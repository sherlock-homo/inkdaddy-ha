from dataclasses import replace
from datetime import date, timedelta
from struct import iter_unpack

from inkdaddy_hub.services.dashboard_art import _battery_tile, _weather_tile, render_forecast_tile
from inkdaddy_hub.services.dashboard_content import ForecastText, PhotoOverlay, WidgetText, render_dashboard
from inkdaddy_hub.services.dashboard_forecast import ForecastDay
from inkdaddy_hub.services.home_assistant import _WEATHER_STATES
from inkdaddy_hub.services.palette import WAVESHARE_7COLOR_6, raw_frame_from_image
from inkdaddy_hub.services.weather_art import (
    BLACK,
    BLUE,
    GREEN,
    RED,
    WEATHER_SKIES,
    WHITE,
    YELLOW,
    foreground,
)
from PIL import Image, ImageChops


def _luminance(rgb):
    linear = [
        v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in rgb
    ]
    return sum(v * w for v, w in zip(linear, (0.2126, 0.7152, 0.0722)))


def test_every_weather_sky_keeps_legible_text_on_the_packed_panel():
    assert set(WEATHER_SKIES) == _WEATHER_STATES
    art = set()
    for condition, background in WEATHER_SKIES.items():
        value = condition.replace("partlycloudy", "partly cloudy").replace("-", " ").capitalize()
        tile = _weather_tile((188, 198), WidgetText("Weather", value, "52 °F"))
        text_ink = foreground(background)
        lo, hi = sorted([_luminance(background), _luminance(text_ink)])
        assert (hi + 0.05) / (lo + 0.05) >= 4.5
        # Both the temperature and condition must be present on uninterrupted sky.
        assert {c for _, c in tile.crop((14, 61, 95, 127)).getcolors()} == {background, text_ink}
        assert {c for _, c in tile.crop((13, 157, 177, 187)).getcolors()} == {background, text_ink}
        art.add(tile.crop((100, 12, 188, 152)).tobytes())
        raw, _ = raw_frame_from_image(tile, dither=True)
        panel = dict(zip(WAVESHARE_7COLOR_6.colors, WAVESHARE_7COLOR_6.packed_values))
        channels = iter(tile.tobytes())
        colors = zip(channels, channels, channels)
        assert raw == bytes((panel[a] << 4) | panel[b] for a, b in zip(colors, colors))
    assert len(art) == len(_WEATHER_STATES)


def test_battery_fill_tracks_real_charge_and_preserves_missing_state():
    w, h = 383, 198
    # Exact unoccluded row inside the outlined track.
    for level, color in [(0, RED), (12, RED), (50, YELLOW), (83, GREEN), (100, GREEN)]:
        tile = _battery_tile((w, h), WidgetText("Battery", f"{level}%", "Last reported"))
        channels = iter(tile.crop((20, 93, w - 21, 94)).tobytes())
        row = zip(channels, channels, channels)
        filled = sum(c == color for c in row)
        # The inner track spans 313 px at this widget size.
        assert filled == round(313 * level / 100)
    missing = _battery_tile((w, h), WidgetText("Battery", "Unavailable"))
    assert missing.getpixel((34, 93)) == BLACK
    assert ImageChops.difference(
        missing, _battery_tile((w, h), WidgetText("Battery", "0%"))
    ).getbbox()


def test_forecast_dispatch_renders_all_seven_days_on_full_dashboard():
    base = date(2026, 11, 25)
    days = tuple(
        ForecastDay(str(base + timedelta(days=i)), 50 + i, 30 + i, "sunny") for i in range(7)
    )
    forecast = ForecastText("7-day forecast", "Atlanta, GA", unit="F", days=days)
    cfg = {
        "name": "Home Status",
        "theme": {"primary": "red", "accent": "blue"},
        "widgets": [
            {
                "type": "weather_summary",
                "source": {"type": "forecast"},
                "x": 0,
                "y": 1,
                "w": 4,
                "h": 1,
            }
        ],
    }
    dashboard = render_dashboard(cfg, [forecast])
    tile = render_forecast_tile((800, 237), forecast, "blue")
    assert dashboard.crop((0, 243, 800, 480)).tobytes() == tile.tobytes()
    # A custom dashboard can leave the complete top row empty. Its name stays in the app.
    assert dashboard.crop((0, 0, 800, 243)).getcolors() == [(800 * 243, (255, 255, 255))]
    assert render_dashboard({**cfg, "name": "Renamed"}, [forecast]).tobytes() == dashboard.tobytes()
    for i in range(7):
        rows = list(days)
        rows[i] = replace(rows[i], high=91)
        changed = render_forecast_tile((800, 237), replace(forecast, days=tuple(rows)), "blue")
        x0, y0, x1, _ = ImageChops.difference(tile, changed).getbbox()
        assert 16 + i * (768 / 7) <= x0 < x1 <= 17 + (i + 1) * (768 / 7)
        assert y0 > 80
    assert {c for _, c in tile.getcolors()} <= set(WAVESHARE_7COLOR_6.colors)


