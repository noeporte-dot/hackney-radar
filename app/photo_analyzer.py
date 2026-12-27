"""
Lightweight computer-vision detector for wooden floors in rental listing photos.
Works with Pillow (preferred, cross-platform including Render Linux) and falls
back automatically to macOS `sips` + raw BMP parsing when Pillow is absent.
"""

import colorsys
import os
import re
import struct
import subprocess
import tempfile
import urllib.request
from typing import Optional, Tuple

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

WOOD_TEXT_RE = re.compile(
    r"\b(wooden\s+floors?|wood\s+flooring|hardwood|parquet|original\s+floorboards?|"
    r"floorboards?|oak\s+flooring|engineered\s+wood|laminate\s+wood|wood\s+effect|"
    r"suelo\s+de\s+madera|parqu[eé])\b",
    re.IGNORECASE,
)


def detect_wood_in_text(title: str, description: str, tags: Optional[list] = None) -> bool:
    if tags and any("madera" in str(t).lower() or "parqu" in str(t).lower() for t in tags):
        return True
    blob = f"{title or ''} {description or ''}"
    return bool(WOOD_TEXT_RE.search(blob))


def _download_image_bytes(url: str, timeout: int = 8) -> Optional[bytes]:
    if not url or not url.startswith("http"):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            return data if len(data) > 512 else None
    except Exception:
        return None


def _decode_pixels_pillow(img_bytes: bytes, target_w: int = 96, target_h: int = 64) -> Optional[list]:
    try:
        from io import BytesIO
        from PIL import Image
    except ImportError:
        return None
    try:
        img = Image.open(BytesIO(img_bytes)).convert("RGB").resize((target_w, target_h))
        raw = list(img.getdata())
        return [raw[y * target_w : (y + 1) * target_w] for y in range(target_h)]
    except Exception:
        return None


