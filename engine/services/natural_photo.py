"""Auto photo size: each photo at its own size, clear and natural (T40, owner 2026-11-29).

The owner compared 12 of their photos four ways (original / enlarged to 4K / cleaned at their
own size / enlarged with AI) and chose the cleaned one as the most natural. Enlarging adds file
size but no real detail; what makes a WhatsApp photo look soft is its heavy JPEG compression
(blocks and smears around edges), which enlarging only magnifies.

The clean-up is Nosratinia's "re-application of JPEG": the photo's own quantisation tables are
applied again on the 64 shifted 8x8 grids and the results averaged. Blocking and ringing differ
from grid to grid and cancel out; real detail, which survives requantisation on every grid,
stays. No AI, nothing invented. Then a light sharpen.

Only where it shows: JPEGs saved below quality 90 and up to about 4 MP (WhatsApp sizes). On a
larger photo the 8x8 blocks are tiny and vanish at screen size, and the clean-up would take half
a minute (measured on the owner's 13 MP phone photos).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import numpy as np
from PIL import Image, ImageFilter

CLEAN_BELOW_QUALITY = 90
CLEAN_MAX_PIXELS = 2048 * 2048
# The light sharpen of the owner's chosen look (the comparison's "C").
SHARPEN = ImageFilter.UnsharpMask(radius=0.7, percent=40, threshold=2)

# The JPEG standard's luminance table (quality 50), to estimate a photo's quality.
_STD_LUMA = np.array([
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
    14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99,
], np.float64)


def _dct_matrix() -> np.ndarray:
    k = np.arange(8)[:, None]
    n = np.arange(8)[None, :]
    m = np.sqrt(2 / 8) * np.cos(np.pi * (2 * n + 1) * k / 16)
    m[0, :] = np.sqrt(1 / 8)
    return m.astype(np.float32)


_D = _dct_matrix()


def jpeg_quality(luma_table: Any) -> int:
    """The libjpeg quality (1-100) a luminance table was made with, estimated."""
    scale = float(np.mean(np.asarray(list(luma_table), np.float64) / _STD_LUMA) * 100)
    return round((200 - scale) / 2 if scale <= 100 else 5000 / max(scale, 1e-6))


def needs_cleaning(im: Image.Image) -> bool:
    """A JPEG whose compression damage shows: below quality 90 and at most about 4 MP."""
    tables: Optional[Dict[int, Any]] = getattr(im, "quantization", None)
    if im.format != "JPEG" or not tables or im.mode not in ("RGB", "L"):
        return False
    return im.width * im.height <= CLEAN_MAX_PIXELS and jpeg_quality(tables[0]) < CLEAN_BELOW_QUALITY


def _reapply(channel: np.ndarray, table: np.ndarray) -> np.ndarray:
    """Requantises ``channel`` with ``table`` on all 64 shifted 8x8 grids and averages."""
    h, w = channel.shape
    padded = np.pad(channel, ((8, 16), (8, 16)), mode="reflect")
    total = np.zeros_like(padded)
    # Enough blocks that every shifted grid covers the whole photo (rounded up; the padding has room).
    hb, wb = -(-(h + 8) // 8), -(-(w + 8) // 8)
    for dy in range(8):
        for dx in range(8):
            sub = padded[dy:dy + hb * 8, dx:dx + wb * 8]
            blocks = sub.reshape(hb, 8, wb, 8).transpose(0, 2, 1, 3) - 128.0
            coeffs = np.round((_D @ blocks @ _D.T) / table) * table
            total[dy:dy + hb * 8, dx:dx + wb * 8] += (_D.T @ coeffs @ _D + 128.0).transpose(0, 2, 1, 3).reshape(hb * 8, wb * 8)
    # Every pixel of the photo is covered by all 64 grids.
    return total[8:8 + h, 8:8 + w] / 64.0


def _scaled_tables(quality: int) -> tuple:
    """The JPEG standard's luminance and chrominance tables at ``quality`` (libjpeg scaling)."""
    s = 5000 / quality if quality < 50 else 200 - 2 * quality
    luma = np.clip(np.floor((_STD_LUMA * s + 50) / 100), 1, 255)
    chroma = np.clip(np.floor((_STD_CHROMA * s + 50) / 100), 1, 255)
    return luma.reshape(8, 8).astype(np.float32), chroma.reshape(8, 8).astype(np.float32)


