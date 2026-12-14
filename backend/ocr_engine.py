"""Local OCR engine powered by RapidOCR v3 (PP-OCRv6: CH+EN+JP) with smart horizontal & vertical manga layout grouping."""

from __future__ import annotations

import os
import re
import threading
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageOps

_OCR_ENGINES: Dict[str, Any] = {}
_OCR_LOCK = threading.Lock()

# Regex helpers for script detection
_RE_CJK = re.compile(r"[\u4e00-\u9fff]")
_RE_KANA = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u31f0-\u31ff\uff66-\uff9f]")
_RE_HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
_RE_LATIN_OR_OTHER_ALPHA = re.compile(r"[A-Za-z\u00c0-\u024f\u0400-\u04ff\u0370-\u03ff]")
_RE_HAS_LETTER = re.compile(
    r"[A-Za-z\u00c0-\u024f\u0400-\u04ff\u0370-\u03ff\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f\uac00-\ud7af\u4e00-\u9fff]"
)
_RE_JP_HINT = re.compile(r"[々ヶ〆〇「」『』〜ー]")


def get_ocr_engine(source_lang: str = "auto", ocr_quality: str = "balanced") -> Any:
    """Lazily initialize and return a RapidOCR v3 engine (PP-OCRv6 natively supports Japanese/English/Chinese)."""
    if source_lang == "ko":
        engine_key = "ko"
    else:
        engine_key = "v6_medium" if ocr_quality == "medium" else "v6_small"

    if engine_key in _OCR_ENGINES:
        return _OCR_ENGINES[engine_key]

    with _OCR_LOCK:
        if engine_key in _OCR_ENGINES:
            return _OCR_ENGINES[engine_key]

        old_no_proxy = os.environ.get("NO_PROXY")
        os.environ["NO_PROXY"] = "*"
        try:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

            if engine_key == "ko":
                engine = RapidOCR(
                    params={
                        "Det.ocr_version": OCRVersion.PPOCRV5,
                        "Det.model_type": ModelType.MOBILE,
                        "Rec.ocr_version": OCRVersion.PPOCRV3,
                        "Rec.lang_type": LangRec.KOREAN,
                        "Rec.model_type": ModelType.MOBILE,
                        "Det.box_thresh": 0.25,
                        "Det.thresh": 0.22,
                        "Det.unclip_ratio": 1.85,
                        "Global.text_score": 0.22,
                    }
                )
            elif engine_key == "v6_medium":
                # PP-OCRv6 Medium: deep model with sharp un-dilated vertical column separation
                engine = RapidOCR(
                    params={
                        "Det.model_type": ModelType.MEDIUM,
                        "Rec.model_type": ModelType.MEDIUM,
                        "Det.thresh": 0.30,
                        "Det.box_thresh": 0.32,
                        "Det.unclip_ratio": 1.45,
                        "Det.use_dilation": False,
                        "Global.use_cls": False,
                        "Global.text_score": 0.22,
                    }
                )
            else:
                # PP-OCRv6 Small with sharp un-dilated contour separation:
                # prevents adjacent vertical Japanese manga columns from bleeding/merging in DBNet
                engine = RapidOCR(
                    params={
                        "Det.thresh": 0.30,
                        "Det.box_thresh": 0.32,
                        "Det.unclip_ratio": 1.45,
                        "Det.use_dilation": False,
                        "Global.use_cls": False,
                        "Global.text_score": 0.22,
                    }
                )
            _OCR_ENGINES[engine_key] = ("v3", engine)
        except Exception:
            from rapidocr_onnxruntime import RapidOCR as LegacyRapidOCR

            _OCR_ENGINES[engine_key] = ("legacy", LegacyRapidOCR())
        finally:
            if old_no_proxy is None:
                os.environ.pop("NO_PROXY", None)
            else:
                os.environ["NO_PROXY"] = old_no_proxy

    return _OCR_ENGINES[engine_key]


def load_pil_image(image_path: str) -> Image.Image:
    """Open an image with EXIF orientation normalized and convert to RGB."""
    img = Image.open(image_path)
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGB")
    return img


