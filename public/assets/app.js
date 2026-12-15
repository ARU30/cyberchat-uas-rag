"use strict";

const state = {
  history: [],
  attachments: [],
  busy: false,
  uploading: false,
  maxUploadMb: 4,
  serverLlmConfigured: false,
  strictGrounding: true,
  useReranker: true,
  activeView: "chat",
  evalData: null,
  evalFilter: "all",
  sourceLabels: {},
  stats: null,
  toastTimer: null,
};

const MAX_ATTACHMENTS = 3;
const ALLOWED_EXTENSIONS = [".pdf", ".docx", ".md", ".markdown", ".txt", ".csv"];

const UPLOAD_ICON = `
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M12 16V4m0 0-4 4m4-4 4 4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`;

const DOC_ICON = `
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M14 2H7a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7l-5-5Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>
    <path d="M14 2v5h5" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>
  </svg>`;

const SHIELD_ICON = `
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M12 2.5 4.5 5.4v5.9c0 4.6 3.1 8.9 7.5 10.2 4.4-1.3 7.5-5.6 7.5-10.2V5.4L12 2.5Z" stroke="currentColor" stroke-width="1.5"/>
    <path d="m8.6 11.8 2.3 2.3 4.5-4.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`;

const $ = (selector) => document.querySelector(selector);

document.addEventListener("DOMContentLoaded", init);

async function init() {
  clearLegacyBrowserKey();
  bindEvents();
  await loadStats();
  loadNews(false);
  window.setInterval(loadStats, 30000);
  $("#input").focus();
}

function clearLegacyBrowserKey() {
  try {
    window.localStorage.removeItem("cyberchat_google_ai_key");
    window.localStorage.removeItem("cyberchat_google_ai_model");
  } catch (_) {
    /* localStorage mungkin dibatasi */
  }
}

function bindEvents() {
  $("#chatForm").addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage();
  });

  $("#newChat").addEventListener("click", newChat);
  $("#menuBtn").addEventListener("click", () => {
    document.body.classList.toggle("sidebar-open");
  });
  $("#backdrop").addEventListener("click", closeSidebar);

  $("#input").addEventListener("input", () => {
    autoResize($("#input"));
    updateSendState();
  });

  $("#input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendMessage();
    }
  });

  document.querySelectorAll("[data-suggestion]").forEach((button) => {
    button.addEventListener("click", () => {
      if (state.busy) return;
      const input = $("#input");
      input.value = button.dataset.suggestion || "";
      autoResize(input);
      updateSendState();
      sendMessage();
    });
  });

  $("#attachBtn").addEventListener("click", openFilePicker);

  const strictToggle = $("#strictGroundingToggle");
  if (strictToggle) {
    strictToggle.addEventListener("change", () => {
      state.strictGrounding = Boolean(strictToggle.checked);
      const badge = $("#ragModeBadge");
      if (badge) {
        badge.textContent = state.strictGrounding ? "Strict" : "Bebas";
        badge.classList.toggle("warn", !state.strictGrounding);
      }
      showToast(
        state.strictGrounding
          ? "Mode Strict Grounded RAG aktif (anti-halusinasi & tolak OOD)."
          : "Mode eksplorasi bebas aktif."
      );
    });
  }

  const rerankToggle = $("#rerankerToggle");
  if (rerankToggle) {
    rerankToggle.addEventListener("change", () => {
      state.useReranker = Boolean(rerankToggle.checked);
      showToast(
        state.useReranker
          ? "RL Adaptive Re-ranking diaktifkan."
          : "RL Re-ranking dinonaktifkan (Hybrid RRF murni)."
      );
    });
  }

  document.querySelectorAll(".view-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view || "chat"));
  });

  const refreshEvalBtn = $("#refreshEvalBtn");
  if (refreshEvalBtn) {
    refreshEvalBtn.addEventListener("click", () => loadEvaluation(true));
  }

  const evalFilters = $("#evalFilters");
  if (evalFilters) {
    evalFilters.addEventListener("click", (event) => {
      const btn = event.target.closest(".eval-filter");
      if (!btn) return;
      state.evalFilter = btn.dataset.filter || "all";
      evalFilters.querySelectorAll(".eval-filter").forEach((el) => {
        el.classList.toggle("active", el === btn);
      });
      if (state.evalData) renderEvalQuestions(state.evalData);
    });
  }

  const refreshNewsBtn = $("#refreshNewsBtn");
  if (refreshNewsBtn) {
    refreshNewsBtn.addEventListener("click", () => loadNews(true));
  }

  $("#fileInput").addEventListener("change", async (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (file) {
      await handleFileUpload(file);
    }
  });

  bindDragAndDrop();

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSidebar();
  });
}

function openFilePicker() {
  if (state.busy || state.uploading) {
    showToast("Tunggu proses saat ini selesai dulu.");
    return;
  }
  $("#fileInput").click();
}

function bindDragAndDrop() {
  const area = $("#mainArea");
  if (!area) return;
  let depth = 0;

  area.addEventListener("dragenter", (event) => {
    if (!event.dataTransfer || !Array.from(event.dataTransfer.types || []).includes("Files")) {
      return;
    }
    event.preventDefault();
    depth += 1;
    area.classList.add("drag-active");
  });

  area.addEventListener("dragover", (event) => {
    if (!event.dataTransfer || !Array.from(event.dataTransfer.types || []).includes("Files")) {
      return;
    }
    event.preventDefault();
  });

  area.addEventListener("dragleave", (event) => {
    if (!area.classList.contains("drag-active")) return;
    event.preventDefault();
    depth = Math.max(0, depth - 1);
    if (depth === 0) {
      area.classList.remove("drag-active");
    }
  });

  area.addEventListener("drop", async (event) => {
    event.preventDefault();
    depth = 0;
    area.classList.remove("drag-active");
    const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
    if (file) {
      await handleFileUpload(file);
    }
  });
}

