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

- **多种导入方式（支持多文件夹）**
  - 选择单张 / 多张图片，或直接一次性拖拽多张图片、多个文件夹到页面。
  - 浏览器选择文件夹上传（可多次点击连续追加多个文件夹）。
  - **多文件夹导入**：在弹窗中连续点击「添加本机文件夹」（或每行粘贴一个路径）一次性导入多个目录（支持子文件夹），自动按原文件夹名分类管理。
- **免费离线 OCR + 免 Key 自动翻译**
  - 内置 **RapidOCR v3（PP-OCRv6）** 本地离线识别，原生覆盖英语、日语、韩语及数十种拉丁/欧洲语言，首次运行自动缓存模型到本地，后续完全离线运行。
  - 智能版面重组：横排文档/截图自动合并段落行；竖排图片/日漫支持同列拼接、对话气泡从右向左（RTL）合并与振假名擦除。
  - 内置免费翻译引擎（Google 整页批量 POST 接口 + `clients5.google.com` 备用镜像 + 自动重试退避 + MyMemory 兜底），**无需 API Key 开箱即用**。
- **支持主流在线大模型与本地模型**
  - 在右上角 **「🤖 模型 / API 设置」** 中内置一键模板：**GPT (OpenAI)**、**Claude (Anthropic 原生协议)**、**Gemini (Google)**、**DeepSeek**、**通义千问**、**硅基流动**、**本地 Ollama**。
  - 支持两种大模型模式：
    - **大模型 API 文本翻译**：本地 OCR 精准定位 + 大模型上下文高质量润色（省 Token、定位稳）。
    - **视觉大模型端到端**：直接传图给多模态模型识别并翻译（适合含手绘拟声词/艺术字的复杂画面）。
- **🎬 多页上下文联译 & 全本剧本回填（告别机翻腔）**
  - **一键跨页联译**：先对全部图片统一提取 OCR 文字，再把多张漫画的连续对话按页码打包在一起跨页联译，大模型模式自动维护跨批**人物译名表（Glossary）与前后文语境**，大幅提升漫画口语自然度与人名一致性。
  - **全本剧本导出 & 外部 AI 一键回填（零 API Key 也能用顶级大模型）**：支持先一键提取全本带 `[#编号]` 的原文剧本（自带专业汉化提示词）→ 直接复制到网页版 ChatGPT / Gemini / Claude / DeepSeek 整本翻译 → 粘贴回来一键写回并批量渲染全部图片。
- **原位置中文渲染与双语校对**
  - 3 种渲染风格：**智能融合背景**（纯色/气泡无痕填充 + 复杂照片 OpenCV 修复）、**纯色遮罩覆盖**、**半透明气泡标签**。
  - 自动发现并调用本机中文字体（微软雅黑、思源黑体、黑体、宋体、楷体等），支持横排/竖排自适应字号排版。
  - 支持「中文译图 / 滑动对比 / 并排对比 / 仅看原图」、文字框双向定位、右侧逐条手动改译文并实时重新渲染。
  - 支持单张下载、**导出到新文件夹**（在目标目录下自动新建独立文件夹，多文件夹翻译自动按原目录分子文件夹存放并自动打开）或打包下载 ZIP（ZIP 内置独立顶层文件夹 + 双语 Markdown + 纯中文 TXT）。

### 环境要求

- Windows 10 / 11（其他系统可通过 Python 命令行运行）
- Python 3.9 及以上

### 快速启动

#### 方式一：Windows 一键双击（推荐）
直接双击项目目录中的 `start.bat`：
- 首次运行会自动创建 `.venv` 虚拟环境并安装 `requirements.txt` 依赖（使用清华镜像源）。
- 启动后会自动在默认浏览器打开 `http://127.0.0.1:18765`。

#### 方式二：命令行手动启动
```powershell
# 1. 创建虚拟环境
python -m venv .venv

# 2. 安装依赖
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 启动本地 Web 服务
.\.venv\Scripts\python.exe app.py --host 127.0.0.1 --port 18765
```

### 使用流程