def detect_page_language(blocks: List[Dict[str, Any]], source_lang: str = "auto") -> str:
    """Detect whether the image page is Japanese (or Korean) based on all detected text blocks."""
    if source_lang and source_lang != "auto":
        return source_lang

    all_text = " ".join(b.get("text", "") for b in blocks)
    if len(_RE_KANA.findall(all_text)) >= 1:
        return "ja"
    if len(_RE_HANGUL.findall(all_text)) >= 2:
        return "ko"
    if len(_RE_JP_HINT.findall(all_text)) >= 2:
        return "ja"
    return "auto"


def is_translatable_text(
    text: str,
    skip_chinese: bool = False,
    effective_lang: str = "auto",
    confidence: float = 1.0,
) -> bool:
    """Decide whether a detected text string should be translated to Chinese."""
    cleaned = text.strip()
    if not cleaned:
        return False

    # Pure numbers, dates, timestamps, punctuation
    if not _RE_HAS_LETTER.search(cleaned):
        return False

    # Japanese kana or Korean hangul should ALWAYS be translated
    if _RE_KANA.search(cleaned) or _RE_HANGUL.search(cleaned):
        return True

    # Filter obvious low-confidence tiny non-CJK artwork noise (e.g. 'f7', 'r$', '2$')
    if (
        confidence < 0.55
        and not _RE_CJK.search(cleaned)
        and len(cleaned) <= 3
        and not cleaned.isalpha()
    ):
        return False

    # If the page is Japanese (explicitly selected or detected via kana), NEVER skip Kanji-only text!
    if effective_lang == "ja":
        return True

    if skip_chinese:
        cjk_count = len(_RE_CJK.findall(cleaned))
        other_alpha_count = len(_RE_LATIN_OR_OTHER_ALPHA.findall(cleaned))
        if cjk_count > 0 and other_alpha_count == 0:
            return False
        if cjk_count >= 2 and cjk_count >= other_alpha_count:
            return False

    return True


def _polygon_to_bbox(poly: List[List[float]]) -> List[int]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return [int(round(min(xs))), int(round(min(ys))), int(round(max(xs))), int(round(max(ys)))]


def _detect_orientation(bbox: List[int], text: str) -> str:
    w = max(1, bbox[2] - bbox[0])
    h = max(1, bbox[3] - bbox[1])
    if h > w * 1.45 and len(text.strip()) >= 2:
        return "vertical"
    return "horizontal"


def _join_text_smart(text_a: str, text_b: str) -> str:
    a = text_a.rstrip()
    b = text_b.lstrip()
    if not a:
        return b
    if not b:
        return a
    if a.endswith("-") and len(a) >= 2 and a[-2].isalpha() and b[0].isalpha():
        return a[:-1] + b
    cjk_or_kana = r"[\u3000-\u30ff\u31f0-\u31ff\u4e00-\u9fff\uff00-\uffef]"
    if re.search(cjk_or_kana, a[-1]) or re.search(cjk_or_kana, b[0]):
        return a + b
    return a + " " + b


def _can_merge_horizontal(prev: Dict[str, Any], curr: Dict[str, Any]) -> bool:
    """Determine if two OCR horizontal lines belong to the same paragraph block."""
    if prev["orientation"] != "horizontal" or curr["orientation"] != "horizontal":
        return False

    x1_a, y1_a, x2_a, y2_a = prev["last_line_bbox"]
    x1_b, y1_b, x2_b, y2_b = curr["bbox"]

    h_a = max(1, y2_a - y1_a)
    h_b = max(1, y2_b - y1_b)
    avg_h = (h_a + h_b) / 2.0

    ratio = h_a / h_b if h_a >= h_b else h_b / h_a
    if ratio > 1.28:
        return False

    v_gap = y1_b - y2_a
    if v_gap < -0.45 * avg_h or v_gap > 0.58 * avg_h:
        return False

    gx1, _, gx2, _ = prev["bbox"]
    overlap_w = min(gx2, x2_b) - max(gx1, x1_b)
    min_w = max(1, min(gx2 - gx1, x2_b - x1_b))
    overlap_ratio = overlap_w / min_w

    left_diff = abs(gx1 - x1_b)
    center_a = (gx1 + gx2) / 2.0
    center_b = (x1_b + x2_b) / 2.0
    center_diff = abs(center_a - center_b)

    if overlap_ratio >= 0.35:
        return True
    if left_diff <= avg_h * 1.8 and overlap_w > -avg_h * 0.5:
        return True
    if center_diff <= avg_h * 1.5 and overlap_w > 0:
        return True
    return False


