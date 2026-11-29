"""Single-version photo enhancement pipeline (backlog item C1).

Owner decisions (2026-11-10): every imported photo is enhanced and the result
replaces the original; output is AVIF with the camera details kept; the quality
slider controls AVIF quality. Size: Auto keeps the photo's own size and cleans it
(T40, 2026-11-29); 2K / 4K / 8K bring it to that size. Blurry-face
restoration was removed in H9 (no permissively licensed model; CodeFormer is
non-commercial).

Everything happens in memory and the file is written exactly once:

    open -> read EXIF/ICC -> turn upright -> sharpen/upscale
         -> save AVIF to temp -> fsync -> verify -> atomic replace

The original file is NOT deleted here. The caller deletes it only after the
database row points at the new file (see ``engine.api.photos``).
"""

from __future__ import annotations

import io
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, Union

from PIL import Image, ImageFilter, ImageOps

from engine.services.media_paths import unique_path
from engine.services.super_resolution_service import enhance_pixels

logger = logging.getLogger("securephotos.enhancement")

TARGET_LONG_EDGE = 7680  # 8K
# Settings → Photo size (owner, 2026-11-19): the long edge each choice brings photos to.
PHOTO_SIZES = {"2k": 2560, "4k": 3840, "8k": 7680}
# Auto (T40, owner 2026-11-29; the default): every photo keeps its own size and is cleaned of
# JPEG compression damage (see natural_photo). Before, Auto enlarged photos to 4K or 8K, which
# made them several times bigger with no real detail.
AUTO = 0
DEFAULT_PHOTO_SIZE = "auto"


def photo_size_to_long_edge(value) -> int:
    """The long edge for a stored ``photo_resolution`` setting; ``AUTO`` (the photo's own size)
    for "auto" and unknown values."""
    return PHOTO_SIZES.get(str(value or "").lower(), AUTO)


EXIF_ORIENTATION_TAG = 0x0112

QUALITY_SLIDER_MIN, QUALITY_SLIDER_MAX = 12, 28
DEFAULT_QUALITY_SLIDER = 18


def slider_to_avif_quality(slider_value: int) -> int:
    """Maps the Settings quality slider (12 = best .. 28 = smallest) to AVIF quality.

    12 -> 92, 18 (default) -> 80, 28 -> 60. Out-of-range values are clamped.

    Args:
        slider_value: Stored ``quality_crf`` setting.

    Returns:
        AVIF quality (0-100 scale used by Pillow).
    """
    try:
        value = int(slider_value)
    except (TypeError, ValueError):
        value = DEFAULT_QUALITY_SLIDER
    value = max(QUALITY_SLIDER_MIN, min(QUALITY_SLIDER_MAX, value))
    return 92 - (value - QUALITY_SLIDER_MIN) * 2


@dataclass(frozen=True)
class EnhancedPhoto:
    """Result of enhancing one photo.

    Attributes:
        path: The new AVIF file (may differ from the source path).
        width: Pixel width.
        height: Pixel height.
        size: File size in bytes.
    """

    path: Path
    width: int
    height: int
    size: int

    mime_type: str = "image/avif"
    # T47: enlarged with AI.
    ai: bool = False


# T31b / T47: small photos are enlarged with AI (Real-ESRGAN) instead of the resize + sharpen:
# cleaner edges (it can't add real detail). Imports: Settings → Photos switch (off by default; the
# owner, 2026-11-29: the switch says imports get slower). One photo's 2K/4K/8K in its details:
# always (``photo_size``, in a queue). On the graphics card where the speed test found it faster,
# otherwise on the processor (about 17 s for a 960 x 1280 photo on the owner's laptop). Only for
# small photos: the model takes at most 1920 px, so a larger photo would lose detail on the way in
# and keeps more with the resize.
AI_ENLARGE_MAX_SOURCE = 2048
AI_ENLARGE_MIN_SCALE = 1.5


def enlarges_with_ai(long_edge: int, target_long_edge: int) -> bool:
    """True when a photo ``long_edge`` px long, brought to ``target_long_edge``, is small enough and
    grows enough for the AI enlarger."""
    return 0 < long_edge <= AI_ENLARGE_MAX_SOURCE and target_long_edge >= AI_ENLARGE_MIN_SCALE * long_edge


