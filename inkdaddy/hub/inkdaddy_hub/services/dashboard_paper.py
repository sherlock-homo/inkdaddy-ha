"""Paper-first artwork for the 800 × 480 six-ink display."""

from __future__ import annotations

from calendar import day_abbr, day_name, month_abbr, month_name
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw

from .dashboard_art import _drawing, _font, _text
from .weather_art import BLACK, BLUE, RED, WHITE, YELLOW, weather_condition, weather_symbol

if TYPE_CHECKING:
    from .dashboard_content import WidgetText

Ink = tuple[int, int, int]


@lru_cache(maxsize=24)
def _violet(size: tuple[int, int]) -> Image.Image:
    # Only use mixed ink over broad shapes. Small labels need the full
    # contrast of a single pigment all the way to the edge of each glyph.
    w, h = size
    row = bytes(RED + BLUE) * ((w + 1) // 2)
    pair = row[: w * 3] + bytes(BLUE) * w
    return Image.frombytes("RGB", size, (pair * ((h + 1) // 2))[: w * h * 3])


def _mark(image: Image.Image, left: int, y: int) -> None:
    """Two interlocking petals, shared by the photograph and forecast."""
    mask = Image.new("L", (27, 26))
    ImageDraw.Draw(mask).ellipse((0, 0, 19, 19), fill=255)
    image.paste(_violet(mask.size), (left, y), mask)
    second = Image.new("L", mask.size)
    ImageDraw.Draw(second).ellipse((7, 6, 26, 25), fill=255)
    image.paste(BLUE, (left, y, left + 27, y + 26), second)
    image.paste(YELLOW, (left, y, left + 27, y + 26), ImageChops.multiply(mask, second))


def draw_caption(image: Image.Image, x: int, width: int, taken: str, location: str) -> None:
    """A compact, stable print caption. Never bake a relative age into offline art."""
    gutter, pad = 49, 13
    limit = width - gutter - pad
    lines: list[tuple[str, int, int, Ink]] = []
    if location:
        words = location.split()
        face = _font(21, 700)
        for end in range(1, len(words)):
            if face.getlength(" ".join(words[: end + 1])) > limit:
                lines.append((" ".join(words[:end]), 21, 700, BLUE))
                words = words[end:]
                break
        lines.append((" ".join(words), 21, 700, BLUE))
    if taken:
        lines.append((taken, 18 if location else 21, 600 if location else 700, BLACK if location else BLUE))
    if not lines:
        return
    text_width = min(limit, max(round(_font(s, weight).getlength(t)) + 2 for t, s, weight, _ in lines))
    height = 42 + 23 * (len(lines) - 1)
    y = 463 - height
    d = _drawing(image)
    d.rectangle((x, y, x + gutter + text_width + pad - 1, 462), fill=WHITE)
    _mark(image, x + 11, y + (height - 26) // 2)
    for i, (line, size, weight, color) in enumerate(lines):
        _text(d, line, x + gutter, y + 28 + i * 23, text_width, size, color, weight=weight, anchor="ls")


@lru_cache(maxsize=48)
def symbol(condition: str, size: int) -> Image.Image:
    # The existing weather illustrations have transparent edges but rely on a
    # coloured sky. Translate white clouds to blue and remove the moon cutout.
    original = weather_symbol(condition)
    colors = {WHITE: BLUE, RED: YELLOW}
    image = Image.new("RGBA", original.size)
    pixels = []
    channels = iter(original.tobytes())
    for r, g, b, alpha in zip(channels, channels, channels, channels):
        color = r, g, b
        if condition == "clear-night" and color == BLACK:
            alpha = 0
        pixels.append((*colors.get(color, color), alpha))
    image.putdata(pixels)
    return image.resize((size, size), Image.Resampling.NEAREST)


def _title(tile: Image.Image, label: str) -> None:
    _text(_drawing(tile), label, tile.width // 2, 23, tile.width - 24, 23, BLACK, weight=650, anchor="mt")


def date_tile(size: tuple[int, int], widget: WidgetText) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    parts = widget.value.replace(",", "").split()
    if len(parts) != 3 or parts[0] not in day_abbr or parts[1] not in month_abbr:
        _title(tile, widget.label)
        _text(d, widget.value, w // 2, h // 2, w - 22, 45, BLACK, anchor="mm")
        return tile
    weekday = day_name[list(day_abbr).index(parts[0])]
    month = month_name[list(month_abbr).index(parts[1])]
    _title(tile, widget.label if widget.label and widget.label != "Date" else weekday)
    number = parts[2].lstrip("0") or "0"
    mask = Image.new("L", size)
    _text(_drawing(mask), number, w // 2, h // 2 - 4, w - 26, min(h - 98, 185), 255, weight=750, anchor="mm")
    tile.paste(_violet(size), (0, 0, w, h), mask)
    _text(d, month, w // 2, h - 49, w - 28, 25, BLACK, anchor="mt")
    return tile


def weather_tile(size: tuple[int, int], widget: WidgetText) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    _title(tile, "Current weather" if widget.label in ("Weather", "") else widget.label)
    parts = widget.detail.split(" · ")
    temperature = next((p.replace(" °", "°") for p in parts if not p.startswith("Reported ")), "")
    reported = next((p.replace("Reported ", "As of ", 1) for p in parts if p.startswith("Reported ")), "")
    bottom = h - (61 if reported else 49)
    cy = (bottom + 48) // 2
    icon_size = min(w // 2, bottom - 48, 180)
    art = symbol(weather_condition(widget.value), icon_size)
    text_width = w - icon_size - (16 if w < 250 else 50)
    text_size = min(h - 120, 115)
    if temperature:
        while text_size > 12 and _font(text_size, 700).getlength(temperature) > text_width:
            text_size -= 1
        text_width = round(_font(text_size, 700).getlength(temperature))
    else:
        text_width = 0
    left = (w - text_width - icon_size) // 2
    tile.paste(art, (left, cy - icon_size // 2), art)
    _text(d, temperature, left + icon_size, cy, text_width, text_size, BLUE, weight=700, anchor="lm")
    _text(d, widget.value or "Unavailable", w // 2, bottom, w - 20, 25, BLACK, anchor="mt")
    if reported:
        _text(d, reported, w // 2, h - 27, w - 20, 16, BLACK, anchor="mt")
    return tile


def battery_tile(size: tuple[int, int], widget: WidgetText) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    _title(tile, "Battery" if widget.label in ("Display battery", "Battery", "") else widget.label)
    try:
        level = float(widget.value.removesuffix("%"))
        if not 0 <= level <= 100:
            raise ValueError
    except ValueError:
        _text(d, widget.value, w // 2, h // 2, w - 22, 36, BLACK, anchor="mm")
        return tile
    _text(d, widget.value, w // 2, h // 2, w - 38, 76, BLUE, weight=700, anchor="mm")
    left, right = (w - min(140, w - 42)) // 2, (w + min(140, w - 42)) // 2
    y = h - 47
    d.rounded_rectangle((left - 2, y, right - 2, y + 19), radius=5, outline=BLUE, width=2)
    d.rectangle((right, y + 6, right + 3, y + 13), fill=BLUE)
    amount = round((right - left - 9) * level / 100)
    if amount:
        d.rectangle((left + 3, y + 5, left + amount + 2, y + 14), fill=RED if level <= 20 else BLUE)
    return tile