async function handleFileUpload(file) {
  if (state.busy || state.uploading) {
    showToast("Tunggu proses saat ini selesai dulu.");
    return;
  }

  const lowerName = (file.name || "").toLowerCase();
  const allowed = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
  if (!allowed) {
    showToast("Format tidak didukung. Gunakan .pdf, .docx, .md, .txt, atau .csv.");
    return;
  }

  const maxBytes = (state.maxUploadMb || 4) * 1024 * 1024;
  if (file.size > maxBytes) {
    showToast(`Ukuran file maksimal ${state.maxUploadMb} MB.`);
    return;
  }

  const existingIndex = state.attachments.findIndex((item) => item.title === file.name);
  if (existingIndex === -1 && state.attachments.length >= MAX_ATTACHMENTS) {
    showToast(`Maksimal ${MAX_ATTACHMENTS} dokumen lampiran per sesi chat.`);
    return;
  }

  state.uploading = true;
  updateSendState();
  showToast(`Membaca dokumen "${file.name}"…`);

  try {
    const formData = new FormData();
    formData.append("file", file);

    const response = await fetchWithTimeout(
      "/api/chat/document",
      {
        method: "POST",
        body: formData,
      },
      60000
    );

    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = await response.json();
        if (body && body.detail) {
          detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
        }
      } catch (_) {
        /* biarkan pesan default */
      }
      throw new Error(detail);
    }

    const doc = await response.json();
    if (existingIndex >= 0) {
      state.attachments[existingIndex] = doc;
    } else {
      state.attachments.push(doc);
    }
    renderAttachments();

    const topicCount = Array.isArray(doc.owasp_topics) ? doc.owasp_topics.length : 0;
    const topicSuffix = topicCount ? ` · ${topicCount} topik keamanan terdeteksi` : "";
    showToast(`"${doc.title}" siap dibahas (${doc.chunks} potongan${topicSuffix}).`);

    state.uploading = false;
    updateSendState();

    // Jika kotak pesan masih kosong, langsung minta CyberGuard menganalisis dokumen yang diunggah.
    if (!$("#input").value.trim()) {
      const prompt = `Analisis dan ringkas dokumen "${doc.title}" yang baru saya unggah ini, soroti ancaman/insiden utama, dampak risiko, serta rekomendasi mitigasi keamanan sibernya.`;
      await sendMessage(prompt, {
        displayText: `Tolong analisis dan ringkas dokumen "${doc.title}".`,
        attachedTitles: [doc.title],
      });
    } else {
      $("#input").focus();
    }
  } catch (error) {
    const message =
      error && error.name === "AbortError"
        ? "Waktu unggah habis. Coba file yang lebih ringkas."
        : (error && error.message) || "Gagal membaca dokumen.";
    showToast(message);
  } finally {
    state.uploading = false;
    updateSendState();
  }
}

function renderAttachments() {
  const bar = $("#attachmentBar");
  if (!bar) return;
  bar.replaceChildren();

  if (!state.attachments.length) {
    bar.hidden = true;
    return;
  }

  bar.hidden = false;
  state.attachments.forEach((doc, index) => {
    const chip = document.createElement("div");
    chip.className = "attachment-chip";

    const icon = document.createElement("span");
    icon.className = "attachment-icon";
    icon.innerHTML = DOC_ICON;

    const info = document.createElement("div");
    info.className = "attachment-info";

    const name = document.createElement("strong");
    name.textContent = doc.title;

    const meta = document.createElement("small");
    const parts = [`${formatNumber(doc.chunks)} potongan`];
    if (doc.truncated) parts.push("dipotong sebagian");
    if (Array.isArray(doc.owasp_topics) && doc.owasp_topics.length) {
      const count = doc.owasp_topics.length;
      parts.push(`${count} topik keamanan terdeteksi`);
    }
    meta.textContent = parts.join(" · ");

    info.append(name, meta);

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "attachment-remove";
    removeBtn.setAttribute("aria-label", `Hapus lampiran ${doc.title}`);
    removeBtn.textContent = "×";
    removeBtn.addEventListener("click", () => {
      if (state.busy || state.uploading) return;
      state.attachments.splice(index, 1);
      renderAttachments();
      showToast(`Lampiran "${doc.title}" dilepas dari sesi.`);
    });

    chip.append(icon, info, removeBtn);
    bar.append(chip);
  });
}

async function sendMessage(overrideText = null, options = {}) {
  if (state.busy || state.uploading) return;
  const input = $("#input");
  const text = overrideText !== null ? String(overrideText).trim() : input.value.trim();
  if (!text) return;

  const history = state.history.slice(-8);
  const activeAttachments = state.attachments.map(({ title, content }) => ({ title, content }));
  const attachedTitles = options.attachedTitles || activeAttachments.map((item) => item.title);
  const displayText = options.displayText || text;

  state.history.push({ role: "user", content: text });

  if (overrideText === null) {
    input.value = "";
    autoResize(input);
  }
  updateSendState();
  closeSidebar();
  hideWelcome();
  appendUser(displayText, attachedTitles);

  setBusy(true);
  const typing = showTyping(activeAttachments.length > 0);

  try {
    const response = await fetchWithTimeout(
      "/api/chat",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          history,
          attachments: activeAttachments,
          strict_grounding: state.strictGrounding,
          use_reranker: state.useReranker,
        }),
      },
      90000
    );

    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = await response.json();
        if (body && body.detail) {
          detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
        }
      } catch (_) {
        /* biarkan pesan default */
      }
      throw new Error(detail);
    }

    const data = await response.json();
    typing.remove();
    appendAssistant(data, text);
    state.history.push({ role: "assistant", content: data.answer });
    loadStats();
  } catch (error) {
    typing.remove();
    const message =
      error && error.name === "AbortError"
        ? "Waktu tunggu habis. Coba lagi dengan pertanyaan yang lebih singkat."
        : (error && error.message) || "Tidak dapat menghubungi server.";
    appendError(message);
  } finally {
    setBusy(false);
    input.focus();
  }
}

async function fetchWithTimeout(url, options, timeoutMs) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    window.clearTimeout(timer);
  }
}

