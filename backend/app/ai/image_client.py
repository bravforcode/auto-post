"""Image generation + Thai text overlay.

Pollinations.ai is the default (free, no key, ~2-5s per image).
For higher quality, set LEONARDO_API_KEY and use Leonardo.ai.

Thai text is NEVER generated in-image. Always overlay via Pillow.
Source: research file — all major models render Thai text poorly.
"""
from __future__ import annotations
import os
import logging
import urllib.parse
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

# Try to find NotoSansThai font (bundled with the system or downloaded)
DEFAULT_FONT_CANDIDATES = [
    "NotoSansThai-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansThai-Bold.ttf",
    "C:/Windows/Fonts/NotoSansThai-Bold.ttf",
    "C:/Windows/Fonts/tahoma.ttf",  # fallback for Windows
    "/System/Library/Fonts/Thonburi.ttc",  # macOS
]


def _find_thai_font() -> str | None:
    """Return the first available Thai-capable font path, or None."""
    for candidate in DEFAULT_FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def generate_image(
    prompt: str,
    output_path: str | Path,
    width: int = 1024,
    height: int = 1024,
    model: str = "flux",
) -> Path | None:
    """Generate an image from prompt via Pollinations.ai (free, no key).

    Returns the output path on success, None on failure.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    params = {"width": width, "height": height, "model": model, "nologo": "true"}
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}?{urllib.parse.urlencode(params)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "auto-post/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        if len(data) < 1000:
            logger.warning("image_gen_small_response size=%d", len(data))
            return None
        output_path.write_bytes(data)
        logger.info("image_generated path=%s size=%d", output_path, len(data))
        return output_path
    except Exception as exc:
        logger.warning("image_gen_failed prompt=%r err=%s", prompt[:40], exc)
        return None


def overlay_text(
    image_path: str | Path,
    text: str,
    output_path: str | Path,
    font_path: str | None = None,
    font_size: int = 48,
    position: str = "bottom",
    text_color: tuple[int, int, int] = (255, 255, 255),
    shadow_color: tuple[int, int, int] = (0, 0, 0),
) -> Path | None:
    """Overlay text on an image. Thai text needs a Thai-capable font."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        logger.error("Pillow not installed; cannot overlay text")
        return None
    image_path = Path(image_path)
    output_path = Path(output_path)
    if not image_path.exists():
        return None
    try:
        img = Image.open(image_path).convert("RGBA")
    except Exception as exc:
        logger.warning("image_open_failed path=%s err=%s", image_path, exc)
        return None
    draw = ImageDraw.Draw(img)
    font_file = font_path or _find_thai_font()
    if not font_file:
        logger.warning("overlay_text_no_font text=%s", text[:30])
        font = ImageFont.load_default()
    else:
        try:
            font = ImageFont.truetype(font_file, font_size)
        except Exception as exc:
            logger.warning("overlay_text_font_load_failed err=%s", exc)
            font = ImageFont.load_default()
    # Compute text size
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
    except Exception:
        text_w, text_h = len(text) * font_size // 2, font_size
    # Position
    if position == "bottom":
        x = (img.width - text_w) // 2
        y = img.height - text_h - 30
    elif position == "top":
        x = (img.width - text_w) // 2
        y = 30
    else:  # center
        x = (img.width - text_w) // 2
        y = (img.height - text_h) // 2
    # Shadow for readability
    for dx, dy in [(2, 2), (-1, -1), (1, -1), (-1, 1)]:
        draw.text((x + dx, y + dy), text, font=font, fill=shadow_color + (200,))
    draw.text((x, y), text, font=font, fill=text_color + (255,))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        img.save(output_path)
        return output_path
    except Exception as exc:
        logger.warning("image_save_failed err=%s", exc)
        return None
