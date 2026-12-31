"""Set type directly in the negative space of an 800 × 480 photograph."""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

from .dashboard_art import _font
from .portrait_focus import Box, faces

_MARGIN = 30
_PANEL = (800, 480)


@dataclass(frozen=True)
class _Setting:
    ink: Image.Image
    x: int
    y: int
    light: bool
    cost: float


def _line(text: str, size: int, weight: int, limit: int, tracking: int = 0) -> Image.Image:
    """Rasterize at final resolution. Keep accents and descenders within the mask."""
    font = _font(size, weight)
    mask = Image.new("L", (limit + size * 2, size * 2))
    draw = ImageDraw.Draw(mask)
    draw.fontmode = "1"
    x = size
    # Limit pathological EXIF strings even when they contain zero-width marks.
    text = " ".join(text.split())[:256]
    if draw.textlength(text, font=font) + tracking * (len(text) - 1) > limit:
        while text and draw.textlength(text + "…", font=font) + tracking * len(text) > limit:
            text = text[:-1]
        text = text.rstrip() + "…"
    for part in (list(text) if tracking else [text]):
        draw.text((x, size), part, fill=255, font=font, anchor="ls")
        x += round(draw.textlength(part, font=font)) + tracking
    return mask.crop(mask.getbbox() or (0, 0, 1, 1))


def _type(taken: str, place: str, size: int) -> list[Image.Image]:
    lines = []
    if place:
        name = _font(size, 590)
        limit = 298 if size == 25 else 230
        if name.getlength(place) > limit and " " in place:
            splits = [i for i, char in enumerate(place) if char == " "]
            split = min(splits, key=lambda i: max(name.getlength(place[:i]), name.getlength(place[i + 1:])))
            lines.append(_line(place[:split], size, 590, limit))
            place = place[split + 1:]
        lines.append(_line(place, size, 590, limit))
    if taken:
        date = taken.upper().replace(" 0", " ")
        lines.append(_line(date, 16 if place else size - 5, 610, 260, 2))
    return lines


def _stack(lines: list[Image.Image], align: float) -> Image.Image:
    width = max(line.width for line in lines)
    height = sum(line.height for line in lines) + 8 * (len(lines) - 1)
    mask = Image.new("L", (width, height))
    y = 0
    for line in lines:
        mask.paste(line, (round(align * (width - line.width)), y))
        y += line.height + 8
    return mask


def _overlap(a: Box, b: Box) -> int:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _choose(gray: Image.Image, taken: str, place: str, portraits: list[Box]) -> _Setting | None:
    # Include hair and give faces breathing room. Even when all margins are
    # crowded, a glyph must never land inside a detected face.
    heads = []
    for left, top, right, bottom in portraits:
        pad, height = (right - left) // 4, bottom - top
        heads.append((left - pad, top - height // 2, right + pad, bottom + height // 5))
    detail = ImageChops.difference(gray, gray.filter(ImageFilter.GaussianBlur(4)))
    best = None
    for size in (25, 21):
        lines = _type(taken, place, size)
        for align in (0.0, 1.0, 0.5):
            mask = _stack(lines, align)
            # Look at the ink and immediate surroundings, not the empty corner
            # of a bounding box next to a short second line.
            sample = mask.filter(ImageFilter.MaxFilter(9))
            x = _MARGIN + round((_PANEL[0] - 2 * _MARGIN - mask.width) * align)
            for anchor in (1.0, 0.0, 0.78, 0.22, 0.5):
                if align == 0.5 and anchor not in (0, 1):
                    continue
                y = _MARGIN + round((_PANEL[1] - 2 * _MARGIN - mask.height) * anchor)
                box = x, y, x + mask.width, y + mask.height
                if any(_overlap(face, box) for face in portraits):
                    continue
                vicinity = x - 16, y - 16, box[2] + 16, box[3] + 16
                proximity = sum(_overlap(head, vicinity) for head in heads)
                stats = ImageStat.Stat(gray.crop(box), sample)
                texture = ImageStat.Stat(detail.crop(box), sample).mean[0]
                # Linear-light diffusion makes mids darker on paper. Account
                # for local variation as well as the mean.
                mean = stats.mean[0]
                spread = stats.stddev[0]
                light = mean < 164
                contrast_cost = mean * 0.65 if light else 255 - mean
                cost = (contrast_cost + spread + 2.1 * texture + proximity / 18
                        + (0 if anchor == 1 else 9 if anchor == 0 else 28)
                        + (12 if align == 0.5 else 0) + (12 if size == 21 else 0))
                if best is None or cost < best.cost:
                    best = _Setting(mask, x, y, light, cost)
    return best


def caption_layers(image: Image.Image, taken: str, place: str, *,
                   portraits: list[Box] | None = None) -> tuple[Image.Image, Image.Image]:
    """Return the photo and its separate, one-bit ink layer for native panel packing."""
    if image.size != _PANEL:
        raise ValueError("Expected a framed 800 × 480 photo.")
    art = Image.new("RGBA", _PANEL)
    taken, place = taken.strip(), " ".join(place.split())[:256]
    if not taken and not place:
        return image, art
    gray = image.convert("L")
    if portraits is None:
        portraits = faces(image)
    choice = _choose(gray, taken, place, portraits)
    if choice is None:
        return image, art
    origin = (choice.x, choice.y)
    alpha = Image.new("L", _PANEL)
    alpha.paste(choice.ink, origin)
    art.paste("white" if choice.light else "black", (0, 0, *_PANEL), alpha)

    # Feather only conflicting tones near the letters. Open sky and deep
    # shadows need no correction. Keep the original, and all faces, untouched.
    light = choice.light
    blend = gray.point([max(0, min(188, round((v - 85 if light else 216 - v) * 1.4)))
                        for v in range(256)])
    proximity = alpha.filter(ImageFilter.GaussianBlur(5)).point([min(255, v * 6) for v in range(256)])
    blend = ImageChops.multiply(blend, proximity)
    for portrait in portraits:
        blend.paste(0, portrait)
    if not blend.getbbox():
        return image, art
    photo = image.convert("RGB")
    photo.paste("black" if light else "white", (0, 0, *_PANEL), blend)
    return photo, art
