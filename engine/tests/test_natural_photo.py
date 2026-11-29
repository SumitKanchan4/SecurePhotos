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


def _enlarged_copy(scene: np.ndarray, jpeg_quality: int, scale: int = 2) -> bytes:
    """What an older version stored: the JPEG enlarged with sharpening, saved as AVIF (no JPEG)."""
    from engine.services.super_resolution_service import enhance_pixels

    jpeg = _jpeg(scene, jpeg_quality).convert("RGB")
    big = enhance_pixels(jpeg, max(jpeg.size) * scale)
    buf = io.BytesIO()
    big.save(buf, "AVIF", quality=80)
    return buf.getvalue()


def test_2k_4k_8k_clean_the_jpeg_before_enlarging():
    """T45: enlarging a WhatsApp JPEG must not magnify its blocks."""
    scene = _scene(640, 480)
    buf = io.BytesIO()
    Image.fromarray(scene).save(buf, "JPEG", quality=60)
    data, w, h = render_enhanced_avif(buf.getvalue(), 85, 1280)
    assert (w, h) == (1280, 960)
    with Image.open(io.BytesIO(data)) as out:
        own = np.asarray(out.convert("RGB").resize((640, 480), Image.Resampling.LANCZOS))
    assert _blockiness(own) < _blockiness(np.asarray(_jpeg(scene, 60).convert("RGB")))


def test_blind_clean_finds_and_removes_blocks_of_an_enlarged_copy():
    """T45: the JPEG is gone; back at its own size the blocks line up and are cleaned."""
    scene = _scene(640, 480, grain=1.0)
    with Image.open(io.BytesIO(_enlarged_copy(scene, 50))) as im:
        own = im.convert("RGB").resize((640, 480), Image.Resampling.LANCZOS)
    assert natural_photo.blockiness(own) >= natural_photo.BLOCKY_RATIO
    cleaned = natural_photo.clean_blocks_blind(own)
    assert natural_photo.blockiness(cleaned) < natural_photo.blockiness(own)

    def error(a):
        return np.abs(np.asarray(a, np.float64) - scene.astype(np.float64)).mean()

    assert error(cleaned) <= error(own)


def test_blind_clean_leaves_a_photo_without_blocks_alone():
    clean = Image.fromarray(_scene(640, 480))
    assert natural_photo.blockiness(clean) < natural_photo.BLOCKY_RATIO
    assert natural_photo.clean_blocks_blind(clean) is clean


def test_back_to_own_size_and_2k_from_an_enlarged_copy_are_cleaned():
    scene = _scene(640, 480, grain=1.0)
    data = _enlarged_copy(scene, 50)
    own_data, w, h = render_enhanced_avif(data, 85, AUTO, exact_size=(640, 480))
    assert (w, h) == (640, 480)
    with Image.open(io.BytesIO(data)) as im:
        plain = im.convert("RGB").resize((640, 480), Image.Resampling.LANCZOS)
    with Image.open(io.BytesIO(own_data)) as out:
        assert natural_photo.blockiness(out.convert("RGB")) < natural_photo.blockiness(plain)

    big_data, w, h = render_enhanced_avif(data, 85, 1280, own_size=(640, 480))
    assert (w, h) == (1280, 960)
    with Image.open(io.BytesIO(big_data)) as out:
        again = out.convert("RGB").resize((640, 480), Image.Resampling.LANCZOS)
    assert natural_photo.blockiness(again) < natural_photo.blockiness(plain)
