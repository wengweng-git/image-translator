# 图译 · Image Translator

[简体中文](#简体中文说明) | [English](#english-guide)

一个开箱即用的本地 Web **多语种图片文字翻译工具**：输入单张图片或整个文件夹，自动识别并翻译图片中的**英语、日语、韩语、法语、德语、西班牙语、俄语等数十种外文**为中文，自然融合渲染回图片原位置，同时提供可编辑的双语对照面板（并额外针对日漫竖排气泡与振假名做了专项优化）。

An out-of-the-box local Web application for **multilingual image text translation**: import single images or entire folders, automatically detect and recognize foreign text (**English, Japanese, Korean, French, German, Spanish, Russian, and dozens of other languages**), translate it into Chinese, render it seamlessly back onto the original image positions, and inspect or edit bilingual results side by side (with extra optimizations for vertical Japanese manga bubbles).

---

<a id="简体中文说明"></a>
## 简体中文说明

### 支持的语言

- **源语言（自动识别或手动指定）**：英语、日语（含横排与竖排漫画）、韩语、法语、德语、西班牙语、俄语、葡萄牙语、意大利语等主流外文（接入视觉大模型后可覆盖几乎所有语种）。
- **目标语言**：简体中文（默认）、繁体中文。

### 核心功能

- **多种导入方式**
  - 选择单张 / 多张图片，或直接拖拽图片与文件夹到页面。
  - 浏览器选择整个文件夹批量上传。
  - **本机路径导入**：直接调用系统文件夹选择框扫描磁盘目录（支持子文件夹），翻译完成后可一键保存到本机指定目录或原目录下的 `translated_zh`。
- **免费离线 OCR + 免 Key 自动翻译**
  - 内置 **RapidOCR v3（PP-OCRv6）** 本地离线识别，原生覆盖英语、日语、韩语及数十种拉丁/欧洲语言，首次运行自动缓存模型到本地，后续完全离线运行。
  - 智能版面重组：横排文档/截图自动合并段落行；竖排图片/日漫支持同列拼接、对话气泡从右向左（RTL）合并与振假名擦除。
  - 内置免费翻译自动降级链路（微软 Edge 翻译 → Google 翻译 → MyMemory），**无需 API Key 开箱即用**。
- **支持主流在线大模型与本地模型**
  - 在右上角 **「🤖 模型 / API 设置」** 中内置一键模板：**GPT (OpenAI)**、**Claude (Anthropic 原生协议)**、**Gemini (Google)**、**DeepSeek**、**通义千问**、**硅基流动**、**本地 Ollama**。
  - 支持两种大模型模式：
    - **大模型 API 文本翻译**：本地 OCR 精准定位 + 大模型上下文高质量润色（省 Token、定位稳）。
    - **视觉大模型端到端**：直接传图给多模态模型识别并翻译（适合含手绘拟声词/艺术字的复杂画面）。
- **原位置中文渲染与双语校对**
  - 3 种渲染风格：**智能融合背景**（纯色/气泡无痕填充 + 复杂照片 OpenCV 修复）、**纯色遮罩覆盖**、**半透明气泡标签**。
  - 自动发现并调用本机中文字体（微软雅黑、思源黑体、黑体、宋体、楷体等），支持横排/竖排自适应字号排版。
  - 支持「中文译图 / 滑动对比 / 并排对比 / 仅看原图」、文字框双向定位、右侧逐条手动改译文并实时重新渲染。
  - 支持单张下载、打包导出 ZIP（译图 + 双语 Markdown + 纯中文 TXT）或保存到本机文件夹。

### 环境要求

- Windows 10 / 11（其他系统可通过 Python 命令行运行）
- Python 3.9 及以上

### 快速启动

#### 方式一：Windows 一键双击（推荐）
直接双击项目目录中的 `start.bat`：
- 首次运行会自动创建 `.venv` 虚拟环境并安装 `requirements.txt` 依赖（使用清华镜像源）。
- 启动后会自动在默认浏览器打开 `http://127.0.0.1:8765`。

#### 方式二：命令行手动启动
```powershell
# 1. 创建虚拟环境
python -m venv .venv

# 2. 安装依赖
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 启动本地 Web 服务
.\.venv\Scripts\python.exe app.py --host 127.0.0.1 --port 8765
```

### 使用流程

1. 打开浏览器访问 `http://127.0.0.1:8765`。
2. 在顶部工具栏选择 **原文语言**（默认「自动识别」，支持英/日/韩/法/德/西/俄等多种外文；翻译日漫建议直接选「日语 / 漫画」）。
3. 点击 **「选择图片」**、**「选择文件夹」**、**「本地路径导入」**，或直接拖入图片/文件夹。
4. 点击 **「全部翻译」**（单图导入会自动开始翻译），在中间画布查看中文译图，可随时切换「滑动对比 / 并排对比」。
5. 如需微调某句译文，在右侧面板直接编辑文字（或勾选「不覆盖」），点击 **「应用修改并重新渲染图片」** 即可即时更新。
6. 点击顶部 **「导出结果」** 打包下载 ZIP 或保存到本机文件夹。

### 配置在线大模型 API（可选）

1. 点击右上角 **「🤖 模型 / API 设置」**。
2. 将「翻译引擎」选为 **大模型 API 文本翻译** 或 **视觉大模型端到端**。
3. 点击快捷模板（GPT / Claude / Gemini / DeepSeek / 通义千问 / 硅基流动 / 本地 Ollama）自动填入 Base URL 与模型名。
4. 填入对应的 **API Key**（本地 Ollama 可留空），点击 **「保存设置」**。配置保存在本地 `config.json`（已被 `.gitignore` 忽略，不会上传到 Git）。

---

<a id="english-guide"></a>
## English Guide

### Supported Languages

- **Source Languages (Auto-detect or Manual)**: English, Japanese (horizontal & vertical), Korean, French, German, Spanish, Russian, Portuguese, Italian, and dozens of other Latin/European scripts (virtually any language when using Vision LLM mode).
- **Target Languages**: Simplified Chinese (default), Traditional Chinese.

### Key Features

- **Flexible Input Options**
  - Upload single or multiple images, drag-and-drop files or folders directly into the browser window.
  - Upload an entire folder via browser folder picker.
  - **Local Folder Import**: Use the native OS folder dialog to scan a local directory (recursively) without duplicating files, and save translated outputs straight back to a local folder (`translated_zh`).
- **Offline Local OCR + Free Out-of-the-Box Translation**
  - Powered by local **RapidOCR v3 (PP-OCRv6)** on CPU — supports English, Japanese, Korean, French, German, Spanish, Russian, and dozens of other languages. Models are cached locally after the first run.
  - Smart layout grouping: merges adjacent horizontal lines for documents/screenshots/posters, plus specialized vertical column stitching, RTL speech-bubble merging, and furigana erasing for manga.
  - Automatic free translation fallback chain (**Microsoft Edge → Google Translate → MyMemory**) requiring **zero API keys**.
- **Optional Online & Local LLM Integration**
  - Built-in one-click presets in **Model / API Settings**: **GPT (OpenAI)**, **Claude (native Anthropic Messages API)**, **Gemini (Google)**, **DeepSeek**, **Qwen**, **SiliconFlow**, and **Local Ollama**.
  - Two LLM modes:
    - **LLM Text Translation**: Uses local OCR bounding boxes + LLM for natural, context-aware Chinese translation.
    - **Vision LLM End-to-End**: Sends the image directly to a multimodal model to detect and translate stylized text or hand-drawn SFX.
- **In-Place Chinese Rendering & Interactive Editing**
  - Three rendering styles: **Smart Blend** (seamless color fill for uniform bubbles/UI + OpenCV Telea inpainting for textured photos), **Solid Mask**, and **Translucent Pill Overlay**.
  - Automatic system CJK font discovery and binary-search font sizing for both horizontal and vertical boxes.
  - Interactive viewer with **Translated / Before-After Slider / Side-by-Side / Original** modes, optional numbered box overlay, inline translation editing with instant re-render, and ZIP / Markdown / TXT / local-folder export.

### Requirements

- Python 3.9+
- Windows 10 / 11 (works on macOS / Linux as well via Python CLI; CJK system fonts are auto-discovered)

### Quick Start

#### Option 1: Windows One-Click Launcher (Recommended)
Double-click `start.bat` in the project folder:
- Automatically creates `.venv` and installs dependencies on first launch.
- Starts the local server and opens `http://127.0.0.1:8765` in your browser.

#### Option 2: Run via CLI
```bash
# 1. Create a virtual environment
python -m venv .venv

# 2. Activate & install dependencies
# Windows:
.venv\Scripts\python.exe -m pip install -r requirements.txt
# macOS / Linux:
source .venv/bin/activate && pip install -r requirements.txt

# 3. Start the server
python app.py --host 127.0.0.1 --port 8765
```

### Usage

1. Open `http://127.0.0.1:8765` in your browser.
2. Select the **source language** from the top bar (**Auto-detect** by default, supporting English, Japanese, Korean, French, German, Spanish, Russian, etc.; pick **Japanese / Manga** for vertical comics).
3. Import images via **Select Images**, **Select Folder**, **Local Folder Path**, or drag-and-drop.
4. Click **Translate All** to process the queue. Switch between **Translated**, **Slider Compare**, and **Side-by-Side** views in the center stage.
5. Edit any translated line (or toggle *Skip*) in the right panel and click **Apply & Re-render** to update the image immediately without re-running OCR.
6. Export results via **Export** (ZIP archive with images + bilingual Markdown + Chinese TXT, or save directly to a local folder).

### Configuring Online LLM APIs (Optional)

1. Click **Model / API Settings** in the top-right corner.
2. Choose **LLM Text Translation** or **Vision LLM End-to-End** under *Translation Engine*.
3. Click a provider preset (**GPT / Claude / Gemini / DeepSeek / Qwen / SiliconFlow / Ollama**) to auto-fill the Base URL and model name.
4. Enter your **API Key** (not required for local Ollama) and click **Save**. Settings are stored locally in `config.json` (excluded by `.gitignore`).

---

## Project Structure / 项目结构

```text
image-translator/
├── app.py                  # FastAPI server & REST endpoints / 本地 Web 服务与接口
├── start.bat               # Windows one-click launcher / Windows 一键启动脚本
├── requirements.txt        # Python dependencies / Python 依赖清单
├── .gitignore              # Ignores .venv, config.json, data/, exports/
├── README.md               # Bilingual documentation / 中英文使用说明
├── backend/
│   ├── config.py           # Settings persistence & font discovery / 配置读写与字体发现
│   ├── ocr_engine.py       # RapidOCR (PP-OCRv6) & layout merging / 本地 OCR 与版面合并
│   ├── translator.py       # Free fallback chain + GPT/Claude/Gemini/LLM / 多引擎翻译
│   └── renderer.py         # Background inpainting & CJK typography / 背景擦除与中文渲染
└── static/
    ├── index.html          # SPA interface / 前端页面
    ├── styles.css          # Light & dark responsive theme / 浅色与深色样式
    └── app.js              # Interactive viewer, batch queue & export / 前端交互逻辑
```

## License / 开源协议

本项目基于 [MIT License](LICENSE) 开源，欢迎自由 Fork、使用与二次开发。

