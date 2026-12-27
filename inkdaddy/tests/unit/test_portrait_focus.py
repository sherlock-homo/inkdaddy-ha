from PIL import Image, ImageDraw

from inkdaddy_hub.services import portrait_focus


def _portrait() -> Image.Image:
    # Exercise the real classifier with an original synthetic fixture.
    image = Image.new("L", (180, 180), 40)
    draw = ImageDraw.Draw(image)
    draw.ellipse((30, 10, 150, 165), 170)
    for x in (63, 117):
        draw.ellipse((x - 17, 68, x + 17, 80), 230)
        draw.ellipse((x - 6, 67, x + 6, 81), 31)
        draw.line((x - 17, 59, x, 53, x + 17, 57), fill=51, width=6)
    draw.polygon([(90, 67), (78, 105), (102, 105)], 120)
    draw.line((65, 122, 90, 127, 115, 122), fill=52, width=5)
    return image


def test_local_cascade_merges_overlapping_windows_without_modifying_photo():
    portrait = _portrait().convert("RGB")
    before = portrait.tobytes()
    box, = portrait_focus.faces(portrait)
    left, top, right, bottom = box
    assert 0 <= left < 45 and 0 <= top < 40
    assert 137 < right <= 180 and 130 < bottom <= 180
    assert portrait.tobytes() == before


def test_empty_or_tiny_photo_has_no_candidates():
    assert portrait_focus.faces(Image.new("RGB", (800, 480), "white")) == []
    assert portrait_focus.faces(_portrait().resize((32, 32))) == []


def test_missing_model_keeps_photo_usable(monkeypatch):
    def unavailable():
        raise FileNotFoundError

    monkeypatch.setattr(portrait_focus, "_cascade", unavailable)
    assert portrait_focus.faces(_portrait()) == []
