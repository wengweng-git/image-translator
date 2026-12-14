"""Image rendering engine: background erasing/inpainting + adaptive Chinese text typography."""

from __future__ import annotations

import functools
import re
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from backend.config import resolve_font_path

_RE_CJK_CHAR = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")


@functools.lru_cache(maxsize=128)
def _load_font(font_path: Optional[str], size: int) -> ImageFont.FreeTypeFont:
    size = max(10, int(size))
    if font_path:
        try:
            return ImageFont.truetype(font_path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> Tuple[int, int]:
    if not text:
        return (0, 0)
    bbox = draw.textbbox((0, 0), text, font=font)
    return (bbox[2] - bbox[0], bbox[3] - bbox[1])


def _tokenize_for_wrap(text: str) -> List[str]:
    """Split text into wrappable tokens: CJK characters individually, Latin/digit runs together."""
    tokens: List[str] = []
    buf = ""
    for ch in text:
        if ch == "\n":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append("\n")
        elif _RE_CJK_CHAR.match(ch):
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        elif ch.isspace():
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> List[str]:
    """Wrap text cleanly to fit within max_width pixels."""
    max_width = max(12, max_width)
    tokens = _tokenize_for_wrap(text)
    lines: List[str] = []
    current = ""

    for tok in tokens:
        if tok == "\n":
            lines.append(current.rstrip())
            current = ""
            continue
        if tok == " " and not current:
            continue

        candidate = current + tok
        w, _ = _text_size(draw, candidate, font)
        if w <= max_width or not current:
            # Handle very long single English token wider than max_width
            if not current and w > max_width and len(tok) > 1:
                piece = ""
                for ch in tok:
                    pw, _ = _text_size(draw, piece + ch, font)
                    if pw > max_width and piece:
                        lines.append(piece)
                        piece = ch
                    else:
                        piece += ch
                current = piece
            else:
                current = candidate
        else:
            lines.append(current.rstrip())
            current = "" if tok == " " else tok

    if current or not lines:
        lines.append(current.rstrip())
    return lines


def _measure_wrapped(
    draw: ImageDraw.ImageDraw,
    lines: List[str],
    font: ImageFont.FreeTypeFont,
    line_spacing: float = 1.18,
) -> Tuple[int, int, int]:
    """Return (max_line_w, total_h, single_line_h)."""
    _, sample_h = _text_size(draw, "汉Ag", font)
    line_h = max(10, sample_h)
    step_h = int(round(line_h * line_spacing))
    max_w = 0
    for line in lines:
        lw, _ = _text_size(draw, line, font)
        if lw > max_w:
            max_w = lw
    total_h = line_h + step_h * max(0, len(lines) - 1)
    return max_w, total_h, step_h


def _fit_horizontal_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    box_w: int,
    box_h: int,
    font_path: Optional[str],
    font_scale: float = 1.0,
) -> Tuple[ImageFont.FreeTypeFont, List[str], int, int]:
    """Binary search optimal font size so wrapped Chinese text fits cleanly inside (box_w, box_h)."""
    pad_x = max(2, min(8, int(box_w * 0.04)))
    pad_y = max(2, min(6, int(box_h * 0.04)))
    avail_w = max(16, box_w - pad_x * 2)
    avail_h = max(14, box_h - pad_y * 2)

    low = 11
    high = max(14, min(72, int(avail_h * 0.95)))

    best_size = low
    best_lines = _wrap_text(draw, text, _load_font(font_path, low), avail_w)

    while low <= high:
        mid = (low + high) // 2
        font = _load_font(font_path, mid)
        lines = _wrap_text(draw, text, font, avail_w)
        mw, mh, _ = _measure_wrapped(draw, lines, font)
        if mw <= avail_w and mh <= avail_h:
            best_size = mid
            best_lines = lines
            low = mid + 1
        else:
            high = mid - 1

    # Apply user font scale gently while keeping inside readable bounds
    scaled_size = max(11, min(84, int(round(best_size * font_scale))))
    final_font = _load_font(font_path, scaled_size)
    final_lines = _wrap_text(draw, text, final_font, avail_w)
    _, total_h, step_h = _measure_wrapped(draw, final_lines, final_font)

    # If font_scale caused vertical overflow, step down until it fits or reaches best_size
    while total_h > avail_h and scaled_size > best_size:
        scaled_size -= 1
        final_font = _load_font(font_path, scaled_size)
        final_lines = _wrap_text(draw, text, final_font, avail_w)
        _, total_h, step_h = _measure_wrapped(draw, final_lines, final_font)

    return final_font, final_lines, total_h, step_h


