"""Local Web Application for Image Translation (OCR + Translate + Chinese Inpainting Render)."""

from __future__ import annotations

import asyncio
import atexit
from contextlib import asynccontextmanager
import io
import os
import re
import shutil
import threading
import time
import uuid
import webbrowser
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.config import (
    BASE_DIR,
    SUPPORTED_IMAGE_EXTENSIONS,
    discover_fonts,
    load_settings,
    update_settings,
)
from backend.ocr_engine import load_pil_image, run_ocr
from backend.renderer import render_translated_image
from backend.translator import (
    ocr_and_translate_llm_vision,
    translate_blocks,
    translate_context_entries,
    translate_llm_text,
)

DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
RENDER_DIR = DATA_DIR / "rendered"
STATIC_DIR = BASE_DIR / "static"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
RENDER_DIR.mkdir(parents=True, exist_ok=True)

# In-memory store for current session items
_STATE_LOCK = threading.Lock()
_SETTINGS = load_settings()
_ITEMS: Dict[str, Dict[str, Any]] = {}
_ITEM_ORDER: List[str] = []
_CLEANUP_TIMER: Optional[threading.Timer] = None


def _purge_all_temp_cache() -> int:
    """Clear in-memory session state and remove all temporary files in data/uploads and data/rendered."""
    global _CLEANUP_TIMER
    with _STATE_LOCK:
        if _CLEANUP_TIMER is not None:
            _CLEANUP_TIMER.cancel()
            _CLEANUP_TIMER = None
        _ITEMS.clear()
        _ITEM_ORDER.clear()

    removed = 0
    for directory in (UPLOAD_DIR, RENDER_DIR):
        if not directory.exists():
            continue
        for p in directory.iterdir():
            try:
                if p.is_file() or p.is_symlink():
                    p.unlink(missing_ok=True)
                    removed += 1
                elif p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                    removed += 1
            except Exception:
                pass
    return removed


def _cancel_deferred_cleanup() -> None:
    global _CLEANUP_TIMER
    with _STATE_LOCK:
        if _CLEANUP_TIMER is not None:
            _CLEANUP_TIMER.cancel()
            _CLEANUP_TIMER = None


def _schedule_deferred_cleanup(delay_seconds: float = 3.5) -> None:
    """Schedule temp cache wipe after browser close; cancelled automatically if the page merely reloaded."""
    global _CLEANUP_TIMER
    with _STATE_LOCK:
        if _CLEANUP_TIMER is not None:
            _CLEANUP_TIMER.cancel()
        timer = threading.Timer(delay_seconds, _purge_all_temp_cache)
        timer.daemon = True
        timer.start()
        _CLEANUP_TIMER = timer


atexit.register(_purge_all_temp_cache)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Wipe any orphaned temp cache left over from previous sessions on startup
    _purge_all_temp_cache()
    try:
        yield
    finally:
        _purge_all_temp_cache()


