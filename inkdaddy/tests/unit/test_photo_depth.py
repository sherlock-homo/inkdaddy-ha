"""Depth captions preserve foreground pixels, readable type and replayable frames."""

import pytest
from inkdaddy_hub.services import photo_depth as depth
from inkdaddy_hub.services.dashboard_content import PhotoDetailsCaption, PhotoOverlay
from inkdaddy_hub.services.palette import unpack_indices
from inkdaddy_hub.services.playback import _pack_photo
from PIL import Image, ImageChops, ImageDraw

SIZE = (800, 480)
DATE = "Oct 05, 2025"


@pytest.mark.parametrize(("background", "code"), [("black", 1), ("white", 0)])
def test_silhouette_overlaps_only_lower_strokes_and_keeps_native_ink(monkeypatch, background, code):
    original = Image.new("RGB", SIZE, background)
    mask = Image.new("L", SIZE)
    ImageDraw.Draw(mask).ellipse((245, 110, 555, 425), fill=255)
    original.paste("#987654", (0, 0, *SIZE), mask)
    before = original.tobytes()
    monkeypatch.setattr(depth, "_subject", lambda image: mask)
    monkeypatch.setattr(depth, "faces", lambda image: [])
    overlay = PhotoOverlay({"widgets": [{"x": 0, "y": 1, "w": 2}]},
                           [PhotoDetailsCaption(DATE, "", "Sample")], art_version=5)
    photo, artwork = overlay.layers(original)
    ink = artwork.getchannel("A")
    assert set(ink.tobytes()) == {0, 255}
    assert not ImageChops.multiply(ink, mask).getbbox()
    assert not ImageChops.multiply(ImageChops.difference(photo, original).convert("L"), mask).getbbox()
    assert original.tobytes() == before
    _, preview = overlay.layers(original, preview=True)
    soft = preview.getchannel("A")
    assert any(soft.histogram()[1:255])
    assert not ImageChops.multiply(soft, mask).getbbox()
    assert overlay.render(original).tobytes() == Image.alpha_composite(
        original.convert("RGBA"), preview
    ).convert("RGB").tobytes()
    left, top, right, bottom = soft.getbbox()
    assert 110 < bottom < 140
    # The small line stays solid. Compare the glass date with the full
    # glyphs to ensure the top stays visible and the lower strokes tuck in.
    location = depth._line("Sample · 2025", 19, 610, 435)
    line = left, top, right, top + location.height
    assert soft.crop(line).tobytes() == ink.crop(line).tobytes()
    assert soft.crop(line).histogram()[255] == location.histogram()[255]
    title = depth._headline("Oct 5", 112)
    assert title is not None
    box = left, bottom - title.height, right, bottom
    assert title.size == soft.crop(box).size
    lost = ImageChops.multiply(title, mask.crop(box)).getbbox()
    assert lost and lost[1] >= title.height * 0.75
    assert soft.crop(box).histogram()[0] < ink.crop(box).histogram()[0]
    raw, digest = _pack_photo(original, overlay)
    assert len(raw) == 192000
    codes = Image.frombytes("L", SIZE, bytes(unpack_indices(raw, 800 * 480)))
    assert codes.histogram(ink)[code] == ink.histogram()[255]
    # Even at the pixel level, the underlying dither must stay unchanged
    # everywhere the panel has no ink, including gaps inside each letter.
    plain, _ = _pack_photo(original, None)
    bare = Image.frombytes("L", SIZE, bytes(unpack_indices(plain, 800 * 480)))
    bare.paste(code, (0, 0, *SIZE), ink)
    assert codes.tobytes() == bare.tobytes()
    assert _pack_photo(original, PhotoOverlay.from_snapshot(overlay.snapshot)) == (raw, digest)


@pytest.mark.parametrize("case", ["thin", "uncertain", "crowded", "face", "failure", "long"])
def test_unreliable_or_unsafe_overlap_defers_to_existing_caption(monkeypatch, case):
    image = Image.new("RGB", SIZE, "white")
    mask = Image.new("L", SIZE)
    ImageDraw.Draw(mask).rectangle((0, 110, 799, 112 if case == "thin" else 479),
                                   fill=100 if case == "uncertain" else 255)
    if case == "crowded":
        mask.paste(255, (0, 0, *SIZE))

    def subject(image):
        if case == "failure":
            raise RuntimeError("inference unavailable")
        return mask

    monkeypatch.setattr(depth, "_subject", subject)
    monkeypatch.setattr(depth, "faces", lambda image: [(0, 0, 800, 220)] if case == "face" else [])
    place = "A long place " * 8 if case == "long" else "Sample"
    fallback = (image, Image.new("RGBA", SIZE))
    monkeypatch.setattr(depth, "caption_layers", lambda *args, **kwargs: fallback)
    assert depth.depth_layers(image, DATE, place) is fallback


def test_no_invented_metadata_or_unnecessary_segmenting(monkeypatch):
    assert depth._titles(DATE, "") == ("2025", "Oct 5")
    assert depth._titles("", "Sample") == ("", "Sample")
    monkeypatch.setattr(depth, "_subject", lambda image: pytest.fail("No caption to place"))
    image = Image.new("RGB", SIZE, "white")
    photo, ink = depth.depth_layers(image, "", "  ")
    assert photo is image and not ink.getbbox()


def test_packaged_local_model_runs_on_cpu():
    pytest.importorskip("onnxruntime")
    assert depth.depth_available()
    image = Image.new("RGB", SIZE, "white")
    ImageDraw.Draw(image).ellipse((220, 110, 570, 440), fill="navy")
    mask = depth._subject(image)
    assert mask is not None and mask.size == image.size
    assert mask.getpixel((400, 270)) > 180 > mask.getpixel((35, 50))



def test_condensed_headline_does_not_mutate_shared_font():
    standard = depth._font(96, 455)
    before = standard.getlength("Mar 30")
    title = depth._headline("Mar 30", 96)
    assert title is not None and title.width < before * 0.85
    assert depth._font(96, 455).getlength("Mar 30") == before


def test_place_only_transparency_and_solid_fallback(monkeypatch):
    mask = Image.new("L", SIZE)
    ImageDraw.Draw(mask).ellipse((245, 110, 555, 425), fill=255)
    monkeypatch.setattr(depth, "_subject", lambda image: mask)
    monkeypatch.setattr(depth, "faces", lambda image: [])
    _, art = depth.depth_layers(Image.new("RGB", SIZE, "white"), "", "Paris")
    assert any(art.getchannel("A").histogram()[1:255])
    panel = depth.panel_ink(art)
    assert set(panel.getchannel("A").tobytes()) == {0, 255}
    assert depth.panel_ink(panel) is panel
