"""Native ink artwork for the 800 × 480 paper dashboard, editions 4 and 5."""

from __future__ import annotations

from calendar import day_abbr, day_name, month_abbr, month_name
from datetime import date
from functools import lru_cache
from math import cos, radians, sin
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageChops, ImageDraw

from .dashboard_art import _drawing, _font, _text
from .dashboard_paper import _violet
from .weather_art import BLACK, BLUE, RED, WEATHER_SKIES, WHITE, YELLOW, weather_condition

if TYPE_CHECKING:
    from .dashboard_content import WidgetText

Ink = tuple[int, int, int]


def dark_paper(sheet: Image.Image) -> Image.Image:
    """Relight a finished dashboard in panel inks, without touching photo layers."""

    def ink_mask(ink: Ink) -> Image.Image:
        difference = ImageChops.difference(sheet, Image.new("RGB", sheet.size, ink))
        return difference.convert("L").point([255] + [0] * 255)

    night = sheet.copy()
    night.paste(BLACK, mask=ink_mask(WHITE))
    night.paste(WHITE, mask=ink_mask(BLACK))
    # Pure blue is difficult to see on black. Interleave paper white with
    # blue at a different pitch from the red dots in violet. Preserve the
    # warm gold of the sun and moon and the low-battery warning verbatim.
    w, h = sheet.size
    blue = Image.new("RGB", sheet.size, WHITE)
    d = ImageDraw.Draw(blue)
    for x in range(0, w + h, 3):
        d.line((x, 0, x - h, h), fill=BLUE)
    night.paste(blue, mask=ink_mask(BLUE))
    return night


