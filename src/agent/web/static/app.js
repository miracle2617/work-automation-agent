"use strict";

const $ = (sel) => document.querySelector(sel);
const KIND_LABEL = { pptx: "PPT", xlsx: "XLSX", docx: "DOCX", pdf: "PDF", file: "FILE" };
const STORE = { sid: "docagent.sid", prefs: "docagent.prefs", history: (sid) => `docagent.history.${sid}` };

const state = {
  config: null,
  sid: null,
  formats: new Set(),
  design: null, // {slug, name, summary, preview}
  offline: false,
  packs: null,
  category: "",
  busy: false,
  history: [],
  pending: [], // [{label, role}]
};

/* ------------------------------------------------------------ helpers */
function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function inline(text) {
  return escapeHtml(text)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

/** Small, safe markdown subset: paragraphs, "-"/"*"/"•" bullets, **bold**, `code`. */
function renderMarkdown(text) {
  const out = [];
  let list = null;
  let para = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${para.map(inline).join("<br>")}</p>`); para = []; } };
  const flushList = () => { if (list) { out.push(`<ul>${list.map((t) => `<li>${inline(t)}</li>`).join("")}</ul>`); list = null; } };
  for (const raw of String(text || "").split("\n")) {
    const line = raw.replace(/^#{1,6}\s+/, "").trimEnd();
    const bullet = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (bullet) { flushPara(); (list ||= []).push(bullet[1]); continue; }
    if (!line.trim()) { flushPara(); flushList(); continue; }
    flushList();
    para.push(line);
  }
  flushPara();
  flushList();
  return out.join("");
}

function fileUrl(name, preview = false) {
  const path = name.split("/").map(encodeURIComponent).join("/");
  return `/api/sessions/${state.sid}/${preview ? "preview" : "files"}/${path}`;
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

let toastTimer;
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3800);
}

class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function api(path, options = {}) {
  const init = { ...options, headers: { ...(options.headers || {}) } };
  if (options.json !== undefined) {
    init.method = init.method || "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.json);
  }
  const res = await fetch(path, init);
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (res.status === 401 && state.config?.auth_required) {
    await askLogin();
    return api(path, options);
  }
  if (!res.ok) throw new ApiError(data?.error || `요청 실패 (${res.status})`, res.status);
  return data;
}

/* ------------------------------------------------------------ login */
let loginWaiters = [];
function askLogin() {
  const dialog = $("#login");
  if (!dialog.open) dialog.showModal();
  $("#loginToken").focus();
  return new Promise((resolve) => loginWaiters.push(resolve));
}

$("#loginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = $("#loginError");
  error.hidden = true;
  const res = await fetch("/api/login", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: $("#loginToken").value }),
  });
  if (!res.ok) {
    error.textContent = "비밀번호가 맞지 않습니다.";
    error.hidden = false;
    return;
  }
  $("#login").close();
  const waiters = loginWaiters;
  loginWaiters = [];
  waiters.forEach((resolve) => resolve());
});
$("#login").addEventListener("cancel", (event) => event.preventDefault());

/* ------------------------------------------------------------ preferences */
function savePrefs() {
  localStorage.setItem(STORE.prefs, JSON.stringify({
    formats: [...state.formats], design: state.design, offline: state.offline,
  }));
}

function loadPrefs() {
  try {
    const prefs = JSON.parse(localStorage.getItem(STORE.prefs) || "{}");
    state.formats = new Set(prefs.formats || []);
    state.design = prefs.design || null;
    state.offline = !!prefs.offline;
  } catch { /* ignore broken storage */ }
}

function renderFormats() {
  document.querySelectorAll("#formatChips .chip").forEach((chip) => {
    chip.setAttribute("aria-pressed", String(state.formats.has(chip.dataset.format)));
  });
  const names = { pptx: "PPT", xlsx: "엑셀", docx: "워드" };
  $("#formatHint").textContent = state.formats.size
    ? `${[...state.formats].map((f) => names[f]).join("·")}만 다룹니다.`
    : "선택하지 않으면 요청을 보고 자동으로 정합니다.";
}

function renderDesign() {
  const card = $("#designCard");
  const thumb = card.querySelector(".thumb");
  const meta = card.querySelector(".meta");
  if (state.design) {
    card.classList.remove("empty");
    thumb.style.backgroundImage = `url("${state.design.preview}")`;
    meta.innerHTML = `<b>${escapeHtml(state.design.name || state.design.slug)}</b><span>${escapeHtml(state.design.summary || "")}</span>`;
  } else {
    card.classList.add("empty");
    thumb.style.backgroundImage = "";
    meta.innerHTML = "<b>자동 선택</b><span>요청에 맞는 팩을 고르거나 기본 테마를 씁니다.</span>";
  }
  $("#clearDesign").hidden = !state.design;
}

function renderMode() {
  const toggle = $("#offlineToggle");
  const badge = $("#modeBadge");
  const claude = !!state.config?.claude;
  toggle.disabled = !claude;
  toggle.checked = !claude || state.offline;
  const offline = toggle.checked;
  badge.className = `badge ${offline ? "offline" : "live"}`;
  badge.textContent = offline ? "예시 모드" : "Claude 연결됨";
  $("#modeHint").textContent = !claude
    ? "서버에 Anthropic API 키가 없어 예시 내용으로만 만듭니다. 서버의 .env에 ANTHROPIC_API_KEY를 넣으면 실제 내용을 작성합니다."
    : offline
      ? "API를 쓰지 않고 템플릿과 예시 내용으로 빠르게 만듭니다."
      : "Claude가 요청을 읽고 내용을 작성합니다. 만든 뒤 이어서 수정할 수 있습니다.";
}

/* ------------------------------------------------------------ files */
async function refreshFiles() {
  if (!state.sid) return;
  try {
    const data = await api(`/api/sessions/${state.sid}`);
    renderFiles(data.files);
  } catch (err) { console.warn(err); }
}

function fileActions(file) {
  const preview = file.previewable
    ? `<button type="button" data-preview="${escapeHtml(file.name)}">보기</button>` : "";
  return `${preview}<a href="${fileUrl(file.name)}" download>받기</a>`;
}

function renderFiles(files) {
  const list = $("#fileList");
  if (!files.length) {
    list.innerHTML = '<li class="empty">아직 파일이 없습니다.</li>';
    return;
  }
  const groups = [["result", "만든 파일"], ["upload", "올린 파일"], ["backup", "수정 전 백업"]];
  list.innerHTML = groups.map(([key, title]) => {
    const rows = files.filter((f) => f.group === key);
    if (!rows.length) return "";
    return `<li class="group">${title}</li>` + rows.map((f) => `
      <li class="file-item" title="${escapeHtml(f.name)}">
        <span class="kind ${f.kind}">${KIND_LABEL[f.kind] || "FILE"}</span>
        <span class="name">${escapeHtml(f.label)}</span>${fileActions(f)}
      </li>`).join("");
  }).join("");
}

async function openPreview(name) {
  const dialog = $("#previewer");
  const frame = $("#previewFrame");
  const pages = $("#previewPages");
  const status = $("#previewStatus");
  $("#previewTitle").textContent = name.split("/").pop();
  $("#previewDownload").href = fileUrl(name);
  frame.hidden = true;
  pages.hidden = true;
  pages.innerHTML = "";
  status.hidden = false;
  status.textContent = "미리보기를 만드는 중… (큰 문서는 몇 초 걸립니다)";
  dialog.showModal();
  try {
    const data = await api(fileUrl(name, true));
    if (data.pages.length) {
      pages.innerHTML = data.pages.map((src, i) =>
        `<img src="${src}" alt="${i + 1}쪽" loading="lazy">`).join("") +
        (data.truncated ? `<p class="hint">앞 ${data.pages.length}쪽만 보여 줍니다. 전체는 내려받아 확인하세요.</p>` : "");
      pages.hidden = false;
    } else {
      frame.src = data.pdf;
      frame.hidden = false;
    }
    status.hidden = true;
  } catch (err) {
    status.textContent = err.message;
  }
}

document.addEventListener("click", (event) => {
  const target = event.target.closest("[data-preview]");
  if (target) openPreview(target.dataset.preview);
  const closer = event.target.closest("[data-close]");
  if (closer) closer.closest("dialog").close();
});

async function uploadFiles(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  if (state.busy) { toast("작업이 끝난 뒤에 파일을 올려 주세요."); return; }
  const limit = (state.config?.max_upload_mb || 30) * 1024 * 1024;
  const tooBig = files.find((f) => f.size > limit);
  if (tooBig) { toast(`${tooBig.name}: 파일이 너무 큽니다(최대 ${state.config.max_upload_mb}MB).`); return; }
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  toast("올리는 중…");
  try {
    const data = await api(`/api/sessions/${state.sid}/upload`, { method: "POST", body: form });
    for (const f of data.files) state.pending.push({ label: f.label, role: f.role });
    renderPending();
    const edits = data.files.filter((f) => f.role === "edit").length;
    toast(edits && $("#offlineToggle").checked
      ? "파일을 올렸습니다. 다만 예시 모드에서는 올린 파일을 고칠 수 없고, Claude가 연결되어야 편집됩니다."
      : edits
      ? "편집할 파일을 열었습니다. 무엇을 고칠지 적어 주세요."
      : "참고 자료를 첨부했습니다. 다음 요청과 함께 전달됩니다.");
    refreshFiles();
  } catch (err) {
    toast(err.message);
  }
}

function renderPending() {
  const box = $("#pending");
  box.hidden = !state.pending.length;
  box.innerHTML = state.pending.map((p) =>
    `<span class="tag">${p.role === "edit" ? "편집" : "참고"} · ${escapeHtml(p.label)}</span>`).join("");
}

/* ------------------------------------------------------------ gallery */
async function openGallery() {
  const dialog = $("#gallery");
  dialog.showModal();
  if (!state.packs) {
    $("#packGrid").innerHTML = '<p class="hint">불러오는 중…</p>';
    try {
      const data = await api("/api/designs");
      state.packs = data.packs;
      $("#packCount").textContent = `${data.packs.length}종`;
      $("#categoryChips").innerHTML = ["", ...data.categories].map((c) =>
        `<button type="button" class="chip" data-category="${escapeHtml(c)}" aria-pressed="${c === state.category}">${escapeHtml(c || "전체")}</button>`).join("");
    } catch (err) {
      $("#packGrid").innerHTML = `<p class="hint error">${escapeHtml(err.message)}</p>`;
      return;
    }
  }
  renderPacks();
  $("#packSearch").focus();
}

function renderPacks() {
  const words = $("#packSearch").value.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = state.packs.filter((p) => {
    if (state.category && p.category !== state.category) return false;
    const hay = [p.slug, p.name, p.summary, p.category, p.style].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
  document.querySelectorAll("#categoryChips .chip").forEach((chip) => {
    chip.setAttribute("aria-pressed", String(chip.dataset.category === state.category));
  });
  $("#packGrid").innerHTML = rows.length ? rows.map((p) => `
    <button type="button" class="pack ${state.design?.slug === p.slug ? "selected" : ""}" data-slug="${escapeHtml(p.slug)}">
      <img loading="lazy" src="${p.preview}" alt="">
      <div class="meta"><b>${escapeHtml(p.name || p.slug)}</b><span>${escapeHtml(p.summary || "")}</span>
        <small>${escapeHtml(p.category || "")} · ${p.slides || "?"}장 템플릿</small></div>
    </button>`).join("") : '<p class="hint">조건에 맞는 디자인이 없습니다.</p>';
}

$("#packSearch").addEventListener("input", renderPacks);
$("#categoryChips").addEventListener("click", (event) => {
  const chip = event.target.closest("[data-category]");
  if (!chip) return;
  state.category = chip.dataset.category;
  renderPacks();
});
$("#packGrid").addEventListener("click", (event) => {
  const card = event.target.closest("[data-slug]");
  if (!card) return;
  selectDesign(state.packs.find((p) => p.slug === card.dataset.slug));
  $("#gallery").close();
});

function selectDesign(pack) {
  state.design = pack ? { slug: pack.slug, name: pack.name, summary: pack.summary, preview: pack.preview } : null;
  if (pack && state.formats.size && !state.formats.has("pptx")) state.formats.add("pptx");
  renderDesign();
  renderFormats();
  savePrefs();
  if (pack) toast(`디자인: ${pack.name || pack.slug}`);
}

/* ------------------------------------------------------------ chat */
function saveHistory() {
  if (!state.sid) return;
  try {
    localStorage.setItem(STORE.history(state.sid), JSON.stringify(state.history.slice(-60)));
  } catch { /* storage full: history is a convenience only */ }
}

function addUserMessage(entry) {
  $("#welcome")?.remove();
  const el = document.createElement("div");
  el.className = "msg user";
  const tags = (entry.tags || []).map((t) => `<span class="tag">${escapeHtml(t)}</span>`).join("");
  el.innerHTML = `<div class="bubble">${escapeHtml(entry.text)}</div>${tags ? `<div class="tags">${tags}</div>` : ""}`;
  $("#messages").appendChild(el);
  scrollDown();
}

function botMessage() {
  $("#welcome")?.remove();
  const el = document.createElement("div");
  el.className = "msg bot";
  el.innerHTML = '<ul class="steps"></ul>';
  $("#messages").appendChild(el);
  scrollDown();
  return el;
}

function addStep(el, text, active = true) {
  const steps = el.querySelector(".steps");
  steps.querySelectorAll("li.active").forEach((li) => li.classList.remove("active"));
  const li = document.createElement("li");
  li.textContent = text;
  if (active) li.classList.add("active");
  steps.appendChild(li);
  scrollDown();
}

function finishBot(el, entry) {
  el.querySelectorAll(".steps li.active").forEach((li) => li.classList.remove("active"));
  if (entry.steps && !el.querySelector(".steps li")) {
    entry.steps.forEach((s) => addStep(el, s, false));
  }
  const bubble = document.createElement("div");
  bubble.className = `bubble${entry.error ? " error" : ""}`;
  bubble.innerHTML = entry.error ? escapeHtml(entry.error) : renderMarkdown(entry.text || "완료했습니다.");
  el.appendChild(bubble);
  if (entry.files?.length) {
    const box = document.createElement("div");
    box.className = "results";
    box.innerHTML = entry.files.map((f) => `
      <div class="result">
        <span class="kind ${f.kind}">${KIND_LABEL[f.kind] || "FILE"}</span>
        <div class="info"><b title="${escapeHtml(f.name)}">${escapeHtml(f.label)}</b><span>${formatSize(f.size)}</span></div>
        <div class="actions">
          ${f.previewable ? `<button type="button" class="ghost small" data-preview="${escapeHtml(f.name)}">보기</button>` : ""}
          <a class="primary button small" href="${fileUrl(f.name)}" download>받기</a>
        </div>
      </div>`).join("");
    el.appendChild(box);
  }
  if (entry.usage?.output_tokens) {
    const u = entry.usage;
    const usage = document.createElement("div");
    usage.className = "usage";
    usage.textContent = `토큰: 입력 ${u.input_tokens.toLocaleString()} · 캐시 ${u.cache_read_input_tokens.toLocaleString()} · 출력 ${u.output_tokens.toLocaleString()}`;
    el.appendChild(usage);
  }
  scrollDown();
}

function scrollDown() {
  const box = $("#messages");
  box.scrollTop = box.scrollHeight;
}

function setBusy(busy) {
  state.busy = busy;
  $("#sendBtn").disabled = busy;
  $("#sendBtn").textContent = busy ? "작업 중…" : "보내기";
}

function followJob(jobId, el) {
  return new Promise((resolve) => {
    let received = 0;
    const steps = [];
    let finished = false;
    const connect = () => {
      const source = new EventSource(`/api/sessions/${state.sid}/jobs/${jobId}/events?since=${received}`);
      source.onmessage = (message) => {
        received += 1;
        const event = JSON.parse(message.data);
        const step = describeEvent(event);
        if (step) { steps.push(step); addStep(el, step, event.type === "status" || event.type === "tool_start"); }
        if (event.type === "done" || event.type === "error") {
          finished = true;
          source.close();
          const entry = event.type === "done"
            ? { role: "bot", text: event.message, files: event.files, usage: event.usage, steps }
            : { role: "bot", error: event.message, steps };
          finishBot(el, entry);
          resolve(entry);
        }
      };
      source.onerror = () => {
        source.close();
        if (!finished) setTimeout(connect, 1500); // resume where we left off
      };
    };
    connect();
  });
}

function describeEvent(event) {
  switch (event.type) {
    case "status": return event.text;
    case "tool_start": return event.label || event.tool;
    case "file": return `저장: ${event.path}`;
    case "backup": return `원본 백업: ${event.path}`;
    case "excel_mcp": return `엑셀 MCP: ${event.status}`;
    case "retry": return "출력 형식 오류로 다시 요청합니다";
    default: return null;
  }
}

async function send(text) {
  const prompt = text.trim();
  if (!prompt || state.busy) return;
  const names = { pptx: "PPT", xlsx: "엑셀", docx: "워드" };
  const tags = [
    ...[...state.formats].map((f) => names[f]),
    ...(state.design && (!state.formats.size || state.formats.has("pptx"))
      ? [`디자인: ${state.design.name || state.design.slug}`] : []),
    ...state.pending.map((p) => `${p.role === "edit" ? "편집" : "첨부"}: ${p.label}`),
  ];
  const userEntry = { role: "user", text: prompt, tags };
  state.history.push(userEntry);
  addUserMessage(userEntry);
  $("#prompt").value = "";
  autosize();
  state.pending = [];
  renderPending();
  setBusy(true);
  const el = botMessage();
  try {
    const { job } = await api(`/api/sessions/${state.sid}/run`, {
      json: {
        prompt,
        formats: [...state.formats],
        design: (!state.formats.size || state.formats.has("pptx")) ? state.design?.slug || null : null,
        offline: $("#offlineToggle").checked,
      },
    });
    const entry = await followJob(job, el);
    state.history.push(entry);
  } catch (err) {
    const entry = { role: "bot", error: err.message };
    finishBot(el, entry);
    state.history.push(entry);
  } finally {
    saveHistory();
    setBusy(false);
    refreshFiles();
  }
}

function restoreHistory() {
  try {
    state.history = JSON.parse(localStorage.getItem(STORE.history(state.sid)) || "[]");
  } catch { state.history = []; }
  for (const entry of state.history) {
    if (entry.role === "user") addUserMessage(entry);
    else finishBot(botMessage(), entry);
  }
}

/* ------------------------------------------------------------ session */
async function ensureSession() {
  const saved = localStorage.getItem(STORE.sid);
  if (saved) {
    try {
      const data = await api(`/api/sessions/${saved}`);
      state.sid = saved;
      renderFiles(data.files);
      state.pending = (data.pending || []).map((label) => ({ label, role: "reference" }));
      renderPending();
      restoreHistory();
      if (data.busy && data.job) {
        setBusy(true);
        const el = botMessage();
        addStep(el, "진행 중인 작업에 다시 연결했습니다");
        const entry = await followJob(data.job, el);
        state.history.push(entry);
        saveHistory();
        setBusy(false);
        refreshFiles();
      }
      return;
    } catch (err) {
      if (err.status !== 404) throw err;
    }
  }
  const data = await api("/api/sessions", { method: "POST" });
  state.sid = data.id;
  localStorage.setItem(STORE.sid, data.id);
  renderFiles([]);
}

async function newChat() {
  if (state.busy) { toast("작업이 끝난 뒤에 새 대화를 시작할 수 있습니다."); return; }
  if (state.history.length && !confirm("새 대화를 시작할까요? 지금 대화의 파일은 서버에서 지워집니다. 필요한 파일은 먼저 내려받으세요.")) return;
  const old = state.sid;
  localStorage.removeItem(STORE.sid);
  if (old) {
    localStorage.removeItem(STORE.history(old));
    api(`/api/sessions/${old}`, { method: "DELETE" }).catch(() => {});
  }
  state.history = [];
  state.pending = [];
  renderPending();
  location.reload();
}

/* ------------------------------------------------------------ composer */
function autosize() {
  const box = $("#prompt");
  box.style.height = "auto";
  box.style.height = `${Math.min(box.scrollHeight, 220)}px`;
}

$("#prompt").addEventListener("input", autosize);
$("#prompt").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    send($("#prompt").value);
  }
});
$("#composer").addEventListener("submit", (event) => { event.preventDefault(); send($("#prompt").value); });
$("#attachBtn").addEventListener("click", () => $("#fileInput").click());
$("#uploadBtn").addEventListener("click", () => $("#fileInput").click());
$("#fileInput").addEventListener("change", (event) => { uploadFiles(event.target.files); event.target.value = ""; });

let dragDepth = 0;
window.addEventListener("dragenter", (event) => {
  if (![...(event.dataTransfer?.types || [])].includes("Files")) return;
  dragDepth += 1;
  $("#dropzone").hidden = false;
});
window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("#dropzone").hidden = true; });
window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => {
  event.preventDefault();
  dragDepth = 0;
  $("#dropzone").hidden = true;
  if (event.dataTransfer?.files?.length) uploadFiles(event.dataTransfer.files);
});

$("#formatChips").addEventListener("click", (event) => {
  const chip = event.target.closest("[data-format]");
  if (!chip) return;
  const format = chip.dataset.format;
  if (state.formats.has(format)) state.formats.delete(format); else state.formats.add(format);
  renderFormats();
  savePrefs();
});

$("#examples").addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.design) {
    if (!state.packs) {
      try { state.packs = (await api("/api/designs")).packs; } catch { state.packs = null; }
    }
    const pack = state.packs?.find((p) => p.slug.includes(button.dataset.design));
    if (pack) selectDesign(pack);
  }
  $("#prompt").value = button.textContent.trim();
  autosize();
  $("#prompt").focus();
});

$("#openGallery").addEventListener("click", openGallery);
$("#clearDesign").addEventListener("click", () => selectDesign(null));
$("#offlineToggle").addEventListener("change", (event) => { state.offline = event.target.checked; savePrefs(); renderMode(); });
$("#newChat").addEventListener("click", newChat);
$("#toggleSide").addEventListener("click", () => $("#side").classList.toggle("open"));
$("#previewer").addEventListener("close", () => { $("#previewFrame").src = "about:blank"; $("#previewPages").innerHTML = ""; });

/* ------------------------------------------------------------ start */
(async function start() {
  if (window.matchMedia("(max-width: 600px)").matches) $("#prompt").placeholder = "만들 문서를 적어 주세요";
  loadPrefs();
  renderFormats();
  renderDesign();
  try {
    state.config = await (await fetch("/api/config")).json();
    renderMode();
    if (state.config.auth_required && !state.config.authenticated) await askLogin();
    await ensureSession();
  } catch (err) {
    toast(`서버에 연결하지 못했습니다: ${err.message}`);
  }
  $("#prompt").focus();
})();
