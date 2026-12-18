/* ===== State ===== */
const state = {
  items: [],
  activeId: null,
  settings: {},
  fonts: [],
  viewMode: "translated", // translated | slider | side | original
  sliderPos: 50,      // 0..100
  zoom: null,         // null = fit, or number like 1.0
  showBoxes: false,
  highlightedBlockId: null,
  batchRunning: false,
  batchStopRequested: false,
  dirtyBlocks: false,
  selectedLocalFolders: [],
  latestPromptWithScript: "",
};

const LLM_PRESETS = {
  gpt: { base: "https://api.openai.com/v1", model: "gpt-4o-mini", visionModel: "gpt-4o" },
  claude: { base: "https://api.anthropic.com/v1", model: "claude-sonnet-4-5", visionModel: "claude-sonnet-4-5" },
  gemini: { base: "https://generativelanguage.googleapis.com/v1beta/openai", model: "gemini-2.5-flash", visionModel: "gemini-2.5-flash" },
  deepseek: { base: "https://api.deepseek.com/v1", model: "deepseek-chat", visionModel: "deepseek-chat" },
  qwen: { base: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus", visionModel: "qwen-vl-max" },
  siliconflow: { base: "https://api.siliconflow.cn/v1", model: "Qwen/Qwen2.5-7B-Instruct", visionModel: "Qwen/Qwen2.5-VL-72B-Instruct" },
  ollama: { base: "http://localhost:11434/v1", model: "qwen2.5:7b", visionModel: "qwen2.5vl:7b" },
};

const $ = (id) => document.getElementById(id);

/* ===== Toast Helper ===== */
function showToast(message, type = "info", duration = 3200) {
  const container = $("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(8px)";
    el.style.transition = "all 0.2s ease";
    setTimeout(() => el.remove(), 220);
  }, duration);
}

/* ===== API Helpers ===== */
async function apiJson(url, options = {}) {
  const resp = await fetch(url, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `请求失败 (${resp.status})`);
  }
  return data;
}

