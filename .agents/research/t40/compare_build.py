"""Builds the T40 look comparison: each photo four ways, with file size and CPU time.

Usage: python -I compare_build.py <repo> <throwaway data dir> <photo folder> <out dir> <models dir> [file name to include]
Open <out dir>/index.html (a copy of compare_page.html) in a browser to compare.
Reads the photos only; writes into <out dir> and the throwaway data dir.
"""

import io
import json
import os
import shutil
import sys
import time
from pathlib import Path

REPO, DATA, SRC, OUT, MODELS = (Path(a) for a in sys.argv[1:6])
os.environ["SECUREPHOTOS_DATA_DIR"] = str(DATA)
sys.path.insert(0, str(REPO))

import numpy as np  # noqa: E402
from PIL import Image, ImageFilter, ImageOps  # noqa: E402

from engine.config import settings  # noqa: E402

assert str(settings.data_dir).startswith(str(DATA)), settings.data_dir
settings.models_dir.mkdir(parents=True, exist_ok=True)
for name in ("realesr_general_x4v3.onnx", "face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx"):
    if not (settings.models_dir / name).exists():
        shutil.copy2(MODELS / name, settings.models_dir / name)

from engine.services import enhancement_service as es  # noqa: E402
from engine.services import face_sharpen  # noqa: E402

QUALITY = es.slider_to_avif_quality(es.DEFAULT_QUALITY_SLIDER)


# ── C: clean the JPEG at its own size (no AI) ───────────────────────────────
def _dct_matrix() -> np.ndarray:
    m = np.zeros((8, 8), np.float32)
    for k in range(8):
        for n in range(8):
            m[k, n] = (np.sqrt(1 / 8) if k == 0 else np.sqrt(2 / 8)) * np.cos(np.pi * (2 * n + 1) * k / 16)
    return m


D = _dct_matrix()


def _reapply(channel: np.ndarray, table: np.ndarray) -> np.ndarray:
    """Re-applies the photo's own JPEG quantisation on all 64 shifted 8x8 grids and averages
    (Nosratinia's method): blocking and ringing cancel out, real detail stays."""
    h, w = channel.shape
    pad = np.pad(channel, ((8, 16), (8, 16)), mode="reflect")
    acc = np.zeros_like(pad)
    count = np.zeros_like(pad)
    hb, wb = (h + 8) // 8, (w + 8) // 8
    for dy in range(8):
        for dx in range(8):
            sub = pad[dy:dy + hb * 8, dx:dx + wb * 8]
            blocks = sub.reshape(hb, 8, wb, 8).transpose(0, 2, 1, 3) - 128.0
            coeffs = D @ blocks @ D.T
            coeffs = np.round(coeffs / table) * table
            rec = (D.T @ coeffs @ D + 128.0).transpose(0, 2, 1, 3).reshape(hb * 8, wb * 8)
            acc[dy:dy + hb * 8, dx:dx + wb * 8] += rec
            count[dy:dy + hb * 8, dx:dx + wb * 8] += 1
    out = acc / np.maximum(count, 1)
    return out[8:8 + h, 8:8 + w]