def _enlarge_with_ai(img: Image.Image, target_long_edge: int) -> "Image.Image | None":
    """Real-ESRGAN 4x, then brought to the exact size; None if it can't (the resize is used)."""
    from engine.services import ai_device
    from engine.services.neural_sr_service import neural_upscale

    on_card = ai_device.device_for("realesr") == ai_device.GPU
    try:
        big = neural_upscale(img)
    except Exception as err:
        logger.warning("AI enlarging failed; using the resize: %s", str(err)[:200])
        if on_card:
            ai_device.mark_cpu(["realesr"], "stopped working on the graphics card")
        return None
    # The exact size the resize would give (from the original, so rounding never differs by a pixel).
    ratio = target_long_edge / max(img.size)
    size = (max(1, round(img.width * ratio)), max(1, round(img.height * ratio)))
    if big.size == size:
        return big
    scale = max(size) / max(big.size)
    resized = big.resize(size, Image.Resampling.LANCZOS)
    # Brought down from 4x it is already crisp; a very small photo still grows a little more.
    return resized.filter(ImageFilter.UnsharpMask(radius=0.8, percent=60, threshold=2)) if scale > 1 else resized


def _has_alpha(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)


def render_enhanced_avif(
    source: Union[Path, bytes],
    avif_quality: int,
    target_long_edge: int = AUTO,
    ai_enlarge: bool = False,
    exact_size: Optional[Tuple[int, int]] = None,
    own_size: Optional[Tuple[int, int]] = None,
    report: Optional[dict] = None,
) -> Tuple[bytes, int, int]:
    """Enhances an image entirely in memory and returns it encoded as AVIF.

    The camera details (EXIF: date, GPS, camera) and colour profile are kept.
    The orientation tag is reset to "normal" because the pixels are already
    turned upright; otherwise viewers would rotate the photo a second time.
    The encoded result is decoded once to verify it before it is returned.

    Args:
        source: Image file path, or the image file's bytes (e.g. a decrypted vault photo).
        avif_quality: AVIF quality from :func:`slider_to_avif_quality`.
        target_long_edge: Photo size from :func:`photo_size_to_long_edge` (``AUTO``: the photo's own
            size, cleaned of JPEG compression damage; T40).
        ai_enlarge: Enlarge small photos with AI (T31b; imports: the Settings switch, one photo's
            size: always, T47): used only when the photo is small (``AI_ENLARGE_MAX_SOURCE``) and
            grows at least ``AI_ENLARGE_MIN_SCALE``; on the graphics card or the processor.
        exact_size: (width, height) to bring the upright photo to, instead of all the above: a
            photo enlarged by an older version, back to its own size (T40). Lanczos only; it was
            sharpened when it was enlarged. When it comes down from an enlarged copy and JPEG
            blocks show, they are cleaned and the Auto sharpen is applied (T45).
        own_size: (width, height) the photo was imported at: an enlarged non-JPEG copy is brought
            back to it and cleaned of JPEG blocks before ``target_long_edge`` is applied (T45).
        report: When given, ``report["ai"]`` says whether the AI enlarger made it (T47).

    Returns:
        (AVIF bytes, width, height).
    """
    from engine.services import natural_photo

    opened = Image.open(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source)
    with opened as im:
        exif = im.getexif()
        icc_profile = im.info.get("icc_profile")
        # An improved copy's AI label (IPTC digital source type, H10) must survive 8K (P2).
        xmp = im.info.get("xmp")
        is_jpeg = im.format == "JPEG"
        stored: Image.Image = im
        # T40: the compression damage is removed where the JPEG's 8x8 grid is, before turning; T45:
        # before enlarging to 2K/4K/8K too, which would otherwise magnify the blocks.
        if exact_size is None and natural_photo.needs_cleaning(im):
            stored = natural_photo.clean_compression(im)
            if im.info.get("exif"):
                stored.info["exif"] = im.info["exif"]  # So it is still turned upright.
        upright = ImageOps.exif_transpose(stored)
        alpha = _has_alpha(upright)
        upright = upright.convert("RGBA" if alpha else "RGB")

    if EXIF_ORIENTATION_TAG in exif:
        exif[EXIF_ORIENTATION_TAG] = 1

    # T45: a copy an older version enlarged (its JPEG is gone) first goes back to its own size,
    # where the enlarged JPEG blocks line up on the 8x8 grid again and can be cleaned.
    back_to = exact_size if exact_size is not None else own_size
    cleaned_back = False
    if back_to is not None and not is_jpeg:
        size = (max(1, int(back_to[0])), max(1, int(back_to[1])))
        if max(upright.size) > max(size) + 2:
            upright = upright.resize(size, Image.Resampling.LANCZOS)
            blind = natural_photo.clean_blocks_blind(upright)
            cleaned_back = blind is not upright
            upright = blind

    if exact_size is not None:
        size = (max(1, int(exact_size[0])), max(1, int(exact_size[1])))
        enhanced = upright.resize(size, Image.Resampling.LANCZOS) if upright.size != size else upright.copy()
        if cleaned_back:  # The light sharpen of the Auto look, as on a cleaned import.
            enhanced = enhanced.filter(natural_photo.SHARPEN)
    elif target_long_edge == AUTO:
        # T40 (owner, 2026-11-29): the photo's own size, never enlarged; a photo (JPEG) gets the
        # light sharpen of the owner's chosen look, a screenshot or drawing (PNG...) stays as it is.
        enhanced = upright.filter(natural_photo.SHARPEN) if is_jpeg else upright.copy()
    else:
        enhanced = None
        if ai_enlarge and not alpha and enlarges_with_ai(max(upright.size), target_long_edge):
            enhanced = _enlarge_with_ai(upright, target_long_edge)
        if report is not None:
            report["ai"] = enhanced is not None
        if enhanced is None:
            enhanced = enhance_pixels(upright, target_long_edge)

    save_kwargs = {"quality": avif_quality}
    if len(exif):
        save_kwargs["exif"] = exif.tobytes()
    if icc_profile:
        save_kwargs["icc_profile"] = icc_profile
    if xmp:
        save_kwargs["xmp"] = xmp if isinstance(xmp, (bytes, bytearray)) else str(xmp).encode("utf-8")
    buffer = io.BytesIO()
    enhanced.save(buffer, "AVIF", **save_kwargs)
    data = buffer.getvalue()

    with Image.open(io.BytesIO(data)) as check:
        check.verify()
    with Image.open(io.BytesIO(data)) as check:
        if check.size != enhanced.size:
            raise IOError(f"Enhanced image has wrong size {check.size}, expected {enhanced.size}.")
    return data, enhanced.size[0], enhanced.size[1]