def test_tiles_can_use_all_four_corners_and_different_upper_row_widths():
    specs = [("date", 0, 1), ("weather", 1, 2), ("device_battery", 3, 1)]
    tiles = [{"type": "stat", "source": {"type": kind}, "x": x, "y": 0, "w": w, "h": 1}
             for kind, x, w in specs]
    values = [WidgetText("Date", "Tue, Sep 16"), WidgetText("Weather", "Sunny", "99 °F"), WidgetText("Battery", "20%")]
    image = render_dashboard({"widgets": tiles, "theme": {"primary": "green"}}, values)
    assert image.getpixel((0, 0)) == image.getpixel((196, 236)) == GREEN
    assert image.getpixel((203, 0)) == WEATHER_SKIES["sunny"]
    assert image.getpixel((603, 0)) == image.getpixel((799, 236)) == BLACK
    # Straight section of the vertical gauge tracks its filled height.
    charge = [y for y in range(237) if image.getpixel((689, y)) == RED]
    assert len(charge) == round((160 - 14) * .20)
    full = {**tiles[0], "w": 4, "h": 2}
    edge = render_dashboard({"widgets": [full], "theme": {"primary": "green"}}, values[:1])
    assert all(edge.getpixel(point) == GREEN for point in ((0, 0), (799, 0), (0, 479), (799, 479)))


def test_forecast_overlay_preserves_original_footer_only_on_saved_offers():
    forecast = ForecastText("Forecast", "Atlanta", days=(ForecastDay("2026-11-25", 54, 44, "rainy"),))
    # An optional key from imported YAML cannot enable historical art on a newly rendered overlay.
    tile = {"x": 0, "y": 0, "w": 4, "forecast": True}
    overlay = PhotoOverlay({"widgets": [tile]}, [forecast])
    original = Image.new("RGB", (800, 480), "white")
    current = overlay.render(original)
    assert PhotoOverlay.from_snapshot(overlay.snapshot).render(original).tobytes() == current.tobytes()
    old = [{**overlay.snapshot[0], "forecast": True}]
    replay = PhotoOverlay.from_snapshot(old)
    assert replay.snapshot == old
    old_art = render_forecast_tile((766, 114), forecast, legacy=True)
    assert replay.render(original).crop((17, 18, 783, 132)).tobytes() == old_art.tobytes()
    footer = (666, 116, 767, 132)
    assert current.crop(footer).getcolors() == [(101 * 16, WHITE)]
    dev29 = [{k: v for k, v in overlay.snapshot[0].items() if k != "art_version"}]
    assert PhotoOverlay.from_snapshot(dev29).render(original).crop(footer).getcolors() == [(101 * 16, YELLOW)]
    assert len(replay.render(original).crop(footer).getcolors()) > 1


def test_v3_paper_dashboard_replays_exact_inks_on_a_clear_forecast():
    from inkdaddy_hub.services.dashboard import SAMPLE_DASHBOARD, load_dashboard_yaml

    cfg = load_dashboard_yaml(SAMPLE_DASHBOARD)
    days = tuple(ForecastDay(str(date(2026, 12, 22) + timedelta(days=i)), 52, 43, "rainy") for i in range(7))
    values = [
        WidgetText("Weather", "Rainy", "52 °F"),
        ForecastText("7-day forecast", "Atlanta", unit="F", days=days),
        WidgetText("Battery", "20%"),
        WidgetText("Date", "Tue, Dec 22"),
    ]
    art = render_dashboard(cfg, values, art_version=3)
    assert art.size == (800, 480)
    assert {ink for _, ink in art.getcolors()} <= set(WAVESHARE_7COLOR_6.colors)
    assert {ink for _, ink in art.crop((0, 54, 196, 172)).getcolors()} == {RED, BLUE, WHITE}
    assert sum(art.getpixel((x, 199)) == RED for x in range(603, 800)) == round(131 * 0.20)
    assert all(art.getpixel((x, y)) == WHITE for x in (0, 799) for y in range(480))
    # No sky disk, tint, or coloured band behind any of the seven rain symbols.
    assert {ink for _, ink in art.crop((0, 326, 800, 398)).getcolors()} == {BLUE, WHITE}
    prior = render_dashboard(cfg, values, art_version=2)
    assert prior.getpixel((799, 479)) == YELLOW
    assert prior.getpixel((799, 0)) == BLACK
    assert prior.getpixel((0, 0)) == BLUE