_STD_CHROMA = np.array(
    [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99,
     47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32, np.float64,
)

# T45 (owner, 2026-11-29: "image is pixelating at 100%"): photos an older version enlarged were
# saved without their JPEG, so its tables are gone. Brought back to their own size, the 8x8 blocks
# line up again and are cleaned with the standard tables at this quality. Measured on simulated
# WhatsApp photos (JPEG 60/75/85, enlarged to 2K, AVIF): blocks gone in every case and closer to the
# clean photo than before, also when the JPEG was quality 85.
BLIND_QUALITY = 65
# Block edges at least this much stronger than the rest of the photo: a JPEG grid shows.
BLOCKY_RATIO = 1.04


def blockiness(img: Image.Image) -> float:
    """How much stronger the steps on the strongest 8-pixel grid line are than elsewhere (1.0: no grid)."""
    grey = np.asarray(img.convert("L"), np.float32)
    ratios = []
    # Small steps only (block edges are faint; real edges are not), and medians across lines, so
    # one strong edge in the picture can't look like a grid.
    for steps in (np.minimum(np.abs(np.diff(grey, axis=1)), 8).mean(0), np.minimum(np.abs(np.diff(grey, axis=0)), 8).mean(1)):
        if steps.size < 16 or float(np.median(steps)) <= 0:
            return 1.0
        ratios.append(max(float(np.median(steps[i::8])) for i in range(8)) / float(np.median(steps)))
    return sum(ratios) / len(ratios)


def clean_blocks_blind(img: Image.Image) -> Image.Image:
    """An image (at the JPEG's own size) with JPEG blocks removed when they show, tables unknown.
    Returns ``img`` itself when no grid shows."""
    if img.mode not in ("RGB", "L") or blockiness(img) < BLOCKY_RATIO:
        return img
    luma, _ = _scaled_tables(BLIND_QUALITY)
    if img.mode == "L":
        return Image.fromarray(np.clip(_reapply(np.asarray(img, np.float32), luma), 0, 255).round().astype(np.uint8), "L")
    # Brightness only: that is where the blocks show. The colour was stored at half size and has
    # been resized twice since; cleaning it again only blurred it (measured). The brightness change
    # is added to R, G and B alike, which leaves the colour exactly as it was (no lossy round trip).
    rgb = np.asarray(img, np.float32)
    bright = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    change = _reapply(bright, luma) - bright
    return Image.fromarray(np.clip(rgb + change[..., None], 0, 255).round().astype(np.uint8), "RGB")


def _colour_scale(im: Image.Image) -> int:
    """How much smaller the colour was stored than the brightness (2 for 4:2:0, 1 for 4:4:4)."""
    layers = getattr(im, "layer", None) or []
    if len(layers) >= 2:
        return max(1, int(layers[0][1]) // max(1, int(layers[1][1])))
    return 2


def clean_compression(im: Image.Image) -> Image.Image:
    """The JPEG's pixels, in their stored orientation, with its compression damage removed.

    Call only when :func:`needs_cleaning` is true (``im`` still opened from the JPEG file, so its
    quantisation tables are known). Returns a new RGB (or L) image of the same size.
    """
    tables = im.quantization
    luma = np.array(list(tables[0]), np.float32).reshape(8, 8)
    if im.mode == "L":
        grey = _reapply(np.asarray(im, np.float32), luma)
        return Image.fromarray(np.clip(grey, 0, 255).round().astype(np.uint8), "L")
    chroma = np.array(list(tables.get(1, tables[0])), np.float32).reshape(8, 8)
    return _clean_ycc(im, luma, chroma, _colour_scale(im))


def _clean_ycc(im: Image.Image, luma: np.ndarray, chroma: np.ndarray, scale: int) -> Image.Image:
    ycc = np.asarray(im.convert("YCbCr"), np.float32)
    channels = [_reapply(ycc[..., 0], luma)]
    # The colour was compressed at its stored size: clean it there, then bring it back up.
    small_size = (max(1, im.width // scale), max(1, im.height // scale))
    for c in (1, 2):
        plane = Image.fromarray(np.clip(ycc[..., c], 0, 255).astype(np.uint8))
        if scale > 1:
            plane = plane.resize(small_size, Image.Resampling.BOX)
        cleaned = Image.fromarray(np.clip(_reapply(np.asarray(plane, np.float32), chroma), 0, 255).round().astype(np.uint8))
        if scale > 1:
            cleaned = cleaned.resize(im.size, Image.Resampling.BICUBIC)
        channels.append(np.asarray(cleaned, np.float32))
    merged = np.clip(np.stack(channels, -1), 0, 255).round().astype(np.uint8)
    return Image.fromarray(merged, "YCbCr").convert("RGB")