def _merge_same_vertical_column(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Step A for vertical text (especially Japanese manga):
    Merge vertically-stacked fragments belonging to the SAME vertical column (top-to-bottom),
    including narrower 1-4 char tails (e.g. 'い', 'る', 'いる', '！') directly below a vertical column.
    """
    sorted_blocks = sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    merged_list: List[Dict[str, Any]] = []

    for curr in sorted_blocks:
        cx1, cy1, cx2, cy2 = curr["bbox"]
        cw = max(1, cx2 - cx1)
        ch = max(1, cy2 - cy1)
        ccx = (cx1 + cx2) / 2.0
        txt_len = len(curr["text"].strip())

        is_vert_or_tail = (curr["orientation"] == "vertical") or (ch >= cw * 0.55 and txt_len <= 4)

        best_idx = -1
        best_gap = 1e9
        if is_vert_or_tail:
            for idx in range(len(merged_list) - 1, -1, -1):
                prev = merged_list[idx]
                prev_is_vert = prev["orientation"] == "vertical"
                px1, py1, px2, py2 = prev["bbox"]
                pw = max(1, px2 - px1)
                ph = max(1, py2 - py1)
                prev_txt = prev["text"].strip()
                # Allow stacking 1-2 char square CJK/Kana pieces vertically (e.g. '抱'+'か'+'れている' or '黒'+'木秀'+'彦')
                prev_is_short_cjk = (
                    len(prev_txt) <= 2
                    and ph >= pw * 0.65
                    and (_RE_KANA.search(prev_txt) or _RE_CJK.search(prev_txt))
                    and (_RE_KANA.search(curr["text"]) or _RE_CJK.search(curr["text"]))
                )
                if not (prev_is_vert or prev_is_short_cjk):
                    continue

                # Center X of curr must sit cleanly within prev column's horizontal span
                if ccx < px1 - pw * 0.20 or ccx > px2 + pw * 0.20:
                    continue
                if cw > pw * 1.45:
                    continue
                if curr["orientation"] == "vertical" and pw > cw * 2.1:
                    continue

                max_gap = 1.25 * pw if prev_is_vert else 0.75 * max(pw, cw)
                v_gap = cy1 - py2
                if -0.40 * pw <= v_gap <= max_gap:
                    if v_gap < best_gap:
                        best_gap = v_gap
                        best_idx = idx

        if best_idx >= 0:
            prev = merged_list[best_idx]
            px1, py1, px2, py2 = prev["bbox"]
            new_bbox = [min(px1, cx1), min(py1, cy1), max(px2, cx2), max(py2, cy2)]
            prev["bbox"] = new_bbox
            prev["polygon"] = [
                [new_bbox[0], new_bbox[1]],
                [new_bbox[2], new_bbox[1]],
                [new_bbox[2], new_bbox[3]],
                [new_bbox[0], new_bbox[3]],
            ]
            prev["sub_polygons"].extend(curr["sub_polygons"])
            prev["text"] = _join_text_smart(prev["text"], curr["text"])
            prev["conf_sum"] = prev.get("conf_sum", prev["confidence"]) + curr["confidence"]
            prev["line_count"] = prev.get("line_count", 1) + 1
            prev["confidence"] = round(prev["conf_sum"] / prev["line_count"], 4)
            prev["orientation"] = "vertical"
        else:
            item = dict(curr)
            item["conf_sum"] = curr["confidence"]
            merged_list.append(item)

    return merged_list


def _is_short_vertical_column_candidate(b: Dict[str, Any]) -> bool:
    """Identify short 1-3 char columns (like leftmost 'な' / 'した' or rightmost '私の') next to a vertical bubble."""
    if b["orientation"] == "vertical":
        return True
    x1, y1, x2, y2 = b["bbox"]
    w = max(1, x2 - x1)
    h = max(1, y2 - y1)
    txt = b["text"].strip()
    if not txt or len(txt) > 4:
        return False
    # Must look roughly square or tall-ish, narrow enough to be a manga column, and contain CJK/Kana
    if w <= 115 and h >= w * 0.65 and (_RE_KANA.search(txt) or _RE_CJK.search(txt)):
        return True
    return False


def _merge_vertical_bubble_columns(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Step B for vertical Japanese text (manga speech bubbles / vertical captions):
    Merge adjacent vertical columns (including short 1-3 char end columns) RIGHT-TO-LEFT
    into complete sentences/bubbles.
    """
    candidates = [b for b in blocks if _is_short_vertical_column_candidate(b)]
    other_blocks = [b for b in blocks if not _is_short_vertical_column_candidate(b)]

    if len(candidates) <= 1:
        return blocks

    # Sort RIGHT-TO-LEFT by right edge x2 (Japanese vertical reading order!)
    candidates.sort(key=lambda b: (-b["bbox"][2], b["bbox"][1]))

    groups: List[Dict[str, Any]] = []
    for col in candidates:
        cx1, cy1, cx2, cy2 = col["bbox"]
        cw = max(1, cx2 - cx1)
        ch = max(1, cy2 - cy1)
        col_is_vertical = col["orientation"] == "vertical"

        best_idx = -1
        best_gap = 1e9

        for idx in range(len(groups) - 1, -1, -1):
            grp = groups[idx]
            grp_is_vertical = grp["orientation"] in ("vertical", "vertical_group")
            # At least one side must be a genuine vertical column (avoid merging unrelated horizontal single chars)
            if not (col_is_vertical or grp_is_vertical):
                continue

            lx1, ly1, lx2, ly2 = grp["last_col_bbox"]
            lw = max(1, lx2 - lx1)
            avg_w = (lw + cw) / 2.0

            w_ratio = lw / cw if lw >= cw else cw / lw
            if w_ratio > 1.9:
                continue

            # Curr column sits immediately to the LEFT of grp's last column
            h_gap = lx1 - cx2
            if h_gap < -0.45 * avg_w or h_gap > 1.15 * avg_w:
                continue

            gy1, gy2 = grp["bbox"][1], grp["bbox"][3]
            overlap_y = min(gy2, cy2) - max(gy1, cy1)
            min_h = max(1, min(gy2 - gy1, ch))
            if overlap_y / min_h < 0.25:
                continue

            # Guard against merging columns from different bubbles stacked vertically
            if abs(gy1 - cy1) > max(gy2 - gy1, ch) * 0.85:
                continue

            if abs(h_gap) < best_gap:
                best_gap = abs(h_gap)
                best_idx = idx

        if best_idx >= 0:
            grp = groups[best_idx]
            gx1, gy1, gx2, gy2 = grp["bbox"]
            new_bbox = [min(gx1, cx1), min(gy1, cy1), max(gx2, cx2), max(gy2, cy2)]
            grp["bbox"] = new_bbox
            grp["polygon"] = [
                [new_bbox[0], new_bbox[1]],
                [new_bbox[2], new_bbox[1]],
                [new_bbox[2], new_bbox[3]],
                [new_bbox[0], new_bbox[3]],
            ]
            grp["sub_polygons"].extend(col["sub_polygons"])
            grp["text"] = _join_text_smart(grp["text"], col["text"])
            grp["conf_sum"] = grp.get("conf_sum", grp["confidence"]) + col["confidence"]
            grp["line_count"] = grp.get("line_count", 1) + col.get("line_count", 1)
            grp["confidence"] = round(grp["conf_sum"] / max(1, grp["line_count"]), 4)
            grp["last_col_bbox"] = col["bbox"]
            grp["orientation"] = "vertical_group"
        else:
            item = dict(col)
            item["last_col_bbox"] = col["bbox"]
            groups.append(item)

    for g in groups:
        g.pop("last_col_bbox", None)

    return other_blocks + groups


def merge_nearby_blocks(raw_blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge adjacent horizontal paragraph lines AND adjacent vertical manga columns (right-to-left)."""
    if len(raw_blocks) <= 1:
        return raw_blocks

    # 1) Merge vertical column continuations (top-to-bottom within same column)
    step1 = _merge_same_vertical_column(raw_blocks)

    # 2) Merge adjacent vertical columns right-to-left (speech bubbles)
    step2 = _merge_vertical_bubble_columns(step1)

    # 3) Merge adjacent horizontal lines top-to-bottom
    horiz = [b for b in step2 if b["orientation"] == "horizontal"]
    verts = [b for b in step2 if b["orientation"] != "horizontal"]

    horiz.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
    h_groups: List[Dict[str, Any]] = []
    for block in horiz:
        best_idx = -1
        best_gap = 1e9
        for idx in range(len(h_groups) - 1, -1, -1):
            grp = h_groups[idx]
            if block["bbox"][1] - grp["bbox"][3] > max(120, (grp["last_line_bbox"][3] - grp["last_line_bbox"][1]) * 4):
                continue
            if _can_merge_horizontal(grp, block):
                gap = abs(block["bbox"][1] - grp["last_line_bbox"][3])
                if gap < best_gap:
                    best_gap = gap
                    best_idx = idx

        if best_idx >= 0:
            grp = h_groups[best_idx]
            gx1, gy1, gx2, gy2 = grp["bbox"]
            bx1, by1, bx2, by2 = block["bbox"]
            new_bbox = [min(gx1, bx1), min(gy1, by1), max(gx2, bx2), max(gy2, by2)]
            grp["bbox"] = new_bbox
            grp["polygon"] = [
                [new_bbox[0], new_bbox[1]],
                [new_bbox[2], new_bbox[1]],
                [new_bbox[2], new_bbox[3]],
                [new_bbox[0], new_bbox[3]],
            ]
            grp["sub_polygons"].extend(block["sub_polygons"])
            grp["text"] = _join_text_smart(grp["text"], block["text"])
            grp["conf_sum"] = grp.get("conf_sum", grp["confidence"]) + block["confidence"]
            grp["line_count"] = grp.get("line_count", 1) + 1
            grp["confidence"] = round(grp["conf_sum"] / grp["line_count"], 4)
            grp["last_line_bbox"] = block["bbox"]
        else:
            item = dict(block)
            item["conf_sum"] = block["confidence"]
            item["line_count"] = block.get("line_count", 1)
            item["last_line_bbox"] = block["bbox"]
            h_groups.append(item)

    combined = h_groups + verts
    combined.sort(key=lambda b: (b["bbox"][1] // 40, b["bbox"][0]))

    result: List[Dict[str, Any]] = []
    for idx, grp in enumerate(combined, start=1):
        grp.pop("conf_sum", None)
        grp.pop("last_line_bbox", None)
        grp["id"] = idx
        result.append(grp)
    return result


def run_ocr(
    image_path: str,
    merge_lines: bool = True,
    skip_chinese: bool = False,
    min_confidence: float = 0.25,
    source_lang: str = "auto",
    ocr_quality: str = "accurate",
) -> Tuple[List[Dict[str, Any]], Tuple[int, int], str]:
    """Run local RapidOCR (PP-OCRv6) on an image and return (blocks, (width, height), detected_lang)."""
    pil_img = load_pil_image(image_path)
    width, height = pil_img.size
    img_np = np.array(pil_img)

    api_kind, engine = get_ocr_engine(source_lang, ocr_quality=ocr_quality)

    raw_items: List[Tuple[Any, str, float]] = []
    if api_kind == "v3":
        res = engine(img_np)
        if res is not None and getattr(res, "boxes", None) is not None and getattr(res, "txts", None) is not None:
            for poly_raw, txt, score in zip(res.boxes, res.txts, res.scores):
                raw_items.append((poly_raw, str(txt).strip(), float(score)))
    else:
        ocr_result, _elapse = engine(img_np)
        if ocr_result:
            for item in ocr_result:
                raw_items.append((item[0], str(item[1]).strip(), float(item[2])))

    raw_blocks: List[Dict[str, Any]] = []
    for idx, (poly_raw, text, score) in enumerate(raw_items, start=1):
        if not text or score < min_confidence:
            continue
        polygon = [[int(round(float(pt[0]))), int(round(float(pt[1])))] for pt in poly_raw]
        bbox = _polygon_to_bbox(polygon)
        if (bbox[2] - bbox[0]) < 4 or (bbox[3] - bbox[1]) < 4:
            continue
        orientation = _detect_orientation(bbox, text)
        raw_blocks.append(
            {
                "id": idx,
                "polygon": polygon,
                "sub_polygons": [polygon],
                "bbox": bbox,
                "text": text,
                "translated": "",
                "confidence": round(score, 4),
                "orientation": orientation,
                "line_count": 1,
                "skip": False,
            }
        )

    blocks = merge_nearby_blocks(raw_blocks) if merge_lines else raw_blocks
    detected_lang = detect_page_language(blocks, source_lang=source_lang)

    for block in blocks:
        if not is_translatable_text(
            block["text"],
            skip_chinese=skip_chinese,
            effective_lang=detected_lang,
            confidence=block.get("confidence", 1.0),
        ):
            block["skip"] = True
            block["translated"] = block["text"]

    return blocks, (width, height), detected_lang