def _overview():
    from inkdaddy_hub.services.dashboard import SAMPLE_DASHBOARD, load_dashboard_yaml

    cfg = load_dashboard_yaml(SAMPLE_DASHBOARD)
    start = date(2026, 12, 20)
    days = tuple(
        ForecastDay(str(start + timedelta(days=i)), 43 + i, 37 - i, "rainy") for i in range(7)
    )
    return cfg, [
        WidgetText("Weather", "Cloudy", "44 °F"),
        ForecastText("7-day forecast", "Madison, WI", unit="F", days=days),
        WidgetText("Battery", "13%"),
        WidgetText("Date", "Sun, Dec 20"),
    ]


def test_v4_overview_uses_one_masthead_and_an_open_week_in_native_inks():
    cfg, values = _overview()
    art = render_dashboard(cfg, values)
    assert art.size == (800, 480)
    assert {ink for _, ink in art.getcolors()} <= set(WAVESHARE_7COLOR_6.colors)
    assert art.tobytes() == render_dashboard(cfg, values, art_version=4).tobytes()
    assert art.tobytes() != render_dashboard(cfg, values, art_version=3).tobytes()
    # Reordering the YAML keeps the same overview when geometry and sources agree.
    reverse = {**cfg, "widgets": cfg["widgets"][::-1]}
    assert art.tobytes() == render_dashboard(reverse, values[::-1]).tobytes()
    # The date spans the width of the previous date cell. There is no banner or divider.
    assert BLACK in {ink for _, ink in art.crop((202, 15, 340, 68)).getcolors()}
    assert art.crop((0, 252, 800, 291)).getcolors() == [(800 * 39, WHITE)]
    for i in range(7):
        mid = round(32 + (i + 0.5) * 736 / 7)
        for top, bottom in ((292, 324), (324, 390), (390, 423), (423, 465)):
            row = art.crop((mid - 50, top, mid + 50, bottom))
            assert len(row.getcolors()) >= 2
            assert row.getpixel((0, 0)) == WHITE
    # The caption for a second unit appears only when needed.
    metric = replace(values[1], unit="C")
    modified = render_dashboard(cfg, [values[0], metric, *values[2:]])
    _, y0, _, y1 = ImageChops.difference(art, modified).getbbox()
    assert 243 <= y0 < y1 < 291


def test_v4_masthead_respects_charge_and_distinguishes_missing_samples():
    cfg, values = _overview()
    for level in (0, 1, 10, 20, 21, 75, 100):
        values[2] = WidgetText("Battery", f"{level}%")
        art = render_dashboard(cfg, values)
        fill = RED if level <= 20 else BLUE
        width = sum(art.getpixel((x, 43)) == fill for x in range(713, 745))
        assert width == (max(1, round(32 * level / 100)) if level else 0)
    values[2] = WidgetText("Battery", "Unavailable")
    assert render_dashboard(cfg, values).getpixel((730, 43)) == BLACK


def test_v4_keeps_custom_labels_and_positions_and_report_times():
    cfg, values = _overview()
    overview = render_dashboard(cfg, values)
    for index in range(4):
        renamed = values.copy()
        renamed[index] = replace(values[index], label="My house")
        assert render_dashboard(cfg, renamed).tobytes() != overview.tobytes()

    values[0] = replace(values[0], detail="44 °F · Reported Dec 20 10:30")
    assert render_dashboard(cfg, values).tobytes() != overview.tobytes()
    # Moving a widget disables the combined layout. The date and battery swap cleanly.
    cfg["widgets"][2]["x"] = 0
    cfg["widgets"][3]["x"] = 3
    custom = render_dashboard(cfg, values)
    assert custom.crop((0, 0, 197, 237)).tobytes() == render_dashboard(
        {"widgets": [cfg["widgets"][2]]}, [values[2]]
    ).crop((0, 0, 197, 237)).tobytes()
    assert all(custom.getpixel((200, y)) == WHITE for y in range(237))


def test_v4_weather_symbols_are_distinct_in_both_sizes_and_packed_without_requantizing():
    from inkdaddy_hub.services.dashboard_editorial import symbol

    for size in (57, 145):
        icons = [symbol(condition, size) for condition in _WEATHER_STATES]
        assert len({icon.tobytes() for icon in icons}) == len(_WEATHER_STATES)
        for icon in icons:
            assert {ink for _, ink in icon.getcolors()} <= set(WAVESHARE_7COLOR_6.colors)
            assert len(icon.getcolors()) >= 2
    cfg, values = _overview()
    art = render_dashboard(cfg, values)
    raw, _ = raw_frame_from_image(art, dither=True)
    ink = dict(zip(WAVESHARE_7COLOR_6.colors, WAVESHARE_7COLOR_6.packed_values))
    channels = iter(art.tobytes())
    colors = zip(channels, channels, channels)
    assert raw == bytes((ink[a] << 4) | ink[b] for a, b in zip(colors, colors))


