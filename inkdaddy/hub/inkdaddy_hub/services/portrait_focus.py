"""Local upright face detection for caption placement. No identities or images are stored.

Bundled pico v6 facefinder by Nenad Markus (MIT, see facefinder.LICENSE).
https://github.com/nenadmarkus/pico/blob/6ed0feb156a66965b0383fa0e1f5cf2573239567/core/facefinder
"""

import struct
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import cast

from PIL import Image

Box = tuple[int, int, int, int]
_Tree = tuple[list[tuple[int, int, int]], tuple[int, ...], int]
_STRIDE = 800
_WINDOW = 64
_TREE = struct.Struct("<252b64b64hi")


@lru_cache(maxsize=1)
def _cascade() -> list[_Tree]:
    """Precompute pixel offsets for one window size across all pyramid levels."""
    data = Path(__file__).with_name("facefinder").read_bytes()
    if (len(data) != 24 + 468 * _TREE.size
            or struct.unpack_from("<i4x4i", data) != (6, 6, 468, 4096, 16)):
        raise ValueError("Unsupported facefinder model")
    trees: list[_Tree] = []
    for values in _TREE.iter_unpack(data[24:]):
        # 63 internal nodes numbered from 1. Each compares two pixels
        # relative to the window center, with a signed intensity threshold.
        offsets = [
            (row * _WINDOW // 256) * _STRIDE + col * _WINDOW // 256
            for row, col in zip(values[:252:2], values[1:252:2])
        ]
        nodes = [(0, 0, 0), *zip(offsets[::2], offsets[1::2], values[253:316])]
        trees.append((nodes, values[316:380], values[-1]))
    return trees


def _scan(gray: Image.Image) -> Iterator[tuple[float, Box]]:
    trees = _cascade()
    scale = min(1.0, _STRIDE / max(gray.size))
    while min(gray.size) * scale >= _WINDOW:
        width, height = round(gray.width * scale), round(gray.height * scale)
        level = gray.resize((width, height), Image.Resampling.BILINEAR)
        pixels = level.tobytes("raw", "L", _STRIDE)
        half = _WINDOW // 2
        for y in range(half, height - half + 1, 5):
            for x in range(half, width - half + 1, 5):
                center = y * _STRIDE + x
                score = 0
                for nodes, leaves, threshold in trees:
                    index = 1
                    while index < 64:
                        a, b, delta = nodes[index]
                        index = index * 2 + (pixels[center + a] - pixels[center + b] <= delta)
                    score += leaves[index - 64]
                    if score <= threshold:
                        break
                else:
                    confidence = (score - trees[-1][2]) / 4096
                    yield confidence, (
                        round((x - half) * gray.width / width), round((y - half) * gray.height / height),
                        round((x + half) * gray.width / width), round((y + half) * gray.height / height),
                    )
        scale /= 1.15


def _overlap(a: Box, b: Box) -> bool:
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    total = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1])
    return 5 * width * height > total  # IoU > 0.25


def faces(image: Image.Image) -> list[Box]:
    """Return unpadded left, top, right, bottom rectangles in input pixels."""
    if min(image.size) < _WINDOW:
        return []
    gray = image.convert("L")
    low, high = cast(tuple[int, int], gray.getextrema())
    if high - low < 12:
        return []
    try:
        candidates = sorted(_scan(gray))
    except (OSError, ValueError):
        # A damaged model must not interrupt an otherwise usable slideshow.
        return []
    result = []
    while candidates:
        score, best = candidates.pop()
        cluster = [(score, best)]
        others: list[tuple[float, Box]] = []
        for item in candidates:
            (cluster if _overlap(best, item[1]) else others).append(item)
        candidates = others
        weight = sum(confidence for confidence, _ in cluster)
        if weight >= 5 and len(cluster) >= 2:
            def coordinate(i: int) -> int:
                return round(sum(confidence * box[i] for confidence, box in cluster) / weight)

            result.append((coordinate(0), coordinate(1), coordinate(2), coordinate(3)))
    return result