def clean_jpeg(path: Path) -> Image.Image:
    """Cleaned in the stored orientation (where the 8x8 grid is), then turned upright."""
    with Image.open(path) as im:
        tables = getattr(im, "quantization", None) or {}
        exif = im.info.get("exif")
        stored = im.convert("RGB")
    if tables:
        luma = np.array(tables[0], np.float32).reshape(8, 8)
        chroma = np.array(tables.get(1, tables[0]), np.float32).reshape(8, 8)
        ycc = np.asarray(stored.convert("YCbCr"), np.float32)
        chans = [_reapply(ycc[..., 0], luma)]
        # Colour was stored at half size (4:2:0): clean it there, then bring it back up.
        half = (max(1, stored.width // 2), max(1, stored.height // 2))
        for c in (1, 2):
            small = np.asarray(Image.fromarray(ycc[..., c].astype(np.uint8)).resize(half, Image.BOX), np.float32)
            cleaned = np.clip(_reapply(small, chroma), 0, 255).astype(np.uint8)
            chans.append(np.asarray(Image.fromarray(cleaned).resize(stored.size, Image.BICUBIC), np.float32))
        stored = Image.fromarray(np.clip(np.stack(chans, -1), 0, 255).astype(np.uint8), "YCbCr").convert("RGB")
    if exif:
        stored.info["exif"] = exif
    upright = ImageOps.exif_transpose(stored)
    return upright.filter(ImageFilter.UnsharpMask(radius=0.7, percent=40, threshold=2))


def avif(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "AVIF", quality=QUALITY)
    return buf.getvalue()


# ── Pick the photos ─────────────────────────────────────────────────────────
def pick() -> list:
    rows = []
    for p in sorted(SRC.glob("*.jp*g")):
        with Image.open(p) as im:
            im.draft("RGB", (640, 640))
            rgb = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
        try:
            faces = face_sharpen.count_faces(rgb, 24)
        except Exception:
            faces = 0
        rows.append({"path": p, "light": float(rgb.mean()), "faces": faces, "px": Image.open(p).size})
    must = sys.argv[6] if len(sys.argv) > 6 else ""  # Optional: a file name always included.
    chosen = [r for r in rows if r["path"].name == must]
    with_faces = sorted((r for r in rows if r["faces"] >= 1 and r not in chosen), key=lambda r: (-r["faces"], r["path"].name))
    step = max(1, len(with_faces) // 6)
    chosen += with_faces[::step][:6]
    rest = [r for r in rows if r not in chosen]
    chosen += sorted(rest, key=lambda r: r["light"])[:3]  # Low light.
    rest = [r for r in rows if r not in chosen]
    chosen += sorted(rest, key=lambda r: -(r["px"][0] * r["px"][1]))[:2]  # The largest.
    return chosen[:12]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    es.ai_enlarge_ready = lambda: True  # D: the app's own AI path, on this CPU.
    photos = []
    for i, row in enumerate(pick(), 1):
        src = row["path"]
        meta = {"name": src.name, "faces": row["faces"], "variants": {}}
        shutil.copy2(src, OUT / f"{i:02d}_A.jpg")
        with Image.open(src) as im:
            w, h = ImageOps.exif_transpose(im).size
        meta["variants"]["A"] = {"file": f"{i:02d}_A.jpg", "w": w, "h": h, "bytes": src.stat().st_size, "seconds": 0.0}

        t = time.perf_counter()
        data, bw, bh = es.render_enhanced_avif(src, QUALITY, es.AUTO, False)
        meta["variants"]["B"] = {"file": f"{i:02d}_B.avif", "w": bw, "h": bh, "bytes": len(data), "seconds": round(time.perf_counter() - t, 2)}
        (OUT / meta["variants"]["B"]["file"]).write_bytes(data)

        t = time.perf_counter()
        cleaned = clean_jpeg(src)
        data = avif(cleaned)
        meta["variants"]["C"] = {"file": f"{i:02d}_C.avif", "w": cleaned.width, "h": cleaned.height, "bytes": len(data), "seconds": round(time.perf_counter() - t, 2)}
        (OUT / meta["variants"]["C"]["file"]).write_bytes(data)

        t = time.perf_counter()
        data, dw, dh = es.render_enhanced_avif(src, QUALITY, es.AUTO, True)
        meta["variants"]["D"] = {"file": f"{i:02d}_D.avif", "w": dw, "h": dh, "bytes": len(data), "seconds": round(time.perf_counter() - t, 2)}
        (OUT / meta["variants"]["D"]["file"]).write_bytes(data)

        photos.append(meta)
        print(f"{i:2d} {src.name}: " + ", ".join(f"{k} {v['w']}x{v['h']} {v['bytes'] // 1024} KB {v['seconds']} s" for k, v in meta["variants"].items()), flush=True)
    (OUT / "data.js").write_text("window.PHOTOS = " + json.dumps(photos, indent=1) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
