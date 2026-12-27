"""Photo details adapt to the delivered crop without storing any face data."""

import pytest
from PIL import Image, ImageChops, ImageDraw

from inkdaddy_hub.services import photo_typography as typography
from inkdaddy_hub.services.dashboard_content import PhotoDetailsCaption, PhotoOverlay
from inkdaddy_hub.services.palette import unpack_indices
from inkdaddy_hub.services.playback import _pack_photo


def caption(place="Lake Superior"):
    return PhotoOverlay({"widgets": [{"x": 0, "y": 1, "w": 2}]},
                        [PhotoDetailsCaption("Oct 04, 2026", "", place)])


@pytest.mark.parametrize(("background", "code"), [("black", 1), ("white", 0)])
def test_native_text_ink_has_no_plate_outline_or_photo_noise(background, code):
    original = Image.new("RGB", (800, 480), background)
    overlay = caption()
    photo, ink = overlay.layers(original)
    assert photo.tobytes() == original.tobytes()
    alpha = ink.getchannel("A")
    assert set(alpha.tobytes()) == {0, 255}
    left, top, right, bottom = alpha.getbbox()
    assert alpha.histogram()[255] < (right - left) * (bottom - top) // 2
    raw, digest = _pack_photo(original, overlay)
    assert len(raw) == 192000
    codes = bytes(unpack_indices(raw, 800 * 480))
    assert codes == alpha.point([1 - code] * 255 + [code]).tobytes()
    assert _pack_photo(original, PhotoOverlay.from_snapshot(overlay.snapshot)) == (raw, digest)


def test_same_metadata_moves_with_negative_space_and_avoids_faces(monkeypatch):
    # Every corner except one is busy. Mirror the scene to exchange preferred sides.
    photo = Image.new("RGB", (800, 480))
    draw = ImageDraw.Draw(photo)
    for x in range(0, 800, 4):
        draw.rectangle((x, 0, x + 1, 479), fill="white")
    draw.rectangle((0, 0, 305, 106), fill="white")
    monkeypatch.setattr(typography, "faces", lambda image: [])
    overlay = caption()
    _, left = overlay.layers(photo)
    _, right = overlay.layers(photo.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    assert left.getbbox()[2] < 305 and left.getbbox()[3] < 106
    assert right.getbbox()[0] > 495 and right.getbbox()[3] < 106
    face = (0, 0, 300, 140)
    monkeypatch.setattr(typography, "faces", lambda image: [face])
    tones, moved = overlay.layers(photo)
    assert moved.getbbox()
    assert moved.crop(face).getbbox() is None
    assert ImageChops.difference(tones, photo).crop(face).getbbox() is None
    assert set(overlay.snapshot[0]["text"]) == {"taken", "location", "age"}


def test_crowded_frame_favors_the_people_over_a_caption(monkeypatch):
    monkeypatch.setattr(typography, "faces", lambda image: [(0, 0, 800, 480)])
    photo = Image.new("RGB", (800, 480), "#868686")
    assert caption().render(photo).tobytes() == photo.tobytes()


def test_adaptive_feather_is_local_and_does_not_change_source_or_tint_neutral_shots():
    photo = Image.new("RGB", (800, 480), "#929292")
    before = photo.tobytes()
    tones, ink = caption("L’Île-du-Havre-Aubert, Québec " * 4).layers(photo)
    assert photo.tobytes() == before
    assert len(set(channel.tobytes() for channel in tones.split())) == 1
    left, top, right, bottom = ink.getbbox()
    assert 20 <= left < right <= 780 and 20 <= top < bottom <= 460
    change = ImageChops.difference(photo, tones)
    assert change.getbbox()
    change.paste("black", (left - 20, top - 20, right + 20, bottom + 20))
    assert change.getbbox() is None