/* ===== Theme ===== */
function initTheme() {
  const saved = localStorage.getItem("img_translator_theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  $("themeIcon").textContent = saved === "dark" ? "☀️" : "🌙";
}

function toggleTheme() {
  const cur = document.documentElement.getAttribute("data-theme") || "light";
  const next = cur === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("img_translator_theme", next);
  $("themeIcon").textContent = next === "dark" ? "☀️" : "🌙";
}

/* ===== Data Loading ===== */
async function loadSettings() {
  try {
    const data = await apiJson("/api/settings");
    state.settings = data.settings || {};
    state.fonts = data.fonts || [];
    populateSettingsForm();
  } catch (err) {
    console.error("loadSettings failed:", err);
  }
}

async function loadItems() {
  try {
    const data = await apiJson("/api/items");
    state.items = data.items || [];
    if (state.items.length && !state.activeId) {
      state.activeId = state.items[0].id;
    }
    renderAll();
  } catch (err) {
    console.error("loadItems failed:", err);
  }
}

function getActiveItem() {
  return state.items.find((it) => it.id === state.activeId) || null;
}

function upsertItem(updated) {
  if (!updated) return;
  const idx = state.items.findIndex((it) => it.id === updated.id);
  if (idx >= 0) {
    state.items[idx] = updated;
  } else {
    state.items.push(updated);
  }
}

/* ===== Upload & Folder Import ===== */
async function uploadFiles(fileEntries) {
  if (!fileEntries.length) {
    showToast("未找到可支持的图片文件", "error");
    return [];
  }

  const formData = new FormData();
  for (const entry of fileEntries) {
    formData.append("files", entry.file, entry.file.name);
    formData.append("rel_paths", entry.relPath || entry.file.webkitRelativePath || entry.file.name);
  }

  showToast(`正在导入 ${fileEntries.length} 个文件...`, "info", 2000);
  try {
    const data = await apiJson("/api/upload", { method: "POST", body: formData });
    const added = data.items || [];
    for (const item of added) {
      state.items.push(item);
    }
    if (added.length) {
      state.activeId = added[0].id;
      state.zoom = null;
      renderAll();
      const skipNote = data.skipped ? `（跳过 ${data.skipped} 个非图片文件）` : "";
      showToast(`已导入 ${added.length} 张图片${skipNote}`, "success");

      // If single image uploaded, translate immediately for snappy UX
      if (added.length === 1) {
        translateSingleItem(added[0].id);
      }
    } else {
      showToast("所选文件中没有支持的图片格式", "error");
    }
    return added;
  } catch (err) {
    showToast(`导入失败：${err.message}`, "error");
    return [];
  }
}

function addLocalFolderPaths(paths) {
  let addedCount = 0;
  for (const raw of paths) {
    const cleaned = String(raw || "").trim().replace(/^["']|["']$/g, "");
    if (!cleaned) continue;
    const exists = state.selectedLocalFolders.some((p) => p.toLowerCase() === cleaned.toLowerCase());
    if (!exists) {
      state.selectedLocalFolders.push(cleaned);
      addedCount += 1;
    }
  }
  renderSelectedFolderList();
  return addedCount;
}

function renderSelectedFolderList() {
  const listEl = $("selectedFolderList");
  const countEl = $("selectedFolderCount");
  const clearBtn = $("btnClearFolderList");
  const folders = state.selectedLocalFolders;

  if (countEl) countEl.textContent = String(folders.length);
  if (clearBtn) clearBtn.classList.toggle("hidden", folders.length === 0);
  if (!listEl) return;

  if (!folders.length) {
    listEl.innerHTML = `<div class="folder-list-empty">点击上方「➕ 添加本机文件夹」可连续添加多个文件夹，或在下方粘贴路径（每行一个）。</div>`;
    return;
  }

  listEl.innerHTML = "";
  folders.forEach((fpath, idx) => {
    const row = document.createElement("div");
    row.className = "folder-tag-row";

    const pathSpan = document.createElement("span");
    pathSpan.className = "folder-tag-path";
    pathSpan.textContent = `📁 ${fpath}`;
    pathSpan.title = fpath;

    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "folder-tag-remove";
    rmBtn.title = "移除该文件夹";
    rmBtn.textContent = "✕";
    rmBtn.addEventListener("click", () => {
      state.selectedLocalFolders.splice(idx, 1);
      renderSelectedFolderList();
    });

    row.appendChild(pathSpan);
    row.appendChild(rmBtn);
    listEl.appendChild(row);
  });
}

async function importLocalFolders() {
  const typedRaw = $("inputLocalFolderPath").value.trim();
  if (typedRaw) {
    const lines = typedRaw.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    addLocalFolderPaths(lines);
    $("inputLocalFolderPath").value = "";
  }

  const folderPaths = [...state.selectedLocalFolders];
  const recursive = $("chkRecursive").checked;
  const autoStart = $("chkAutoStartBatch").checked;

  if (!folderPaths.length) {
    showToast("请至少添加一个文件夹（点击「添加本机文件夹」或粘贴路径）", "error");
    return;
  }

  const btn = $("btnConfirmImportFolder");
  btn.disabled = true;
  btn.textContent = "正在扫描...";

  try {
    const data = await apiJson("/api/import-folders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder_paths: folderPaths, recursive }),
    });
    const added = data.items || [];
    if (!added.length) {
      showToast("所选文件夹中没有找到支持的图片文件", "error");
      return;
    }
    for (const item of added) {
      state.items.push(item);
    }
    state.activeId = added[0].id;
    state.zoom = null;
    state.selectedLocalFolders = [];
    renderSelectedFolderList();
    closeModal("folderModal");
    renderAll();

    const missNote = data.missing && data.missing.length ? `（跳过 ${data.missing.length} 个无效路径）` : "";
    showToast(`已从 ${data.folder_count} 个文件夹导入共 ${added.length} 张图片${missNote}`, "success", 3600);

    if (autoStart) {
      translateBatch(added.map((it) => it.id));
    }
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "扫描并导入全部";
  }
}

/* ===== Translation Execution ===== */
async function translateSingleItem(itemId) {
  const item = state.items.find((it) => it.id === itemId);
  if (!item) return;

  item.status = "processing";
  item.error = "";
  renderQueue();
  if (state.activeId === itemId) {
    renderStage();
    renderInspector();
  }

  try {
    const data = await apiJson(`/api/items/${itemId}/translate`, { method: "POST" });
    upsertItem(data.item);
    state.dirtyBlocks = false;
    renderAll();
    showToast(`「${data.item.name}」翻译完成`, "success", 2200);
  } catch (err) {
    item.status = "error";
    item.error = err.message;
    renderAll();
    showToast(`「${item.name}」翻译失败：${err.message}`, "error", 5000);
  }
}

async function translateBatch(targetIds = null) {
  if (state.batchRunning) return;
  const ids = targetIds
    ? targetIds
    : state.items
        .filter((it) => it.status === "pending" || it.status === "error")
        .map((it) => it.id);

  // If all are already done, re-translate all items
  const runIds = ids.length ? ids : state.items.map((it) => it.id);
  if (!runIds.length) return;

  state.batchRunning = true;
  state.batchStopRequested = false;
  updateBatchUI(0, runIds.length);

  let doneCount = 0;
  let successCount = 0;

  for (const id of runIds) {
    if (state.batchStopRequested) break;
    const item = state.items.find((it) => it.id === id);
    if (!item) continue;

    state.activeId = id;
    item.status = "processing";
    item.error = "";
    renderAll();

    try {
      const data = await apiJson(`/api/items/${id}/translate`, { method: "POST" });
      upsertItem(data.item);
      successCount += 1;
    } catch (err) {
      item.status = "error";
      item.error = err.message;
    }

    doneCount += 1;
    updateBatchUI(doneCount, runIds.length);
    renderAll();

    // Gentle pacing between pages to avoid free translation API rate limits on large folders
    if (!state.batchStopRequested && doneCount < runIds.length) {
      await new Promise((r) => setTimeout(r, 350));
    }
  }

  state.batchRunning = false;
  const stopped = state.batchStopRequested;
  state.batchStopRequested = false;
  updateBatchUI(doneCount, runIds.length, true);

  if (stopped) {
    showToast(`已停止批量翻译（完成 ${successCount}/${runIds.length}）`, "info");
  } else {
    showToast(`批量翻译完成：成功 ${successCount} / ${runIds.length} 张`, successCount === runIds.length ? "success" : "info");
  }
}

function updateBatchUI(done, total, finished = false) {
  const wrap = $("batchProgressWrap");
  const btnAll = $("btnTranslateAll");
  const btnStop = $("btnStopBatch");

  if (!finished && state.batchRunning) {
    wrap.classList.remove("hidden");
    btnAll.classList.add("hidden");
    btnStop.classList.remove("hidden");
  } else {
    btnAll.classList.remove("hidden");
    btnStop.classList.add("hidden");
    if (finished) {
      setTimeout(() => {
        if (!state.batchRunning) wrap.classList.add("hidden");
      }, 2500);
    }
  }

  const pct = total > 0 ? Math.round((done / total) * 100) : 0;
  $("batchProgressText").textContent = `批量进度 ${done} / ${total}`;
  $("batchProgressPct").textContent = `${pct}%`;
  $("batchProgressBar").style.width = `${pct}%`;
}

/* ===== Re-render after Inline Edits ===== */
async function applyInlineRerender() {
  const item = getActiveItem();
  if (!item) return;

  const btn = $("btnApplyRerender");
  btn.disabled = true;
  btn.textContent = "正在重新渲染...";

  try {
    const renderMode = $("quickRenderMode").value;
    const data = await apiJson(`/api/items/${item.id}/rerender`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        blocks: item.blocks,
        render_mode: renderMode,
      }),
    });
    upsertItem(data.item);
    state.dirtyBlocks = false;
    renderAll();
    showToast("已重新渲染中文译图", "success", 2000);
  } catch (err) {
    showToast(`重新渲染失败：${err.message}`, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "🎨 应用修改并重新渲染图片";
  }
}

/* ===== Render UI ===== */
function renderAll() {
  renderTopbarState();
  renderQueue();
  renderStage();
  renderInspector();
}

