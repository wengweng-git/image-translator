"""Multi-engine translation module: Free Bing/Edge, Google, MyMemory + OpenAI-compatible LLM (Text & Vision)."""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import io
import json
import re
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import httpx
from PIL import Image, ImageOps

from backend.config import AppSettings

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36 Edg/128.0.0.0"
)

_EDGE_TOKEN_LOCK = threading.Lock()
_EDGE_TOKEN_CACHE: Dict[str, Any] = {"token": "", "expires_at": 0.0}

_RE_KANA = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_RE_HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
_RE_CYRILLIC = re.compile(r"[\u0400-\u04ff]")


def _make_httpx_client(use_direct: bool = False) -> httpx.Client:
    """Create an httpx.Client that fixes the Windows Python https://localhost proxy scheme bug."""
    if use_direct:
        return httpx.Client(follow_redirects=True, trust_env=False)

    proxies = urllib.request.getproxies()
    raw_proxy = proxies.get("https") or proxies.get("http") or proxies.get("all") or ""
    if raw_proxy:
        # Windows registry ProxyServer is an HTTP proxy even for HTTPS traffic,
        # but Python's getproxies() labels it "https://127.0.0.1:port", causing TLS-in-TLS EOF.
        fixed_proxy = re.sub(
            r"^https://(127\.0\.0\.1|localhost)(:\d+)?",
            r"http://\1\2",
            raw_proxy,
            flags=re.I,
        )
        if fixed_proxy != raw_proxy:
            return httpx.Client(follow_redirects=True, proxy=fixed_proxy, trust_env=False)
    return httpx.Client(follow_redirects=True)


def _has_system_proxy() -> bool:
    proxies = urllib.request.getproxies()
    return bool(proxies.get("https") or proxies.get("http") or proxies.get("all"))


def _with_retry(fn, retries: int = 3, base_delay: float = 1.2):
    """Run a network callable with exponential backoff on 429 / 5xx / transient errors."""
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            return fn()
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            code = exc.response.status_code
            if code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
        except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, httpx.ProxyError) as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_exc:
        raise last_exc


def _map_lang_bing(lang: str) -> str:
    mapping = {
        "auto": "",
        "zh-CN": "zh-Hans",
        "zh-TW": "zh-Hant",
        "en": "en",
        "ja": "ja",
        "ko": "ko",
        "fr": "fr",
        "de": "de",
        "es": "es",
        "ru": "ru",
        "pt": "pt",
        "it": "it",
        "ar": "ar",
        "th": "th",
        "vi": "vi",
    }
    return mapping.get(lang, lang)


def _map_lang_google(lang: str) -> str:
    mapping = {
        "auto": "auto",
        "zh-CN": "zh-CN",
        "zh-TW": "zh-TW",
        "en": "en",
        "ja": "ja",
        "ko": "ko",
        "fr": "fr",
        "de": "de",
        "es": "es",
        "ru": "ru",
        "pt": "pt",
        "it": "it",
        "ar": "ar",
        "th": "th",
        "vi": "vi",
    }
    return mapping.get(lang, lang)


def _guess_source_lang_for_mymemory(text: str, source_lang: str) -> str:
    if source_lang and source_lang != "auto":
        return source_lang
    if _RE_KANA.search(text):
        return "ja"
    if _RE_HANGUL.search(text):
        return "ko"
    if _RE_CYRILLIC.search(text):
        return "ru"
    return "en"


def _get_edge_token(client: httpx.Client) -> str:
    """Fetch and cache the free Microsoft Edge translation JWT token."""
    now = time.time()
    with _EDGE_TOKEN_LOCK:
        if _EDGE_TOKEN_CACHE["token"] and now < _EDGE_TOKEN_CACHE["expires_at"]:
            return _EDGE_TOKEN_CACHE["token"]

    resp = client.get(
        "https://edge.microsoft.com/translate/auth",
        headers={"User-Agent": _USER_AGENT},
        timeout=12.0,
    )
    resp.raise_for_status()
    token = resp.text.strip()
    if not token:
        raise RuntimeError("Empty token from Edge Translator auth endpoint")

    with _EDGE_TOKEN_LOCK:
        _EDGE_TOKEN_CACHE["token"] = token
        _EDGE_TOKEN_CACHE["expires_at"] = time.time() + 450.0  # ~7.5 min
    return token


