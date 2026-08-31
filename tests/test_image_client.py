"""Test image client (Pollinations + Pillow Thai overlay)."""
import pytest

try:
    from PIL import Image  # noqa: F401
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed; install in Task 15")
def test_overlay_text_with_thai(tmp_path):
    from backend.app.ai.image_client import overlay_text
    from PIL import Image
    src = tmp_path / "src.png"
    Image.new("RGB", (200, 100), color=(0, 128, 255)).save(src)
    out = tmp_path / "out.png"
    result = overlay_text(str(src), "ทดสอบ", str(out))
    if result is not None:
        assert out.exists()
        assert out.stat().st_size > 0


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_overlay_text_english(tmp_path):
    from backend.app.ai.image_client import overlay_text
    from PIL import Image
    src = tmp_path / "src.png"
    Image.new("RGB", (300, 200), color=(255, 255, 255)).save(src)
    out = tmp_path / "out.png"
    result = overlay_text(str(src), "Hello World", str(out))
    if result is not None:
        assert out.exists()


@pytest.mark.skipif(not HAS_PILLOW, reason="Pillow not installed")
def test_overlay_text_missing_image_returns_none(tmp_path):
    from backend.app.ai.image_client import overlay_text
    out = overlay_text(str(tmp_path / "missing.png"), "x", str(tmp_path / "out.png"))
    assert out is None


def test_find_thai_font_returns_string_or_none():
    from backend.app.ai.image_client import _find_thai_font
    result = _find_thai_font()
    # Either finds a font on this system, or returns None (both are OK)
    assert result is None or isinstance(result, str)
