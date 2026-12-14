"""Configuration management and system font discovery."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"

SUPPORTED_IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
}

FONT_CANDIDATES = [
    ("msyh", "微软雅黑 (推荐)", [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
    ]),
    ("msyhbd", "微软雅黑 粗体", [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyhbd.ttf",
    ]),
    ("notosans", "思源黑体 (Noto Sans SC)", [
        r"C:\Windows\Fonts\Noto Sans SC (TrueType).otf",
        r"C:\Windows\Fonts\NotoSansSC-VF.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]),
    ("simhei", "黑体 (SimHei)", [
        r"C:\Windows\Fonts\simhei.ttf",
    ]),
    ("simsun", "宋体 (SimSun)", [
        r"C:\Windows\Fonts\simsun.ttc",
    ]),
    ("kaiti", "楷体 (STKaiti)", [
        r"C:\Windows\Fonts\STKAITI.TTF",
        r"C:\Windows\Fonts\simkai.ttf",
    ]),
]


@dataclass
class AppSettings:
    source_lang: str = "auto"
    target_lang: str = "zh-CN"
    engine: str = "auto"  # auto | bing | google | mymemory | llm_text | llm_vision
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    render_mode: str = "smart"  # smart | solid | overlay
    font_id: str = "auto"
    font_scale: float = 1.0
    merge_lines: bool = True
    skip_chinese: bool = False
    min_confidence: float = 0.25
    ocr_quality: str = "balanced"  # balanced (PP-OCRv6 small, recommended) | medium (PP-OCRv6 medium)

    def to_public_dict(self) -> Dict:
        data = asdict(self)
        data["has_llm_api_key"] = bool(self.llm_api_key.strip())
        # Mask key in public responses unless user overwrites it
        if self.llm_api_key.strip():
            key = self.llm_api_key.strip()
            if len(key) > 8:
                data["llm_api_key_masked"] = f"{key[:4]}...{key[-4:]}"
            else:
                data["llm_api_key_masked"] = "****"
        else:
            data["llm_api_key_masked"] = ""
        data.pop("llm_api_key", None)
        return data


def discover_fonts() -> List[Dict[str, str]]:
    """Return available Chinese fonts on the host machine."""
    found: List[Dict[str, str]] = []
    for font_id, label, paths in FONT_CANDIDATES:
        for p in paths:
            if os.path.isfile(p):
                found.append({"id": font_id, "label": label, "path": p})
                break
    return found


def resolve_font_path(font_id: str = "auto") -> Optional[str]:
    """Resolve a font ID to an existing font file path."""
    available = discover_fonts()
    if font_id and font_id != "auto":
        for item in available:
            if item["id"] == font_id:
                return item["path"]
    if available:
        return available[0]["path"]
    return None


def load_settings() -> AppSettings:
    """Load settings from config.json if it exists."""
    defaults = AppSettings()
    if not CONFIG_PATH.is_file():
        return defaults
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        valid_fields = set(asdict(defaults).keys())
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return AppSettings(**filtered)
    except Exception:
        return defaults


def save_settings(settings: AppSettings) -> None:
    """Persist settings to config.json."""
    CONFIG_PATH.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def update_settings(current: AppSettings, patch: Dict) -> AppSettings:
    """Apply partial updates to settings and persist."""
    data = asdict(current)
    for key, value in patch.items():
        if key not in data:
            continue
        if key == "llm_api_key":
            # Keep existing key if frontend sends None; allow empty string only if explicitly cleared
            if value is None:
                continue
            data[key] = str(value).strip()
        elif key == "font_scale":
            try:
                data[key] = max(0.6, min(1.6, float(value)))
            except (TypeError, ValueError):
                pass
        elif key == "min_confidence":
            try:
                data[key] = max(0.0, min(0.95, float(value)))
            except (TypeError, ValueError):
                pass
        elif key in ("merge_lines", "skip_chinese"):
            data[key] = bool(value)
        else:
            if value is not None:
                data[key] = str(value).strip()
    updated = AppSettings(**data)
    save_settings(updated)
    return updated