def translate_bing_edge(
    texts: List[str],
    source_lang: str = "auto",
    target_lang: str = "zh-CN",
) -> List[str]:
    """Batch-translate strings using the free Microsoft Edge Translator endpoint."""
    if not texts:
        return []

    to_lang = _map_lang_bing(target_lang) or "zh-Hans"
    from_lang = _map_lang_bing(source_lang)

    results: List[str] = []
    with _make_httpx_client() as client:
        token = _get_edge_token(client)
        # Process in chunks to respect API limits (<= 40 items or <= 7000 chars)
        batch: List[str] = []
        batch_chars = 0

        def _flush(items: List[str]) -> List[str]:
            nonlocal token
            params: Dict[str, str] = {"to": to_lang, "api-version": "3.0"}
            if from_lang:
                params["from"] = from_lang
            body = [{"Text": t} for t in items]
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": _USER_AGENT,
            }
            resp = client.post(
                "https://api-edge.cognitive.microsofttranslator.com/translate",
                params=params,
                headers=headers,
                json=body,
                timeout=20.0,
            )
            if resp.status_code == 401:
                with _EDGE_TOKEN_LOCK:
                    _EDGE_TOKEN_CACHE["expires_at"] = 0.0
                token = _get_edge_token(client)
                headers["Authorization"] = f"Bearer {token}"
                resp = client.post(
                    "https://api-edge.cognitive.microsofttranslator.com/translate",
                    params=params,
                    headers=headers,
                    json=body,
                    timeout=20.0,
                )
            resp.raise_for_status()
            payload = resp.json()
            out: List[str] = []
            for entry, orig in zip(payload, items):
                translations = entry.get("translations") or []
                if translations and translations[0].get("text"):
                    out.append(translations[0]["text"].strip())
                else:
                    out.append(orig)
            return out

        for txt in texts:
            if batch and (len(batch) >= 35 or batch_chars + len(txt) > 6000):
                results.extend(_flush(batch))
                batch = []
                batch_chars = 0
            batch.append(txt)
            batch_chars += len(txt)
        if batch:
            results.extend(_flush(batch))

    return results


def _google_translate_gtx(
    client: httpx.Client,
    text: str,
    sl: str,
    tl: str,
) -> str:
    resp = client.post(
        "https://translate.googleapis.com/translate_a/single",
        params={
            "client": "gtx",
            "sl": sl,
            "tl": tl,
            "dt": "t",
        },
        data={"q": text},
        headers={"User-Agent": _USER_AGENT},
        timeout=18.0,
    )
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list) and data and isinstance(data[0], list):
        parts = [seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0]]
        return "".join(parts).strip() or text
    return text


def _google_translate_clients5(
    client: httpx.Client,
    text: str,
    sl: str,
    tl: str,
) -> str:
    resp = client.post(
        "https://clients5.google.com/translate_a/t",
        params={"client": "dict-chrome-ex", "sl": sl, "tl": tl},
        data={"q": text},
        headers={"User-Agent": _USER_AGENT},
        timeout=18.0,
    )
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, str):
            return first.strip() or text
        if isinstance(first, list) and first and isinstance(first[0], str):
            return first[0].strip() or text
    return text


def _translate_google_chunk(
    client: httpx.Client,
    chunk: List[str],
    sl: str,
    tl: str,
) -> List[str]:
    """Translate a batch of strings in ONE HTTP request via newline-joined POST, with safe fallback."""
    cleaned = [re.sub(r"\s*\r?\n\s*", " ", t).strip() for t in chunk]
    joined = "\n".join(cleaned)

    def _call_batch() -> str:
        try:
            return _google_translate_gtx(client, joined, sl, tl)
        except Exception:
            return _google_translate_clients5(client, joined, sl, tl)

    translated_joined = _with_retry(_call_batch, retries=3, base_delay=1.2)
    parts = [p.strip() for p in translated_joined.split("\n")]
    if len(parts) == len(chunk):
        return [p or orig for p, orig in zip(parts, chunk)]

    # If line count ever drifted, split recursively to preserve exact 1-to-1 alignment
    if len(chunk) > 1:
        mid = len(chunk) // 2
        left = _translate_google_chunk(client, chunk[:mid], sl, tl)
        right = _translate_google_chunk(client, chunk[mid:], sl, tl)
        return left + right

    return [translated_joined.strip() or chunk[0]]


