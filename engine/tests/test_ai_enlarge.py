"""T31b / T47: small photos enlarged with AI, on the graphics card or the processor (imports: a
switch, off by default; one photo's 2K/4K/8K: always, see test_photo_size)."""

import io

import pytest
from PIL import Image

from engine.services import ai_device, enhancement_service, neural_sr_service


def _jpeg(w: int, h: int, mode: str = "RGB") -> bytes:
    img = Image.new(mode, (w, h), (120, 90, 60) if mode == "RGB" else (120, 90, 60, 200))
    out = io.BytesIO()
    img.save(out, "PNG" if mode == "RGBA" else "JPEG", quality=90)
    return out.getvalue()


@pytest.fixture
def ai(monkeypatch):
    """A stand-in for Real-ESRGAN (4x)."""
    calls = []

    def fake_upscale(img, tile_size=512, tile_pad=32):
        calls.append(img.size)
        # Like the real one: inputs over 1920 px are first reduced to 1920 (sizes truncated).
        w, h = img.size
        if max(w, h) > 1920:
            r = 1920 / max(w, h)
            w, h = int(w * r), int(h * r)
        return img.resize((w * 4, h * 4))

    monkeypatch.setattr(neural_sr_service, "neural_upscale", fake_upscale)
    return calls


def test_a_small_photo_is_enlarged_with_ai_when_switched_on(ai):
    _, w, h = enhancement_service.render_enhanced_avif(_jpeg(1600, 1200), 60, 3840, ai_enlarge=True)
    assert (w, h) == (3840, 2880) and ai == [(1600, 1200)]
    # A 2000 px photo going to 4K (Auto) grows only 1.9x and still qualifies, at exactly the
    # size the resize gives (2000x1333 -> 3840x2559, though the model works on 1920x1279).
    _, w, h = enhancement_service.render_enhanced_avif(_jpeg(2000, 1333), 60, 3840, ai_enlarge=True)
    assert ai[-1] == (2000, 1333) and (w, h) == (3840, 2559)


def test_switched_off_or_not_much_bigger_uses_the_resize(ai):
    enhancement_service.render_enhanced_avif(_jpeg(1600, 1200), 60, 3840, ai_enlarge=False)
    enhancement_service.render_enhanced_avif(_jpeg(2400, 1800), 60, 7680, ai_enlarge=True)  # larger than 2048 px: resize keeps more
    enhancement_service.render_enhanced_avif(_jpeg(1600, 1200), 60, 2000, ai_enlarge=True)  # only 1.25x bigger
    enhancement_service.render_enhanced_avif(_jpeg(400, 300, "RGBA"), 60, 3840, ai_enlarge=True)  # transparency
    assert ai == []


def test_without_a_fast_card_the_processor_enlarges_it(ai, monkeypatch):
    """T47 (owner, 2026-11-29): before, only a fast graphics card ran it, so most PCs never did."""
    monkeypatch.setattr(ai_device, "device_for", lambda key: ai_device.CPU)
    report = {}
    _, w, _ = enhancement_service.render_enhanced_avif(_jpeg(960, 1280), 60, 7680, ai_enlarge=True, report=report)
    assert w == 5760 and ai == [(960, 1280)] and report == {"ai": True}
    report = {}
    enhancement_service.render_enhanced_avif(_jpeg(960, 1280), 60, 7680, ai_enlarge=False, report=report)
    assert report == {"ai": False}


def test_if_ai_fails_the_photo_is_still_enhanced_and_the_card_is_not_used_again(monkeypatch):
    marked = []
    monkeypatch.setattr(ai_device, "device_for", lambda key: ai_device.GPU)
    monkeypatch.setattr(neural_sr_service, "neural_upscale", lambda img, **k: (_ for _ in ()).throw(RuntimeError("Device removed")))
    monkeypatch.setattr(ai_device, "mark_cpu", lambda keys, why: marked.append((list(keys), why)))
    report = {}
    _, w, h = enhancement_service.render_enhanced_avif(_jpeg(1600, 1200), 60, 3840, ai_enlarge=True, report=report)
    assert (w, h) == (3840, 2880) and report == {"ai": False}
    assert marked == [(["realesr"], "stopped working on the graphics card")]
    # On the processor there is no card to give up.
    monkeypatch.setattr(ai_device, "device_for", lambda key: ai_device.CPU)
    enhancement_service.render_enhanced_avif(_jpeg(1600, 1200), 60, 3840, ai_enlarge=True)
    assert len(marked) == 1


def test_the_rule_for_small_photos():
    assert enhancement_service.enlarges_with_ai(1280, 7680)  # WhatsApp to 8K
    assert enhancement_service.enlarges_with_ai(1600, 2560)  # 1.6x
    assert not enhancement_service.enlarges_with_ai(1920, 2560)  # only 1.33x bigger
    assert not enhancement_service.enlarges_with_ai(4000, 7680)  # a phone photo: the resize keeps more
    assert not enhancement_service.enlarges_with_ai(0, 7680)


def test_the_setting_is_off_by_default():
    from engine.api.system import DEFAULT_APP_SETTINGS

    assert DEFAULT_APP_SETTINGS["photo_enlarge_ai"] is False
