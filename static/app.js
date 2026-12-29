(() => {
  const state = {
    parsed: null,
    selectedMode: "video",
    selectedQualityId: null,
    tasks: [],
    history: [],
    historyFilter: "all",
    historyQuery: "",
    pollingTimer: null,
    currentPlayerId: null,
  };

  // DOM References
  const el = {
    engineStatus: document.getElementById("engineStatus"),
    openDownloadsBtn: document.getElementById("openDownloadsBtn"),
    openSettingsBtn: document.getElementById("openSettingsBtn"),
    parseForm: document.getElementById("parseForm"),
    urlInput: document.getElementById("urlInput"),
    clearInputBtn: document.getElementById("clearInputBtn"),
    pasteBtn: document.getElementById("pasteBtn"),
    parseBtn: document.getElementById("parseBtn"),
    parseError: document.getElementById("parseError"),
    parseErrorText: document.getElementById("parseErrorText"),
    parseSkeleton: document.getElementById("parseSkeleton"),
    resultCard: document.getElementById("resultCard"),
    resultThumb: document.getElementById("resultThumb"),
    resultThumbPlaceholder: document.getElementById("resultThumbPlaceholder"),
    resultPlatform: document.getElementById("resultPlatform"),
    resultDuration: document.getElementById("resultDuration"),
    resultUploader: document.getElementById("resultUploader"),
    resultViews: document.getElementById("resultViews"),
    resultTitle: document.getElementById("resultTitle"),
    resultSourceLink: document.getElementById("resultSourceLink"),
    closeResultBtn: document.getElementById("closeResultBtn"),
    modeVideoBtn: document.getElementById("modeVideoBtn"),
    modeAudioBtn: document.getElementById("modeAudioBtn"),
    qualityGrid: document.getElementById("qualityGrid"),
    startDownloadBtn: document.getElementById("startDownloadBtn"),
    startDownloadText: document.getElementById("startDownloadText"),
    activeTasksSection: document.getElementById("activeTasksSection"),
    activeTasksCount: document.getElementById("activeTasksCount"),
    activeTasksList: document.getElementById("activeTasksList"),
    historyCount: document.getElementById("historyCount"),
    historyGrid: document.getElementById("historyGrid"),
    historyEmpty: document.getElementById("historyEmpty"),
    historyFilterPills: document.getElementById("historyFilterPills"),
    historySearch: document.getElementById("historySearch"),
    playerModal: document.getElementById("playerModal"),
    playerModalBadge: document.getElementById("playerModalBadge"),
    playerModalTitle: document.getElementById("playerModalTitle"),
    playerModalMeta: document.getElementById("playerModalMeta"),
    closePlayerBtn: document.getElementById("closePlayerBtn"),
    videoPlayer: document.getElementById("videoPlayer"),
    audioPlayerWrap: document.getElementById("audioPlayerWrap"),
    audioCoverImg: document.getElementById("audioCoverImg"),
    audioPlayer: document.getElementById("audioPlayer"),
    playerRevealBtn: document.getElementById("playerRevealBtn"),
    playerDownloadLink: document.getElementById("playerDownloadLink"),
    settingsModal: document.getElementById("settingsModal"),
    closeSettingsBtn: document.getElementById("closeSettingsBtn"),
    cancelSettingsBtn: document.getElementById("cancelSettingsBtn"),
    settingsForm: document.getElementById("settingsForm"),
    settingDownloadDir: document.getElementById("settingDownloadDir"),
    settingCookies: document.getElementById("settingCookies"),
    settingProxy: document.getElementById("settingProxy"),
    toastContainer: document.getElementById("toastContainer"),
  };

  // ---------- Helpers ----------

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatNumber(n) {
    if (!n && n !== 0) return "";
    if (n >= 100000000) return `${(n / 100000000).toFixed(1)}亿次播放`;
    if (n >= 10000) return `${(n / 10000).toFixed(1)}万次播放`;
    return `${n.toLocaleString()} 次播放`;
  }

  function formatRelativeTime(isoStr) {
    if (!isoStr) return "";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return "";
    const diffSec = Math.floor((Date.now() - d.getTime()) / 1000);
    if (diffSec < 60) return "刚刚";
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
    if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${m}-${day}`;
  }

  function showToast(message, type = "info") {
    const node = document.createElement("div");
    node.className = `toast ${type}`;
    node.innerHTML = `<span class="toast-dot"></span><span>${escapeHtml(message)}</span>`;
    el.toastContainer.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transform = "translateY(8px)";
      node.style.transition = "all 0.22s ease";
      setTimeout(() => node.remove(), 240);
    }, 3400);
  }

  async function api(path, options = {}) {
    const resp = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const text = await resp.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!resp.ok) {
      throw new Error(data.detail || `请求失败 (${resp.status})`);
    }
    return data;
  }

  // ---------- Engine Health ----------

  async function checkHealth() {
    try {
      const info = await api("/api/health");
      el.engineStatus.classList.add("ready");
      const label = el.engineStatus.querySelector(".engine-label");
      label.textContent = info.ffmpeg_available
        ? `引擎就绪 · FFmpeg 已连接`
        : `yt-dlp ${info.yt_dlp_version}`;
      el.engineStatus.title = `yt-dlp ${info.yt_dlp_version}\nFFmpeg: ${info.ffmpeg_path || "未检测到"}\n目录: ${info.download_dir}`;
    } catch {
      const label = el.engineStatus.querySelector(".engine-label");
      label.textContent = "本地服务未连接";
    }
  }

  // ---------- Parse Video ----------

  function setParseLoading(loading) {
    el.parseBtn.disabled = loading;
    el.parseBtn.querySelector(".btn-label").textContent = loading ? "解析中" : "解析视频";
    el.parseBtn.querySelector(".btn-spinner").classList.toggle("hidden", !loading);
    el.parseSkeleton.classList.toggle("hidden", !loading);
    if (loading) {
      el.resultCard.classList.add("hidden");
      el.parseError.classList.add("hidden");
    }
  }

  function showParseError(msg) {
    el.parseErrorText.textContent = msg;
    el.parseError.classList.remove("hidden");
  }

  async function handleParse(rawUrl) {
    const value = (rawUrl ?? el.urlInput.value).trim();
    if (!value) {
      showParseError("请先粘贴视频链接或分享文案");
      el.urlInput.focus();
      return;
    }

    setParseLoading(true);
    try {
      const data = await api("/api/parse", {
        method: "POST",
        body: JSON.stringify({ url: value }),
      });
      state.parsed = data;
      state.selectedMode = "video";
      renderParsedResult();
      showToast(`已成功解析：${data.title.slice(0, 26)}`, "success");
    } catch (err) {
      showParseError(err.message || "无法解析该链接，请检查地址是否正确");
    } finally {
      setParseLoading(false);
    }
  }

  function renderParsedResult() {
    const data = state.parsed;
    if (!data) return;

    el.resultCard.classList.remove("hidden");
    el.resultTitle.textContent = data.title;
    el.resultUploader.textContent = data.uploader || data.platform;
    el.resultPlatform.textContent = data.platform;
    el.resultDuration.textContent = data.duration_text || "--:--";
    el.resultSourceLink.href = data.url;

    const viewsText = formatNumber(data.view_count);
    if (viewsText) {
      el.resultViews.textContent = viewsText;
      el.resultViews.classList.remove("hidden");
    } else {
      el.resultViews.classList.add("hidden");
    }

    if (data.thumbnail) {
      el.resultThumb.src = data.thumbnail;
      el.resultThumb.classList.remove("hidden");
      el.resultThumbPlaceholder.classList.add("hidden");
      el.resultThumb.onerror = () => {
        el.resultThumb.classList.add("hidden");
        el.resultThumbPlaceholder.classList.remove("hidden");
      };
    } else {
      el.resultThumb.classList.add("hidden");
      el.resultThumbPlaceholder.classList.remove("hidden");
    }

    updateModeButtons();
    renderQualityOptions();
    el.resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function updateModeButtons() {
    const isVideo = state.selectedMode === "video";
    el.modeVideoBtn.classList.toggle("active", isVideo);
    el.modeAudioBtn.classList.toggle("active", !isVideo);
    el.modeVideoBtn.setAttribute("aria-selected", String(isVideo));
    el.modeAudioBtn.setAttribute("aria-selected", String(!isVideo));
  }

  function getActiveOptions() {
    if (!state.parsed?.qualities) return [];
    return state.parsed.qualities[state.selectedMode] || [];
  }

  function renderQualityOptions() {
    const options = getActiveOptions();
    if (!options.length) {
      el.qualityGrid.innerHTML = `<div class="q-sub">暂无可用格式选项</div>`;
      return;
    }

    if (!options.some((o) => o.id === state.selectedQualityId)) {
      const def = options.find((o) => o.recommended) || options[0];
      state.selectedQualityId = def.id;
    }

    el.qualityGrid.innerHTML = options
      .map((opt) => {
        const selected = opt.id === state.selectedQualityId;
        return `
          <button type="button" class="quality-card ${selected ? "selected" : ""}" data-qid="${escapeHtml(opt.id)}">
            <div class="q-top">
              <span class="q-badge">${escapeHtml(opt.badge)}</span>
              <span class="q-size">${escapeHtml(opt.filesize_text || "")}</span>
            </div>
            <div class="q-label">${escapeHtml(opt.label)}</div>
            <div class="q-sub">${escapeHtml(opt.sublabel || "")}</div>
          </button>
        `;
      })
      .join("");

    const currentOpt = options.find((o) => o.id === state.selectedQualityId) || options[0];
    el.startDownloadText.textContent =
      state.selectedMode === "audio"
        ? `提取并保存音频 (${currentOpt.badge})`
        : `保存高清视频 (${currentOpt.badge})`;
  }

  // ---------- Start Download & Task Polling ----------

  async function handleStartDownload() {
    if (!state.parsed) return;
    const options = getActiveOptions();
    const chosen = options.find((o) => o.id === state.selectedQualityId) || options[0];
    if (!chosen) return;

    el.startDownloadBtn.disabled = true;
    try {
      const task = await api("/api/download", {
        method: "POST",
        body: JSON.stringify({
          url: state.parsed.url,
          title: state.parsed.title,
          thumbnail: state.parsed.thumbnail,
          platform: state.parsed.platform,
          duration_text: state.parsed.duration_text,
          mode: state.selectedMode,
          quality_id: chosen.id,
          quality_label: `${chosen.label} (${chosen.badge})`,
          format_selector: chosen.format_selector,
          audio_codec: chosen.audio_codec || null,
          audio_quality: chosen.audio_quality || null,
        }),
      });
      showToast("已开始高速下载，正在保存到本地", "success");
      await refreshTasks();
      startPolling();
      el.activeTasksSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return task;
    } catch (err) {
      showToast(err.message || "启动下载失败", "error");
    } finally {
      el.startDownloadBtn.disabled = false;
    }
  }

  let prevCompletedIds = new Set();

  async function refreshTasks() {
    try {
      const data = await api("/api/tasks");
      state.tasks = data.tasks || [];
      renderTasks();

      let newlyCompleted = false;
      for (const t of state.tasks) {
        if (t.status === "completed" && !prevCompletedIds.has(t.id)) {
          prevCompletedIds.add(t.id);
          newlyCompleted = true;
        }
      }
      if (newlyCompleted) {
        await refreshHistory();
      }

      const hasRunning = state.tasks.some((t) =>
        ["queued", "downloading", "processing"].includes(t.status)
      );
      if (!hasRunning && state.pollingTimer) {
        clearInterval(state.pollingTimer);
        state.pollingTimer = null;
      }
    } catch {
      // silent during polling
    }
  }

  function startPolling() {
    if (state.pollingTimer) return;
    state.pollingTimer = setInterval(refreshTasks, 650);
  }

  function renderTasks() {
    const list = state.tasks;
    if (!list.length) {
      el.activeTasksSection.classList.add("hidden");
      return;
    }
    el.activeTasksSection.classList.remove("hidden");
    const runningCount = list.filter((t) =>
      ["queued", "downloading", "processing"].includes(t.status)
    ).length;
    el.activeTasksCount.textContent = runningCount > 0 ? `${runningCount} 进行中` : `${list.length}`;

    el.activeTasksList.innerHTML = list
      .map((t) => {
        const isRunning = ["queued", "downloading", "processing"].includes(t.status);
        const isDone = t.status === "completed";
        const isErr = t.status === "error" || t.status === "cancelled";
        const pct = Math.max(0, Math.min(100, Number(t.progress || 0)));

        const thumbHtml = t.thumbnail
          ? `<img src="${escapeHtml(t.thumbnail)}" alt="" />`
          : `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><polygon points="5 3 19 12 5 21 5 3"/></svg>`;

        let actionsHtml = "";
        if (isRunning) {
          actionsHtml = `<button type="button" class="mini-btn danger" data-action="cancel-task" data-id="${escapeHtml(t.id)}">取消</button>`;
        } else if (isDone) {
          actionsHtml = `
            <button type="button" class="mini-btn" data-action="preview" data-id="${escapeHtml(t.id)}">预览</button>
            <button type="button" class="mini-btn" data-action="reveal" data-id="${escapeHtml(t.id)}">打开目录</button>
            <a class="mini-btn accent" href="/api/files/${escapeHtml(t.id)}/download" download>保存文件</a>
          `;
        } else {
          actionsHtml = `<button type="button" class="mini-btn" data-action="dismiss-task" data-id="${escapeHtml(t.id)}">移除</button>`;
        }

        const rightStats = isRunning
          ? `<span>${pct.toFixed(1)}%</span>${t.speed_text ? `<span>${escapeHtml(t.speed_text)}</span>` : ""}${t.eta_text && t.eta_text !== "--" ? `<span>剩余 ${escapeHtml(t.eta_text)}</span>` : ""}`
          : isDone
            ? `<span>${escapeHtml(t.filesize_text || "")}</span><span>100%</span>`
            : "";

        return `
          <div class="task-card ${escapeHtml(t.status)}">
            <div class="task-thumb">${thumbHtml}</div>
            <div class="task-body">
              <div class="task-title-row">
                <div class="task-title" title="${escapeHtml(t.title)}">${escapeHtml(t.title)}</div>
                <span class="task-tag">${escapeHtml(t.quality_label || t.ext)}</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill" style="width: ${pct}%"></div>
              </div>
              <div class="task-stats">
                <span>${escapeHtml(t.stage_text || "")}</span>
                <div class="task-stats-right">${rightStats}</div>
              </div>
              ${isErr && t.error ? `<div class="task-error-text">${escapeHtml(t.error)}</div>` : ""}
            </div>
            <div class="task-actions">${actionsHtml}</div>
          </div>
        `;
      })
      .join("");
  }

  // ---------- History Library ----------

  async function refreshHistory() {
    try {
      const data = await api("/api/history");
      state.history = data.items || [];
      for (const item of state.history) {
        if (item.status === "completed") prevCompletedIds.add(item.id);
      }
      renderHistory();
    } catch {
      // ignore
    }
  }

  function renderHistory() {
    const query = state.historyQuery.trim().toLowerCase();
    const filtered = state.history.filter((item) => {
      if (state.historyFilter !== "all" && item.mode !== state.historyFilter) return false;
      if (query && !(item.title || "").toLowerCase().includes(query)) return false;
      return true;
    });

    el.historyCount.textContent = String(state.history.length);

    if (!filtered.length) {
      el.historyGrid.innerHTML = "";
      el.historyEmpty.classList.remove("hidden");
      return;
    }

    el.historyEmpty.classList.add("hidden");
    el.historyGrid.innerHTML = filtered
      .map((item) => {
        const exists = item.file_exists !== false;
        const ext = (item.ext || (item.mode === "audio" ? "mp3" : "mp4")).toUpperCase();
        const thumb = item.thumbnail
          ? `<img src="${escapeHtml(item.thumbnail)}" alt="" loading="lazy" />`
          : `<div class="thumb-placeholder"><svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><polygon points="5 3 19 12 5 21 5 3"/></svg></div>`;
        return `
          <article class="history-card" data-id="${escapeHtml(item.id)}">
            <div class="history-thumb-wrap" data-action="${exists ? "preview" : ""}" data-id="${escapeHtml(item.id)}">
              ${thumb}
              <span class="history-ext-badge">${escapeHtml(ext)}</span>
              ${item.filesize_text ? `<span class="history-size-badge">${escapeHtml(item.filesize_text)}</span>` : ""}
              ${
                exists
                  ? `<div class="play-overlay">
                      <div class="play-circle">
                        <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><polygon points="7 4 20 12 7 20 7 4"/></svg>
                      </div>
                    </div>`
                  : ""
              }
            </div>
            <div class="history-body">
              <div class="history-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
              <div class="history-meta">
                <span>${escapeHtml(item.platform || "视频")} · ${escapeHtml(item.quality_label || ext)}</span>
                <span>${escapeHtml(formatRelativeTime(item.completed_at || item.created_at))}</span>
              </div>
              <div class="history-actions">
                <div class="history-actions-left">
                  ${
                    exists
                      ? `
                        <button type="button" class="icon-sm-btn" title="在线预览播放" data-action="preview" data-id="${escapeHtml(item.id)}">
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>
                        </button>
                        <a class="icon-sm-btn" title="浏览器另存为" href="/api/files/${escapeHtml(item.id)}/download" download>
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                        </a>
                        <button type="button" class="icon-sm-btn" title="打开本地所在文件夹" data-action="reveal" data-id="${escapeHtml(item.id)}">
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
                        </button>
                      `
                      : `<span class="missing-tag">本地文件已移除</span>`
                  }
                </div>
                <button type="button" class="icon-sm-btn danger" title="删除记录" data-action="delete-history" data-id="${escapeHtml(item.id)}">
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>
                </button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  // ---------- Player Modal ----------

  function findRecordById(id) {
    return (
      state.history.find((i) => i.id === id) ||
      state.tasks.find((t) => t.id === id) ||
      null
    );
  }

  function openPlayerModal(id) {
    const item = findRecordById(id);
    if (!item) return;

    state.currentPlayerId = id;
    const isAudio = item.mode === "audio" || ["mp3", "m4a", "wav", "flac"].includes((item.ext || "").toLowerCase());
    const streamUrl = `/api/files/${encodeURIComponent(id)}/stream`;
    const downloadUrl = `/api/files/${encodeURIComponent(id)}/download`;

    el.playerModalTitle.textContent = item.title || "媒体预览";
    el.playerModalBadge.textContent = (item.ext || (isAudio ? "MP3" : "MP4")).toUpperCase();
    el.playerModalMeta.textContent = `${item.platform || "本地文件"} · ${item.filesize_text || ""}`;
    el.playerDownloadLink.href = downloadUrl;

    if (isAudio) {
      el.videoPlayer.pause();
      el.videoPlayer.removeAttribute("src");
      el.videoPlayer.classList.add("hidden");
      el.audioPlayerWrap.classList.remove("hidden");
      el.audioCoverImg.src = item.thumbnail || "";
      el.audioPlayer.src = streamUrl;
      el.audioPlayer.play().catch(() => {});
    } else {
      el.audioPlayer.pause();
      el.audioPlayer.removeAttribute("src");
      el.audioPlayerWrap.classList.add("hidden");
      el.videoPlayer.classList.remove("hidden");
      el.videoPlayer.src = streamUrl;
      el.videoPlayer.play().catch(() => {});
    }

    el.playerModal.classList.remove("hidden");
  }

  function closePlayerModal() {
    el.videoPlayer.pause();
    el.videoPlayer.removeAttribute("src");
    el.videoPlayer.load();
    el.audioPlayer.pause();
    el.audioPlayer.removeAttribute("src");
    el.audioPlayer.load();
    el.playerModal.classList.add("hidden");
    state.currentPlayerId = null;
  }

  // ---------- Settings Modal ----------

  async function openSettingsModal() {
    try {
      const cfg = await api("/api/settings");
      el.settingDownloadDir.value = cfg.download_dir || "";
      el.settingCookies.value = cfg.cookies_from_browser || "none";
      el.settingProxy.value = cfg.proxy || "";
      el.settingsModal.classList.remove("hidden");
    } catch (err) {
      showToast(err.message || "无法加载设置", "error");
    }
  }

  function closeSettingsModal() {
    el.settingsModal.classList.add("hidden");
  }

  async function handleSaveSettings(e) {
    e.preventDefault();
    try {
      await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({
          download_dir: el.settingDownloadDir.value.trim(),
          cookies_from_browser: el.settingCookies.value,
          proxy: el.settingProxy.value.trim(),
        }),
      });
      closeSettingsModal();
      checkHealth();
      showToast("偏好设置已保存", "success");
    } catch (err) {
      showToast(err.message || "保存设置失败", "error");
    }
  }

  // ---------- Action Delegation ----------

  async function handleDelegatedAction(action, id) {
    if (!action || !id) return;
    if (action === "preview") {
      openPlayerModal(id);
    } else if (action === "reveal") {
      try {
        await api(`/api/files/${encodeURIComponent(id)}/reveal`, { method: "POST" });
      } catch (err) {
        showToast(err.message || "无法打开目录", "error");
      }
    } else if (action === "cancel-task") {
      try {
        await api(`/api/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST" });
        showToast("正在取消下载任务...");
        refreshTasks();
      } catch (err) {
        showToast(err.message || "取消失败", "error");
      }
    } else if (action === "dismiss-task") {
      try {
        await api(`/api/history/${encodeURIComponent(id)}`, { method: "DELETE" });
        refreshTasks();
      } catch {
        // ignore
      }
    } else if (action === "delete-history") {
      const removeLocal = window.confirm("是否同时删除硬盘上的本地视频文件？\n\n点击「确定」：删除记录并删除本地文件\n点击「取消」：仅移除此条历史记录（保留本地文件）");
      try {
        await api(`/api/history/${encodeURIComponent(id)}?delete_file=${removeLocal}`, {
          method: "DELETE",
        });
        showToast(removeLocal ? "已删除记录与本地文件" : "已从历史记录中移除", "success");
        refreshHistory();
        refreshTasks();
      } catch (err) {
        showToast(err.message || "删除失败", "error");
      }
    }
  }

  // ---------- Event Listeners ----------

  el.urlInput.addEventListener("input", () => {
    el.clearInputBtn.classList.toggle("hidden", !el.urlInput.value.trim());
    if (!el.urlInput.value.trim()) {
      el.parseError.classList.add("hidden");
    }
  });

  el.clearInputBtn.addEventListener("click", () => {
    el.urlInput.value = "";
    el.clearInputBtn.classList.add("hidden");
    el.parseError.classList.add("hidden");
    el.urlInput.focus();
  });

  el.pasteBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (!text || !text.trim()) {
        showToast("剪贴板为空，请先复制视频链接", "error");
        return;
      }
      el.urlInput.value = text.trim();
      el.clearInputBtn.classList.remove("hidden");
      showToast("已读取剪贴板，正在解析...");
      handleParse(text.trim());
    } catch {
      el.urlInput.focus();
      showToast("请直接在输入框按 Ctrl+V 粘贴链接");
    }
  });

  el.parseForm.addEventListener("submit", (e) => {
    e.preventDefault();
    handleParse();
  });

  el.closeResultBtn.addEventListener("click", () => {
    el.resultCard.classList.add("hidden");
    state.parsed = null;
  });

  el.modeVideoBtn.addEventListener("click", () => {
    state.selectedMode = "video";
    state.selectedQualityId = null;
    updateModeButtons();
    renderQualityOptions();
    el.resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });

  el.modeAudioBtn.addEventListener("click", () => {
    state.selectedMode = "audio";
    state.selectedQualityId = null;
    updateModeButtons();
    renderQualityOptions();
    el.resultCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });

  el.qualityGrid.addEventListener("click", (e) => {
    const card = e.target.closest(".quality-card");
    if (!card) return;
    state.selectedQualityId = card.dataset.qid;
    renderQualityOptions();
  });

  el.startDownloadBtn.addEventListener("click", handleStartDownload);

  el.activeTasksList.addEventListener("click", (e) => {
    const target = e.target.closest("[data-action]");
    if (!target) return;
    handleDelegatedAction(target.dataset.action, target.dataset.id);
  });

  el.historyGrid.addEventListener("click", (e) => {
    const target = e.target.closest("[data-action]");
    if (!target) return;
    handleDelegatedAction(target.dataset.action, target.dataset.id);
  });

  el.historyFilterPills.addEventListener("click", (e) => {
    const pill = e.target.closest(".filter-pill");
    if (!pill) return;
    state.historyFilter = pill.dataset.filter;
    el.historyFilterPills.querySelectorAll(".filter-pill").forEach((b) =>
      b.classList.toggle("active", b === pill)
    );
    renderHistory();
  });

  el.historySearch.addEventListener("input", () => {
    state.historyQuery = el.historySearch.value;
    renderHistory();
  });

  el.openDownloadsBtn.addEventListener("click", async () => {
    try {
      await api("/api/open-downloads", { method: "POST" });
    } catch (err) {
      showToast(err.message || "打开目录失败", "error");
    }
  });

  el.openSettingsBtn.addEventListener("click", openSettingsModal);
  el.closeSettingsBtn.addEventListener("click", closeSettingsModal);
  el.cancelSettingsBtn.addEventListener("click", closeSettingsModal);
  el.settingsForm.addEventListener("submit", handleSaveSettings);

  el.closePlayerBtn.addEventListener("click", closePlayerModal);
  el.playerRevealBtn.addEventListener("click", () => {
    if (state.currentPlayerId) {
      handleDelegatedAction("reveal", state.currentPlayerId);
    }
  });

  el.playerModal.addEventListener("click", (e) => {
    if (e.target === el.playerModal) closePlayerModal();
  });

  el.settingsModal.addEventListener("click", (e) => {
    if (e.target === el.settingsModal) closeSettingsModal();
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      el.urlInput.focus();
      el.urlInput.select();
    } else if (e.key === "Escape") {
      if (!el.playerModal.classList.contains("hidden")) closePlayerModal();
      if (!el.settingsModal.classList.contains("hidden")) closeSettingsModal();
    }
  });

  // Initial Load
  checkHealth();
  refreshHistory();
  refreshTasks().then(() => {
    if (state.tasks.some((t) => ["queued", "downloading", "processing"].includes(t.status))) {
      startPolling();
    }
  });
})();