def test_dark_mode_preserves_accent_inks_light_layout_and_historical_offers():
    cfg, values = _overview()
    values[0] = WidgetText("Weather", "Clear night", "37 °F")
    light = render_dashboard(cfg, values)
    cfg["theme"]["dark_mode"] = False
    assert render_dashboard(cfg, values).tobytes() == light.tobytes()
    cfg["theme"]["dark_mode"] = True
    dark = render_dashboard(cfg, values)
    assert render_dashboard(cfg, values, art_version=4).tobytes() == light.tobytes()
    assert {ink for _, ink in dark.getcolors()} <= set(WAVESHARE_7COLOR_6.colors)
    # Keep gold, warning red and every glyph. Lighten the dark blue ink.
    colors = set(zip(iter_unpack("BBB", light.tobytes()), iter_unpack("BBB", dark.tobytes())))
    assert colors == {
        (BLACK, WHITE), (WHITE, BLACK), (YELLOW, YELLOW), (RED, RED),
        (BLUE, BLUE), (BLUE, WHITE),
    }
    assert dark.crop((0, 252, 800, 291)).getcolors() == [(800 * 39, BLACK)]
    assert raw_frame_from_image(dark, dither=True) == raw_frame_from_image(dark)


def test_dark_mode_leaves_the_photo_and_overlay_unchanged():
    _, values = _overview()
    cfg = {"widgets": [{"x": 0, "y": 1, "w": 4, "forecast": True}]}
    base = Image.new("RGB", (800, 480), (97, 69, 148))
    light = PhotoOverlay(cfg, [values[1]])
    dark = PhotoOverlay({**cfg, "theme": {"dark_mode": True}}, [values[1]])
    assert dark.snapshot == light.snapshot
    assert dark.render(base).tobytes() == light.render(base).tobytes()


def test_external_power_is_distinct_from_charge_in_overview_and_custom_tiles():
    cfg, values = _overview()
    for dark in (False, True):
        cfg["theme"]["dark_mode"] = dark
        ink = WHITE if dark else BLACK
        labels = set()
        for detail in ("", "Plugged in", "Charging", "Plugged in · Not charging", "Plugged in · Full"):
            values[2] = WidgetText("Battery", "59%", detail)
            art = render_dashboard(cfg, values)
            assert (art.getpixel((688, 51)) == ink) == bool(detail)
            labels.add(art.crop((500, 61, 756, 90)).tobytes())
            tile = render_dashboard(
                {"widgets": [cfg["widgets"][2]], "theme": {"dark_mode": dark}},
                [values[2]],
            )
            if detail:
                assert tile.getpixel((673, 52)) == ink
                assert len(tile.crop((603, 196, 800, 236)).getcolors()) >= 2
                assert tile.getpixel((799, 236)) == (BLACK if dark else WHITE)
        assert len(labels) == 5

    # The existing colored presets have a large gauge on a black tile in light mode.
    # Keep that styling when a power status is available, including a missing ADC reading.
    for width in (1, 2):
        custom = {"widgets": [{**cfg["widgets"][2], "x": 0, "w": width}],
                  "theme": {"primary": "red"}}
        for level in ("Unavailable", "59%"):
            status = WidgetText("Battery", level, "Plugged in")
            tile = render_dashboard(custom, [status])
            assert tile.getpixel((0, 0)) == BLACK
            assert len(tile.crop((0, 208, width * 200 - 3, 237)).getcolors()) >= 2


def test_v5_short_weeks_are_centered_and_old_partial_weeks_replay_left_aligned():
    cfg, values = _overview()
    for length in range(1, 8):
        forecast = replace(values[1], days=values[1].days[:length])
        art = render_dashboard(cfg, [values[0], forecast, *values[2:]])
        week = art.crop((0, 294, 800, 466))
        x0, _, x1, _ = ImageChops.difference(week, Image.new("RGB", week.size, WHITE)).getbbox()
        assert abs((x1 + x0) / 2 - 400) < 6
        assert week.tobytes() == render_forecast_tile(
            (800, 237), forecast, edition=5
        ).crop((0, 51, 800, 223)).tobytes()
    old = render_forecast_tile((800, 237), replace(values[1], days=values[1].days[:1]), edition=4)
    assert old.crop((200, 53, 800, 237)).getcolors() == [(600 * 184, WHITE)]