1. 打开浏览器访问 `http://127.0.0.1:18765`。
2. 在顶部工具栏选择 **原文语言**（默认「自动识别」，支持英/日/韩/法/德/西/俄等多种外文；翻译日漫建议直接选「日语 / 漫画」）。
3. 点击 **「选择图片」**、**「选择文件夹」**、**「多文件夹导入」**，或直接一次性拖入多张图片 / 多个文件夹。
4. 点击 **「全部翻译」**（逐页翻译）或 **「🎬 跨页联译」**（推荐漫画使用：先提取全本对话文字再结合前后页语境一起翻译；没有 API Key 也可以在该弹窗内一键复制全本剧本给网页 AI 翻译后再粘贴回填）。
5. 如需微调某句译文，在右侧面板直接编辑文字（或勾选「不覆盖」），点击 **「应用修改并重新渲染图片」** 即可即时更新。
6. 点击顶部 **「导出结果」**：选择「导出到新文件夹」会在你选中的目录下自动新建独立文件夹存放所有译图与对照文本（并自动打开该文件夹）；选择「打包下载 ZIP」也会内置独立顶层文件夹，解压不散乱。

### 翻译接口费用与网络说明（免费 vs 大模型 API）

#### 1. 内置免 Key 免费通道（零配置直接用）
| 引擎选项 | 费用 | 是否需要 API Key | 网络 / 代理建议 | 说明 |
| --- | --- | --- | --- | --- |
| **自动优选（默认，推荐）** | 免费 | 不需要 | 建议开启系统代理（会自动兼容代理并在断连时尝试直连） | 优先走 Google 整页批量接口（每张图仅 1 次请求，防限流）+ 备用镜像 + 自动重试 |
| **Google 翻译（免费）** | 免费 | 不需要 | 同上 | 显式使用 Google 免费批量通道 |
| **MyMemory（免费备用）** | 免费（有每日字数上限） | 不需要 | 通常可直连 | 应急备用；日语翻中文质量不如 Google |

#### 2. 大模型 API（可选升级，在右上角「🤖 模型 / API 设置」配置）
点击设置中的快捷模板即可自动填充 Base URL 与模型名，支持点击 **「🔌 测试连接」** 立即验证：

| 提供方 | 免费 / 计费情况 | 国内网络 | 支持视觉端到端 | 推荐模型 |
| --- | --- | --- | --- | --- |
| **本地 Ollama** | **100% 永久免费、不限量** | 完全离线，无需代理 | 支持（如 `qwen2.5vl:7b`） | `qwen2.5:7b` / `qwen2.5vl:7b` |
| **Google Gemini** | 官方 AI Studio 提供**免费层额度** | 需挂代理 | 支持 | `gemini-2.5-flash` |
| **硅基流动 SiliconFlow** | 提供**部分免费开源模型** + 注册赠额 | 国内直连，无需代理 | 支持 | `Qwen/Qwen2.5-7B-Instruct`（免费） |
| **DeepSeek / 通义千问** | 注册通常有体验额度，付费极低价 | 国内直连，无需代理 | 通义千问支持（`qwen-vl-max`） | `deepseek-chat` / `qwen-plus` |
| **GPT (OpenAI) / Claude** | 付费 API（无长期免费额度） | 需挂代理或中转 | 支持 | `gpt-4o-mini` / `claude-sonnet-4-5` |

> **如何选择？**
> - 想零配置免费用：保持默认 **「自动优选免费引擎」** 即可。
> - 想大批量翻译几十上百张图且不挂代理、永不限流：优先使用 **本地 Ollama**（完全免费）或 **硅基流动 / DeepSeek / 通义千问**（国内直连）。
> - 想连漫画里的手绘艺术字/拟声词也一起翻译：将翻译引擎切为 **「视觉大模型端到端」**（如 `gemini-2.5-flash`、`qwen-vl-max`、`gpt-4o`、`claude-sonnet-4-5`）。

### 常见问题（FAQ）

- **首次使用需要下载模型吗？**
  需要且仅需首次运行时自动下载一次约 25MB 的 PP-OCRv6 通用模型（覆盖英/日/法/德/西等 50+ 语种），缓存在 `.venv` 内后即永久本地离线识别；仅首次选择韩语时额外下载一次约 10MB 韩语模型。
- **批量翻译中途有个别失败怎么办？**
  顶部按钮会自动变成 **「重试失败 (N)」**，直接点击即可只重跑失败的图片，不会重复翻译已完成的页面。