function setBusy(busy) {
  state.busy = busy;
  document.body.classList.toggle("busy", busy);
  $("#input").disabled = busy;
  updateSendState();
}

function updateSendState() {
  const hasText = Boolean($("#input").value.trim());
  const locked = state.busy || state.uploading;
  $("#sendBtn").disabled = locked || !hasText;
  const attachBtn = $("#attachBtn");
  if (attachBtn) {
    attachBtn.disabled = locked;
    attachBtn.classList.toggle("uploading", state.uploading);
  }
}

function autoResize(element) {
  element.style.height = "auto";
  element.style.height = `${Math.min(element.scrollHeight, 160)}px`;
}

function newChat() {
  if (state.busy || state.uploading) {
    showToast("Tunggu proses selesai dulu.");
    return;
  }
  state.history = [];
  state.attachments = [];
  renderAttachments();
  document.querySelectorAll("#messages .msg").forEach((element) => element.remove());
  $("#welcome").hidden = false;
  $("#input").value = "";
  autoResize($("#input"));
  updateSendState();
  $("#messages").scrollTo({ top: 0, behavior: "smooth" });
  $("#input").focus();
  closeSidebar();
  showToast("Percakapan baru dimulai.");
}

function hideWelcome() {
  $("#welcome").hidden = true;
}

function appendUser(text, attachedTitles = []) {
  const article = document.createElement("article");
  article.className = "msg user";
  const body = document.createElement("div");
  body.className = "msg-body";
  const bubble = document.createElement("div");
  bubble.className = "bubble";

  if (Array.isArray(attachedTitles) && attachedTitles.length) {
    const tags = document.createElement("div");
    tags.className = "user-attachments";
    attachedTitles.forEach((title) => {
      const tag = document.createElement("span");
      tag.className = "user-attachment-pill";
      tag.textContent = title;
      tags.append(tag);
    });
    bubble.append(tags);
  }

  const copy = document.createElement("div");
  copy.textContent = text;
  bubble.append(copy);

  body.append(bubble);
  article.append(body);
  $("#messages").append(article);
  scrollToBottom();
}

function assistantShell() {
  const article = document.createElement("article");
  article.className = "msg assistant";
  const avatar = document.createElement("span");
  avatar.className = "avatar";
  avatar.setAttribute("aria-hidden", "true");
  avatar.innerHTML = SHIELD_ICON;
  const body = document.createElement("div");
  body.className = "msg-body";
  article.append(avatar, body);
  $("#messages").append(article);
  return article;
}

function appendAssistant(data, originalQuery = "") {
  const article = assistantShell();
  const body = article.querySelector(".msg-body");

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  const content = document.createElement("div");
  content.className = "md";
  content.innerHTML = renderMarkdown(data.answer || "");
  bubble.append(content);
  body.append(bubble);

  if (data.mode === "guide") {
    const actions = document.createElement("div");
    actions.className = "guide-actions";

    const uploadBtn = document.createElement("button");
    uploadBtn.type = "button";
    uploadBtn.className = "inline-upload-btn";
    uploadBtn.innerHTML = `${UPLOAD_ICON}<span>Unggah Dokumen (.pdf / .docx / .md / .txt / .csv)</span>`;
    uploadBtn.addEventListener("click", openFilePicker);
    actions.append(uploadBtn);

    const badge = document.createElement("span");
    badge.className = "mode-badge guide";
    badge.textContent = "Panduan unggah";
    actions.append(badge);

    body.append(actions);
  } else {
    const badgeRow = document.createElement("div");
    badgeRow.className = "mode-badges-row";
    if (data.mode === "refused") {
      const badge = document.createElement("span");
      badge.className = "mode-badge refused";
      badge.textContent = "Out-of-Domain Ditolak · Anti-Halusinasi";
      badgeRow.append(badge);
    } else if (data.grounded) {
      const badge = document.createElement("span");
      badge.className = "mode-badge grounded";
      badge.textContent = data.reranked ? "Strict Grounded RAG · RL Re-ranked" : "Strict Grounded RAG";
      badgeRow.append(badge);
    }
    if (data.mode === "extractive" || data.mode === "fallback") {
      const badge = document.createElement("span");
      badge.className = "mode-badge";
      badge.textContent =
        data.mode === "fallback" ? "Fallback database lokal" : "Mode ekstraktif lokal (terverifikasi konteks)";
      badgeRow.append(badge);
    }
    if (badgeRow.childElementCount) {
      body.append(badgeRow);
    }
  }

  if (Array.isArray(data.citations) && data.citations.length) {
    body.append(renderSources(data.citations));
  }

  if (originalQuery && data.mode !== "guide") {
    body.append(renderFeedbackBar(originalQuery, data.citations || []));
  }

  const sources = Array.isArray(data.citations) ? data.citations.length : 0;
  const seconds = ((Number(data.latency_ms) || 0) / 1000).toFixed(1);
  const confText =
    typeof data.confidence === "number" ? ` · skor ${(data.confidence * 100).toFixed(0)}%` : "";
  const meta = document.createElement("div");
  meta.className = "msg-meta";
  if (data.mode === "guide") {
    meta.textContent = `Panduan interaktif · ${seconds} dtk`;
  } else if (data.mode === "refused") {
    meta.textContent = `OOD Guard aktif${confText} · ${seconds} dtk`;
  } else if (data.mode === "llm") {
    const cits = Array.isArray(data.citations) ? data.citations : [];
    const engines = [];
    const activeProviders = Array.isArray(state.stats && state.stats.ai_providers)
      ? state.stats.ai_providers.filter((p) => p.configured)
      : [];
    const hasGemini = activeProviders.some((p) => p.id === "gemini") || !activeProviders.length;
    if (hasGemini) {
      const hasLiveSearch = cits.some((item) => item.source === "gemini-search");
      engines.push(hasLiveSearch ? "Gemini + Google Search" : "Google Gemini");
    }
    if (cits.some((item) => item.source === "openrouter-ai")) engines.push("OpenRouter Free");
    if (cits.some((item) => item.source === "deepseek-ai")) engines.push("DeepSeek");
    if (cits.some((item) => item.source === "qwen-ai")) engines.push("Qwen");
    const engineLabel = engines.length > 1 ? `Multi-AI (${engines.join(" + ")})` : engines[0] || "AI";
    meta.textContent = sources
      ? `${engineLabel} · ${sources} sumber${confText} · ${seconds} dtk`
      : `${engineLabel}${confText} · ${seconds} dtk`;
  } else {
    meta.textContent = `${sources} chunk terambil${confText} · ${seconds} dtk`;
  }
  body.append(meta);

  scrollToBottom();
}