def translate_google_free(
    texts: List[str],
    source_lang: str = "auto",
    target_lang: str = "zh-CN",
) -> List[str]:
    """Batch-translate strings using Google Translate POST endpoints (1 request per page, with proxy/direct fallback)."""
    if not texts:
        return []
    sl = _map_lang_google(source_lang) or "auto"
    tl = _map_lang_google(target_lang) or "zh-CN"

    # Pack into chunks of <= 25 items and <= 2400 chars (typically 1 single request per manga page!)
    chunks: List[List[str]] = []
    cur: List[str] = []
    cur_chars = 0
    for txt in texts:
        if cur and (len(cur) >= 25 or cur_chars + len(txt) > 2400):
            chunks.append(cur)
            cur = []
            cur_chars = 0
        cur.append(txt)
        cur_chars += len(txt)
    if cur:
        chunks.append(cur)

    def _run_all(use_direct: bool) -> List[str]:
        out: List[str] = []
        with _make_httpx_client(use_direct=use_direct) as client:
            for idx, ch in enumerate(chunks):
                if idx > 0:
                    time.sleep(0.25)
                out.extend(_translate_google_chunk(client, ch, sl, tl))
        return out

    try:
        return _run_all(use_direct=False)
    except Exception:
        # If system proxy dropped/failed, automatically retry direct connection
        if _has_system_proxy():
            return _run_all(use_direct=True)
        raise


def translate_mymemory_free(
    texts: List[str],
    source_lang: str = "auto",
    target_lang: str = "zh-CN",
) -> List[str]:
    """Translate strings using the free MyMemory API (fallback)."""
    if not texts:
        return []
    tl = "zh-TW" if target_lang == "zh-TW" else "zh-CN"
    results: List[str] = []
    with _make_httpx_client() as client:
        for txt in texts:
            sl = _guess_source_lang_for_mymemory(txt, source_lang)
            resp = client.get(
                "https://api.mymemory.translated.net/get",
                params={"q": txt[:500], "langpair": f"{sl}|{tl}"},
                headers={"User-Agent": _USER_AGENT},
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json()
            translated = (data.get("responseData") or {}).get("translatedText") or ""
            # Guard against quota/error messages returned as text
            if translated and "MYMEMORY WARNING" not in translated.upper():
                results.append(translated.strip())
            else:
                results.append(txt)
    return results


def _extract_json_payload(content: str) -> Any:
    """Robustly parse JSON from an LLM response (handles markdown code fences)."""
    cleaned = content.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Try finding outermost object or array
        start_obj = cleaned.find("{")
        end_obj = cleaned.rfind("}")
        start_arr = cleaned.find("[")
        end_arr = cleaned.rfind("]")
        candidates = []
        if start_obj != -1 and end_obj > start_obj:
            candidates.append(cleaned[start_obj : end_obj + 1])
        if start_arr != -1 and end_arr > start_arr:
            candidates.append(cleaned[start_arr : end_arr + 1])
        for cand in sorted(candidates, key=len, reverse=True):
            try:
                return json.loads(cand)
            except json.JSONDecodeError:
                continue
        raise


def _is_anthropic_native(base_url: str) -> bool:
    return "anthropic.com" in base_url.lower()


def _call_chat_llm(
    settings: AppSettings,
    system_prompt: str,
    user_text: str,
    image_b64: Optional[str] = None,
    timeout: float = 60.0,
) -> str:
    """Unified chat/vision caller supporting OpenAI-compatible APIs (GPT/Gemini/DeepSeek/Qwen/Ollama) AND native Anthropic Claude API."""
    base_url = settings.llm_base_url.rstrip("/")
    if not base_url:
        raise ValueError("请先在设置中填写大模型 API Base URL")
    api_key = settings.llm_api_key.strip()
    if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
        raise ValueError("请先在设置中填写大模型 API Key")

    model = settings.llm_model or "gpt-4o-mini"

    if _is_anthropic_native(base_url):
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        if image_b64:
            user_content: Any = [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": image_b64,
                    },
                },
                {"type": "text", "text": user_text},
            ]
        else:
            user_content = user_text

        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": 4096,
            "temperature": 0.1 if image_b64 else 0.2,
            "messages": [{"role": "user", "content": user_content}],
        }
        if system_prompt:
            payload["system"] = system_prompt

        endpoint = base_url if base_url.endswith("/messages") else f"{base_url}/messages"
        with _make_httpx_client() as client:
            resp = client.post(endpoint, headers=headers, json=payload, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()

        blocks = data.get("content") or []
        return "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")

    # OpenAI-compatible Chat Completions (OpenAI GPT, Google Gemini OpenAI endpoint, DeepSeek, Qwen, SiliconFlow, Ollama, relays)
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    messages: List[Dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    if image_b64:
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                ],
            }
        )
    else:
        messages.append({"role": "user", "content": user_text})

    payload = {
        "model": model,
        "temperature": 0.1 if image_b64 else 0.2,
        "messages": messages,
    }
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    with _make_httpx_client() as client:
        resp = client.post(endpoint, headers=headers, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()

    return data["choices"][0]["message"]["content"]


def translate_llm_text(
    texts: List[str],
    settings: AppSettings,
) -> List[str]:
    """Translate a list of OCR strings using GPT / Claude / Gemini / OpenAI-compatible LLM."""
    if not texts:
        return []

    target_label = "繁体中文" if settings.target_lang == "zh-TW" else "简体中文"
    items = [{"id": idx, "text": txt} for idx, txt in enumerate(texts)]

    system_prompt = (
        f"你是一位专业的图片/漫画文本翻译专家。请将输入 JSON 数组中的每条图片 OCR 文本准确、自然、简洁地翻译成{target_label}。\n"
        "要求：\n"
        "1. 译文需符合中文口语/书面语习惯，长度尽量精炼以适合排版回原图。\n"
        "2. 保留必要的专有名词、数字、代码、型号。\n"
        "3. 严格只返回 JSON 对象，格式为：{\"translations\": [{\"id\": 0, \"zh\": \"译文\"}, ...]}，不要输出任何额外说明。"
    )

    content = _call_chat_llm(
        settings=settings,
        system_prompt=system_prompt,
        user_text=json.dumps(items, ensure_ascii=False),
        timeout=60.0,
    )
    parsed = _extract_json_payload(content)

    mapping: Dict[int, str] = {}
    entries = parsed.get("translations", []) if isinstance(parsed, dict) else parsed
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict) and "id" in entry:
                zh = entry.get("zh") or entry.get("translated") or entry.get("text") or ""
                mapping[int(entry["id"])] = str(zh).strip()

    return [mapping.get(idx, orig) or orig for idx, orig in enumerate(texts)]