- **临时缓存会一直占硬盘吗？**
  不会。已导出到新文件夹或下载到本地的译图会永久保存；未导出的临时缓存（`data/uploads/` 与 `data/rendered/`）会在你**关闭浏览器标签页后约 3.5 秒自动清空**（正常按 F5 刷新不会丢失），重启或关闭本地服务时也会自动清理残留缓存。
- **配置的大模型 API Key 会被上传到 Git 吗？**
  不会。所有设置保存在本地 `config.json`，已写入 `.gitignore` 自动忽略。

---

<a id="english-guide"></a>
## English Guide

### Supported Languages

- **Source Languages (Auto-detect or Manual)**: English, Japanese (horizontal & vertical), Korean, French, German, Spanish, Russian, Portuguese, Italian, and dozens of other Latin/European scripts (virtually any language when using Vision LLM mode).
- **Target Languages**: Simplified Chinese (default), Traditional Chinese.

### Key Features

- **Flexible Input Options (Multi-Folder Ready)**
  - Upload single or multiple images, or drag-and-drop multiple files and multiple folders directly into the browser window at once.
  - Upload folders via browser picker (appends seamlessly so you can queue multiple folders).
  - **Multi-Folder Local Import**: Add multiple local directories in one modal (via native OS folder picker or by pasting multiple paths, one per line) with recursive subfolder scanning and folder-name preservation.
- **Offline Local OCR + Free Out-of-the-Box Translation**
  - Powered by local **RapidOCR v3 (PP-OCRv6)** on CPU — supports English, Japanese, Korean, French, German, Spanish, Russian, and dozens of other languages. Models are cached locally after the first run.
  - Smart layout grouping: merges adjacent horizontal lines for documents/screenshots/posters, plus specialized vertical column stitching, RTL speech-bubble merging, and furigana erasing for manga.
  - Built-in free translation pipeline (**Batched Google Translate POST** with `clients5.google.com` backup mirror, exponential backoff retry, and MyMemory fallback) requiring **zero API keys**.
- **Optional Online & Local LLM Integration**
  - Built-in one-click presets in **Model / API Settings**: **GPT (OpenAI)**, **Claude (native Anthropic Messages API)**, **Gemini (Google)**, **DeepSeek**, **Qwen**, **SiliconFlow**, and **Local Ollama**.
  - Two LLM modes:
    - **LLM Text Translation**: Uses local OCR bounding boxes + LLM for natural, context-aware Chinese translation.
    - **Vision LLM End-to-End**: Sends the image directly to a multimodal model to detect and translate stylized text or hand-drawn SFX.
- **🎬 Cross-Page Context Translation & Whole-Script Backfill**
  - **One-Click Cross-Page Translation**: Runs local OCR across all queued pages first, then translates consecutive multi-page dialogues together with a rolling **character/term glossary** and preceding-line context so character names and spoken tone stay natural and consistent across the entire comic.
  - **Script Export & External AI Backfill (No API Key Needed)**: Extract the entire multi-page dialogue script with `[#ID]` markers and a ready-to-paste localization prompt → translate it in web ChatGPT / Gemini / Claude / DeepSeek → paste the translated lines back and batch-render all pages in one click.
- **In-Place Chinese Rendering & Interactive Editing**
  - Three rendering styles: **Smart Blend** (seamless color fill for uniform bubbles/UI + OpenCV Telea inpainting for textured photos), **Solid Mask**, and **Translucent Pill Overlay**.
  - Automatic system CJK font discovery and binary-search font sizing for both horizontal and vertical boxes.
  - Interactive viewer with **Translated / Before-After Slider / Side-by-Side / Original** modes, optional numbered box overlay, inline translation editing with instant re-render, and clean **dedicated-folder export** (both local-folder save and ZIP archives automatically create a dedicated top-level folder and preserve per-folder subdirectories).

### Requirements

- Python 3.9+
- Windows 10 / 11 (works on macOS / Linux as well via Python CLI; CJK system fonts are auto-discovered)

### Quick Start