function renderFeedbackBar(query, citations) {
  const row = document.createElement("div");
  row.className = "feedback-row";

  const label = document.createElement("span");
  label.textContent = "RL Feedback:";

  const upBtn = document.createElement("button");
  upBtn.type = "button";
  upBtn.className = "feedback-btn";
  upBtn.textContent = "👍 Relevan (+1)";

  const downBtn = document.createElement("button");
  downBtn.type = "button";
  downBtn.className = "feedback-btn";
  downBtn.textContent = "👎 Kurang Tepat (-1)";

  const sendFeedback = async (helpful, clickedBtn) => {
    upBtn.disabled = true;
    downBtn.disabled = true;
    clickedBtn.classList.add("selected");
    try {
      const res = await fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query,
          helpful,
          citation_titles: citations.map((c) => c.title).slice(0, 6),
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const out = await res.json();
      renderRlWeightsMini(out.weights);
      showToast(
        `Bobot RL diperbarui (reward ${out.reward > 0 ? "+1" : "-1"}, total ${out.total_feedback} feedback).`
      );
    } catch (_) {
      showToast("Gagal mengirim umpan balik RL.");
      upBtn.disabled = false;
      downBtn.disabled = false;
      clickedBtn.classList.remove("selected");
    }
  };

  upBtn.addEventListener("click", () => sendFeedback(true, upBtn));
  downBtn.addEventListener("click", () => sendFeedback(false, downBtn));

  row.append(label, upBtn, downBtn);
  return row;
}

function showTyping(hasAttachments = false) {
  const article = assistantShell();
  const body = article.querySelector(".msg-body");
  const typing = document.createElement("div");
  typing.className = "typing";
  const aiActive = Boolean(state.serverLlmConfigured);
  let label = "Mencari di basis pengetahuan…";
  if (aiActive && hasAttachments) {
    label = "Sedang menganalisis dokumen..sabar";
  } else if (aiActive) {
    label = "Sedang menyiapkan jawaban..sabar";
  } else if (hasAttachments) {
    label = "Menganalisis dokumen lampiran…";
  }
  typing.innerHTML = `<span></span><span></span><span></span><em>${label}</em>`;
  body.append(typing);
  scrollToBottom();
  return article;
}

function appendError(message) {
  const article = assistantShell();
  const body = article.querySelector(".msg-body");
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  const paragraph = document.createElement("p");
  paragraph.className = "error-text";
  paragraph.textContent = `Maaf, permintaan gagal: ${message}`;
  bubble.append(paragraph);
  body.append(bubble);
  scrollToBottom();
}

function renderSources(citations) {
  const wrapper = document.createElement("div");
  wrapper.className = "sources";

  const heading = document.createElement("div");
  heading.className = "sources-head";
  heading.textContent = `Sumber (${citations.length})`;
  wrapper.append(heading);

  const grid = document.createElement("div");
  grid.className = "source-grid";

  citations.forEach((citation) => {
    const card = document.createElement(citation.url ? "a" : "div");
    card.className = "source-card";
    if (citation.url) {
      card.href = citation.url;
      card.target = "_blank";
      card.rel = "noopener noreferrer";
    }

    const top = document.createElement("div");
    top.className = "source-card-top";
    const index = document.createElement("span");
    index.className = "source-index";
    index.textContent = `[${citation.index}]`;
    const kind = document.createElement("span");
    kind.className = "source-kind";
    kind.textContent = state.sourceLabels[citation.source] || citation.source || "sumber";
    top.append(index, kind);

    if (typeof citation.score === "number") {
      const scoreEl = document.createElement("span");
      scoreEl.className = "source-score";
      scoreEl.textContent = `skor ${citation.score.toFixed(2)}`;
      top.append(scoreEl);
    }

    const title = document.createElement("strong");
    title.textContent = citation.title || "Sumber";

    const snippet = document.createElement("p");
    snippet.textContent = citation.snippet || "";

    card.append(top, title);
    if (citation.heading) {
      const headingEl = document.createElement("span");
      headingEl.className = "source-heading";
      headingEl.textContent = citation.heading;
      card.append(headingEl);
    }
    card.append(snippet);

    if (citation.url) {
      const link = document.createElement("span");
      link.className = "source-link";
      link.textContent = "Buka sumber ↗";
      card.append(link);
    }

    grid.append(card);
  });

  wrapper.append(grid);
  return wrapper;
}

function scrollToBottom() {
  const messages = $("#messages");
  window.requestAnimationFrame(() => {
    messages.scrollTo({ top: messages.scrollHeight, behavior: "smooth" });
  });
}

/* ------------------------------------------------------------- markdown */

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderInline(value) {
  return value
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
    .replace(/~~([^~]+)~~/g, "<del>$1</del>")
    .replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
    )
    .replace(/\[(\d{1,2})\]/g, '<span class="cite-ref">[$1]</span>');
}