def ocr_and_translate_llm_vision(
    image_path: str,
    settings: AppSettings,
) -> Tuple[List[Dict[str, Any]], Tuple[int, int]]:
    """End-to-end OCR + translation using Vision LLM (GPT-4o / Claude / Gemini / Qwen-VL)."""
    img = Image.open(image_path)
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGB")
    orig_w, orig_h = img.size

    send_img = img.copy()
    max_side = 1600
    if max(orig_w, orig_h) > max_side:
        send_img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    send_img.save(buf, format="JPEG", quality=88)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    target_label = "繁体中文" if settings.target_lang == "zh-TW" else "简体中文"
    prompt = (
        f"请识别这张图片中的所有外文文本区域，并将它们准确、自然地翻译成{target_label}。\n"
        "请严格以 JSON 格式输出，格式如下：\n"
        "{\"blocks\": [{\"bbox\": [xmin, ymin, xmax, ymax], \"text\": \"原文\", \"translated\": \"中文译文\"}]}\n"
        "注意：\n"
        "1. bbox 使用 0 到 1000 的归一化整数坐标：[左, 上, 右, 下]。\n"
        "2. 将属于同一段或同一个气泡的多行合并为一个 block。\n"
        "3. 如果图片中没有需要翻译的文字，返回 {\"blocks\": []}。\n"
        "4. 只输出 JSON，不要包含其他文字。"
    )

    content = _call_chat_llm(
        settings=settings,
        system_prompt="",
        user_text=prompt,
        image_b64=b64,
        timeout=90.0,
    )
    parsed = _extract_json_payload(content)
    raw_items = parsed.get("blocks", []) if isinstance(parsed, dict) else parsed

    blocks: List[Dict[str, Any]] = []
    if isinstance(raw_items, list):
        for idx, item in enumerate(raw_items, start=1):
            if not isinstance(item, dict):
                continue
            bbox_norm = item.get("bbox")
            text = str(item.get("text") or "").strip()
            translated = str(item.get("translated") or item.get("zh") or "").strip()
            if not bbox_norm or len(bbox_norm) != 4 or not (text or translated):
                continue
            x1 = max(0, min(orig_w - 1, int(round(float(bbox_norm[0]) / 1000.0 * orig_w))))
            y1 = max(0, min(orig_h - 1, int(round(float(bbox_norm[1]) / 1000.0 * orig_h))))
            x2 = max(x1 + 4, min(orig_w, int(round(float(bbox_norm[2]) / 1000.0 * orig_w))))
            y2 = max(y1 + 4, min(orig_h, int(round(float(bbox_norm[3]) / 1000.0 * orig_h))))
            poly = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
            orientation = "vertical" if (y2 - y1) > (x2 - x1) * 2.2 else "horizontal"
            blocks.append(
                {
                    "id": idx,
                    "polygon": poly,
                    "sub_polygons": [poly],
                    "bbox": [x1, y1, x2, y2],
                    "text": text,
                    "translated": translated or text,
                    "confidence": 0.99,
                    "orientation": orientation,
                    "line_count": 1,
                    "skip": False,
                }
            )
    return blocks, (orig_w, orig_h)