def _decode_pixels_sips(img_bytes: bytes, target_w: int = 96, target_h: int = 64) -> Optional[list]:
    if not os.path.exists("/usr/bin/sips"):
        return None
    try:
        with tempfile.TemporaryDirectory() as td:
            in_path = os.path.join(td, "in.img")
            out_path = os.path.join(td, "out.bmp")
            with open(in_path, "wb") as f:
                f.write(img_bytes)
            subprocess.run(
                ["/usr/bin/sips", "-s", "format", "bmp", "-z", str(target_h), str(target_w), in_path, "--out", out_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
            if not os.path.exists(out_path):
                return None
            bmp = open(out_path, "rb").read()
            if len(bmp) < 54 or bmp[:2] != b"BM":
                return None
            pixel_offset = struct.unpack_from("<I", bmp, 10)[0]
            width = struct.unpack_from("<i", bmp, 18)[0]
            height_raw = struct.unpack_from("<i", bmp, 22)[0]
            bpp = struct.unpack_from("<H", bmp, 28)[0]
            if bpp not in (24, 32) or width <= 0 or height_raw == 0:
                return None
            height = abs(height_raw)
            top_down = height_raw < 0
            bytes_per_px = bpp // 8
            row_stride = ((width * bpp + 31) // 32) * 4

            rows = []
            for r in range(height):
                src_r = r if top_down else (height - 1 - r)
                start = pixel_offset + src_r * row_stride
                row = []
                for c in range(width):
                    i = start + c * bytes_per_px
                    if i + 3 > len(bmp):
                        row.append((0, 0, 0))
                    else:
                        b, g, red = bmp[i], bmp[i + 1], bmp[i + 2]
                        row.append((red, g, b))
                rows.append(row)
            return rows
    except Exception:
        return None


def _is_wood_pixel(r: int, g: int, b: int) -> bool:
    """Detect warm oak / honey / walnut / light pine wooden floor tones."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    deg = h * 360.0
    # Classic wood hue range (reddish-brown to honey-oak to pale warm ash)
    if 16.0 <= deg <= 46.0:
        if 0.14 <= s <= 0.68 and 0.18 <= v <= 0.88:
            # Ensure it's not pure grey or overly neon orange
            if r >= g >= b and (r - b) >= 18:
                return True
    return False


def _is_exterior_brick_or_floorplan(rows: list) -> bool:
    h = len(rows)
    w = len(rows[0]) if rows else 0
    if h < 16 or w < 16:
        return True
    # Floorplans: huge amount of pure white (> 75%)
    white_px = 0
    total_px = h * w
    for row in rows:
        for r, g, b in row:
            if r > 240 and g > 240 and b > 240:
                white_px += 1
    if white_px / total_px > 0.72:
        return True

    # Outdoor sky check in top 25%: lots of saturated blue
    sky_px = 0
    top_n = max(1, h // 4)
    for row in rows[:top_n]:
        for r, g, b in row:
            if b > 140 and b > r + 25 and b > g + 8:
                sky_px += 1
    if sky_px / (top_n * w) > 0.30:
        return True
    return False


def analyze_wood_floor_pixels(rows: list) -> Tuple[bool, int]:
    """
    Returns (has_wood_floor, confidence_pct_0_to_100).
    Focuses on the lower 42% of the photo (interior floor zone) and penalizes
    images where the upper wall has identical brown/wood color (likely brick wall).
    """
    if not rows or not rows[0]:
        return False, 0
    if _is_exterior_brick_or_floorplan(rows):
        return False, 0

    h = len(rows)
    w = len(rows[0])

    top_rows = rows[: int(h * 0.45)]
    bot_rows = rows[int(h * 0.58) :]

    # Measure wood ratio in floor zone (center-weighted to ignore side cabinets/walls)
    margin = max(1, w // 10)
    bot_wood = 0
    bot_total = 0
    bot_luma_diffs = 0
    for row in bot_rows:
        inner = row[margin : w - margin]
        prev_l = None
        for r, g, b in inner:
            bot_total += 1
            if _is_wood_pixel(r, g, b):
                bot_wood += 1
            luma = 0.299 * r + 0.587 * g + 0.114 * b
            if prev_l is not None:
                diff = abs(luma - prev_l)
                if 2.0 <= diff <= 35.0:
                    bot_luma_diffs += 1
            prev_l = luma

    top_wood = 0
    top_total = 0
    for row in top_rows:
        for r, g, b in row:
            top_total += 1
            if _is_wood_pixel(r, g, b):
                top_wood += 1

    bot_ratio = bot_wood / max(1, bot_total)
    top_ratio = top_wood / max(1, top_total)
    texture_ratio = bot_luma_diffs / max(1, bot_total)

    # True interior wood floor: significant wood in bottom half, LESS in top half (wall/window),
    # and real subtle grain/plank texture (not a flat beige carpet or solid rectangle).
    dominance = bot_ratio - top_ratio * 0.55

    if bot_ratio >= 0.24 and dominance >= 0.10 and texture_ratio >= 0.18:
        conf = int(min(97, max(45, (bot_ratio * 95) + (dominance * 55))))
        return True, conf
    if bot_ratio >= 0.40 and texture_ratio >= 0.15:
        conf = int(min(94, max(42, bot_ratio * 105)))
        return True, conf
    return False, int(max(0, min(39, bot_ratio * 80)))


def analyze_listing_wood_floor(image_url: str, title: str = "", description: str = "", tags: Optional[list] = None) -> dict:
    """
    Combine text signal + real photo pixel analysis for wood floors.
    Returns:
      {"has_wood_floor": bool, "wood_confidence": int, "wood_source": str}
    """
    text_hit = detect_wood_in_text(title, description, tags)
    photo_hit = False
    photo_conf = 0

    if image_url:
        img_bytes = _download_image_bytes(image_url)
        if img_bytes:
            rows = _decode_pixels_pillow(img_bytes) or _decode_pixels_sips(img_bytes)
            if rows:
                photo_hit, photo_conf = analyze_wood_floor_pixels(rows)

    if text_hit and photo_hit:
        return {"has_wood_floor": True, "wood_confidence": max(92, photo_conf), "wood_source": "texto+foto"}
    if text_hit:
        return {"has_wood_floor": True, "wood_confidence": 90, "wood_source": "texto"}
    if photo_hit:
        return {"has_wood_floor": True, "wood_confidence": photo_conf, "wood_source": "foto"}
    return {"has_wood_floor": False, "wood_confidence": photo_conf, "wood_source": ""}
