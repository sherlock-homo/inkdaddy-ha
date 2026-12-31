import { Bytes, Logger, MemoryBlobStorageDriver, Millis } from "@matter/main";
import { BdxInitMessageSchema, BdxMessenger, BdxProtocol, Flow, NodeSession, ScopedStorage } from "@matter/main/protocol";
import { BdxMessageType, BdxStatusCode } from "@matter/main/types";
import { FRAME_BYTES, FRAME_SCOPE, FramePacking, MAX_BLOCK_BYTES, PALETTE_PACKED_BYTES } from "./wire.mjs";

const logger = Logger.get("FrameBdx");
const MAX_STAGED_FRAMES = 4;
const FRAME_TTL_MS = 15 * 60_000;
const designator = /^inkdaddy\/([a-f0-9]{24})\.(raw|packed)$/;

// Limit the upstream generic BDX handler to receiver-driven requests for an exact,
// temporarily offered frame on this CASE peer. Other BDX traffic never gets storage.
export class FrameBdxProtocol extends BdxProtocol {
  #peers = new Map();

  constructor() {
    super();
    this.sessionStarted.on((session, scope) => {
      if (scope === FRAME_SCOPE) trackFrameSession(session);
    });
  }

  isTransferring(peerAddress, transferId) {
    const active = this.sessionFor(peerAddress, FRAME_SCOPE);
    const file = active?.initMessage?.fileDesignator;
    return file !== undefined && designator.exec(Bytes.toString(file))?.[1] === transferId;
  }

  async onNewExchange(exchange, message) {
    let rejection = BdxStatusCode.UnexpectedMessage;
    let allowed = false;
    if (exchange.session instanceof NodeSession && !exchange.session.isPase &&
        message.payloadHeader.messageType === BdxMessageType.ReceiveInit) {
      try {
        const request = new BdxInitMessageSchema().decode(message.payload);
        const [, transferId, suffix] = designator.exec(Bytes.toString(request.fileDesignator)) ?? [];
        const peer = this.#peers.get(exchange.session.peerAddress.toString());
        const offered = transferId && peer?.frames.get(transferId);
        allowed = offered && suffix === offered.suffix && offered.expires > Date.now() &&
            request.transferProtocol.receiverDrive && !request.transferProtocol.asynchronousTransfer &&
            Number(request.startOffset ?? 0) === 0 && Number(request.maxLength) === offered.length &&
            !request.metaData?.length;
        rejection = BdxStatusCode.FileDesignatorUnknown;
      } catch {
        rejection = BdxStatusCode.BadMessageContent;
      }
    }
    if (allowed) return super.onNewExchange(exchange, message);
    await exchange.nextMessage();
    try {
      await new BdxMessenger(exchange).sendError(rejection);
    } finally {
      await exchange.close();
    }
  }

  stage(peerAddress, transferId, payload, sha256, packing) {
    const length = payload.length;
    if (!validStagedLength(packing, length)) return false;
    const suffix = packing === FramePacking.Raw ? "raw" : "packed";
    const peerKey = peerAddress.toString();
    let peer = this.#peers.get(peerKey);
    if (!peer) {
      const driver = new MemoryBlobStorageDriver();
      const storage = new ScopedStorage(driver, ["display-frames"], FRAME_SCOPE);
      this.enablePeerForScope(peerAddress, storage, {
        maxBlockSize: MAX_BLOCK_BYTES,
        maxTransferSize: FRAME_BYTES,
        preferredDriverModes: [Flow.DriverMode.ReceiverDrive],
        // Match v12's per-response budget for a slow child. No extra messages are sent.
        messageTimeout: Millis(60_000),
      });
      peer = { driver, frames: new Map() };
      this.#peers.set(peerKey, peer);
    }
    for (const [id, frame] of peer.frames) {
      if (frame.expires <= Date.now()) this.release(peerAddress, id);
    }
    const existing = peer.frames.get(transferId);
    if (existing && (existing.sha256 !== sha256 || existing.packing !== packing || existing.length !== length)) return false;
    if (!existing && peer.frames.size >= MAX_STAGED_FRAMES) return false;
    peer.driver.setBytes(["display-frames", transferId], suffix, payload);
    peer.frames.set(transferId, { sha256, packing, length, suffix, expires: Date.now() + FRAME_TTL_MS });
    return true;
  }

  release(peerAddress, transferId) {
    const peer = this.#peers.get(peerAddress.toString());
    const frame = peer?.frames.get(transferId);
    if (!frame) return;
    peer.driver.delete(["display-frames", transferId], frame.suffix);
    peer.frames.delete(transferId);
  }
}

// Log sender progress only. A block sent by the companion may still be lost over Thread.
// Neither filenames nor address, frame ID, digest, or content belong in diagnostics.
export function trackFrameSession(session, warn = message => logger.warn(message)) {
  const start = performance.now();
  let lastProgress = start;
  let bytes = 0;
  let blocks = 0;
  let finished = false;
  session.progressInfo.on(transferred => {
    // Matter.js also emits a zero at negotiation and a final summary.
    if (transferred <= bytes) return;
    bytes = transferred;
    blocks++;
    lastProgress = performance.now();
  });
  session.progressFinished.once(() => { finished = true; });
  session.closed.once(() => {
    if (finished) return;
    const now = performance.now();
    const size = session.transferParameters?.blockSize ?? 0;
    const length = session.dataLength ?? Number(session.initMessage?.maxLength ?? 0);
    warn(`Incomplete frame transfer: blocks_sent=${blocks} bytes_sent=${bytes} total_bytes=${length} ` +
      `block_size=${size} elapsed_ms=${Math.round(now - start)} stalled_ms=${Math.round(now - lastProgress)}`);
  });
}

function validStagedLength(packing, length) {
  switch (packing) {
    case FramePacking.Raw: return length === FRAME_BYTES;
    case FramePacking.PackBits: return length > 0 && length < FRAME_BYTES;
    case FramePacking.Palette: return length === PALETTE_PACKED_BYTES;
    default: return false;
  }
}