ENGINE_DISPLAY_NAMES = {
    "bing": "微软翻译 (免费)",
    "google": "Google 翻译 (免费)",
    "mymemory": "MyMemory (免费)",
    "llm_text": "大模型文本翻译",
    "llm_vision": "视觉大模型端到端",
}


def translate_blocks(
    blocks: List[Dict[str, Any]],
    settings: AppSettings,
    detected_lang: str = "auto",
) -> Tuple[List[Dict[str, Any]], str]:
    """Translate active OCR blocks in place and return (blocks, used_engine_label)."""
    active_indices = [i for i, b in enumerate(blocks) if not b.get("skip") and b.get("text", "").strip()]
    if not active_indices:
        return blocks, ENGINE_DISPLAY_NAMES.get(settings.engine, "无需翻译")

    texts = [blocks[i]["text"] for i in active_indices]
    engine = settings.engine
    effective_source = settings.source_lang if settings.source_lang != "auto" else (detected_lang or "auto")

    errors: List[str] = []
    translated: Optional[List[str]] = None
    used_engine = engine

    if engine == "llm_text":
        translated = translate_llm_text(texts, settings)
        used_engine = "llm_text"
    elif engine == "bing":
        # Legacy Edge auth endpoint was retired by Microsoft; try Bing first then fall back to Google
        try:
            translated = translate_bing_edge(texts, effective_source, settings.target_lang)
            used_engine = "bing"
        except Exception:
            translated = translate_google_free(texts, effective_source, settings.target_lang)
            used_engine = "google"
    elif engine == "google":
        translated = translate_google_free(texts, effective_source, settings.target_lang)
        used_engine = "google"
    elif engine == "mymemory":
        translated = translate_mymemory_free(texts, effective_source, settings.target_lang)
        used_engine = "mymemory"
    else:
        # Auto fallback chain: Google Batched (with clients5 mirror & retry) -> Bing -> MyMemory
        chain = [
            ("google", translate_google_free),
            ("bing", translate_bing_edge),
            ("mymemory", translate_mymemory_free),
        ]
        for eng_key, fn in chain:
            try:
                translated = fn(texts, effective_source, settings.target_lang)
                used_engine = eng_key
                break
            except Exception as exc:
                errors.append(f"{eng_key}: {exc}")

    if translated is None:
        detail = "; ".join(errors) or "未知错误"
        raise RuntimeError(
            f"免费翻译通道暂时受限或无法连接（可稍后重试失败项、检查代理，或在「模型/API设置」中接入 DeepSeek/通义千问等国内直连模型）：{detail}"
        )

    for idx, zh in zip(active_indices, translated):
        # Safeguard: if any translated string still contains Japanese Hiragana/Katakana,
        # retry that item explicitly with ja -> target_lang
        if _RE_KANA.search(zh) and used_engine in ("bing", "google", "mymemory"):
            try:
                retried = translate_google_free([blocks[idx]["text"]], "ja", settings.target_lang)
                if retried and retried[0] and not _RE_KANA.search(retried[0]):
                    zh = retried[0]
            except Exception:
                pass
        blocks[idx]["translated"] = zh

    return blocks, ENGINE_DISPLAY_NAMES.get(used_engine, used_engine)


