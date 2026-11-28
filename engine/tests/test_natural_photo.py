"""T40: Auto keeps each photo at its own size and cleans away JPEG compression damage."""

import io

import numpy as np
import piexif
from PIL import Image

from engine.services import natural_photo
from engine.services.enhancement_service import AUTO, render_enhanced_avif


def _scene(w: int, h: int, seed: int = 4, grain: float = 4.0) -> np.ndarray:
    """A photo-like picture: smooth light, a few edges, fine grain."""
    rng = np.random.default_rng(seed)
    x = np.linspace(0, 1, w)[None, :, None]
    y = np.linspace(0, 1, h)[:, None, None]
    img = 60 + 120 * x + 50 * y * np.array([1.0, 0.8, 0.6])
    img = img + np.where((x > 0.3) & (x < 0.6) & (y > 0.25) & (y < 0.7), 70, 0)  # A bright object.
    img = img + 25 * np.sin(x * 40) * np.cos(y * 30)  # Detail at several scales.
    img = img + rng.normal(0, grain, (h, w, 3))
    return np.clip(img, 0, 255).astype(np.uint8)


def _jpeg(rgb: np.ndarray, quality: int, **kwargs) -> Image.Image:
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "JPEG", quality=quality, **kwargs)
    buf.seek(0)
    return Image.open(buf)


def _blockiness(rgb: np.ndarray) -> float:
    """How much stronger the steps are across 8x8 block edges than inside the blocks."""
    g = rgb.astype(np.float64).mean(axis=2)
    steps = np.abs(np.diff(g, axis=1))
    edges = steps[:, 7::8].mean()
    inside = np.delete(steps, np.s_[7::8], axis=1).mean()
    return edges / inside


def test_only_compressed_small_jpegs_are_cleaned():
    scene = _scene(720, 540)
    assert natural_photo.needs_cleaning(_jpeg(scene, 80))  # WhatsApp-like.
    assert not natural_photo.needs_cleaning(_jpeg(scene, 95))  # Saved with care: nothing to clean.
    big = _jpeg(_scene(2200, 2000), 80)  # 4.4 MP: blocks too small to see at screen size.
    assert not natural_photo.needs_cleaning(big)
    png = io.BytesIO()
    Image.fromarray(scene).save(png, "PNG")
    png.seek(0)
    assert not natural_photo.needs_cleaning(Image.open(png))


def test_jpeg_quality_is_estimated_from_its_tables():
    for q in (50, 75, 80, 90):
        assert abs(natural_photo.jpeg_quality(_jpeg(_scene(64, 64), q).quantization[0]) - q) <= 2


def test_cleaning_removes_blocks_without_moving_away_from_the_real_picture():
    scene = _scene(400, 296)  # Neither side a multiple of 16: the edges must be covered too.
    im = _jpeg(scene, 35)
    compressed = np.asarray(im.convert("RGB"))
    cleaned = np.asarray(natural_photo.clean_compression(im))
    assert cleaned.shape == compressed.shape
    assert _blockiness(cleaned) < _blockiness(compressed) * 0.8

    # Nothing is invented: the cleaned photo is at least as close to the real picture.
    smooth = _scene(400, 296, grain=0.0)
    im = _jpeg(smooth, 35)

    def error(a):
        return np.abs(np.asarray(a, np.float64) - smooth.astype(np.float64)).mean()

    assert error(natural_photo.clean_compression(im)) <= error(im.convert("RGB"))


def test_auto_cleans_in_the_stored_orientation_and_turns_the_photo_upright():
    """A sideways phone photo: cleaned where its 8x8 grid is, then turned; own size kept."""
    scene = _scene(640, 480)
    scene[:60, :60] = (250, 30, 30)  # Red marker top-left of the stored pixels.
    exif = piexif.dump({"0th": {piexif.ImageIFD.Orientation: 6}})
    buf = io.BytesIO()
    Image.fromarray(scene).save(buf, "JPEG", quality=75, exif=exif)
    data, w, h = render_enhanced_avif(buf.getvalue(), 80, AUTO)
    assert (w, h) == (480, 640)
    with Image.open(io.BytesIO(data)) as out:
        r, g, b = out.convert("RGB").getpixel((w - 15, 15))  # Top-right once upright.
    assert r > 180 and g < 90 and b < 90