function renderMarkdown(source) {
  if (!source) return "";

  const codeBlocks = [];
  let text = String(source).replace(/\r\n?/g, "\n");

  text = text.replace(/```([\w.+-]*)[^\n]*\n([\s\S]*?)```/g, (_, language, code) => {
    const index = codeBlocks.length;
    const languageClass = language ? ` class="language-${escapeHtml(language)}"` : "";
    codeBlocks.push(
      `<pre><code${languageClass}>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`
    );
    return `\n\u0000CODE${index}\u0000\n`;
  });

  text = escapeHtml(text);
  const lines = text.split("\n");
  const output = [];
  let paragraph = [];
  let listType = null;

  const flushParagraph = () => {
    if (paragraph.length) {
      output.push(`<p>${paragraph.join("<br>")}</p>`);
      paragraph = [];
    }
  };

  const closeList = () => {
    if (listType) {
      output.push(`</${listType}>`);
      listType = null;
    }
  };

  const openList = (type) => {
    if (listType !== type) {
      closeList();
      output.push(`<${type}>`);
      listType = type;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();

    if (!line) {
      flushParagraph();
      closeList();
      continue;
    }

    const codeMatch = line.match(/^\u0000CODE(\d+)\u0000$/);
    if (codeMatch) {
      flushParagraph();
      closeList();
      output.push(codeBlocks[Number(codeMatch[1])] || "");
      continue;
    }

    const headingMatch = line.match(/^(#{1,6})\s+(.*)$/);
    if (headingMatch) {
      flushParagraph();
      closeList();
      const level = headingMatch[1].length;
      output.push(`<h${level}>${renderInline(headingMatch[2])}</h${level}>`);
      continue;
    }

    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(line)) {
      flushParagraph();
      closeList();
      output.push("<hr>");
      continue;
    }

    if (/^>\s?/.test(line)) {
      flushParagraph();
      closeList();
      output.push(`<blockquote>${renderInline(line.replace(/^>\s?/, ""))}</blockquote>`);
      continue;
    }

    const ordered = line.match(/^(\d+)[.)]\s+(.*)$/);
    const unordered = line.match(/^[-*+]\s+(.*)$/);
    if (ordered || unordered) {
      flushParagraph();
      const type = ordered ? "ol" : "ul";
      openList(type);
      output.push(`<li>${renderInline(ordered ? ordered[2] : unordered[1])}</li>`);
      continue;
    }

    closeList();
    paragraph.push(renderInline(line));
  }

  flushParagraph();
  closeList();
  return output.join("\n");
}

/* ------------------------------------------------------------------ news */

async function loadNews(forceRefresh = false) {
  const feed = $("#newsFeed");
  const updated = $("#newsUpdated");
  const refreshBtn = $("#refreshNewsBtn");
  if (!feed) return;

  if (refreshBtn) {
    refreshBtn.disabled = true;
    refreshBtn.textContent = "Memuat…";
  }
  if (forceRefresh || !feed.querySelector(".news-card")) {
    feed.innerHTML =
      '<div class="news-empty">Mengambil berita keamanan siber nasional & internasional terkini…</div>';
  }

  try {
    const url = `/api/news?limit=6${forceRefresh ? "&refresh=true" : ""}`;
    const response = await fetchWithTimeout(url, { cache: "no-store" }, 65000);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    renderNews(data);
    if (data.available && !data.cached) {
      loadStats();
    }
  } catch (error) {
    const msg =
      error && error.name === "AbortError"
        ? "Waktu tunggu habis saat mengambil berita dari Gemini AI. Klik Perbarui untuk mencoba lagi."
        : "Gagal memuat berita keamanan siber terkini.";
    feed.innerHTML = `<div class="news-empty">${escapeHtml(msg)}</div>`;
    if (updated) updated.textContent = "Gagal memuat";
  } finally {
    if (refreshBtn) {
      refreshBtn.disabled = false;
      refreshBtn.textContent = "Perbarui";
    }
  }
}

function renderNews(data) {
  const feed = $("#newsFeed");
  const updated = $("#newsUpdated");
  if (!feed) return;
  feed.replaceChildren();

  const items = Array.isArray(data.items) ? data.items : [];
  if (!data.available || !items.length) {
    const box = document.createElement("div");
    box.className = "news-empty";
    box.textContent =
      data.reason ||
      "Layanan berita keamanan siber Gemini AI sedang belum dikonfigurasi di server.";
    feed.append(box);
    if (updated) updated.textContent = "Server belum dikonfigurasi";
    return;
  }

  if (updated) {
    const stamp = data.generated_at ? relativeTime(data.generated_at) : "baru saja";
    const providers = Array.isArray(data.ai_providers) && data.ai_providers.length
      ? data.ai_providers.join(" + ")
      : data.model || "AI";
    updated.textContent = `Diperbarui ${stamp} · ${providers}`;
  }

  const insightsBar = $("#aiInsightsBar");
  if (insightsBar) {
    insightsBar.replaceChildren();
    const insights = Array.isArray(data.ai_insights) ? data.ai_insights : [];
    if (insights.length) {
      insightsBar.hidden = false;
      insights.forEach((ins) => {
        const box = document.createElement("div");
        box.className = "ai-insight-card";
        const head = document.createElement("div");
        head.className = "ai-insight-head";
        head.textContent = `Rangkuman ${ins.provider} (${ins.model})`;
        const body = document.createElement("p");
        body.textContent = ins.summary;
        box.append(head, body);
        insightsBar.append(box);
      });
    } else {
      insightsBar.hidden = true;
    }
  }

  items.forEach((item) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "news-card";

    const top = document.createElement("div");
    top.className = "news-badges";

    const sev = document.createElement("span");
    const sevKey = String(item.severity || "Info").toLowerCase();
    sev.className = `news-sev sev-${sevKey}`;
    sev.textContent = item.severity || "Info";

    const cat = document.createElement("span");
    cat.className = "news-cat";
    cat.textContent = item.category || "Keamanan Siber";

    top.append(sev, cat);

    if (item.region) {
      const region = document.createElement("span");
      const isNational = item.region === "nasional";
      region.className = `news-region ${isNational ? "region-id" : "region-intl"}`;
      region.textContent = isNational ? "Nasional" : "Internasional";
      top.append(region);
    }

    const title = document.createElement("strong");
    title.textContent = item.title;

    const summary = document.createElement("p");
    summary.textContent = item.summary;

    const foot = document.createElement("div");
    foot.className = "news-card-foot";
    const metaParts = [item.source, item.date].filter(Boolean);
    foot.textContent = metaParts.length ? `${metaParts.join(" · ")} · Klik untuk analisis →` : "Klik untuk analisis →";

    card.append(top, title, summary, foot);
    card.addEventListener("click", () => {
      if (state.busy) return;
      const prompt = `Bahas lebih mendalam berita keamanan siber terkini berikut: "${item.title}" (${item.source || "sumber berita"}, ${item.date || "terbaru"}). Jelaskan kronologi, dampak risiko, indikator deteksi, dan langkah mitigasi defensif yang harus dilakukan.`;
      sendMessage(prompt, {
        displayText: `Analisis berita terkini: ${item.title}`,
      });
    });

    feed.append(card);
  });
}