def translate_context_entries(
    entries: List[Dict[str, Any]],
    settings: AppSettings,
    detected_lang: str = "auto",
) -> Tuple[Dict[int, str], str, Dict[str, str]]:
    """
    Translate dialogue entries across MULTIPLE pages together with cross-page context & rolling glossary.
    Each entry is {"gid": int, "page": str, "text": str}.
    Returns (gid -> zh_translation, used_engine_label, glossary_dict).
    """
    if not entries:
        return {}, ENGINE_DISPLAY_NAMES.get(settings.engine, "无需翻译"), {}

    effective_source = settings.source_lang if settings.source_lang != "auto" else (detected_lang or "auto")
    engine = settings.engine
    target_label = "繁体中文" if settings.target_lang == "zh-TW" else "简体中文"
    glossary: Dict[str, str] = {}

    if engine in ("llm_text", "llm_vision"):
        # Chunk across pages with rolling context (recent translated lines + accumulated character/term glossary)
        chunks: List[List[Dict[str, Any]]] = []
        cur: List[Dict[str, Any]] = []
        cur_chars = 0
        for item in entries:
            tlen = len(item["text"])
            if cur and (len(cur) >= 65 or cur_chars + tlen > 3000):
                chunks.append(cur)
                cur = []
                cur_chars = 0
            cur.append(item)
            cur_chars += tlen
        if cur:
            chunks.append(cur)

        gid_to_zh: Dict[int, str] = {}
        recent_context: List[Dict[str, str]] = []

        system_prompt = (
            f"你是一位经验丰富的漫画/图片本地化汉化专家。下面会提供按页码顺序排列的多张图片连续对话与文字，请结合前后页完整剧情语境，将其翻译为自然、地道、口语化的{target_label}。\n"
            "核心要求：\n"
            "1. 【上下文连贯】结合前后对话推断说话人、主语与情绪语气，杜绝生硬机翻腔（例如日语「マジで？」译为「真的假的？」、「むぐ…」译为「唔咕…」而非字面直译）。\n"
            "2. 【人名与术语统一】全篇所有页面的人名、称呼和专有名词必须前后完全一致，并把识别到的重要人名/术语对照填入 glossary。\n"
            "3. 【适合气泡排版】中文表达精炼自然，保留感叹号、省略号等情绪标点。\n"
            "4. 【严格格式】只返回严格 JSON 对象，不要输出任何解释，格式为：\n"
            "{\"glossary\": {\"原文名\": \"中文译名\"}, \"translations\": [{\"gid\": 1, \"zh\": \"中文译文\"}]}"
        )

        for chunk in chunks:
            user_payload: Dict[str, Any] = {
                "dialogues": [{"gid": e["gid"], "page": e["page"], "text": e["text"]} for e in chunk],
            }
            if glossary:
                user_payload["glossary_so_far"] = glossary
            if recent_context:
                user_payload["previous_context"] = recent_context[-8:]

            content = _call_chat_llm(
                settings=settings,
                system_prompt=system_prompt,
                user_text=json.dumps(user_payload, ensure_ascii=False),
                timeout=120.0,
            )
            parsed = _extract_json_payload(content)

            if isinstance(parsed, dict) and isinstance(parsed.get("glossary"), dict):
                for k, v in parsed["glossary"].items():
                    if k and v:
                        glossary[str(k).strip()] = str(v).strip()

            tr_list = parsed.get("translations", []) if isinstance(parsed, dict) else parsed
            chunk_map: Dict[int, str] = {}
            if isinstance(tr_list, list):
                for row in tr_list:
                    if isinstance(row, dict) and "gid" in row:
                        zh = str(row.get("zh") or row.get("translated") or row.get("text") or "").strip()
                        if zh:
                            chunk_map[int(row["gid"])] = zh

            for e in chunk:
                zh = chunk_map.get(e["gid"], e["text"])
                gid_to_zh[e["gid"]] = zh
                recent_context.append({"orig": e["text"], "zh": zh})

        return gid_to_zh, "大模型跨页上下文联译", glossary

    # Free engines: batch ALL pages' texts together in large multi-page chunks (fewer requests & unified language)
    texts = [e["text"] for e in entries]
    if engine == "mymemory":
        translated = translate_mymemory_free(texts, effective_source, settings.target_lang)
        used = "MyMemory (免费联译)"
    else:
        translated = translate_google_free(texts, effective_source, settings.target_lang)
        used = "Google 跨页批量翻译 (免费)"

    gid_to_zh = {}
    for e, zh in zip(entries, translated):
        if _RE_KANA.search(zh):
            try:
                retried = translate_google_free([e["text"]], "ja", settings.target_lang)
                if retried and retried[0] and not _RE_KANA.search(retried[0]):
                    zh = retried[0]
            except Exception:
                pass
        gid_to_zh[e["gid"]] = zh

    return gid_to_zh, used, glossary