function renderTopbarState() {
  const hasItems = state.items.length > 0;
  const doneCount = state.items.filter((it) => it.has_translated).length;
  const pendingCount = state.items.filter((it) => it.status === "pending").length;
  const errorCount = state.items.filter((it) => it.status === "error").length;
  const todoCount = pendingCount + errorCount;

  $("btnTranslateAll").disabled = !hasItems || state.batchRunning;
  if ($("btnContextModal")) {
    $("btnContextModal").disabled = !hasItems || state.batchRunning;
  }
  if (errorCount > 0 && pendingCount === 0) {
    $("btnTranslateAllLabel").textContent = `重试失败 (${errorCount})`;
  } else if (todoCount > 0) {
    $("btnTranslateAllLabel").textContent = `全部翻译 (${todoCount})`;
  } else {
    $("btnTranslateAllLabel").textContent = "全部重新翻译";
  }
  $("btnExportMenu").disabled = doneCount === 0;
  $("btnClearQueue").disabled = !hasItems || state.batchRunning;
  $("queueCountBadge").textContent = String(state.items.length);
}

function renderQueue() {
  const list = $("queueList");
  if (!state.items.length) {
    list.innerHTML = `<div class="queue-empty">还没有图片<br />点击上方按钮或直接拖入图片/文件夹</div>`;
    return;
  }

  const statusMap = {
    pending: { label: "待翻译", cls: "status-pending" },
    processing: { label: "处理中...", cls: "status-processing" },
    ocr_done: { label: "已提文字", cls: "status-ocr_done" },
    done: { label: "已完成", cls: "status-done" },
    error: { label: "失败", cls: "status-error" },
  };

  list.innerHTML = "";
  for (const item of state.items) {
    const row = document.createElement("div");
    row.className = `queue-item ${item.id === state.activeId ? "active" : ""}`;
    row.addEventListener("click", () => {
      if (state.activeId !== item.id) {
        state.activeId = item.id;
        state.zoom = null;
        state.highlightedBlockId = null;
        renderAll();
      }
    });

    const thumb = document.createElement("img");
    thumb.className = "queue-thumb";
    thumb.src = item.has_translated ? item.translated_url : item.original_url;
    thumb.alt = item.name;
    thumb.loading = "lazy";

    const info = document.createElement("div");
    info.className = "queue-info";

    const nameEl = document.createElement("div");
    nameEl.className = "queue-name";
    nameEl.textContent = item.name;
    nameEl.title = item.rel_path;

    const st = statusMap[item.status] || statusMap.pending;
    const pill = document.createElement("span");
    pill.className = `status-pill ${st.cls}`;
    pill.textContent = (item.status === "done" || item.status === "ocr_done") && item.blocks ? `${st.label} · ${item.blocks.length}处` : st.label;

    info.appendChild(nameEl);
    if (item.rel_path && item.rel_path !== item.name) {
      const subEl = document.createElement("div");
      subEl.className = "queue-sub";
      subEl.textContent = item.rel_path;
      info.appendChild(subEl);
    }
    info.appendChild(pill);

    const delBtn = document.createElement("button");
    delBtn.className = "queue-del";
    delBtn.title = "移除图片";
    delBtn.textContent = "✕";
    delBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await deleteItem(item.id);
    });

    row.appendChild(thumb);
    row.appendChild(info);
    row.appendChild(delBtn);
    list.appendChild(row);
  }
}

async function deleteItem(itemId) {
  try {
    await apiJson(`/api/items/${itemId}`, { method: "DELETE" });
    const idx = state.items.findIndex((it) => it.id === itemId);
    if (idx >= 0) state.items.splice(idx, 1);
    if (state.activeId === itemId) {
      state.activeId = state.items[Math.min(idx, state.items.length - 1)]?.id || null;
    }
    renderAll();
  } catch (err) {
    showToast(`移除失败：${err.message}`, "error");
  }
}

function renderStage() {
  const item = getActiveItem();
  const hasItem = !!item;

  $("emptyState").classList.toggle("hidden", hasItem);
  $("stageToolbar").classList.toggle("hidden", !hasItem);
  $("viewerWrap").classList.toggle("hidden", !hasItem);
  $("stageFooter").classList.toggle("hidden", !hasItem);

  if (!item) return;

  // Update toolbar buttons
  const btnTrans = $("btnTranslateCurrent");
  btnTrans.disabled = item.status === "processing";
  btnTrans.textContent = item.status === "processing"
    ? "⏳ 翻译中..."
    : (item.has_translated ? "🔄 重新翻译" : "✨ 翻译此图");
  $("btnDownloadCurrent").disabled = !item.has_translated;

  // Loading indicator
  $("canvasLoading").classList.toggle("hidden", item.status !== "processing");

  // Update segmented active button
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === state.viewMode);
  });

  const effectiveMode = item.has_translated ? state.viewMode : "original";
  const isSide = effectiveMode === "side";

  $("singleStage").classList.toggle("hidden", isSide);
  $("sideStage").classList.toggle("hidden", !isSide);

  if (isSide) {
    $("sideImgOrig").src = item.original_url;
    $("sideImgTrans").src = item.translated_url;
    renderBoundingBoxes($("sideBoxOrig"), item);
    renderBoundingBoxes($("sideBoxTrans"), item);
  } else {
    const imgBase = $("imgBase");
    const imgOverlay = $("imgOverlay");
    const compareClip = $("compareClip");
    const sliderHandle = $("sliderHandle");
    const badgeL = $("badgeLeft");
    const badgeR = $("badgeRight");

    if (effectiveMode === "slider") {
      imgBase.src = item.original_url;
      imgOverlay.src = item.translated_url;
      compareClip.classList.remove("hidden");
      sliderHandle.classList.remove("hidden");
      badgeL.classList.remove("hidden");
      badgeR.classList.remove("hidden");
      applySliderPosition(state.sliderPos);
    } else if (effectiveMode === "translated") {
      imgBase.src = item.translated_url;
      compareClip.classList.add("hidden");
      sliderHandle.classList.add("hidden");
      badgeL.classList.add("hidden");
      badgeR.classList.add("hidden");
    } else {
      imgBase.src = item.original_url;
      compareClip.classList.add("hidden");
      sliderHandle.classList.add("hidden");
      badgeL.classList.add("hidden");
      badgeR.classList.add("hidden");
    }

    applyZoomToFrame(item);
    renderBoundingBoxes($("boxOverlayLayer"), item);
  }

  // Footer meta
  const dimText = item.width && item.height ? `${item.width} × ${item.height}px` : "";
  $("stageFileMeta").textContent = [item.rel_path, dimText].filter(Boolean).join("  ·  ");

  if (item.status === "error") {
    $("stageEngineMeta").textContent = `❌ 错误：${item.error}`;
  } else if (item.has_translated) {
    const sec = (item.elapsed_ms / 1000).toFixed(2);
    $("stageEngineMeta").textContent = `引擎：${item.used_engine || "默认"}  ·  耗时 ${sec}s`;
  } else {
    $("stageEngineMeta").textContent = "等待翻译";
  }
}