/* ----------------------------------------------------------------- stats */

async function loadStats() {
  try {
    const response = await fetch("/api/stats", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    state.stats = data;
    state.sourceLabels = data.source_labels || {};
    state.serverLlmConfigured = Boolean(data.llm_configured);
    if (Number(data.max_upload_mb) > 0) {
      state.maxUploadMb = Number(data.max_upload_mb);
    }
    renderStats(data);
  } catch (_) {
    $("#syncDot").className = "dot error";
    $("#syncText").textContent = "Server tidak terjangkau";
    $("#syncDetail").textContent = "Pastikan server FastAPI berjalan.";
    $("#topbarSync").textContent = "server offline";
  }
}

function renderStats(data) {
  const documents = Number(data.documents) || 0;
  const chunks = Number(data.chunks) || 0;
  const sources = Array.isArray(data.sources) ? data.sources : [];

  $("#statDocs").textContent = formatNumber(documents);
  $("#statChunks").textContent = formatNumber(chunks);
  $("#statSources").textContent = formatNumber(sources.length);
  $("#syncInterval").textContent = data.sync_interval_hours || 24;

  renderSourceList(sources, Boolean(data.sync && data.sync.running));
  renderAiProviders(Array.isArray(data.ai_providers) ? data.ai_providers : []);
  if (data.rl_reranker && data.rl_reranker.weights) {
    renderRlWeightsMini(data.rl_reranker.weights);
  }
  renderSync(data);
}

function renderRlWeightsMini(weights) {
  const box = $("#rlWeightsMini");
  if (!box || !weights) return;
  const labels = { rrf: "RRF", dense: "VEC", lexical: "LEX", heading: "HDG", entity: "ENT" };
  box.replaceChildren();
  Object.keys(labels).forEach((key) => {
    const val = Number(weights[key] || 0);
    const pill = document.createElement("div");
    pill.className = "rl-w-pill";
    pill.title = `Bobot RL ${key}: ${(val * 100).toFixed(1)}%`;
    pill.innerHTML = `<span>${labels[key]}</span><strong>${Math.round(val * 100)}%</strong>`;
    box.append(pill);
  });
}

/* ----------------------------------------------------- evaluation dashboard */

function switchView(view) {
  state.activeView = view === "eval" ? "eval" : "chat";
  const isEval = state.activeView === "eval";
  const evalEl = $("#evalDashboard");
  const msgsEl = $("#messages");
  const formEl = $("#chatForm");
  if (evalEl) evalEl.hidden = !isEval;
  if (msgsEl) msgsEl.hidden = isEval;
  if (formEl) formEl.hidden = isEval;
  document.querySelectorAll(".view-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === state.activeView);
  });
  if (isEval && !state.evalData) {
    loadEvaluation(false);
  }
}

