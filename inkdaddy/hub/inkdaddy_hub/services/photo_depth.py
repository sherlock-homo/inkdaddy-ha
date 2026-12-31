"""Subject-aware photo captions, composed locally at the panel's native size."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from .dashboard_art import _TYPEFACE, _font
from .photo_typography import _line, _stack, caption_layers
from .portrait_focus import Box, faces

if TYPE_CHECKING:
    from onnxruntime import InferenceSession

_LOG = logging.getLogger(__name__)
_MODEL = Path(__file__).with_name("u2netp.onnx")
_SHA256 = "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8"
_LOCK = Lock()


@lru_cache(maxsize=1)
def _session() -> InferenceSession | None:
    """One CPU session per worker. Never fetch weights or send photos over the network."""
    try:
        import onnxruntime as ort

        model = _MODEL.read_bytes()
        if hashlib.sha256(model).hexdigest() != _SHA256:
            raise ValueError("Unexpected subject model")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        return ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
    except Exception:  # noqa: BLE001 - native runtime errors must not stop playback
        _LOG.warning("Photo depth unavailable. Using adaptive captions.")
        return None


def depth_available() -> bool:
    with _LOCK:
        return _session() is not None


def _subject(image: Image.Image) -> Image.Image | None:
    """Estimate a foreground silhouette from the final crop, never the original upload."""
    with _LOCK:
        model = _session()
        if model is None:
            return None
        import numpy as np

        small = image.convert("RGB").resize((320, 320), Image.Resampling.LANCZOS)
        pixels = np.asarray(small, dtype=np.float32)
        pixels /= max(1.0, float(pixels.max()))
        pixels -= (0.485, 0.456, 0.406)
        pixels /= (0.229, 0.224, 0.225)
        batch = np.ascontiguousarray(pixels.transpose(2, 0, 1)[None])
        scores = model.run(["1959"], {"input.1": batch})[0][0, 0]
        if not np.isfinite(scores).all() or scores.max() < 0.75 or scores.min() > 0.25:
            return None
        mask = Image.fromarray((scores.clip(0, 1) * 255).astype("uint8"))
    return mask.resize(image.size, Image.Resampling.BICUBIC)


def _titles(taken: str, place: str) -> tuple[str, str]:
    parts = re.fullmatch(r"(.+?) 0?(\d{1,2}), (\d{4})", taken)
    if parts:
        month, day, year = parts.groups()
        if place:
            return f"{place}  ·  {year}", f"{month} {day}"
        return year, f"{month} {day}"
    return (place, taken) if taken else ("", place)


@dataclass(frozen=True)
class _Placement:
    ink: Image.Image
    title: Image.Image
    x: int
    y: int
    light: bool
    cost: float


@lru_cache(maxsize=8)
def _date_face(size: int) -> ImageFont.FreeTypeFont:
    # Use a separate font instance. Changing axes on the shared dashboard
    # face would also condense the clock and weather on subsequent renders.
    face = ImageFont.truetype(str(_TYPEFACE), 3 * size, layout_engine=ImageFont.Layout.BASIC)
    face.set_variation_by_axes([12, 455, 75])
    return face


def _headline(title: str, size: int) -> Image.Image | None:
    font = _date_face(size)
    if font.getlength(title) > 480 * 3:
        return None
    left, top, right, bottom = map(round, font.getbbox(title))
    if right <= left or bottom <= top:
        return None
    big = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(big).text((-left, -top), title, font=font, fill=255)
    # Round sharp terminals slightly before downsampling to panel size.
    blur = max(2, size / 27)
    soft = ImageOps.expand(big, 8).filter(ImageFilter.GaussianBlur(blur))
    glyphs = soft.point([0] * 125 + [255] * 131)
    bounds = glyphs.getbbox()
    return glyphs.crop(bounds).reduce(3) if bounds else None


def _placement(image: Image.Image, matte: Image.Image, core: Image.Image,
               portraits: list[Box], taken: str, place: str) -> _Placement | None:
    """Find a skyline that crosses a few lower strokes without losing a letter."""
    kicker, title = _titles(taken, place)
    gray = image.convert("L")
    detail = ImageChops.difference(gray, gray.filter(ImageFilter.GaussianBlur(4)))
    best = None
    if _font(19, 610).getlength(kicker) > 425:
        return None
    lines = [_line(kicker, 19, 610, 435)] if kicker else []
    for size in (148, 128, 112, 96, 90, 80, 70, 62, 56):
        headline = _headline(title, size)
        if headline is None:
            continue
        big = headline.point([0] * 128 + [255] * 128)
        total = big.histogram()[255]
        # Check each run of connected columns as well as the whole line.
        # A small amount of missing ink could otherwise erase one digit's base.
        runs = []
        for match in re.finditer(b"\x01+", bytes(big.getprojection()[0])):
            left, right = match.span()
            runs.append((left, right, big.crop((left, 0, right, big.height)).histogram()[255]))
        for step in range(17):
            ax = step / 16
            align = ax if step in (0, 16) else 0.5
            label = _stack([*lines, big], align)
            w, h = label.size
            offset = round(align * (w - big.width))
            x = 30 + round((740 - w) * ax)
            small = label.crop((0, 0, w, lines[0].height)) if lines else None
            min_y = 19
            for y in range(min_y, 226 - h, 3):
                box = x, y, x + w, y + h
                covered = ImageChops.darker(label, matte.crop(box))
                bounds = covered.getbbox()
                if not bounds or bounds[1] < h - big.height * 0.23:
                    continue
                hidden = covered.histogram()[255]
                loss = hidden / max(total, 1)
                if not 0.019 <= loss <= 0.095:
                    continue
                # Prefer a solid subject continuing below the type. Reject thin
                # lines like arches, foliage and stray strands across the text.
                below = y + max(8, big.height // 4)
                support = core.crop((x, below, x + w, below + h))
                if ImageChops.subtract(covered, support).histogram()[255] > hidden * 0.15:
                    continue
                if any(covered.crop((offset + l, 0, offset + r, h)).histogram()[255] > area * 0.18
                       for l, r, area in runs):
                    continue
                # Avoid a rectangular face-shaped cutout if segmentation missed a head.
                ink = ImageChops.subtract(label, covered)
                if any(ink.crop((l - x, t - y, r - x, b - y)).getbbox()
                       for l, t, r, b in portraits if l < x + w and r > x and t < y + h and b > y):
                    continue
                stats = ImageStat.Stat(gray.crop(box), ink)
                texture = ImageStat.Stat(detail.crop(box), ink).mean[0]
                mean = stats.mean[0]
                light = mean < 158
                contrast = mean * 0.65 if light else 255 - mean
                if small is not None:
                    tones = ImageStat.Stat(gray.crop((x, y, x + w, y + small.height)), small)
                    conflict = tones.mean[0] if light else 255 - tones.mean[0]
                    contrast += conflict * 0.75 + tones.stddev[0] * 0.60
                score = (abs(0.051 - loss) * 525 + (148 - size) * 0.38
                         + abs(ax - 0.5) * 38 + (y - min_y) * 0.08
                         + contrast * 0.24 + stats.stddev[0] * 0.35 + texture * 0.72)
                if best is None or score < best.cost:
                    # Compute the rim before clipping so it follows the
                    # type, never the outline of a head.
                    title_mask = Image.new("L", label.size)
                    title_mask.paste(headline, (offset, h - big.height))
                    best = _Placement(ink, title_mask, x, y, light, score)
    return best


def depth_layers(image: Image.Image, taken: str, place: str) -> tuple[Image.Image, Image.Image]:
    """Set translucent type behind the subject, with adaptive captions on crowded crops."""
    if image.size != (800, 480):
        raise ValueError("Expected a framed 800 × 480 photo.")
    taken, place = " ".join(taken.split())[:256], " ".join(place.split())[:256]
    if not taken and not place:
        return image, Image.new("RGBA", image.size)
    try:
        subject = _subject(image)
    except Exception:  # noqa: BLE001 - native runtime errors must not stop playback
        _LOG.warning("Subject detection failed. Using an adaptive caption.")
        subject = None
    if subject is None:
        return caption_layers(image, taken, place)
    matte = subject.point([0] * 64 + [255] * 192).filter(ImageFilter.MaxFilter(5))
    core = subject.point([0] * 148 + [255] * 108).filter(ImageFilter.MaxFilter(7))
    portraits = faces(image)
    choice = _placement(image, matte, core, portraits, taken, place)
    if choice is None:
        return caption_layers(image, taken, place, portraits=portraits)
    return image, _glass(image, choice, matte, portraits)


def _glass(image: Image.Image, choice: _Placement, matte: Image.Image,
           portraits: list[Box]) -> Image.Image:
    """A clear rim and a translucent interior. Keep the smaller line solid."""
    x, y = choice.x, choice.y
    width, height = choice.ink.size
    box = (x, y, x + width, y + height)
    glyphs = choice.title
    title_box = glyphs.getbbox()
    assert title_box is not None  # Placement requires visible lettering.
    top = title_box[1]
    # A vertical wash lets the actual photograph show through the date.
    # Stronger pigment where it would blend into a bright or dark patch.
    local = image.crop(box).convert("L").filter(ImageFilter.GaussianBlur(3))
    competing = local if choice.light else ImageChops.invert(local)
    coat = Image.linear_gradient("L").resize((width, height - top))
    coat = coat.point([round(235 - 99 * (v / 255) ** 1.45) for v in range(256)])
    tint = Image.new("L", glyphs.size)
    tint.paste(coat, (0, top))
    tint = ImageChops.add(tint, competing.point([max(0, v - 75) // 2 for v in range(256)]))
    # Erode with a clear border even at the top and bottom of the tight crop.
    expanded = ImageOps.expand(glyphs, 1)
    inside = expanded.filter(ImageFilter.MinFilter(3)).crop((1, 1, width + 1, height + 1))
    coverage = ImageChops.subtract(glyphs, ImageChops.multiply(inside, ImageChops.invert(tint)))
    if top:
        coverage.paste(choice.ink.crop((0, 0, width, top)), (0, 0))
    coverage.paste(0, (0, 0, width, height), matte.crop(box))
    color = (176, 244, 255) if choice.light else (17, 30, 62)
    layer = Image.new("RGB", glyphs.size, color)
    # A fine light-catching edge runs up the left and along the top.
    highlight = ImageChops.subtract(glyphs, expanded.crop((0, 0, width, height)))
    edge = (255, 255, 255) if choice.light else (102, 116, 151)
    layer.paste(edge, (0, 0, width, height), highlight)
    layer.paste("white" if choice.light else "black", (0, 0, width, top))
    layer.putalpha(coverage)
    art = Image.new("RGBA", image.size)
    art.paste(layer, box)
    for face in portraits:
        art.paste((0, 0, 0, 0), face)
    return art


def panel_ink(art: Image.Image) -> Image.Image:
    """Convert a translucent caption to exact ink over the original dithered photo."""
    alpha = art.getchannel("A")
    bounds = alpha.getbbox()
    if not bounds or not any(alpha.histogram()[1:255]):
        return art
    # Ordered coverage keeps the type independent of the photo's own error
    # diffusion. Holes in the pigment reveal the original panel pixels.
    local = alpha.crop(bounds)
    rows = (bytes(8 + 16 * rank for rank in row) for row in (
        (0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5),
    ))
    strip = b"".join((row * ((local.width + 3) // 4))[:local.width] for row in rows)
    screen = Image.frombytes("L", local.size, strip * ((local.height + 3) // 4))
    ink = ImageChops.subtract(local, screen).point([0] + [255] * 255)
    # Keep every printed mark either black or white, even on monochrome photos.
    pigment = art.crop(bounds).convert("L").point([0] * 128 + [255] * 128).convert("RGBA")
    pigment.putalpha(ink)
    output = Image.new("RGBA", art.size)
    output.paste(pigment, bounds)
    return output