def enhance_to_avif(source: Path, avif_quality: int, target_long_edge: int = AUTO, ai_enlarge: bool = False) -> EnhancedPhoto:
    """Enhances one library photo and writes it as AVIF next to the source.

    See :func:`render_enhanced_avif` for what is kept and changed. The file is
    written to a temp name, fsynced, then atomically moved into place.

    Args:
        source: Existing image file.
        avif_quality: AVIF quality from :func:`slider_to_avif_quality`.

    Returns:
        The new file's details. ``path`` is ``source`` itself if it was already
        ``.avif``; otherwise a free ``<name>.avif`` beside it.

    Raises:
        Exception: Any decode/encode/verification error. No file is left behind
            on failure; the source is never modified.
    """
    dest = source if source.suffix.lower() == ".avif" else unique_path(source.with_suffix(".avif"))
    temp = dest.parent / f".{dest.name}.opt.tmp"
    report: dict = {}
    try:
        data, width, height = render_enhanced_avif(source, avif_quality, target_long_edge, ai_enlarge, report=report)
        with open(temp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp, dest)
    except Exception:
        temp.unlink(missing_ok=True)
        raise

    logger.info("Enhanced %s -> %s (%dx%d, %d bytes)", source.name, dest.name, width, height, len(data))
    return EnhancedPhoto(path=dest, width=width, height=height, size=len(data), ai=bool(report.get("ai")))