app = FastAPI(title="图译 · 图片文字中文翻译", version="1.0.0", lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _sanitize_rel_path(name: str) -> str:
    cleaned = name.replace("\\", "/").strip("/")
    parts = [p for p in cleaned.split("/") if p and p not in (".", "..")]
    return "/".join(parts) if parts else f"image_{uuid.uuid4().hex[:8]}.png"


def _item_public_view(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": item["id"],
        "name": item["name"],
        "rel_path": item["rel_path"],
        "source_folder": item.get("source_folder", ""),
        "status": item["status"],
        "error": item.get("error", ""),
        "width": item.get("width", 0),
        "height": item.get("height", 0),
        "blocks": item.get("blocks", []),
        "used_engine": item.get("used_engine", ""),
        "elapsed_ms": item.get("elapsed_ms", 0),
        "render_version": item.get("render_version", 0),
        "has_translated": bool(item.get("translated_path") and os.path.isfile(item["translated_path"])),
        "original_url": f"/api/items/{item['id']}/original",
        "translated_url": (
            f"/api/items/{item['id']}/translated?v={item.get('render_version', 0)}"
            if item.get("translated_path") and os.path.isfile(item["translated_path"])
            else ""
        ),
    }


def _register_image_file(
    file_path: Path,
    display_name: str,
    rel_path: str,
    source_folder: str = "",
    managed_upload: bool = False,
) -> Dict[str, Any]:
    item_id = uuid.uuid4().hex[:12]
    try:
        pil_img = load_pil_image(str(file_path))
        width, height = pil_img.size
    except Exception:
        width, height = 0, 0

    item = {
        "id": item_id,
        "name": display_name,
        "rel_path": rel_path,
        "original_path": str(file_path),
        "translated_path": "",
        "source_folder": source_folder,
        "managed_upload": managed_upload,
        "status": "pending",  # pending | processing | done | error
        "error": "",
        "width": width,
        "height": height,
        "blocks": [],
        "used_engine": "",
        "elapsed_ms": 0,
        "render_version": 0,
    }
    with _STATE_LOCK:
        _ITEMS[item_id] = item
        _ITEM_ORDER.append(item_id)
    return item


def _cleanup_item_files(item: Dict[str, Any]) -> None:
    if item.get("managed_upload") and item.get("original_path"):
        try:
            Path(item["original_path"]).unlink(missing_ok=True)
        except Exception:
            pass
    if item.get("translated_path"):
        try:
            Path(item["translated_path"]).unlink(missing_ok=True)
        except Exception:
            pass


# ---- Pydantic Models ----

class ImportFolderRequest(BaseModel):
    folder_path: str
    recursive: bool = True


class ImportFoldersRequest(BaseModel):
    folder_paths: List[str]
    recursive: bool = True


class RerenderRequest(BaseModel):
    blocks: List[Dict[str, Any]]
    render_mode: Optional[str] = None
    font_id: Optional[str] = None
    font_scale: Optional[float] = None


class BatchContextRequest(BaseModel):
    item_ids: Optional[List[str]] = None


class BatchApplyScriptRequest(BaseModel):
    script_text: str
    item_ids: Optional[List[str]] = None


class ExportRequest(BaseModel):
    item_ids: Optional[List[str]] = None
    include_text: bool = True


class SaveToFolderRequest(BaseModel):
    output_folder: str = ""
    item_ids: Optional[List[str]] = None
    open_folder: bool = True


# ---- API Routes ----

@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {"status": "ok", "app": "image-translator", "items": len(_ITEMS)}


@app.get("/api/settings")
def get_settings_api() -> Dict[str, Any]:
    with _STATE_LOCK:
        pub = _SETTINGS.to_public_dict()
    return {
        "settings": pub,
        "fonts": discover_fonts(),
    }


@app.post("/api/settings")
def update_settings_api(patch: Dict[str, Any]) -> Dict[str, Any]:
    global _SETTINGS
    with _STATE_LOCK:
        _SETTINGS = update_settings(_SETTINGS, patch)
        pub = _SETTINGS.to_public_dict()
    return {"settings": pub, "fonts": discover_fonts()}


@app.post("/api/test-llm")
async def test_llm_api(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Test LLM API connectivity with current or unsaved form values."""
    with _STATE_LOCK:
        from dataclasses import asdict
        from backend.config import AppSettings

        merged = asdict(_SETTINGS)
        for k in ("llm_base_url", "llm_model", "target_lang"):
            if patch.get(k):
                merged[k] = str(patch[k]).strip()
        if patch.get("llm_api_key") is not None and str(patch.get("llm_api_key")).strip():
            merged["llm_api_key"] = str(patch["llm_api_key"]).strip()
        test_cfg = AppSettings(**merged)

    try:
        t0 = time.perf_counter()
        out = await asyncio.to_thread(translate_llm_text, ["Hello, world!"], test_cfg)
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "sample": out[0] if out else "", "elapsed_ms": ms}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/pick-folder")
async def pick_folder_api() -> Dict[str, Any]:
    """Open native OS folder picker dialog on the local machine."""
    def _open_dialog() -> str:
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            selected = filedialog.askdirectory(title="选择包含图片的文件夹")
            root.destroy()
            return selected or ""
        except Exception:
            return ""

    folder = await asyncio.to_thread(_open_dialog)
    return {"folder_path": folder}


def _scan_local_folders(folder_paths: List[str], recursive: bool = True) -> tuple[List[Dict[str, Any]], List[str], List[str]]:
    """Scan one or more local folders and register all supported image files, preserving folder names."""
    valid_folders: List[Path] = []
    missing_folders: List[str] = []
    seen_resolved: set[str] = set()

    for raw in folder_paths:
        cleaned = str(raw).strip().strip('"').strip("'")
        if not cleaned:
            continue
        folder = Path(cleaned)
        if not folder.exists() or not folder.is_dir():
            missing_folders.append(cleaned)
            continue
        key = str(folder.resolve()).lower()
        if key in seen_resolved:
            continue
        seen_resolved.add(key)
        valid_folders.append(folder)

    added: List[Dict[str, Any]] = []
    used_folder_names: Dict[str, int] = {}
    for folder in valid_folders:
        base_name = folder.name or "folder"
        count = used_folder_names.get(base_name.lower(), 0) + 1
        used_folder_names[base_name.lower()] = count
        folder_prefix = base_name if count == 1 else f"{base_name}_{count}"

        iterator = folder.rglob("*") if recursive else folder.glob("*")
        files = sorted(
            [
                p
                for p in iterator
                if p.is_file()
                and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
                and "translated_zh" not in p.parts
                and not any(part.endswith("_中文译图") or part.startswith("图译结果_") for part in p.parts)
            ],
            key=lambda p: str(p).lower(),
        )
        for fpath in files:
            rel_inner = str(fpath.relative_to(folder)).replace("\\", "/")
            rel = f"{folder_prefix}/{rel_inner}"
            item = _register_image_file(
                file_path=fpath,
                display_name=fpath.name,
                rel_path=rel,
                source_folder=str(folder),
                managed_upload=False,
            )
            added.append(_item_public_view(item))

    return added, [str(f) for f in valid_folders], missing_folders


@app.post("/api/import-folder")
async def import_folder_api(req: ImportFolderRequest) -> Dict[str, Any]:
    raw_path = req.folder_path.strip().strip('"').strip("'")
    if not raw_path:
        raise HTTPException(status_code=400, detail="请输入有效的文件夹路径")

    folder = Path(raw_path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=404, detail=f"找不到文件夹：{raw_path}")

    added_items, imported_folders, _ = await asyncio.to_thread(_scan_local_folders, [raw_path], req.recursive)
    return {
        "imported": len(added_items),
        "folder": imported_folders[0] if imported_folders else str(folder),
        "folders": imported_folders,
        "items": added_items,
    }


@app.post("/api/import-folders")
async def import_folders_api(req: ImportFoldersRequest) -> Dict[str, Any]:
    cleaned_paths = [p.strip().strip('"').strip("'") for p in req.folder_paths if p and p.strip()]
    if not cleaned_paths:
        raise HTTPException(status_code=400, detail="请至少添加一个有效的文件夹路径")

    added_items, imported_folders, missing_folders = await asyncio.to_thread(
        _scan_local_folders, cleaned_paths, req.recursive
    )
    if not imported_folders:
        raise HTTPException(status_code=404, detail=f"找不到指定文件夹：{', '.join(missing_folders)}")

    return {
        "imported": len(added_items),
        "folder_count": len(imported_folders),
        "folders": imported_folders,
        "missing": missing_folders,
        "items": added_items,
    }


@app.post("/api/upload")
async def upload_images_api(
    files: List[UploadFile] = File(...),
    rel_paths: Optional[List[str]] = Form(default=None),
) -> Dict[str, Any]:
    added: List[Dict[str, Any]] = []
    skipped = 0

    for idx, up in enumerate(files):
        orig_name = up.filename or f"image_{idx}.png"
        ext = Path(orig_name).suffix.lower()
        if ext not in SUPPORTED_IMAGE_EXTENSIONS:
            skipped += 1
            continue

        rel_raw = rel_paths[idx] if (rel_paths and idx < len(rel_paths) and rel_paths[idx]) else orig_name
        rel_clean = _sanitize_rel_path(rel_raw)
        display_name = Path(rel_clean).name

        save_name = f"{uuid.uuid4().hex[:12]}{ext}"
        save_path = UPLOAD_DIR / save_name
        content = await up.read()
        save_path.write_bytes(content)

        item = await asyncio.to_thread(
            _register_image_file,
            save_path,
            display_name,
            rel_clean,
            "",
            True,
        )
        added.append(_item_public_view(item))

    return {"uploaded": len(added), "skipped": skipped, "items": added}


@app.get("/api/items")
def list_items_api() -> Dict[str, Any]:
    # Browser is active (or just finished F5 reload) -> cancel any pending tab-close cleanup
    _cancel_deferred_cleanup()
    with _STATE_LOCK:
        items = [_item_public_view(_ITEMS[iid]) for iid in _ITEM_ORDER if iid in _ITEMS]
    return {"items": items}


@app.post("/api/session-close")
def session_close_api() -> Dict[str, Any]:
    """Triggered via navigator.sendBeacon when browser tab/window closes; clears cache after brief reload grace period."""
    _schedule_deferred_cleanup(delay_seconds=3.5)
    return {"scheduled": True}


@app.delete("/api/items/{item_id}")
def delete_item_api(item_id: str) -> Dict[str, Any]:
    with _STATE_LOCK:
        item = _ITEMS.pop(item_id, None)
        if item_id in _ITEM_ORDER:
            _ITEM_ORDER.remove(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="图片不存在")
    _cleanup_item_files(item)
    return {"deleted": item_id}


@app.delete("/api/items")
def clear_items_api() -> Dict[str, Any]:
    removed = _purge_all_temp_cache()
    return {"cleared": removed}


@app.get("/api/items/{item_id}/original")
def get_original_image(item_id: str) -> FileResponse:
    with _STATE_LOCK:
        item = _ITEMS.get(item_id)
    if not item or not os.path.isfile(item["original_path"]):
        raise HTTPException(status_code=404, detail="原图不存在")
    return FileResponse(item["original_path"])


@app.get("/api/items/{item_id}/translated")
def get_translated_image(item_id: str) -> FileResponse:
    with _STATE_LOCK:
        item = _ITEMS.get(item_id)
    if not item or not item.get("translated_path") or not os.path.isfile(item["translated_path"]):
        raise HTTPException(status_code=404, detail="译图尚未生成")
    return FileResponse(item["translated_path"], media_type="image/png")


@app.post("/api/items/{item_id}/translate")
async def translate_item_api(item_id: str) -> Dict[str, Any]:
    with _STATE_LOCK:
        item = _ITEMS.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="图片不存在")
        settings = _SETTINGS
        item["status"] = "processing"
        item["error"] = ""
        orig_path = item["original_path"]

    def _process() -> Dict[str, Any]:
        t0 = time.perf_counter()
        if settings.engine == "llm_vision":
            blocks, (w, h) = ocr_and_translate_llm_vision(orig_path, settings)
            used_engine = "视觉大模型端到端"
        else:
            blocks, (w, h), detected_lang = run_ocr(
                orig_path,
                merge_lines=settings.merge_lines,
                skip_chinese=settings.skip_chinese,
                min_confidence=settings.min_confidence,
                source_lang=settings.source_lang,
                ocr_quality=settings.ocr_quality,
            )
            blocks, used_engine = translate_blocks(blocks, settings, detected_lang=detected_lang)

        rendered = render_translated_image(
            image_path=orig_path,
            blocks=blocks,
            render_mode=settings.render_mode,
            font_id=settings.font_id,
            font_scale=settings.font_scale,
        )
        out_path = RENDER_DIR / f"{item_id}_zh.png"
        rendered.save(str(out_path), format="PNG")
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "blocks": blocks,
            "width": w,
            "height": h,
            "used_engine": used_engine,
            "translated_path": str(out_path),
            "elapsed_ms": elapsed_ms,
        }

    try:
        res = await asyncio.to_thread(_process)
        with _STATE_LOCK:
            if item_id not in _ITEMS:
                raise HTTPException(status_code=404, detail="图片已被移除")
            it = _ITEMS[item_id]
            it["blocks"] = res["blocks"]
            it["width"] = res["width"]
            it["height"] = res["height"]
            it["used_engine"] = res["used_engine"]
            it["translated_path"] = res["translated_path"]
            it["elapsed_ms"] = res["elapsed_ms"]
            it["render_version"] = int(time.time() * 1000)
            it["status"] = "done"
            it["error"] = ""
            return {"item": _item_public_view(it)}
    except HTTPException:
        raise
    except Exception as exc:
        with _STATE_LOCK:
            if item_id in _ITEMS:
                _ITEMS[item_id]["status"] = "error"
                _ITEMS[item_id]["error"] = str(exc)
        return JSONResponse(
            status_code=500,
            content={"detail": str(exc), "item": _item_public_view(_ITEMS[item_id]) if item_id in _ITEMS else None},
        )


@app.post("/api/items/{item_id}/ocr")
async def ocr_item_only_api(item_id: str) -> Dict[str, Any]:
    """Stage 1 only: run local OCR without translating yet (for multi-page context translation)."""
    with _STATE_LOCK:
        item = _ITEMS.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="图片不存在")
        settings = _SETTINGS
        item["status"] = "processing"
        item["error"] = ""
        orig_path = item["original_path"]

    def _run() -> Dict[str, Any]:
        t0 = time.perf_counter()
        blocks, (w, h), detected_lang = run_ocr(
            orig_path,
            merge_lines=settings.merge_lines,
            skip_chinese=settings.skip_chinese,
            min_confidence=settings.min_confidence,
            source_lang=settings.source_lang,
            ocr_quality=settings.ocr_quality,
        )
        return {
            "blocks": blocks,
            "width": w,
            "height": h,
            "detected_lang": detected_lang,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }

    try:
        res = await asyncio.to_thread(_run)
        with _STATE_LOCK:
            if item_id not in _ITEMS:
                raise HTTPException(status_code=404, detail="图片已被移除")
            it = _ITEMS[item_id]
            it["blocks"] = res["blocks"]
            it["width"] = res["width"]
            it["height"] = res["height"]
            it["detected_lang"] = res["detected_lang"]
            it["elapsed_ms"] = res["elapsed_ms"]
            it["status"] = "ocr_done"
            it["error"] = ""
            return {"item": _item_public_view(it)}
    except HTTPException:
        raise
    except Exception as exc:
        with _STATE_LOCK:
            if item_id in _ITEMS:
                _ITEMS[item_id]["status"] = "error"
                _ITEMS[item_id]["error"] = str(exc)
        return JSONResponse(status_code=500, content={"detail": str(exc)})


def _collect_global_entries(items: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], Dict[int, tuple[str, int]]]:
    """Assign deterministic global sequential IDs (gid = 1..N) across ordered pages."""
    entries: List[Dict[str, Any]] = []
    gid_map: Dict[int, tuple[str, int]] = {}
    gid = 1
    for page_idx, it in enumerate(items, start=1):
        page_label = f"P{page_idx} ({it['rel_path']})"
        for b_idx, block in enumerate(it.get("blocks", [])):
            if block.get("skip") or not str(block.get("text") or "").strip():
                continue
            entries.append({
                "gid": gid,
                "page": page_label,
                "item_id": it["id"],
                "block_idx": b_idx,
                "text": str(block["text"]).strip(),
            })
            gid_map[gid] = (it["id"], b_idx)
            gid += 1
    return entries, gid_map


def _parse_pasted_script(raw_text: str) -> Dict[int, str]:
    """Parse pasted translations in [#1] text, 1. text, or JSON format into {gid: zh}."""
    mapping: Dict[int, str] = {}
    cleaned = raw_text.strip()
    if not cleaned:
        return mapping

    # Try JSON first (e.g. {"translations": [{"gid": 1, "zh": "..."}]})
    try:
        from backend.translator import _extract_json_payload

        parsed = _extract_json_payload(cleaned)
        rows = parsed.get("translations", []) if isinstance(parsed, dict) else parsed
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and ("gid" in row or "id" in row):
                    g = int(row.get("gid", row.get("id")))
                    zh = str(row.get("zh") or row.get("translated") or row.get("text") or "").strip()
                    if zh:
                        mapping[g] = zh
            if mapping:
                return mapping
    except Exception:
        pass

    # Parse line-based formats: "[#12] 译文", "#12 译文", "[12] 译文", "12. 译文", "12: 译文"
    line_re = re.compile(r"^\s*(?:\[#?(\d+)\]|#(\d+)|(\d+)[.)：:\t])\s*(.+?)\s*$")
    for line in cleaned.splitlines():
        m = line_re.match(line)
        if m:
            gid_str = m.group(1) or m.group(2) or m.group(3)
            zh = m.group(4).strip()
            if gid_str and zh:
                mapping[int(gid_str)] = zh
    return mapping


@app.post("/api/batch-script")
def build_batch_script_api(req: BatchContextRequest) -> Dict[str, Any]:
    """Build a numbered multi-page dialogue script + ready-to-paste prompt for external AI web chats."""
    with _STATE_LOCK:
        target_ids = req.item_ids if req.item_ids else list(_ITEM_ORDER)
        items = [_ITEMS[iid] for iid in target_ids if iid in _ITEMS]
        target_lang = _SETTINGS.target_lang

    entries, _ = _collect_global_entries(items)
    if not entries:
        raise HTTPException(status_code=400, detail="请先对图片提取文字（OCR），暂无可导出的对话文本")

    target_label = "繁体中文" if target_lang == "zh-TW" else "简体中文"
    script_lines: List[str] = []
    last_page = ""
    for e in entries:
        if e["page"] != last_page:
            if script_lines:
                script_lines.append("")
            script_lines.append(f"=== {e['page']} ===")
            last_page = e["page"]
        script_lines.append(f"[#{e['gid']}] {e['text']}")

    script_body = "\n".join(script_lines)
    prompt_header = (
        f"你是一位专业的漫画/图片汉化翻译专家。以下是按页码顺序提取的多张图片连续对话，请结合全篇上下文语境翻译成自然、地道的{target_label}口语：\n"
        "1. 统一全篇人物姓名、称呼和专有名词；\n"
        "2. 结合前后页剧情准确表达语气，杜绝生硬机翻腔（例如口语感叹词、拟声词要翻自然）；\n"
        "3. 严格保留每行开头的 `[#编号]` 标记，一行对应一条译文，不要合并或遗漏编号，不要输出多余解释。\n\n"
    )
    return {
        "total_lines": len(entries),
        "page_count": len(items),
        "script_text": script_body,
        "prompt_with_script": prompt_header + script_body,
    }


@app.post("/api/batch-context-translate")
async def batch_context_translate_api(req: BatchContextRequest) -> Dict[str, Any]:
    """Translate ALL pages' extracted dialogues together with cross-page context, then render all images."""
    with _STATE_LOCK:
        target_ids = req.item_ids if req.item_ids else list(_ITEM_ORDER)
        items_snapshot = [dict(_ITEMS[iid]) for iid in target_ids if iid in _ITEMS]
        settings = _SETTINGS

    if not items_snapshot:
        raise HTTPException(status_code=400, detail="队列中没有可翻译的图片")

    def _process_all() -> Dict[str, Any]:
        t0 = time.perf_counter()
        # Ensure every item has OCR blocks
        detected_langs: List[str] = []
        for it in items_snapshot:
            if not it.get("blocks"):
                blocks, (w, h), dlang = run_ocr(
                    it["original_path"],
                    merge_lines=settings.merge_lines,
                    skip_chinese=settings.skip_chinese,
                    min_confidence=settings.min_confidence,
                    source_lang=settings.source_lang,
                    ocr_quality=settings.ocr_quality,
                )
                it["blocks"] = blocks
                it["width"] = w
                it["height"] = h
                it["detected_lang"] = dlang
            if it.get("detected_lang"):
                detected_langs.append(it["detected_lang"])

        # If any page detected Japanese, treat whole comic batch as Japanese!
        batch_lang = "ja" if "ja" in detected_langs else (detected_langs[0] if detected_langs else "auto")

        entries, gid_map = _collect_global_entries(items_snapshot)
        gid_to_zh, used_engine, glossary = translate_context_entries(
            entries=entries,
            settings=settings,
            detected_lang=batch_lang,
        )

        # Write translations back into each item's blocks
        by_id = {it["id"]: it for it in items_snapshot}
        for gid, (iid, b_idx) in gid_map.items():
            if gid in gid_to_zh:
                by_id[iid]["blocks"][b_idx]["translated"] = gid_to_zh[gid]

        # Render all images
        for it in items_snapshot:
            rendered = render_translated_image(
                image_path=it["original_path"],
                blocks=it["blocks"],
                render_mode=settings.render_mode,
                font_id=settings.font_id,
                font_scale=settings.font_scale,
            )
            out_path = RENDER_DIR / f"{it['id']}_zh.png"
            rendered.save(str(out_path), format="PNG")
            it["translated_path"] = str(out_path)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "items_snapshot": items_snapshot,
            "total_blocks": len(entries),
            "used_engine": used_engine,
            "glossary": glossary,
            "elapsed_ms": elapsed_ms,
        }

    try:
        res = await asyncio.to_thread(_process_all)
        now_ver = int(time.time() * 1000)
        updated_views: List[Dict[str, Any]] = []
        with _STATE_LOCK:
            per_ms = max(1, res["elapsed_ms"] // max(1, len(res["items_snapshot"])))
            for snap in res["items_snapshot"]:
                iid = snap["id"]
                if iid not in _ITEMS:
                    continue
                it = _ITEMS[iid]
                it["blocks"] = snap["blocks"]
                it["width"] = snap["width"]
                it["height"] = snap["height"]
                it["detected_lang"] = snap.get("detected_lang", "")
                it["translated_path"] = snap["translated_path"]
                it["used_engine"] = res["used_engine"]
                it["elapsed_ms"] = per_ms
                it["render_version"] = now_ver
                it["status"] = "done"
                it["error"] = ""
                updated_views.append(_item_public_view(it))

        return {
            "items": updated_views,
            "total_blocks": res["total_blocks"],
            "used_engine": res["used_engine"],
            "glossary": res["glossary"],
            "elapsed_ms": res["elapsed_ms"],
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/batch-apply-script")
async def batch_apply_script_api(req: BatchApplyScriptRequest) -> Dict[str, Any]:
    """Apply user-pasted translated script ([#1] zh ...) back to all pages and batch-render images."""
    gid_to_zh = _parse_pasted_script(req.script_text)
    if not gid_to_zh:
        raise HTTPException(
            status_code=400,
            detail="未能解析出译文，请确保每行保留 [#1] 译文 格式或 JSON 格式",
        )

    with _STATE_LOCK:
        target_ids = req.item_ids if req.item_ids else list(_ITEM_ORDER)
        items_snapshot = [dict(_ITEMS[iid]) for iid in target_ids if iid in _ITEMS]
        settings = _SETTINGS

    _, gid_map = _collect_global_entries(items_snapshot)
    if not gid_map:
        raise HTTPException(status_code=400, detail="请先提取图片文字后再回填译文")

    by_id = {it["id"]: it for it in items_snapshot}
    applied_blocks = 0
    touched_ids: set[str] = set()
    for gid, (iid, b_idx) in gid_map.items():
        if gid in gid_to_zh:
            by_id[iid]["blocks"][b_idx]["translated"] = gid_to_zh[gid]
            applied_blocks += 1
            touched_ids.add(iid)

    if applied_blocks == 0:
        raise HTTPException(status_code=400, detail="粘贴的编号与当前队列剧本不匹配，请检查 [#编号]")

    def _render_all() -> None:
        for it in items_snapshot:
            if it["id"] not in touched_ids:
                continue
            rendered = render_translated_image(
                image_path=it["original_path"],
                blocks=it["blocks"],
                render_mode=settings.render_mode,
                font_id=settings.font_id,
                font_scale=settings.font_scale,
            )
            out_path = RENDER_DIR / f"{it['id']}_zh.png"
            rendered.save(str(out_path), format="PNG")
            it["translated_path"] = str(out_path)

    await asyncio.to_thread(_render_all)

    now_ver = int(time.time() * 1000)
    updated_views: List[Dict[str, Any]] = []
    with _STATE_LOCK:
        for snap in items_snapshot:
            iid = snap["id"]
            if iid not in _ITEMS or iid not in touched_ids:
                continue
            it = _ITEMS[iid]
            it["blocks"] = snap["blocks"]
            it["translated_path"] = snap["translated_path"]
            it["used_engine"] = "外部剧本回填"
            it["render_version"] = now_ver
            it["status"] = "done"
            it["error"] = ""
            updated_views.append(_item_public_view(it))

    return {
        "applied_blocks": applied_blocks,
        "total_blocks": len(gid_map),
        "updated_pages": len(updated_views),
        "items": updated_views,
    }


@app.post("/api/items/{item_id}/rerender")
async def rerender_item_api(item_id: str, req: RerenderRequest) -> Dict[str, Any]:
    with _STATE_LOCK:
        item = _ITEMS.get(item_id)
        if not item:
            raise HTTPException(status_code=404, detail="图片不存在")
        settings = _SETTINGS
        orig_path = item["original_path"]

    render_mode = req.render_mode or settings.render_mode
    font_id = req.font_id or settings.font_id
    font_scale = req.font_scale if req.font_scale is not None else settings.font_scale

    def _rerender() -> str:
        rendered = render_translated_image(
            image_path=orig_path,
            blocks=req.blocks,
            render_mode=render_mode,
            font_id=font_id,
            font_scale=font_scale,
        )
        out_path = RENDER_DIR / f"{item_id}_zh.png"
        rendered.save(str(out_path), format="PNG")
        return str(out_path)

    out_path = await asyncio.to_thread(_rerender)
    with _STATE_LOCK:
        it = _ITEMS[item_id]
        it["blocks"] = req.blocks
        it["translated_path"] = out_path
        it["render_version"] = int(time.time() * 1000)
        it["status"] = "done"
        return {"item": _item_public_view(it)}


def _build_text_summaries(items: List[Dict[str, Any]]) -> tuple[str, str]:
    md_lines = ["# 图片翻译汇总（中英对照）", ""]
    zh_lines = []
    for it in items:
        md_lines.append(f"## {it['rel_path']}")
        md_lines.append("")
        zh_lines.append(f"===== {it['rel_path']} =====")
        blocks = [b for b in it.get("blocks", []) if b.get("text") or b.get("translated")]
        if not blocks:
            md_lines.append("_（未检测到文本）_")
            zh_lines.append("（未检测到文本）")
        else:
            for idx, b in enumerate(blocks, start=1):
                orig = str(b.get("text", "")).replace("\n", " ")
                zh = str(b.get("translated", "")).replace("\n", " ")
                md_lines.append(f"{idx}. **译文**：{zh}  ")
                md_lines.append(f"   原文：`{orig}`")
                zh_lines.append(zh)
        md_lines.append("")
        zh_lines.append("")
    return "\n".join(md_lines), "\n".join(zh_lines)


def _safe_folder_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip().strip(".")
    return cleaned or "translated"


def _resolve_export_layout(done_items: List[Dict[str, Any]]) -> tuple[str, bool]:
    """
    Determine a clean dedicated export folder name and whether to strip a single redundant top-level folder prefix.
    - Single source folder (e.g. all items under 'Vol01/...'): export folder = 'Vol01_中文译图', strip 'Vol01/' prefix.
    - Multiple source folders (e.g. 'Vol01/...' and 'Vol02/...'): export folder = '图译结果_YYYYMMDD_HHMMSS', keep subfolders.
    - Loose images: export folder = '图译结果_YYYYMMDD_HHMMSS', keep filenames.
    """
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    top_dirs: set[str] = set()
    all_have_dir = True
    for it in done_items:
        rel = str(it.get("rel_path", "")).replace("\\", "/").strip("/")
        if "/" in rel:
            top_dirs.add(rel.split("/", 1)[0])
        else:
            all_have_dir = False

    if all_have_dir and len(top_dirs) == 1:
        single_name = _safe_folder_name(next(iter(top_dirs)))
        return f"{single_name}_中文译图", True

    return f"图译结果_{timestamp}", False


def _unique_arcname(rel_path: str, seen: set[str], strip_top_dir: bool = False) -> str:
    rel = str(rel_path).replace("\\", "/").strip("/")
    if strip_top_dir and "/" in rel:
        rel = rel.split("/", 1)[1]
    p = Path(rel)
    stem = p.stem
    parent = str(p.parent).replace("\\", "/") if str(p.parent) != "." else ""
    base = f"{parent}/{stem}_zh.png" if parent else f"{stem}_zh.png"
    candidate = base
    counter = 2
    while candidate.lower() in seen:
        candidate = f"{parent}/{stem}_zh_{counter}.png" if parent else f"{stem}_zh_{counter}.png"
        counter += 1
    seen.add(candidate.lower())
    return candidate


@app.post("/api/export-zip")
def export_zip_api(req: ExportRequest) -> StreamingResponse:
    with _STATE_LOCK:
        if req.item_ids:
            selected = [_ITEMS[iid] for iid in req.item_ids if iid in _ITEMS]
        else:
            selected = [_ITEMS[iid] for iid in _ITEM_ORDER if iid in _ITEMS]
        done_items = [
            it for it in selected
            if it.get("translated_path") and os.path.isfile(it["translated_path"])
        ]

    if not done_items:
        raise HTTPException(status_code=400, detail="暂无已翻译完成的图片可供导出")

    root_folder, strip_top = _resolve_export_layout(done_items)
    buf = io.BytesIO()
    seen_names: set[str] = set()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for it in done_items:
            arcname = _unique_arcname(it["rel_path"], seen_names, strip_top_dir=strip_top)
            zf.write(it["translated_path"], arcname=f"{root_folder}/{arcname}")
        if req.include_text:
            md_text, zh_text = _build_text_summaries(done_items)
            zf.writestr(f"{root_folder}/translations_bilingual.md", md_text.encode("utf-8"))
            zf.writestr(f"{root_folder}/translations_zh.txt", zh_text.encode("utf-8"))

    buf.seek(0)
    filename = f"translated_images_{time.strftime('%Y%m%d_%H%M%S')}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/save-to-folder")
async def save_to_folder_api(req: SaveToFolderRequest) -> Dict[str, Any]:
    with _STATE_LOCK:
        if req.item_ids:
            selected = [_ITEMS[iid] for iid in req.item_ids if iid in _ITEMS]
        else:
            selected = [_ITEMS[iid] for iid in _ITEM_ORDER if iid in _ITEMS]
        done_items = [
            it for it in selected
            if it.get("translated_path") and os.path.isfile(it["translated_path"])
        ]

    if not done_items:
        raise HTTPException(status_code=400, detail="暂无已翻译完成的图片可供保存")

    folder_name, strip_top = _resolve_export_layout(done_items)
    out_dir_str = req.output_folder.strip().strip('"').strip("'")
    if not out_dir_str:
        # Default parent directory: parent of first source folder or project exports directory
        first_folder = next((it.get("source_folder") for it in done_items if it.get("source_folder")), "")
        parent_dir = Path(first_folder).parent if first_folder else (BASE_DIR / "exports")
    else:
        parent_dir = Path(out_dir_str)

    # Always create a dedicated subfolder inside the chosen directory (avoid overwriting existing folders)
    out_dir = parent_dir / folder_name
    if out_dir.exists():
        out_dir = parent_dir / f"{folder_name}_{time.strftime('%Y%m%d_%H%M%S')}"

    def _write_files() -> int:
        out_dir.mkdir(parents=True, exist_ok=True)
        seen: set[str] = set()
        count = 0
        for it in done_items:
            arc = _unique_arcname(it["rel_path"], seen, strip_top_dir=strip_top)
            target = out_dir / arc
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(it["translated_path"], target)
            count += 1
        md_text, zh_text = _build_text_summaries(done_items)
        (out_dir / "translations_bilingual.md").write_text(md_text, encoding="utf-8")
        (out_dir / "translations_zh.txt").write_text(zh_text, encoding="utf-8")
        if req.open_folder and os.name == "nt":
            try:
                os.startfile(str(out_dir))
            except Exception:
                pass
        return count

    saved_count = await asyncio.to_thread(_write_files)
    return {
        "saved": saved_count,
        "folder_name": out_dir.name,
        "output_folder": str(out_dir),
    }


# Mount static frontend assets
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    _cancel_deferred_cleanup()
    return FileResponse(str(STATIC_DIR / "index.html"))


def _open_browser_later(url: str) -> None:
    time.sleep(1.2)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _find_available_port(host: str, preferred_port: int) -> int:
    import socket

    for port in range(preferred_port, preferred_port + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) != 0:
                return port
    return preferred_port


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="图译 · 本地图片翻译 Web 应用")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    parser.add_argument("--port", type=int, default=18765, help="监听端口")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    args = parser.parse_args()

    actual_port = _find_available_port(args.host, args.port)
    url = f"http://{args.host}:{actual_port}"
    print(f"\n  图译 (Image Translator) 已启动：{url}\n")
    if not args.no_browser:
        threading.Thread(target=_open_browser_later, args=(url,), daemon=True).start()

    uvicorn.run(app, host=args.host, port=actual_port, log_level="info")