def _sample_region_colors(
    img_rgb: np.ndarray,
    bbox: List[int],
    sub_polygons: List[List[List[int]]],
) -> Tuple[Tuple[int, int, int], float]:
    """Sample background median color and texture std around the text polygon(s)."""
    h, w, _ = img_rgb.shape
    x1, y1, x2, y2 = bbox
    margin = max(6, min(18, int(min(x2 - x1, y2 - y1) * 0.25)))

    rx1 = max(0, x1 - margin)
    ry1 = max(0, y1 - margin)
    rx2 = min(w, x2 + margin)
    ry2 = min(h, y2 + margin)

    roi = img_rgb[ry1:ry2, rx1:rx2]
    if roi.size == 0:
        return (255, 255, 255), 0.0

    rh, rw = roi.shape[:2]
    inner_mask = np.zeros((rh, rw), dtype=np.uint8)
    for poly in sub_polygons:
        pts = np.array([[p[0] - rx1, p[1] - ry1] for p in poly], dtype=np.int32)
        cv2.fillPoly(inner_mask, [pts], 255)

    # Ring around text polygons
    k_outer = max(5, min(15, margin))
    kernel_dilate = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_outer, k_outer))
    outer_mask = cv2.dilate(inner_mask, kernel_dilate, iterations=1)
    ring_mask = cv2.subtract(outer_mask, inner_mask)

    ring_pixels = roi[ring_mask > 0]
    if ring_pixels.shape[0] < 16:
        # Fallback to perimeter pixels of ROI
        ring_pixels = np.concatenate(
            [roi[0, :], roi[-1, :], roi[:, 0], roi[:, -1]],
            axis=0,
        )

    median_rgb = np.median(ring_pixels, axis=0)
    std_val = float(np.mean(np.std(ring_pixels.astype(np.float32), axis=0)))
    bg_color = (int(median_rgb[0]), int(median_rgb[1]), int(median_rgb[2]))
    return bg_color, std_val


def _pick_text_color(bg_color: Tuple[int, int, int]) -> Tuple[Tuple[int, int, int], Tuple[int, int, int]]:
    """Return (text_color, stroke_color) with strong contrast against bg_color."""
    lum = 0.299 * bg_color[0] + 0.587 * bg_color[1] + 0.114 * bg_color[2]
    if lum >= 140:
        return (22, 24, 29), (255, 255, 255)
    return (248, 250, 252), (18, 20, 26)