#### Option 1: Windows One-Click Launcher (Recommended)
Double-click `start.bat` in the project folder:
- Automatically creates `.venv` and installs dependencies on first launch.
- Starts the local server and opens `http://127.0.0.1:18765` in your browser.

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
python app.py --host 127.0.0.1 --port 18765
```

### Usage

1. Open `http://127.0.0.1:18765` in your browser.
2. Select the **source language** from the top bar (**Auto-detect** by default, supporting English, Japanese, Korean, French, German, Spanish, Russian, etc.; pick **Japanese / Manga** for vertical comics).
3. Import images via **Select Images**, **Select Folder**, **Multi-Folder Import** (add multiple local directories at once), or drag-and-drop multiple files/folders directly onto the page.
4. Click **Translate All** (page-by-page) or **Cross-Page Translate** (recommended for comics: extracts all pages' text first and translates them together with cross-page context, or lets you export the full script for web AI chats and backfill in one click).
5. Edit any translated line (or toggle *Skip*) in the right panel and click **Apply & Re-render** to update the image immediately without re-running OCR.
6. Export results via **Export**: **Export to New Folder** automatically creates a dedicated output folder inside your chosen directory (preserving subfolders when multiple folders were imported) and opens it; **Download ZIP** also wraps everything inside a single top-level folder along with bilingual Markdown and Chinese TXT summaries.

### Translation Engines, Pricing & Proxy Notes

#### 1. Built-in Free Engines (Zero Setup, No API Key)
| Engine | Cost | API Key | Network / Proxy Notes | Details |
| --- | --- | --- | --- | --- |
| **Auto (Default, Recommended)** | Free | Not required | Works directly globally; system proxy recommended in mainland China (auto-detects Windows proxy & falls back to direct) | Batches an entire image into **1 POST request** to Google Translate + `clients5.google.com` mirror + automatic retry backoff |
| **Google Translate (Free)** | Free | Not required | Same as above | Explicit batched Google Translate endpoint |
| **MyMemory (Backup)** | Free (daily char limit) | Not required | Direct access | Emergency fallback; lower Japanese-to-Chinese quality than Google |

#### 2. Optional LLM APIs (Configure in **Model / API Settings** with **Test Connection**)
| Provider | Free Tier / Pricing | Vision Mode | Recommended Models |
| --- | --- | --- | --- |
| **Local Ollama** | **100% Free, Offline, Unlimited** | Yes (`qwen2.5vl:7b`) | `qwen2.5:7b` / `qwen2.5vl:7b` |
| **Google Gemini** | Official **free tier** via Google AI Studio | Yes | `gemini-2.5-flash` |
| **SiliconFlow** | Offers **free open-source models** & starter credits (direct in China) | Yes | `Qwen/Qwen2.5-7B-Instruct` |
| **DeepSeek / Qwen** | Low-cost pay-as-you-go (direct in China, no rate-limit issues) | Qwen (`qwen-vl-max`) | `deepseek-chat` / `qwen-plus` |
| **GPT (OpenAI) / Claude** | Paid API (native OpenAI & Anthropic `/v1/messages` supported) | Yes | `gpt-4o-mini` / `claude-sonnet-4-5` |

> Settings and API keys are stored locally in `config.json` (ignored by `.gitignore`). If any page fails mid-batch due to transient network errors, click **Retry Failed (N)** in the top bar to resume without re-translating completed images.

---

## Project Structure / 项目结构

```text
image-translator/
├── app.py                  # FastAPI server & REST endpoints / 本地 Web 服务与接口
├── start.bat               # Windows one-click launcher / Windows 一键启动脚本
├── git_sync.bat            # Windows Git commit & push helper / Windows 一键提交推送脚本
├── requirements.txt        # Python dependencies / Python 依赖清单
├── .gitignore              # Ignores .venv, config.json, data/, exports/
├── CHANGELOG.md            # Bilingual version history / 中英文更新日志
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

## Changelog & Git Sync / 更新日志与 Git 同步

- 完整版本更新历史请查看：[CHANGELOG.md](CHANGELOG.md)
- 日常更新代码后，如需快速提交并推送到 GitHub：
  - **Windows 一键方式**：双击项目目录下的 `git_sync.bat`（自动读取本机系统代理、展示变更文件清单、输入提交说明后自动完成 `add / commit / push`，且受 `.gitignore` 保护不会上传密钥或本地图片）。
  - **命令行方式**：
    ```bash
    git status
    git add .
    git commit -m "feat: your update summary"
    git push origin main
    ```

## License / 开源协议

本项目基于 [MIT License](LICENSE) 开源，欢迎自由 Fork、使用与二次开发。