async function loadEvaluation(force = false) {
  const sub = $("#evalSubtitle");
  if (force && sub) sub.textContent = "Memuat ulang hasil evaluasi…";
  try {
    const res = await fetch("/api/evaluation", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.evalData = data;
    renderEvaluation(data);
  } catch (_) {
    if (sub) sub.textContent = "Gagal memuat hasil evaluasi dari /api/evaluation.";
  }
}

function pct(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return `${(Number(val) * 100).toFixed(1)}%`;
}

function renderEvaluation(data) {
  const sub = $("#evalSubtitle");
  if (!data || !data.available) {
    if (sub) sub.textContent = (data && data.reason) || "Belum ada hasil evaluasi.";
    return;
  }

  const ds = data.dataset || {};
  const formats = ds.formats
    ? Object.entries(ds.formats)
        .map(([k, v]) => `${v} ${k.toUpperCase()}`)
        .join(", ")
    : "";
  if (sub) {
    sub.textContent = `Dataset: ${ds.documents || 24} dokumen (${formatNumber(ds.total_words || 0)} kata · ${formats}) · Encoder: ${data.embedding_model || "multilingual-e5-small"} · Dievaluasi ${relativeTime(data.generated_at)}`;
  }

  const best = data.best_system || {};
  const kpis = [
    { label: `Recall@${data.top_k || 6}`, value: pct(best.recall_at_k), desc: `1-Hop ${pct(best.single_hop_recall)} · M-Hop ${pct(best.multi_hop_recall)}` },
    { label: "Context Precision", value: pct(best.context_precision), desc: `MRR ${pct(best.mrr)}` },
    { label: "Faithfulness", value: pct(best.faithfulness), desc: "Bebas halusinasi / grounded" },
    { label: "Answer Relevance", value: pct(best.answer_relevance), desc: "Kesamaan semantik + kata kunci" },
    { label: "OOD Rejection", value: pct(best.ood_rejection_accuracy), desc: "Akurasi tolak 5 soal jebakan" },
    { label: "Avg Latency", value: `${best.avg_latency_ms || 0} ms`, desc: "Rata-rata waktu per kueri" },
  ];
  const kpiBox = $("#evalKpis");
  if (kpiBox) {
    kpiBox.innerHTML = kpis
      .map(
        (k) =>
          `<div class="eval-kpi"><small>${escapeHtml(k.label)}</small><strong>${escapeHtml(k.value)}</strong><span>${escapeHtml(k.desc)}</span></div>`
      )
      .join("");
  }

  // 1. Chunking comparison
  const chunkBox = $("#evalChunkingBox");
  if (chunkBox && Array.isArray(data.chunking_comparison)) {
    chunkBox.innerHTML = `
      <table class="eval-table">
        <thead>
          <tr><th>Strategi</th><th>Chunks</th><th>Recall@6</th><th>Ctx Prec</th><th>MRR</th><th>Ans Rel</th></tr>
        </thead>
        <tbody>
          ${data.chunking_comparison
            .map(
              (r) => `
            <tr class="${r.chunk_strategy === "recursive" ? "highlight-row" : ""}">
              <td><strong>${escapeHtml(r.chunk_strategy === "recursive" ? "Recursive Heading-Aware" : "Fixed-Size (Baseline)")}</strong><br><small style="color:var(--faint)">Avg ${r.avg_chunk_chars} kar</small></td>
              <td>${formatNumber(r.chunks_created)}</td>
              <td>${pct(r.recall_at_k)}</td>
              <td>${pct(r.context_precision)}</td>
              <td>${pct(r.mrr)}</td>
              <td>${pct(r.answer_relevance)}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  }

  // 2. RL Weights comparison
  const rlBox = $("#evalRlBox");
  const rlOpt = data.rl_optimization || {};
  if (rlBox && rlOpt.learned_weights) {
    const initW = rlOpt.initial_weights || {};
    const learnedW = (data.rl_reranker && data.rl_reranker.weights) || rlOpt.learned_weights;
    const keys = ["rrf", "dense", "lexical", "heading", "entity"];
    rlBox.innerHTML = `
      <p style="margin:0 0 12px;font-size:12px;color:var(--muted)">${escapeHtml(rlOpt.algorithm || "REINFORCE Policy Gradient")}</p>
      ${keys
        .map((k) => {
          const w0 = Number(initW[k] || 0);
          const w1 = Number(learnedW[k] || 0);
          const diff = ((w1 - w0) * 100).toFixed(1);
          const sign = w1 >= w0 ? "+" : "";
          return `
          <div class="rl-compare-row">
            <code>${k.toUpperCase()}</code>
            <div class="eval-bar-track"><div class="eval-bar-fill" style="width:${Math.min(100, Math.round(w1 * 180))}%"></div></div>
            <span style="font-family:var(--mono);font-size:11px;text-align:right">${(w1 * 100).toFixed(1)}% (${sign}${diff}%)</span>
          </div>`;
        })
        .join("")}`;
  }

  // 3. Ablation table
  const abBox = $("#evalAblationBox");
  if (abBox && Array.isArray(data.ablation_study)) {
    abBox.innerHTML = `
      <table class="eval-table">
        <thead>
          <tr>
            <th>Konfigurasi Sistem</th>
            <th>Recall@6</th>
            <th>Context Precision</th>
            <th>MRR</th>
            <th>Faithfulness</th>
            <th>Answer Relevance</th>
            <th>OOD Rejection</th>
          </tr>
        </thead>
        <tbody>
          ${data.ablation_study
            .map((r, idx) => {
              const isBest = idx === data.ablation_study.length - 1;
              return `
              <tr class="${isBest ? "highlight-row" : ""}">
                <td><strong>${escapeHtml(r.config)}</strong></td>
                <td class="eval-bar-cell">${pct(r.recall_at_k)}<div class="eval-bar-track"><div class="eval-bar-fill" style="width:${Math.round((r.recall_at_k || 0) * 100)}%"></div></div></td>
                <td class="eval-bar-cell">${pct(r.context_precision)}<div class="eval-bar-track"><div class="eval-bar-fill" style="width:${Math.round((r.context_precision || 0) * 100)}%"></div></div></td>
                <td>${pct(r.mrr)}</td>
                <td>${pct(r.faithfulness)}</td>
                <td>${pct(r.answer_relevance)}</td>
                <td>${pct(r.ood_rejection_accuracy)}</td>
              </tr>`;
            })
            .join("")}
        </tbody>
      </table>`;
  }

  renderEvalQuestions(data);
}

function renderEvalQuestions(data) {
  const box = $("#evalQuestionsBox");
  if (!box || !Array.isArray(data.per_question_results)) return;
  const rows = data.per_question_results.filter(
    (r) => state.evalFilter === "all" || r.type === state.evalFilter
  );
  const typeLabels = {
    single_hop: "Single-Hop",
    multi_hop: "Multi-Hop",
    out_of_domain: "Out-of-Domain",
  };

  box.innerHTML = `
    <table class="eval-table">
      <thead>
        <tr>
          <th>ID</th>
          <th>Kategori</th>
          <th>Pertanyaan Uji</th>
          <th>Mode</th>
          <th>Recall@6</th>
          <th>Ctx Prec</th>
          <th>Faith.</th>
          <th>Ans Rel.</th>
          <th>Aksi</th>
        </tr>
      </thead>
      <tbody>
        ${rows
          .map(
            (r) => `
          <tr>
            <td><code>${escapeHtml(r.id)}</code></td>
            <td><span class="q-type-badge ${escapeHtml(r.type)}">${escapeHtml(typeLabels[r.type] || r.type)}</span></td>
            <td>${escapeHtml(r.question)}</td>
            <td><code>${escapeHtml(r.mode)}</code></td>
            <td>${r.type === "out_of_domain" ? (r.ood_correct ? "PASS" : "FAIL") : pct(r.recall_at_k)}</td>
            <td>${r.type === "out_of_domain" ? "—" : pct(r.context_precision)}</td>
            <td>${pct(r.faithfulness)}</td>
            <td>${pct(r.answer_relevance)}</td>
            <td><button type="button" class="test-q-btn" data-test-q="${escapeHtml(r.question)}">Uji di Chat →</button></td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  box.querySelectorAll(".test-q-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = btn.getAttribute("data-test-q") || "";
      switchView("chat");
      sendMessage(q);
    });
  });
}