function applySliderPosition(pct) {
  const clamped = Math.max(0, Math.min(100, pct));
  state.sliderPos = clamped;
  $("compareClip").style.clipPath = `inset(0 0 0 ${clamped}%)`;
  $("sliderHandle").style.left = `${clamped}%`;
}

function applyZoomToFrame(item) {
  const imgBase = $("imgBase");
  const zoomLabel = $("zoomLabel");
  if (!state.zoom) {
    const bodyRect = $("stageBody").getBoundingClientRect();
    const maxW = Math.max(240, bodyRect.width - 48);
    const maxH = Math.max(240, bodyRect.height - 48);
    imgBase.style.width = "";
    imgBase.style.maxWidth = `${maxW}px`;
    imgBase.style.maxHeight = `${maxH}px`;
    zoomLabel.textContent = "适应";
  } else {
    const baseW = item.width || imgBase.naturalWidth || 800;
    imgBase.style.maxWidth = "none";
    imgBase.style.maxHeight = "none";
    imgBase.style.width = `${Math.round(baseW * state.zoom)}px`;
    zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
  }
}

function renderBoundingBoxes(container, item) {
  container.innerHTML = "";
  if (!state.showBoxes || !item.blocks || !item.blocks.length || !item.width || !item.height) {
    return;
  }

  for (const block of item.blocks) {
    const [x1, y1, x2, y2] = block.bbox;
    const rect = document.createElement("div");
    rect.className = `bbox-rect ${block.skip ? "skipped" : ""} ${state.highlightedBlockId === block.id ? "active" : ""}`;
    rect.dataset.blockId = String(block.id);
    rect.style.left = `${(x1 / item.width) * 100}%`;
    rect.style.top = `${(y1 / item.height) * 100}%`;
    rect.style.width = `${((x2 - x1) / item.width) * 100}%`;
    rect.style.height = `${((y2 - y1) / item.height) * 100}%`;
    rect.title = `${block.translated || block.text}`;

    const num = document.createElement("span");
    num.className = "bbox-num";
    num.textContent = String(block.id);
    rect.appendChild(num);

    rect.addEventListener("click", (e) => {
      e.stopPropagation();
      highlightBlock(block.id, true);
    });
    container.appendChild(rect);
  }
}

