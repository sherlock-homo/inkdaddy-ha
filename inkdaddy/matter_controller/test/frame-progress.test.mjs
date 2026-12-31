import { strict as assert } from "node:assert";
import test from "node:test";
import { Observable } from "@matter/main";
import { InkDaddyController } from "../src/controller.mjs";
import { FrameBdxProtocol, trackFrameSession } from "../src/frame-bdx.mjs";

const transferId = "000000112233445566778899";
const session = () => ({
  progressInfo: Observable(), progressFinished: Observable(), closed: Observable(),
  initMessage: { maxLength: 4096, fileDesignator: Buffer.from(`inkdaddy/${transferId}.packed`) },
  transferParameters: { blockSize: 1024 },
});

test("sender reports block progress and duration once on an incomplete transfer without identifiers", () => {
  const bdx = session();
  const warnings = [];
  trackFrameSession(bdx, warning => warnings.push(warning));
  for (const bytes of [0, 1024, 2048, 2048]) bdx.progressInfo.emit(bytes, 4096);
  bdx.closed.emit();
  bdx.closed.emit();
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /^Incomplete frame transfer: blocks_sent=2 bytes_sent=2048 total_bytes=4096 block_size=1024 elapsed_ms=\d+ stalled_ms=\d+$/);
});

test("successful transfers stay quiet and pre-negotiation errors report no blocks", () => {
  const warnings = [];
  for (const success of [true, false]) {
    const bdx = session();
    trackFrameSession(bdx, warning => warnings.push(warning));
    if (success) bdx.progressFinished.emit(4096);
    else bdx.transferParameters = undefined;
    bdx.closed.emit();
    assert.equal(warnings.length, success ? 0 : 1);
  }
  assert.match(warnings[0], /blocks_sent=0 bytes_sent=0 total_bytes=4096 block_size=0/);
});

test("a 120-second receipt recheck leaves the active authenticated download alone", async () => {
  const bdx = new FrameBdxProtocol();
  const peerAddress = { nodeId: 41n };
  const peer = { peerAddress };
  const record = { device_uid: "xiao-mg24-test", offers: [{ id: transferId, state: "queued" }] };
  bdx.sessionFor = (address, scope) => {
    assert.equal(address, peerAddress);
    assert.equal(scope, "inkdaddy");
    return session();
  };
  assert.equal(bdx.isTransferring(peerAddress, "ffffffffffffffffffffffff"), false);
  const manager = { createContext: () => ({ get: async () => ({ 41: record }) }) };
  const controller = await InkDaddyController.open({ peers: { commissioned: [peer] } }, bdx, manager);
  assert.deepEqual(await controller.getReceipt("41", transferId), { transfer_id: transferId, state: "queued" });
  record.offers[0].state = "displayed";
  assert.deepEqual(await controller.getReceipt("41", transferId), { transfer_id: transferId, state: "displayed" });
  await bdx.close();
});