function renderAiProviders(providers) {
  const container = $("#aiProviderList");
  const badge = $("#aiProviderCount");
  if (!container) return;
  container.replaceChildren();

  const activeCount = providers.filter((p) => p.configured).length;
  if (badge) {
    badge.textContent = `${activeCount}/${providers.length || 4}`;
  }

  providers.forEach((provider) => {
    const row = document.createElement("div");
    row.className = "ai-provider-row";

    const dot = document.createElement("span");
    dot.className = `ai-provider-dot ${provider.configured ? "on" : "off"}`;

    const copy = document.createElement("div");
    copy.className = "ai-provider-copy";
    const name = document.createElement("span");
    name.className = "ai-provider-name";
    name.textContent = provider.name;
    const sub = document.createElement("small");
    sub.className = "ai-provider-sub";
    sub.textContent = provider.website.replace(/^https?:\/\/(www\.)?/, "");
    copy.append(name, sub);

    const status = document.createElement("span");
    status.className = `ai-provider-pill ${provider.configured ? "on" : "off"}`;
    status.textContent = provider.configured ? "Aktif" : "Belum diset";
    if (!provider.configured && provider.env_var) {
      status.title = `Set ${provider.env_var} di environment server`;
    }

    row.append(dot, copy, status);
    container.append(row);
  });
}

function renderSourceList(sources, running) {
  const container = $("#sourceList");
  container.replaceChildren();

  if (!sources.length) {
    if (running) {
      container.innerHTML =
        '<div class="skeleton-line"></div><div class="skeleton-line short"></div>';
      return;
    }
    const empty = document.createElement("div");
    empty.className = "source-empty";
    empty.textContent = "Belum ada dokumen. Server akan mengisi basis pengetahuan saat sinkronisasi pertama.";
    container.append(empty);
    return;
  }

  sources.forEach((source) => {
    const row = document.createElement("div");
    row.className = "source-row";

    const dot = document.createElement("span");
    dot.className = "source-dot";

    const name = document.createElement("span");
    name.className = "source-name";
    name.textContent =
      (state.sourceLabels && state.sourceLabels[source.source]) || source.source;

    const count = document.createElement("span");
    count.className = "source-count";
    count.textContent = formatNumber(source.documents);

    row.append(dot, name, count);
    row.title = `${formatNumber(source.documents)} dokumen · ${formatNumber(source.chunks)} potongan`;
    container.append(row);
  });
}

function renderSync(data) {
  const sync = data.sync || {};
  const dot = $("#syncDot");
  const text = $("#syncText");
  const detail = $("#syncDetail");
  const topbar = $("#topbarSync");
  const lastSync = data.last_sync_at;

  if (sync.running) {
    dot.className = "dot running";
    text.textContent = sync.message || "Menyinkronkan basis pengetahuan…";
    if (sync.total_chunks) {
      detail.textContent = `${formatNumber(sync.processed_chunks || 0)} / ${formatNumber(
        sync.total_chunks
      )} potongan diproses`;
    } else {
      detail.textContent = "Mengambil data terbaru dari OWASP…";
    }
    topbar.textContent = "memperbarui basis pengetahuan…";
    return;
  }

  if (!data.documents && sync.phase !== "error") {
    const aiReady = Boolean(data.llm_configured);
    if (data.backend === "memory") {
      dot.className = aiReady ? "dot ok" : "dot warn";
      text.textContent = aiReady ? "Mode live Gemini AI aktif" : "API key server belum aktif";
      detail.textContent = aiReady
        ? "Berita & jawaban diambil langsung via Gemini + Google Search."
        : "Konfigurasikan GEMINI_API_KEY di environment server.";
      topbar.textContent = aiReady ? "live Gemini AI" : "konfigurasi server";
      return;
    }
    dot.className = "dot warn";
    text.textContent = "Basis pengetahuan kosong";
    detail.textContent = "Jalankan sinkronisasi: cyberchat sync";
    topbar.textContent = "belum ada data";
    return;
  }

  if (sync.phase === "error") {
    dot.className = "dot error";
    text.textContent = "Sinkronisasi terakhir gagal";
    detail.textContent = (sync.errors && sync.errors[0]) || "Data lama tetap digunakan.";
    topbar.textContent = lastSync ? `data ${relativeTime(lastSync)}` : "data lama";
    return;
  }

  if (sync.phase === "partial") {
    dot.className = "dot warn";
    text.textContent = "Sinkronisasi sebagian berhasil";
    detail.textContent = lastSync ? `Terakhir ${relativeTime(lastSync)}` : "Lihat log server.";
    topbar.textContent = `diperbarui ${relativeTime(lastSync)}`;
    return;
  }

  dot.className = "dot ok";
  text.textContent = "Basis pengetahuan siap";
  detail.textContent = lastSync
    ? `Terakhir ${relativeTime(lastSync)} · ${formatNumber(data.chunks)} potongan`
    : "Belum pernah disinkronkan.";
  topbar.textContent = lastSync ? `diperbarui ${relativeTime(lastSync)}` : "belum disinkronkan";
}

function formatNumber(value) {
  return new Intl.NumberFormat("id-ID").format(Number(value) || 0);
}

function relativeTime(isoString) {
  if (!isoString) return "belum pernah";
  const timestamp = new Date(isoString).getTime();
  if (Number.isNaN(timestamp)) return "belum pernah";
  const seconds = Math.round((Date.now() - timestamp) / 1000);
  if (seconds < 45) return "baru saja";
  const formatter = new Intl.RelativeTimeFormat("id", { numeric: "auto" });
  if (seconds < 3600) return formatter.format(-Math.round(seconds / 60), "minute");
  if (seconds < 86400) return formatter.format(-Math.round(seconds / 3600), "hour");
  return formatter.format(-Math.round(seconds / 86400), "day");
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(state.toastTimer);
  state.toastTimer = window.setTimeout(() => toast.classList.remove("show"), 2400);
}

function closeSidebar() {
  document.body.classList.remove("sidebar-open");
}