function highlightBlock(blockId, scrollCard = false) {
  state.highlightedBlockId = blockId;
  document.querySelectorAll(".bbox-rect").forEach((el) => {
    el.classList.toggle("active", Number(el.dataset.blockId) === blockId);
  });
  document.querySelectorAll(".block-card").forEach((el) => {
    const match = Number(el.dataset.blockId) === blockId;
    el.classList.toggle("active", match);
    if (match && scrollCard) {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  });
}

function renderInspector() {
  const item = getActiveItem();
  const list = $("inspectorList");
  const footer = $("inspectorFooter");

  if (!item || !item.blocks || !item.blocks.length) {
    $("blockCountBadge").textContent = "0";
    $("btnCopyZh").disabled = true;
    $("btnCopyBilingual").disabled = true;
    footer.classList.add("hidden");

    if (item && item.status === "done") {
      list.innerHTML = `<div class="inspector-empty">未在这张图片中检测到可识别文字。</div>`;
    } else if (item && item.status === "error") {
      list.innerHTML = `<div class="inspector-empty">翻译出错：${escapeHtml(item.error || "请重试")}</div>`;
    } else {
      list.innerHTML = `<div class="inspector-empty">选择图片并点击「翻译」后，<br />这里会显示识别到的原文与中文译文，支持直接编辑并重新渲染回图片。</div>`;
    }
    return;
  }

  $("blockCountBadge").textContent = String(item.blocks.length);
  $("btnCopyZh").disabled = false;
  $("btnCopyBilingual").disabled = false;
  footer.classList.remove("hidden");
  $("quickRenderMode").value = state.settings.render_mode || "smart";

  list.innerHTML = "";
  for (const block of item.blocks) {
    const card = document.createElement("div");
    card.className = `block-card ${block.skip ? "skipped" : ""} ${state.highlightedBlockId === block.id ? "active" : ""}`;
    card.dataset.blockId = String(block.id);

    card.addEventListener("mouseenter", () => highlightBlock(block.id, false));

    const head = document.createElement("div");
    head.className = "block-card-head";

    const idxSpan = document.createElement("span");
    idxSpan.className = "block-index";
    const confPct = Math.round((block.confidence || 0) * 100);
    idxSpan.textContent = `#${block.id}  ·  置信度 ${confPct}%`;

    const skipLabel = document.createElement("label");
    skipLabel.className = "block-skip-toggle";
    const skipChk = document.createElement("input");
    skipChk.type = "checkbox";
    skipChk.checked = !!block.skip;
    skipChk.addEventListener("change", () => {
      block.skip = skipChk.checked;
      card.classList.toggle("skipped", block.skip);
      state.dirtyBlocks = true;
    });
    skipLabel.appendChild(skipChk);
    skipLabel.appendChild(document.createTextNode("不覆盖"));

    head.appendChild(idxSpan);
    head.appendChild(skipLabel);

    const origDiv = document.createElement("div");
    origDiv.className = "block-orig";
    origDiv.textContent = block.text;

    const zhInput = document.createElement("textarea");
    zhInput.className = "block-zh-input";
    zhInput.value = block.translated || "";
    zhInput.placeholder = "输入中文译文...";
    zhInput.rows = Math.min(4, Math.max(2, Math.ceil((block.translated || "").length / 18)));
    zhInput.addEventListener("focus", () => highlightBlock(block.id, false));
    zhInput.addEventListener("input", () => {
      block.translated = zhInput.value;
      state.dirtyBlocks = true;
    });

    card.appendChild(head);
    card.appendChild(origDiv);
    card.appendChild(zhInput);
    list.appendChild(card);
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/* ===== Settings Modal ===== */
function populateSettingsForm() {
  const s = state.settings;
  $("setSourceLang").value = s.source_lang || "auto";
  if ($("quickSourceLang")) {
    $("quickSourceLang").value = s.source_lang || "auto";
  }
  $("setTargetLang").value = s.target_lang || "zh-CN";
  $("setEngine").value = s.engine === "bing" ? "auto" : (s.engine || "auto");
  $("setLlmBaseUrl").value = s.llm_base_url || "https://api.openai.com/v1";
  $("setLlmModel").value = s.llm_model || "gpt-4o-mini";
  $("setLlmApiKey").value = "";
  $("apiKeyStatus").textContent = s.has_llm_api_key ? `（已保存：${s.llm_api_key_masked}）` : "（未配置）";
  $("setRenderMode").value = s.render_mode || "smart";
  if ($("setOcrQuality")) {
    $("setOcrQuality").value = s.ocr_quality || "balanced";
  }
  $("setFontScale").value = String(s.font_scale ?? 1.0);
  $("fontScaleVal").textContent = `${Number(s.font_scale ?? 1.0).toFixed(2)}x`;
  $("setMergeLines").checked = s.merge_lines !== false;
  $("setSkipChinese").checked = !!s.skip_chinese;

  const fontSel = $("setFontId");
  fontSel.innerHTML = `<option value="auto">自动选择系统最佳中文字体</option>`;
  for (const f of state.fonts) {
    const opt = document.createElement("option");
    opt.value = f.id;
    opt.textContent = f.label;
    fontSel.appendChild(opt);
  }
  fontSel.value = s.font_id || "auto";

  toggleLlmHighlight();
}

function toggleLlmHighlight() {
  const eng = $("setEngine").value;
  const isLlm = eng === "llm_text" || eng === "llm_vision";
  $("llmConfigSection").classList.toggle("highlight", isLlm);
}

async function saveSettingsForm() {
  const patch = {
    source_lang: $("setSourceLang").value,
    target_lang: $("setTargetLang").value,
    engine: $("setEngine").value,
    llm_base_url: $("setLlmBaseUrl").value.trim(),
    llm_model: $("setLlmModel").value.trim(),
    render_mode: $("setRenderMode").value,
    ocr_quality: $("setOcrQuality") ? $("setOcrQuality").value : "balanced",
    font_id: $("setFontId").value,
    font_scale: parseFloat($("setFontScale").value),
    merge_lines: $("setMergeLines").checked,
    skip_chinese: $("setSkipChinese").checked,
  };
  const keyInput = $("setLlmApiKey").value.trim();
  if (keyInput) {
    patch.llm_api_key = keyInput;
  }

  try {
    const data = await apiJson("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    state.settings = data.settings;
    state.fonts = data.fonts || state.fonts;
    if ($("quickSourceLang")) {
      $("quickSourceLang").value = state.settings.source_lang || "auto";
    }
    closeModal("settingsModal");
    showToast("设置已保存", "success");
  } catch (err) {
    showToast(`保存失败：${err.message}`, "error");
  }
}

/* ===== Export & Clipboard ===== */
async function copyText(text, label) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(`已复制${label}到剪贴板`, "success", 2000);
  } catch {
    showToast("复制失败，请检查浏览器剪贴板权限", "error");
  }
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function exportZip() {
  try {
    showToast("正在打包译图和文本...", "info", 2000);
    const resp = await fetch("/api/export-zip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ include_text: true }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || "导出失败");
    }
    const blob = await resp.blob();
    downloadBlob(blob, `图译结果_${new Date().toISOString().slice(0, 10)}.zip`);
    showToast("ZIP 打包下载已开始", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function saveToLocalFolder() {
  try {
    const pick = await apiJson("/api/pick-folder", { method: "POST" });
    const chosen = pick.folder_path || "";
    // If user cancelled dialog, still allow saving to default folder? No, respect cancel if empty unless user confirms
    if (!chosen) {
      showToast("已取消选择保存目录", "info", 1800);
      return;
    }
    const res = await apiJson("/api/save-to-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ output_folder: chosen, open_folder: true }),
    });
    showToast(`已新建文件夹「${res.folder_name}」并保存 ${res.saved} 张译图：${res.output_folder}`, "success", 5200);
  } catch (err) {
    showToast(`保存失败：${err.message}`, "error");
  }
}

function exportAllText(format) {
  const done = state.items.filter((it) => it.blocks && it.blocks.length);
  if (!done.length) {
    showToast("暂无可导出的文本结果", "error");
    return;
  }
  const lines = [];
  if (format === "md") {
    lines.push("# 图片翻译汇总（中英对照）", "");
    for (const it of done) {
      lines.push(`## ${it.rel_path}`, "");
      it.blocks.forEach((b, i) => {
        lines.push(`${i + 1}. **译文**：${b.translated || ""}  `);
        lines.push(`   原文：\`${b.text || ""}\``);
      });
      lines.push("");
    }
    downloadBlob(new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" }), "图片翻译_中英对照.md");
  } else {
    for (const it of done) {
      lines.push(`===== ${it.rel_path} =====`);
      it.blocks.forEach((b) => lines.push(b.translated || ""));
      lines.push("");
    }
    downloadBlob(new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" }), "图片翻译_纯中文.txt");
  }
  showToast("文本导出已开始", "success");
}

/* ===== Recursive Drag & Drop (Files + Folders) ===== */
async function collectDroppedFiles(dataTransfer) {
  const results = [];

  async function readEntry(entry, prefix = "") {
    if (entry.isFile) {
      await new Promise((resolve) => {
        entry.file((file) => {
          results.push({ file, relPath: prefix ? `${prefix}/${file.name}` : file.name });
          resolve();
        }, () => resolve());
      });
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      const readAll = async () => {
        const entries = await new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
        if (!entries.length) return;
        for (const child of entries) {
          await readEntry(child, prefix ? `${prefix}/${entry.name}` : entry.name);
        }
        await readAll();
      };
      await readAll();
    }
  }

  const items = dataTransfer.items;
  if (items && items.length && typeof items[0].webkitGetAsEntry === "function") {
    for (const item of items) {
      const entry = item.webkitGetAsEntry();
      if (entry) await readEntry(entry);
    }
  } else if (dataTransfer.files) {
    for (const file of dataTransfer.files) {
      results.push({ file, relPath: file.name });
    }
  }
  return results;
}

/* ===== Cross-Page Context Translation & Script Backfill ===== */
function updateContextEngineBanner() {
  const s = state.settings || {};
  const eng = s.engine || "auto";
  const map = {
    auto: "自动优选免费引擎 (Google 跨页批量)",
    google: "Google 翻译 (免费跨页批量)",
    mymemory: "MyMemory (免费备用)",
    llm_text: `大模型文本联译 (${s.llm_model || "LLM"})`,
    llm_vision: `大模型联译 (${s.llm_model || "LLM"})`,
  };
  $("ctxCurrentEngine").textContent = map[eng] || eng;
  const isLlm = eng === "llm_text" || eng === "llm_vision";
  $("ctxEngineHint").textContent = isLlm
    ? "已启用大模型：将自动携带全篇剧情上下文与人物译名表进行地道口语润色。"
    : "提示：配置大模型 API（如 Gemini 免费层 / 硅基流动 / DeepSeek / 本地 Ollama）可大幅提升漫画口语语义；无 Key 也可切到右侧标签「导出剧本」复制给网页版 AI 翻译后一键回填。";
}

function setContextProgress(show, label = "", pct = 0) {
  const wrap = $("ctxAutoProgress");
  wrap.classList.toggle("hidden", !show);
  if (show) {
    $("ctxProgressLabel").textContent = label;
    $("ctxProgressPct").textContent = `${pct}%`;
    $("ctxProgressBar").style.width = `${pct}%`;
  }
}

async function ensureAllItemsOcr(onStep) {
  const todo = state.items.filter((it) => !it.blocks || !it.blocks.length);
  const total = state.items.length;
  let done = total - todo.length;
  for (const item of todo) {
    if (onStep) onStep(done + 1, total, item.name);
    item.status = "processing";
    renderQueue();
    const res = await apiJson(`/api/items/${item.id}/ocr`, { method: "POST" });
    upsertItem(res.item);
    done += 1;
    renderQueue();
  }
  renderAll();
}

async function runCrossPageContextTranslate() {
  if (!state.items.length || state.batchRunning) return;
  const btn = $("btnRunContextTranslate");
  btn.disabled = true;
  state.batchRunning = true;
  $("ctxGlossaryBox").classList.add("hidden");
  renderTopbarState();

  try {
    // Stage 1: OCR all pages
    await ensureAllItemsOcr((idx, total, name) => {
      const pct = Math.round((idx / total) * 55);
      setContextProgress(true, `阶段 1/3：提取文字 (${idx}/${total}) - ${name}`, pct);
    });

    // Stage 2 & 3: Cross-page context translation + batch rendering
    setContextProgress(true, `阶段 2/3：正在将 ${state.items.length} 页对话合并进行跨页上下文翻译并渲染...`, 72);
    const res = await apiJson("/api/batch-context-translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_ids: state.items.map((it) => it.id) }),
    });

    for (const updated of res.items || []) {
      upsertItem(updated);
    }
    setContextProgress(true, `阶段 3/3：完成！共联译 ${res.total_blocks} 条对话（${(res.elapsed_ms / 1000).toFixed(1)}s）`, 100);
    renderAll();

    // Display unified character/term glossary if returned by LLM
    const gloss = res.glossary || {};
    const entries = Object.entries(gloss);
    if (entries.length) {
      const chips = $("ctxGlossaryChips");
      chips.innerHTML = "";
      for (const [orig, zh] of entries.slice(0, 24)) {
        const span = document.createElement("span");
        span.className = "pill";
        span.textContent = `${orig} → ${zh}`;
        chips.appendChild(span);
      }
      $("ctxGlossaryBox").classList.remove("hidden");
    }

    showToast(`跨页联译完成：共 ${res.items.length} 张图 / ${res.total_blocks} 条对话（${res.used_engine}）`, "success", 4500);
  } catch (err) {
    setContextProgress(false);
    showToast(`跨页联译失败：${err.message}`, "error", 5500);
  } finally {
    state.batchRunning = false;
    btn.disabled = false;
    renderTopbarState();
  }
}

async function extractAllAndBuildScript() {
  if (!state.items.length || state.batchRunning) return;
  const btn = $("btnExtractAllOcr");
  btn.disabled = true;
  state.batchRunning = true;
  renderTopbarState();

  try {
    await ensureAllItemsOcr((idx, total, name) => {
      btn.textContent = `🔍 提取中 (${idx}/${total})...`;
      $("ctxScriptMeta").textContent = `正在识别 ${name}`;
    });

    btn.textContent = "📝 正在生成全本剧本...";
    const res = await apiJson("/api/batch-script", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_ids: state.items.map((it) => it.id) }),
    });

    $("txtExportedScript").value = res.script_text || "";
    state.latestPromptWithScript = res.prompt_with_script || "";
    $("btnCopyPromptScript").disabled = !state.latestPromptWithScript;
    $("ctxScriptMeta").textContent = `已提取 ${res.page_count} 页，共 ${res.total_lines} 条对话`;
    showToast(`全本剧本已生成（共 ${res.total_lines} 条），可一键复制发给外部 AI`, "success", 3200);
  } catch (err) {
    showToast(`提取剧本失败：${err.message}`, "error", 4500);
  } finally {
    state.batchRunning = false;
    btn.disabled = false;
    btn.textContent = "🔍 1. 提取全部图片文字生成剧本";
    renderTopbarState();
  }
}

async function applyPastedScript() {
  const raw = $("txtPastedTranslations").value.trim();
  if (!raw) {
    showToast("请先将外部 AI 翻译好的中文结果粘贴到文本框中", "error");
    return;
  }

  const btn = $("btnApplyPastedScript");
  btn.disabled = true;
  btn.textContent = "🎨 正在回填译文并批量渲染全部图片...";

  try {
    const res = await apiJson("/api/batch-apply-script", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        script_text: raw,
        item_ids: state.items.map((it) => it.id),
      }),
    });
    for (const updated of res.items || []) {
      upsertItem(updated);
    }
    renderAll();
    closeModal("contextModal");
    showToast(`回填成功！已更新 ${res.applied_blocks}/${res.total_blocks} 条译文并渲染 ${res.updated_pages} 张图片`, "success", 4800);
  } catch (err) {
    showToast(`回填失败：${err.message}`, "error", 5000);
  } finally {
    btn.disabled = false;
    btn.textContent = "🎨 一键回填译文并批量渲染全部图片";
  }
}