@lru_cache(maxsize=48)
def symbol(condition: str, size: int) -> Image.Image:
    """A single stroke family for current conditions and the seven small illustrations."""
    art = Image.new("RGB", (240, 240), WHITE)
    d = ImageDraw.Draw(art)
    stroke = 7 if size > 76 else 10

    def cloud(x: int, y: int, color: Ink) -> None:
        # Inset the joined silhouette together so there are no lines inside the cloud.
        for i, ink in ((0, color), (stroke, WHITE)):
            d.rounded_rectangle(
                (x + i, y + 40 + i, x + 180 - i, y + 114 - i), radius=38 - i, fill=ink
            )
            d.ellipse((x + 36 + i, y + i, x + 146 - i, y + 110 - i), fill=ink)

    def sun(x: int, y: int, r: int) -> None:
        d.ellipse((x - r, y - r, x + r, y + r), fill=YELLOW)
        for deg in range(0, 360, 30):
            dx, dy = cos(radians(deg)), sin(radians(deg))
            d.line(
                [(round(x + dx * t), round(y + dy * t)) for t in (r + 18, r + 38)],
                fill=BLACK,
                width=stroke,
            )

    if condition == "sunny":
        sun(120, 120, 58)
    elif condition == "clear-night":
        d.ellipse((34, 30, 202, 198), fill=YELLOW)
        d.ellipse((80, 2, 230, 148), fill=WHITE)
        d.polygon(
            (
                (162, 36),
                (172, 68),
                (204, 78),
                (172, 88),
                (162, 120),
                (152, 88),
                (120, 78),
                (152, 68),
            ),
            fill=BLUE,
        )
    elif condition == "partlycloudy":
        sun(154, 92, 38)
        cloud(18, 86, BLACK)
    elif condition == "cloudy":
        cloud(46, 40, BLUE)
        cloud(14, 86, BLACK)
    elif condition == "fog":
        sun(120, 112, 52)
        d.rectangle((0, 122, 240, 240), fill=WHITE)
        for x, y in ((30, 132), (60, 162), (20, 192)):
            d.line((x, y, x + 154, y), fill=BLACK, width=stroke)
    elif condition in ("windy", "windy-variant"):
        if condition == "windy-variant":
            cloud(19, 9, BLUE)
            d.rectangle((0, 91, 240, 240), fill=WHITE)
            d.rectangle((125, 53, 240, 106), fill=WHITE)
        else:
            d.arc((84, 28, 140, 84), 180, 450, fill=BLUE, width=stroke)
            d.line((44, 84 - stroke // 2, 112, 84 - stroke // 2), fill=BLUE, width=stroke)
        d.arc((156, 68, 224, 136), 180, 450, fill=BLACK, width=stroke)
        d.line((14, 136 - stroke // 2, 190, 136 - stroke // 2), fill=BLACK, width=stroke)
        d.arc((98, 160, 154, 216), 270, 540, fill=BLACK, width=stroke)
        d.line((52, 160 + stroke // 2, 126, 160 + stroke // 2), fill=BLACK, width=stroke)
    elif condition == "exceptional":
        d.polygon(((120, 28), (222, 202), (18, 202)), outline=RED, width=stroke)
        d.line((120, 90, 120, 144), fill=RED, width=14)
        d.ellipse((112, 158, 128, 174), fill=RED)
    elif condition in WEATHER_SKIES:
        cloud(30, 26, BLACK)
        if condition.startswith("lightning"):
            d.polygon(
                ((122, 118), (154, 118), (130, 160), (156, 160), (88, 230), (108, 182), (84, 182)),
                fill=YELLOW,
            )
        if condition != "lightning":
            xs = [68, 104, 140, 176] if condition == "pouring" else [72, 120, 168]
            for x in xs:
                if condition == "hail":
                    d.ellipse((x - 12, 170, x + 12, 194), fill=BLUE)
                elif condition == "snowy" or (x == 120 and condition == "snowy-rainy"):
                    for dx, dy in ((20, 0), (10, 18), (-10, 18)):
                        d.line((x - dx, 182 - dy, x + dx, 182 + dy), fill=BLUE, width=stroke)
                elif x != 120 or condition != "lightning-rainy":
                    d.line(
                        (x + 10, 162, x - 8, 222 if condition == "pouring" else 202),
                        fill=BLUE,
                        width=stroke,
                    )
    # Stipple only after sizing. One red dot in eight warms the panel's yellow.
    art = art.resize((size, size), Image.Resampling.NEAREST)
    for y in range(0, size, 2):
        for x in range(y % 4, size, 4):
            if art.getpixel((x, y)) == YELLOW:
                art.putpixel((x, y), RED)
    return art


def _date_parts(value: str) -> tuple[str, str, str] | None:
    parts = value.replace(",", "").split()
    if len(parts) != 3 or parts[0] not in day_abbr or parts[1] not in month_abbr:
        return None
    weekday = day_name[list(day_abbr).index(parts[0])]
    month = month_name[list(month_abbr).index(parts[1])]
    return weekday, month, parts[2].lstrip("0") or "0"


def date_tile(size: tuple[int, int], widget: WidgetText, *, primary: Ink = BLUE) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    cx, cy = w // 2, h // 2
    parts = _date_parts(widget.value)
    if not parts:
        _text(d, widget.label, cx, cy - 45, w - 30, 21, BLUE, anchor="mm")
        _text(d, widget.value, cx, cy, w - 30, 35, BLACK, anchor="mm")
        return tile
    weekday, month, number = parts
    title = weekday if widget.label in ("Date", "") else widget.label
    _text(d, title, cx, cy + 58, w - 30, 23, BLACK, weight=480, anchor="mm")
    mask = Image.new("L", size)
    _text(_drawing(mask), number, cx, cy - 2, w - 30, 92, 255, weight=440, anchor="mm")
    number_ink = _violet(size) if primary == BLUE else BLACK if primary == WHITE else primary
    tile.paste(number_ink, (0, 0), mask)
    _text(d, month.upper(), cx, cy - 66, w - 30, 19, BLACK, weight=540, anchor="mm")
    return tile


def _battery(tile: Image.Image, widget: WidgetText, cx: int, cy: int) -> None:
    d = _drawing(tile)
    x, y = cx - 22, cy - 9
    d.rounded_rectangle((x, y, x + 39, y + 17), radius=5, outline=BLACK, width=2)
    d.rounded_rectangle((x + 42, y + 5, x + 44, y + 12), radius=1, fill=BLACK)
    try:
        level = float(widget.value.removesuffix("%"))
    except ValueError:
        level = -1
    if not 0 <= level <= 100:
        d.line((x + 13, y + 9, x + 26, y + 9), fill=BLACK, width=2)
    elif level:
        amount = max(1, round(level * 0.32))
        d.rectangle((x + 4, y + 4, x + 3 + amount, y + 13), fill=RED if level <= 20 else BLUE)


def is_plugged_in(widget: WidgetText, edition: int) -> bool:
    return edition >= 5 and widget.detail.startswith(("Plugged in", "Charging"))


def _plug(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    """A small power plug drawn independently of the battery's state of charge."""
    for dx in (-4, 4):
        draw.line((x + dx, y - 9, x + dx, y - 3), fill=BLACK, width=2)
    draw.rounded_rectangle((x - 6, y - 4, x + 6, y + 5), radius=3, fill=BLACK)
    draw.line((x, y + 5, x, y + 9), fill=BLACK, width=3)


def battery_tile(
    size: tuple[int, int], widget: WidgetText, *, powered: bool = False
) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    cx, cy = w // 2, h // 2
    if powered:
        _plug(d, cx - 28, cy - 66)
    _battery(tile, widget, cx + 12 if powered else cx, cy - 66)
    _text(d, widget.value, cx, cy - 2, w - 30, 56, BLACK, weight=410, anchor="mm")
    label = "Battery" if widget.label in ("", "Display battery") else widget.label
    _text(d, label, cx, cy + 58, w - 30, 23, BLACK, weight=480, anchor="mm")
    _text(d, widget.detail, cx, cy + 96, w - 26, 16, BLACK, weight=500, anchor="mm")
    return tile


def _weather_figure(widget: WidgetText, width: int) -> tuple[Image.Image, str, str]:
    """Fit the icon and temperature together. Set the unit as a smaller superscript."""
    parts = widget.detail.split(" · ")
    temp = next((p for p in parts if not p.startswith("Reported ")), "")
    reported = next((p for p in parts if p.startswith("Reported ")), "")
    value, deg, unit = temp.partition("°")
    number = value.strip().removesuffix(".0")[:32]
    suffix = deg + unit.strip()[:3]
    condition = weather_condition(widget.value)
    icon = min(150, width // 3 if number else width) if condition in WEATHER_SKIES else 0
    gap = 20 if icon and number else 0
    font_size = 148
    while True:
        digits = round(_font(font_size, 375).getlength(number))
        unit_size = max(12, font_size // 3)
        units = round(_font(unit_size, 500).getlength(suffix))
        if icon + gap + digits + units <= width or font_size <= 12:
            break
        font_size -= 1
    total = min(width, icon + gap + digits + units)
    figure = Image.new("RGB", (total, 150), WHITE)
    if icon:
        figure.paste(symbol(condition, icon), (0, 75 - icon // 2))
    if number:
        d = _drawing(figure)
        x = icon + gap
        top = 75 - font_size // 3
        _text(d, number, x, top, total - x - units, font_size, BLACK, weight=375)
        _text(d, suffix, total - units, top, units, unit_size, BLACK, weight=500)
    return figure, reported, suffix


def weather_tile(size: tuple[int, int], widget: WidgetText) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    cx, cy = w // 2, h // 2
    if widget.label not in ("Weather", "Current weather", ""):
        _text(d, widget.label, cx, cy - 92, w - 28, 19, BLUE, anchor="mm")
    figure, reported, _ = _weather_figure(widget, w - 28)
    if figure.width:
        tile.paste(figure, (cx - figure.width // 2, cy - 86))
    y = cy + 67 if figure.width else cy
    _text(d, widget.value or "Unavailable", cx, y, w - 26, 23, BLACK, weight=480, anchor="mm")
    _text(d, reported, cx, cy + 96, w - 26, 16, BLACK, weight=500, anchor="mm")
    return tile


def forecast_tile(
    size: tuple[int, int],
    forecast: WidgetText,
    accent: Ink,
    *,
    heading: str | None = None,
    center_days: bool = False,
) -> Image.Image:
    tile = Image.new("RGB", size, WHITE)
    d = _drawing(tile)
    w, h = size
    compact, short = w < 250, h < 146
    pad = 9 if compact else 32
    if heading is None:
        unit = getattr(forecast, "unit", "")
        title = "" if forecast.label in ("7-day forecast", "Forecast") else forecast.label
        heading = " · ".join(p for p in (title, forecast.value, "°" + unit if unit else "") if p)
    if heading:
        fs = 15 if short or compact else 21
        ink = BLACK if accent in (YELLOW, WHITE) else accent
        _text(
            d, heading, w // 2, 15 if short else 20, w - 2 * pad, fs, ink, weight=570, anchor="mm"
        )
    days = getattr(forecast, "days", ())
    if not days:
        _text(
            d,
            forecast.detail or "Forecast unavailable",
            w // 2,
            h // 2 + 8,
            w - 2 * pad,
            22,
            BLACK,
            anchor="mm",
        )
        return tile
    # Distribute a short week evenly without pushing a pair to opposite edges.
    columns = max(4, min(len(days), 7)) if center_days else 7
    col = (w - 2 * pad) / columns
    offset = (columns - min(len(days), 7)) / 2 if center_days else 0
    width = int(col) - 2
    wide = col > 75
    top = h // 2 - 50
    degree = "" if compact else "°"
    for i, day in enumerate(days[:7]):
        x = round(pad + (i + offset + 0.5) * col)
        label = date.fromisoformat(day.date).strftime("%a")
        _text(
            d,
            label[:1] if compact else label,
            x,
            40 if short else top,
            width,
            14 if compact or short else 21 if wide else 17,
            BLACK,
            weight=540,
            anchor="mm",
        )
        if not short:
            icon = min(width, 57)
            tile.paste(symbol(day.condition, icon), (x - icon // 2, top + 44 - icon // 2))
        _text(
            d,
            f"{day.high}{degree}",
            x,
            67 if short else top + 95,
            width,
            15 if compact else 18 if short else 32 if wide else 24,
            BLACK,
            weight=590,
            anchor="mm",
        )
        _text(
            d,
            f"{day.low}{degree}",
            x,
            92 if short else top + 129,
            width,
            13 if compact else 15 if short else 23 if wide else 18,
            BLUE,
            weight=510,
            anchor="mm",
        )
    return tile


# Compose the overview as a single spread only when the four widgets occupy
# their original positions. Reordered YAML should not change the artwork.
_OVERVIEW = {
    "date": (0, 0, 1, 1),
    "weather": (1, 0, 2, 1),
    "device_battery": (3, 0, 1, 1),
    "forecast": (0, 1, 4, 1),
}


def overview(
    tiles: list[dict[str, Any]], widgets: list[WidgetText], *, edition: int = 4
) -> Image.Image | None:
    if (
        len(tiles) != 4
        or {str(t.get("source", {}).get("type")): (t["x"], t["y"], t["w"], t["h"]) for t in tiles}
        != _OVERVIEW
    ):
        return None
    content = {t["source"]["type"]: widget for t, widget in zip(tiles, widgets, strict=True)}
    today, battery = content["date"], content["device_battery"]
    weather, forecast = content["weather"], content["forecast"]
    tile = Image.new("RGB", (800, 480), WHITE)
    d = _drawing(tile)
    parts = _date_parts(today.value)
    when = f"{parts[0]}, {parts[1]} {parts[2]}" if parts else today.value
    if today.label not in ("Date", ""):
        when = f"{today.label} · {when}"
    _text(d, when, 48, 43, 414, 26, BLACK, weight=520, anchor="lm")
    level = battery.value
    custom_battery = battery.label not in ("Battery", "Display battery", "")
    if custom_battery:
        _text(d, battery.label, 590, 43, 116, 18, BLACK, weight=480, anchor="rm")
    powered = is_plugged_in(battery, edition)
    if powered:
        _plug(d, 688, 43)
    shift = 22 if powered else 0
    _text(
        d,
        level,
        695 - shift,
        43,
        (95 if custom_battery else 212) - shift,
        23,
        BLACK,
        weight=480,
        anchor="rm",
    )
    _battery(tile, battery, 731, 43)
    _text(d, battery.detail, 752, 72, 250, 16, BLACK, anchor="rm")

    figure, reported, unit = _weather_figure(weather, 436)
    custom = weather.label not in ("Weather", "Current weather", "")
    place = weather.label if custom else forecast.value
    detail = weather.value or "Unavailable"
    place_width = _font(34, 540).getlength(place[:256])
    detail_width = _font(28, 470).getlength(detail[:256])
    label_width = min(268, round(max(place_width, detail_width)))
    x = (800 - figure.width - 42 - label_width) // 2
    if figure.width:
        tile.paste(figure, (x, 96))
        x += figure.width + 42
    else:
        x = (800 - label_width) // 2
    room = 752 - x
    mask = Image.new("L", (room, 54))
    _text(_drawing(mask), place, 0, 27, room, 34, 255, weight=540, anchor="lm")
    tile.paste(_violet(mask.size), (x, 119), mask)
    _text(d, detail, x, 191, room, 28, BLACK, weight=470, anchor="lm")
    _text(d, reported, x, 225, room, 16, BLACK, weight=500, anchor="lm")

    # Current weather and the forecast may have different units or custom names.
    title = "" if forecast.label in ("7-day forecast", "Forecast") else forecast.label
    degrees = "°" + getattr(forecast, "unit", "") if getattr(forecast, "days", ()) else ""
    if not title and not custom and degrees and degrees != unit:
        title = "Forecast"
    heading = " · ".join(
        p
        for p in (title, forecast.value if custom else "", degrees if degrees != unit else "")
        if p
    )
    strip = forecast_tile((800, 237), forecast, YELLOW, heading=heading, center_days=edition >= 5)
    tile.paste(strip, (0, 243))
    return tile
