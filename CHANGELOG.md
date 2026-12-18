# 更新日志 · Changelog

本项目按提交记录维护中英文功能更新历史，方便回溯每次功能迭代与修复。  
All notable changes to **Image Translator (图译)** are documented in this file.

---

## 2026-12-18

### 新增与优化 / Added & Improved
- **关闭浏览器与重启服务自动清理临时缓存**
  - 前端在关闭浏览器标签页时通过 `pagehide` + `sendBeacon("/api/session-close")` 通知后端，延迟 3.5 秒自动清空未导出的临时上传副本（`data/uploads/`）与译图缓存（`data/rendered/`）；若只是按 F5 刷新页面会自动取消清理，不丢失当前进度；同时在服务启动和退出时自动清理历史残留缓存，避免占用硬盘空间。
  - Added automatic temp-cache cleanup on browser close (`pagehide` + `sendBeacon` with a 3.5s F5-reload grace period) and on server startup/shutdown so unexported cache files in `data/uploads/` and `data/rendered/` never pile up on disk.
- **多页上下文联译 & 全本剧本回填**
  - 新增 `POST /api/items/{id}/ocr`（仅提取文字）、`POST /api/batch-context-translate`（多页连续对话打包跨页上下文联译 + 自动维护人物译名表 `glossary`）、`POST /api/batch-script`（生成带专业汉化提示词的全本 `[#编号]` 剧本）与 `POST /api/batch-apply-script`（一键回填外部 AI 译文并批量渲染全部图片）。
  - 顶部新增 **「🎬 跨页联译」** 弹窗，同时支持「大模型全自动跨页联译」与「零 API Key 复制剧本给网页版 ChatGPT/Gemini/Claude/DeepSeek 翻译后一键回填」。
  - Added two-stage cross-page context translation with rolling character/term glossary, plus whole-script export & one-click backfill so users can also polish multi-page comic scripts in web AI chats without an API key.
- **多文件夹批量导入 (`762871d`)**
  - 新增 `POST /api/import-folders` 接口与「📂 多文件夹导入」弹窗，支持连续添加多个本机目录或一次粘贴多行路径（每行一个），导入时自动保留各文件夹名称防止同名图片冲突。
  - Added `POST /api/import-folders` and a Multi-Folder Import modal supporting adding multiple local directories or pasting multiple paths (one per line), preserving folder structure to avoid filename collisions.
- **独立文件夹导出 (`762871d`)**
  - 「导出到新文件夹」会在目标目录下自动创建独立文件夹（单文件夹命名为 `<目录名>_中文译图`，多文件夹命名为 `图译结果_YYYYMMDD_HHMMSS` 并保留各自子目录），保存后自动打开该文件夹。
  - 「打包下载 ZIP」自动内置一层顶层文件夹，避免解压散落文件。
  - Both local-folder export and ZIP export now wrap outputs inside a clean dedicated top-level folder (preserving subfolders for multi-folder batches) and auto-open the created folder on Windows.
- **端口防冲突与启动校验**
  - 默认端口调整为 `18765`，`/api/health` 增加应用身份标识 `image-translator`，`start.bat` 启动前校验身份且端口被其他程序占用时自动顺延空闲端口，彻底避免误打开其他本地服务。
  - Switched default port to `18765`, added `"app": "image-translator"` identity verification in `/api/health`, and auto-fallback to the next free port to prevent port conflicts with other local servers.
- **更新中英文文档 (`df2232e`)**
  - 同步更新 `README.md` 中英文使用步骤与功能说明。

---

## 2026-12-14

### 新增与优化 / Added & Improved
- **大模型连接测试与接口说明 (`389dd96`)**
  - 新增 `POST /api/test-llm` 与设置弹窗「🔌 测试连接」按钮；清理已下线的微软旧免 Key 选项；优先标注免费/低成本大模型预设（本地 Ollama、Gemini、硅基流动）；在 `README.md` 补充中英文免费与付费接口对比及代理说明。
  - Added `POST /api/test-llm` and an in-modal **Test Connection** button, cleaned up deprecated free engine options, highlighted free/offline LLM presets, and added pricing/proxy comparison tables to `README.md`.
- **防限流整页批量翻译 (`d814535`)**
  - 将 Google 免费翻译由逐气泡并发请求改为**整页 1 次 POST 批量请求**，新增 `clients5.google.com` 备用镜像、指数退避重试、系统代理/直连自动回退，以及前端批量节流与「重试失败」按钮。
  - Batched Google Translate into 1 POST request per image with `clients5.google.com` fallback, exponential backoff retries, proxy/direct auto-fallback, gentle batch pacing, and a **Retry Failed** action.
- **开源协议与跨版本兼容 (`808f177`)**
  - 新增 MIT `LICENSE`，优化 `requirements.txt` 兼容 Python 3.9 ~ 3.13。
  - Added MIT `LICENSE` and Python 3.9–3.13 environment markers in `requirements.txt`.
- **多语种文档完善 (`3c08e1b`)**
  - 在中英文 `README.md` 明确列出支持的 50+ 源语言与目标语言。
- **首个完整版本发布 (`591b626`)**
  - 本地 Web 图片翻译软件上线：集成 RapidOCR v3（PP-OCRv6）离线多语种识别、日漫竖排气泡合并与凸包振假名擦除、免 Key 自动翻译、原生支持 GPT / Claude / Gemini / DeepSeek / 通义千问 / Ollama 大模型 API、原位置中文融合渲染、双语编辑实时重渲染及一键启动脚本 `start.bat`。
  - Initial release with local RapidOCR v3 (PP-OCRv6), vertical Japanese manga bubble merging & convex-hull furigana erasing, free translation, native GPT/Claude/Gemini/OpenAI-compatible LLM support, in-place Chinese rendering, live editing, and Windows `start.bat` launcher.