/* ===== Modal Helpers ===== */
function openModal(id) {
  $(id).classList.remove("hidden");
}
function closeModal(id) {
  $(id).classList.add("hidden");
}

/* ===== Event Wiring ===== */
function initEvents() {
  // Theme
  $("btnThemeToggle").addEventListener("click", toggleTheme);

  // Pick images / folder upload
  const triggerImages = () => $("inputImages").click();
  const triggerFolder = () => $("inputFolder").click();
  const triggerLocalModal = () => openModal("folderModal");

  $("btnPickImages").addEventListener("click", triggerImages);
  $("emptyPickImages").addEventListener("click", triggerImages);
  $("btnPickFolderUpload").addEventListener("click", triggerFolder);
  $("emptyPickFolder").addEventListener("click", triggerFolder);
  $("btnLocalFolderModal").addEventListener("click", triggerLocalModal);
  $("emptyLocalPath").addEventListener("click", triggerLocalModal);

  $("inputImages").addEventListener("change", (e) => {
    const files = Array.from(e.target.files || []).map((f) => ({ file: f, relPath: f.name }));
    e.target.value = "";
    if (files.length) uploadFiles(files);
  });

  $("inputFolder").addEventListener("change", (e) => {
    const files = Array.from(e.target.files || []).map((f) => ({
      file: f,
      relPath: f.webkitRelativePath || f.name,
    }));
    e.target.value = "";
    if (files.length) uploadFiles(files);
  });

  // Multi-folder picker inside modal
  $("btnBrowseNativeFolder").addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/pick-folder", { method: "POST" });
      if (res.folder_path) {
        const added = addLocalFolderPaths([res.folder_path]);
        if (added) {
          showToast("已加入列表，可继续点击添加更多文件夹", "success", 2000);
        } else {
          showToast("该文件夹已在列表中", "info", 1800);
        }
      }
    } catch (err) {
      showToast("无法打开系统文件夹窗口，请在下方直接粘贴路径", "info");
    }
  });
  $("btnAddTypedFolders").addEventListener("click", () => {
    const raw = $("inputLocalFolderPath").value.trim();
    if (!raw) return;
    const lines = raw.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    const added = addLocalFolderPaths(lines);
    $("inputLocalFolderPath").value = "";
    if (added) {
      showToast(`已添加 ${added} 个文件夹到列表`, "success", 1800);
    }
  });
  $("btnClearFolderList").addEventListener("click", () => {
    state.selectedLocalFolders = [];
    renderSelectedFolderList();
  });
  $("btnConfirmImportFolder").addEventListener("click", importLocalFolders);

  // Quick source language selector in topbar
  $("quickSourceLang").addEventListener("change", async (e) => {
    const lang = e.target.value;
    try {
      const data = await apiJson("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_lang: lang }),
      });
      state.settings = data.settings;
      $("setSourceLang").value = lang;
      showToast(`已切换原文语言：${e.target.options[e.target.selectedIndex].text}`, "success", 2000);
    } catch (err) {
      showToast(`切换语言失败：${err.message}`, "error");
    }
  });

  // Batch & single translate
  $("btnTranslateAll").addEventListener("click", () => translateBatch());
  $("btnContextModal").addEventListener("click", () => {
    updateContextEngineBanner();
    setContextProgress(false);
    openModal("contextModal");
  });
  document.querySelectorAll(".ctx-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.ctxTab;
      document.querySelectorAll(".ctx-tab").forEach((t) => t.classList.toggle("active", t === tab));
      $("ctxTabAuto").classList.toggle("hidden", target !== "auto");
      $("ctxTabScript").classList.toggle("hidden", target !== "script");
    });
  });
  $("btnCtxOpenSettings").addEventListener("click", () => {
    closeModal("contextModal");
    populateSettingsForm();
    openModal("settingsModal");
  });
  $("btnRunContextTranslate").addEventListener("click", runCrossPageContextTranslate);
  $("btnExtractAllOcr").addEventListener("click", extractAllAndBuildScript);
  $("btnCopyPromptScript").addEventListener("click", () => {
    if (state.latestPromptWithScript) {
      copyText(state.latestPromptWithScript, "汉化提示词 + 全本剧本");
    }
  });
  $("btnApplyPastedScript").addEventListener("click", applyPastedScript);
  $("btnStopBatch").addEventListener("click", () => {
    state.batchStopRequested = true;
    showToast("将在当前图片完成后停止...", "info");
  });
  $("btnTranslateCurrent").addEventListener("click", () => {
    const item = getActiveItem();
    if (item) translateSingleItem(item.id);
  });

  // Download single translated image
  $("btnDownloadCurrent").addEventListener("click", async () => {
    const item = getActiveItem();
    if (!item || !item.has_translated) return;
    const resp = await fetch(item.translated_url);
    const blob = await resp.blob();
    const stem = item.name.replace(/\.[^.]+$/, "");
    downloadBlob(blob, `${stem}_zh.png`);
  });

  // Clear queue
  $("btnClearQueue").addEventListener("click", async () => {
    if (!state.items.length) return;
    await apiJson("/api/items", { method: "DELETE" });
    state.items = [];
    state.activeId = null;
    renderAll();
    showToast("已清空队列", "info", 1800);
  });

  // View modes
  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.viewMode = btn.dataset.view;
      renderStage();
    });
  });

  $("chkShowBoxes").addEventListener("change", (e) => {
    state.showBoxes = e.target.checked;
    renderStage();
  });

  // Zoom controls
  $("btnZoomIn").addEventListener("click", () => {
    const cur = state.zoom || 1.0;
    state.zoom = Math.min(2.5, Math.round((cur + 0.2) * 10) / 10);
    renderStage();
  });
  $("btnZoomOut").addEventListener("click", () => {
    const cur = state.zoom || 1.0;
    state.zoom = Math.max(0.3, Math.round((cur - 0.2) * 10) / 10);
    renderStage();
  });
  $("btnZoomFit").addEventListener("click", () => {
    state.zoom = null;
    renderStage();
  });

  // Interactive Comparison Slider drag
  const handle = $("sliderHandle");
  let draggingSlider = false;
  const updateFromClientX = (clientX) => {
    const rect = $("imageFrame").getBoundingClientRect();
    if (rect.width <= 0) return;
    const pct = ((clientX - rect.left) / rect.width) * 100;
    applySliderPosition(pct);
  };
  handle.addEventListener("pointerdown", (e) => {
    draggingSlider = true;
    handle.setPointerCapture(e.pointerId);
    updateFromClientX(e.clientX);
  });
  window.addEventListener("pointermove", (e) => {
    if (!draggingSlider) return;
    updateFromClientX(e.clientX);
  });
  window.addEventListener("pointerup", () => {
    draggingSlider = false;
  });

  // Inspector actions
  $("btnApplyRerender").addEventListener("click", applyInlineRerender);
  $("btnCopyZh").addEventListener("click", () => {
    const item = getActiveItem();
    if (!item || !item.blocks) return;
    const text = item.blocks.map((b) => b.translated || "").filter(Boolean).join("\n");
    copyText(text, "全部中文译文");
  });
  $("btnCopyBilingual").addEventListener("click", () => {
    const item = getActiveItem();
    if (!item || !item.blocks) return;
    const text = item.blocks
      .map((b, i) => `${i + 1}. ${b.translated || ""}\n   原文: ${b.text || ""}`)
      .join("\n\n");
    copyText(text, "中英对照文本");
  });

  // Export dropdown
  const expMenu = $("exportDropdown");
  $("btnExportMenu").addEventListener("click", (e) => {
    e.stopPropagation();
    expMenu.classList.toggle("hidden");
  });
  document.addEventListener("click", () => expMenu.classList.add("hidden"));
  $("btnExportZip").addEventListener("click", exportZip);
  $("btnSaveToFolder").addEventListener("click", saveToLocalFolder);
  $("btnExportAllMd").addEventListener("click", () => exportAllText("md"));
  $("btnExportAllTxt").addEventListener("click", () => exportAllText("txt"));

  // Settings modal
  $("btnOpenSettings").addEventListener("click", () => {
    populateSettingsForm();
    openModal("settingsModal");
  });
  $("btnSaveSettings").addEventListener("click", saveSettingsForm);
  $("btnTestLlm").addEventListener("click", async () => {
    const btn = $("btnTestLlm");
    btn.disabled = true;
    btn.textContent = "测试中...";
    try {
      const payload = {
        llm_base_url: $("setLlmBaseUrl").value.trim(),
        llm_model: $("setLlmModel").value.trim(),
        target_lang: $("setTargetLang").value,
      };
      const keyVal = $("setLlmApiKey").value.trim();
      if (keyVal) payload.llm_api_key = keyVal;
      const res = await apiJson("/api/test-llm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      showToast(`连接成功（${res.elapsed_ms}ms）：Hello, world! → ${res.sample}`, "success", 4000);
    } catch (err) {
      showToast(`连接失败：${err.message}`, "error", 5000);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔌 测试连接";
    }
  });
  $("setEngine").addEventListener("change", toggleLlmHighlight);
  $("setFontScale").addEventListener("input", (e) => {
    $("fontScaleVal").textContent = `${Number(e.target.value).toFixed(2)}x`;
  });

  document.querySelectorAll(".chip-btn[data-preset]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const preset = LLM_PRESETS[chip.dataset.preset];
      if (!preset) return;
      const isVision = $("setEngine").value === "llm_vision";
      $("setLlmBaseUrl").value = preset.base;
      $("setLlmModel").value = isVision && preset.visionModel ? preset.visionModel : preset.model;
      // If user clicked an LLM preset while still on a free engine, auto-switch to llm_text for convenience
      if ($("setEngine").value !== "llm_text" && $("setEngine").value !== "llm_vision") {
        $("setEngine").value = "llm_text";
        toggleLlmHighlight();
      }
      showToast(`已填入 ${chip.textContent} 配置，请填写 API Key 后保存`, "info", 2400);
    });
  });

  // Modal close handlers
  document.querySelectorAll("[data-close]").forEach((el) => {
    el.addEventListener("click", () => closeModal(el.dataset.close));
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModal("settingsModal");
      closeModal("folderModal");
      closeModal("contextModal");
    }
  });

  // Global drag & drop
  let dragCounter = 0;
  window.addEventListener("dragenter", (e) => {
    e.preventDefault();
    dragCounter += 1;
    $("dragOverlay").classList.remove("hidden");
  });
  window.addEventListener("dragover", (e) => {
    e.preventDefault();
  });
  window.addEventListener("dragleave", (e) => {
    e.preventDefault();
    dragCounter = Math.max(0, dragCounter - 1);
    if (dragCounter === 0) $("dragOverlay").classList.add("hidden");
  });
  window.addEventListener("drop", async (e) => {
    e.preventDefault();
    dragCounter = 0;
    $("dragOverlay").classList.add("hidden");
    const entries = await collectDroppedFiles(e.dataTransfer);
    if (entries.length) uploadFiles(entries);
  });

  // Re-fit image on window resize
  window.addEventListener("resize", () => {
    const item = getActiveItem();
    if (item && !state.zoom) applyZoomToFrame(item);
  });

  // Automatically clear temporary server cache when closing browser/tab
  // (3.5s backend grace window ensures F5 page refresh does NOT clear active work)
  window.addEventListener("pagehide", () => {
    if (navigator.sendBeacon) {
      navigator.sendBeacon("/api/session-close");
    }
  });
}

/* ===== Boot ===== */
(async function boot() {
  initTheme();
  initEvents();
  await Promise.all([loadSettings(), loadItems()]);
})();