def _draw_vertical_chinese(
    draw: ImageDraw.ImageDraw,
    text: str,
    bbox: List[int],
    font_path: Optional[str],
    font_scale: float,
    text_color: Tuple[int, int, int],
    stroke_width: int,
    stroke_fill: Tuple[int, int, int],
) -> None:
    """Render Chinese text top-to-bottom in vertical columns (right-to-left) for tall boxes."""
    x1, y1, x2, y2 = bbox
    box_w = max(14, x2 - x1)
    box_h = max(20, y2 - y1)
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return

    # Choose font size to fit into 1..N columns
    best_size = 12
    best_cols = 1
    for size in range(min(48, int(box_w * 0.92)), 11, -1):
        step_y = int(round(size * 1.08))
        chars_per_col = max(1, (box_h - 4) // step_y)
        cols_needed = (len(chars) + chars_per_col - 1) // chars_per_col
        total_w = cols_needed * int(round(size * 1.15))
        if total_w <= box_w:
            best_size = size
            best_cols = cols_needed
            break

    size = max(11, min(64, int(round(best_size * font_scale))))
    font = _load_font(font_path, size)
    step_y = int(round(size * 1.08))
    col_w = int(round(size * 1.15))
    chars_per_col = max(1, (box_h - 4) // step_y)
    cols_needed = max(1, (len(chars) + chars_per_col - 1) // chars_per_col)

    total_w = cols_needed * col_w
    start_x = x1 + (box_w - total_w) // 2 + total_w - col_w

    for col_idx in range(cols_needed):
        col_chars = chars[col_idx * chars_per_col : (col_idx + 1) * chars_per_col]
        cx = start_x - col_idx * col_w
        col_h = len(col_chars) * step_y
        cy = y1 + max(2, (box_h - col_h) // 2)
        for ch in col_chars:
            cw, _ = _text_size(draw, ch, font)
            draw.text(
                (cx + (col_w - cw) // 2, cy),
                ch,
                font=font,
                fill=text_color,
                stroke_width=stroke_width,
                stroke_fill=stroke_fill if stroke_width > 0 else None,
            )
            cy += step_y


def render_translated_image(
    image_path: str,
    blocks: List[Dict[str, Any]],
    render_mode: str = "smart",
    font_id: str = "auto",
    font_scale: float = 1.0,
) -> Image.Image:
    """Render Chinese translations back onto the original image."""
    pil_img = Image.open(image_path)
    pil_img = ImageOps.exif_transpose(pil_img)
    if pil_img.mode != "RGB":
        pil_img = pil_img.convert("RGB")

    active_blocks = [
        b for b in blocks
        if not b.get("skip") and str(b.get("translated") or "").strip()
    ]
    if not active_blocks:
        return pil_img

    img_rgb = np.array(pil_img)
    h, w, _ = img_rgb.shape
    font_path = resolve_font_path(font_id)

    # Pre-analyze each block's local background color and texture
    block_styles: List[Tuple[Tuple[int, int, int], float]] = []
    inpaint_mask = np.zeros((h, w), dtype=np.uint8)
    solid_fill_indices: List[int] = []

    for idx, block in enumerate(active_blocks):
        sub_polys = block.get("sub_polygons") or [block["polygon"]]
        bg_color, bg_std = _sample_region_colors(img_rgb, block["bbox"], sub_polys)
        block_styles.append((bg_color, bg_std))

        if render_mode == "smart":
            if bg_std <= 30.0:
                solid_fill_indices.append(idx)
            else:
                for poly in sub_polys:
                    pts = np.array(poly, dtype=np.int32)
                    cv2.fillPoly(inpaint_mask, [pts], 255)
                # For merged vertical manga bubbles on screentone backgrounds,
                # also cover the convex hull between columns to erase furigana
                if block.get("orientation") == "vertical_group" and len(sub_polys) >= 2:
                    all_pts = np.array([pt for poly in sub_polys for pt in poly], dtype=np.int32)
                    hull = cv2.convexHull(all_pts)
                    cv2.fillPoly(inpaint_mask, [hull], 255)

    # Phase 1: Background erasing for "smart" mode
    if render_mode == "smart":
        # OpenCV inpaint for textured photographic / screentone regions
        if np.any(inpaint_mask > 0):
            dilate_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
            inpaint_mask = cv2.dilate(inpaint_mask, dilate_kernel, iterations=1)
            img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
            inpainted_bgr = cv2.inpaint(img_bgr, inpaint_mask, inpaintRadius=7, flags=cv2.INPAINT_TELEA)
            img_rgb = cv2.cvtColor(inpainted_bgr, cv2.COLOR_BGR2RGB)

        # Clean flat fill for uniform background regions (documents, manga bubbles, UI screenshots)
        for idx in solid_fill_indices:
            block = active_blocks[idx]
            bg_color, _ = block_styles[idx]
            sub_polys = block.get("sub_polygons") or [block["polygon"]]
            local_mask = np.zeros((h, w), dtype=np.uint8)
            for poly in sub_polys:
                pts = np.array(poly, dtype=np.int32)
                cv2.fillPoly(local_mask, [pts], 255)
            # For merged vertical speech bubbles, also fill the convex hull of columns
            # so tiny Japanese furigana (ruby text) between columns are completely erased
            if block.get("orientation") == "vertical_group" and len(sub_polys) >= 2:
                all_pts = np.array([pt for poly in sub_polys for pt in poly], dtype=np.int32)
                hull = cv2.convexHull(all_pts)
                cv2.fillPoly(local_mask, [hull], 255)
            k_size = 13 if block.get("orientation") in ("vertical", "vertical_group") else 11
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))
            local_mask = cv2.dilate(local_mask, k, iterations=1)
            img_rgb[local_mask > 0] = bg_color

    canvas = Image.fromarray(img_rgb).convert("RGBA")
    overlay_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay_layer)

    # Phase 2: Solid / Overlay background pills if selected
    for idx, block in enumerate(active_blocks):
        bg_color, _ = block_styles[idx]
        x1, y1, x2, y2 = block["bbox"]
        pad = 3
        rx1, ry1 = max(0, x1 - pad), max(0, y1 - pad)
        rx2, ry2 = min(w, x2 + pad), min(h, y2 + pad)
        radius = min(8, max(3, int(min(rx2 - rx1, ry2 - ry1) * 0.14)))

        if render_mode == "solid":
            overlay_draw.rounded_rectangle(
                [rx1, ry1, rx2, ry2],
                radius=radius,
                fill=(bg_color[0], bg_color[1], bg_color[2], 248),
            )
        elif render_mode == "overlay":
            lum = 0.299 * bg_color[0] + 0.587 * bg_color[1] + 0.114 * bg_color[2]
            pill_bg = (255, 255, 255, 222) if lum >= 140 else (18, 22, 30, 222)
            border_col = (180, 188, 200, 180) if lum >= 140 else (90, 102, 124, 180)
            overlay_draw.rounded_rectangle(
                [rx1, ry1, rx2, ry2],
                radius=radius,
                fill=pill_bg,
                outline=border_col,
                width=1,
            )

    canvas = Image.alpha_composite(canvas, overlay_layer).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    # Phase 3: Draw crisp Chinese text inside each block
    for idx, block in enumerate(active_blocks):
        bg_color, bg_std = block_styles[idx]
        text_color, stroke_color = _pick_text_color(bg_color)
        translated = str(block.get("translated") or "").strip()
        x1, y1, x2, y2 = block["bbox"]
        box_w = max(14, x2 - x1)
        box_h = max(14, y2 - y1)

        # Subtle stroke on textured backgrounds in smart mode for maximum legibility
        stroke_w = 2 if (render_mode == "smart" and bg_std > 28.0) else 0

        if block.get("orientation") == "vertical" and box_h > box_w * 2.2 and box_w < 110:
            _draw_vertical_chinese(
                draw=draw,
                text=translated,
                bbox=[x1, y1, x2, y2],
                font_path=font_path,
                font_scale=font_scale,
                text_color=text_color,
                stroke_width=stroke_w,
                stroke_fill=stroke_color,
            )
            continue

        font, lines, total_h, step_h = _fit_horizontal_font(
            draw=draw,
            text=translated,
            box_w=box_w,
            box_h=box_h,
            font_path=font_path,
            font_scale=font_scale,
        )

        # Center text inside manga speech bubbles (vertical_group) & compact labels;
        # left-align wide UI/document paragraphs
        is_bubble = block.get("orientation") == "vertical_group"
        is_left_aligned = (not is_bubble) and (
            (len(lines) >= 2 and box_w > 180) or (box_w > box_h * 5.0 and x1 < w * 0.25)
        )
        pad_x = max(2, min(8, int(box_w * 0.03)))
        start_y = y1 + max(0, (box_h - total_h) // 2)

        for line_idx, line in enumerate(lines):
            lw, _ = _text_size(draw, line, font)
            if is_left_aligned:
                tx = x1 + pad_x
            else:
                tx = x1 + max(0, (box_w - lw) // 2)
            ty = start_y + line_idx * step_h
            draw.text(
                (tx, ty),
                line,
                font=font,
                fill=text_color,
                stroke_width=stroke_w,
                stroke_fill=stroke_color if stroke_w > 0 else None,
            )

    return canvas
