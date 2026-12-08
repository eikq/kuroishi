"use strict";

let formInit = false;
let currentFilter = "all";
let currentCat = "claude";
let currentLang = "ps";
let currentOS = "win";
let showExamplesManual = false;
let latestRequests = [];
let latestState = null;
let latestModes = null;
let lastLogCount = -1;
let lastReqSig = "";
let currentCommand = "";
let currentActiveFix = "";
let hubSearchTimer = null;
let claudeSnippetVariant = "daily";
let currentViewName = "api";
let expandedReqIds = new Set();
let reqErrorStore = {};
let showAllAgentsSplit = false;
let sparkSamplesCache = [];
let claudeSessions = [];
let claudeSelectedSessionId = "";
let claudeSelectedAgent = "all";
let claudeSearchQuery = "";
let claudeAutoScroll = true;
let claudeLastData = null;
let claudeLastRailSig = "";
let claudePollTimer = null;
let claudeSessionsLastFetch = 0;
let openClaudeDetails = new Set();
let claudeNodeMap = new Map();
let mdCodeStore = new Map();
let claudeProgrammaticScroll = false;
let claudeRailMode = "sessions";
let claudeInspectorTab = "plan";
let claudeShowTasks = true;
let claudeLastSessionsSig = "";
let claudeLastInspectorSig = "";
let claudeLastInspectorData = null;
let claudeInspectorServerAvailable = null;
let claudeUserPickedInspectorTab = false;
let openDiffFiles = new Set();
let studioBootId = "";
let studioRestarting = false;
let userSidebarCollapsedPref = false;
let latestPreflight = null;
let wizardCurrentStep = 1;
let wizardConnectTab = "claude";
let wizardAutoOpened = false;
let wizardWorkChosen = false;
let latestValidation = null;
let validateConfigTimer = null;
let wizardManualSaveTimer = null;

function applyTheme(theme, persist) {
  const next = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  const metaCs = document.querySelector('meta[name="color-scheme"]');
  if (metaCs) metaCs.content = next;
  const lbl = document.getElementById("themeToggleLabel");
  if (lbl) lbl.textContent = next === "dark" ? "Light Mode" : "Dark Mode";
  const btn = document.getElementById("btnThemeToggle");
  if (btn) {
    btn.setAttribute("aria-pressed", next === "light" ? "true" : "false");
    btn.title = next === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode";
  }
  if (persist) {
    try {
      localStorage.setItem("kuroishi-theme", next);
    } catch (_) {}
  }
}

function initTheme() {
  const cur = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  applyTheme(cur, false);
  window.addEventListener("storage", (ev) => {
    if (ev.key === "kuroishi-theme" || ev.key === "basalt-theme") {
      applyTheme(ev.newValue === "light" ? "light" : "dark", false);
    }
  });
}

function toggleTheme() {
  const cur = document.documentElement.dataset.theme === "light" ? "light" : "dark";
  applyTheme(cur === "dark" ? "light" : "dark", true);
}

function applySidebarCollapsed(collapsed, persist) {
  const isCol = Boolean(collapsed);
  document.documentElement.dataset.sidebarCollapsed = isCol ? "true" : "false";
  const btn = document.getElementById("btnSidebarCollapse");
  if (btn) {
    btn.setAttribute("aria-expanded", isCol ? "false" : "true");
    btn.setAttribute("aria-label", isCol ? "Expand sidebar" : "Collapse sidebar");
    btn.title = isCol ? "Expand sidebar" : "Collapse sidebar";
  }
  if (persist) {
    try {
      localStorage.setItem("kuroishi-sidebar-collapsed", isCol ? "1" : "0");
    } catch (_) {}
  }
}

function initAppSidebar() {
  userSidebarCollapsedPref = document.documentElement.dataset.sidebarCollapsed === "true";
  applySidebarCollapsed(currentViewName === "claude" ? true : userSidebarCollapsedPref, false);
  window.addEventListener("storage", (ev) => {
    if (ev.key === "kuroishi-sidebar-collapsed" || ev.key === "basalt-sidebar-collapsed") {
      userSidebarCollapsedPref = ev.newValue === "1";
      if (currentViewName !== "claude") {
        applySidebarCollapsed(userSidebarCollapsedPref, false);
      }
    }
  });
}

function toggleAppSidebar() {
  const isCol = document.documentElement.dataset.sidebarCollapsed === "true";
  const next = !isCol;
  if (currentViewName === "claude") {
    applySidebarCollapsed(next, false);
  } else {
    userSidebarCollapsedPref = next;
    applySidebarCollapsed(next, true);
  }
}

const SAFE_AVATAR_TONES = new Set(["terracotta", "sage", "slate", "amber", "indigo", "plum", "teal", "user"]);

function svgIcon(id, cls) {
  return `<svg class="${cls || "ic"}" aria-hidden="true"><use href="#${id}"/></svg>`;
}

function avatarToneClass(tone, isMain) {
  const t = String(tone || "").toLowerCase();
  if (SAFE_AVATAR_TONES.has(t)) return `av-${t}`;
  return isMain ? "av-terracotta" : "av-indigo";
}

function agentAvatarIconId(agent) {
  if (!agent || agent.id === "main" || agent.role === "main") return "ic-layers";
  const lbl = `${agent.short_label || ""} ${agent.label || ""}`.toLowerCase();
  if (/shader|glsl|render|texture|ui|layout|icon|style|visual|audio/.test(lbl)) return "ic-layers";
  if (/search|audit|explore|scan|inspect|review/.test(lbl)) return "ic-search";
  if (/test|build|verify|shell|bash|run|compile/.test(lbl)) return "ic-terminal";
  if (agent.role === "workflow") return "ic-git-branch";
  return "ic-code";
}

function renderAgentAvatar(agent, sizeCls) {
  const isMain = !agent || agent.id === "main" || agent.role === "main";
  const toneCls = avatarToneClass(agent && agent.avatar_tone, isMain);
  const sz = sizeCls || "sm";
  const icCls = sz === "xs" ? "ic-xs" : sz === "sm" ? "ic-sm" : "ic";
  return `<span class="avatar-badge ${sz} ${toneCls}" aria-hidden="true">${svgIcon(agentAvatarIconId(agent), icCls)}</span>`;
}

const CAT_LANGS = {
  claude: [
    { id: "ps", label: "PowerShell" },
    { id: "cmd", label: "CMD" },
    { id: "bash", label: "Bash" },
  ],
  agents: [
    { id: "codex", label: "Codex CLI" },
    { id: "cline", label: "Cline / Roo Code" },
    { id: "aider", label: "Aider" },
  ],
  chat: [
    { id: "curl", label: "curl" },
    { id: "python", label: "Python" },
    { id: "js", label: "JavaScript" },
  ],
  vision: [
    { id: "python", label: "Python (Image)" },
    { id: "curl", label: "Notes" },
  ],
};

function showToast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => t.classList.remove("show"), 2400);
}

function copyText(text, msg) {
  if (!text) return;
  navigator.clipboard.writeText(text).then(() => showToast(msg || "Copied"));
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec || 0)));
  if (s < 60) return `${s}s`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  return r > 0 ? `${m}m ${r}s` : `${m}m`;
}

function fmtShortTime(tsVal) {
  if (!tsVal) return "";
  if (typeof tsVal === "string" && /^\d{2}:\d{2}:\d{2}/.test(tsVal)) return tsVal.slice(0, 8);
  const d = typeof tsVal === "number" ? new Date(tsVal > 1e12 ? tsVal : tsVal * 1000) : new Date(tsVal);
  if (Number.isNaN(d.getTime())) return String(tsVal);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

function fmtCompact(n) {
  if (n >= 1000000) return (n / 1000000).toFixed(1) + "M";
  if (n >= 1000) return (n / 1000).toFixed(1) + "K";
  return String(n);
}

function fmtBytes(bytes) {
  const b = Number(bytes || 0);
  if (b >= 1024 ** 3) return (b / 1024 ** 3).toFixed(2) + " GiB";
  if (b >= 1024 ** 2) return (b / 1024 ** 2).toFixed(1) + " MiB";
  return b + " B";
}

function fmtEta(sec) {
  const s = Math.max(0, Math.round(Number(sec || 0)));
  if (!s) return "--";
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}m ${r}s` : `${r}s`;
}

function switchView(name) {
  currentViewName = name;
  document.body.classList.toggle("view-is-claude", name === "claude");
  if (name === "claude") {
    applySidebarCollapsed(true, false);
  } else {
    applySidebarCollapsed(userSidebarCollapsedPref, false);
  }
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
  const view = document.getElementById("view-" + name);
  if (view) view.classList.add("active");
  const nav = document.getElementById("nav-" + name);
  if (nav) nav.classList.add("active");
  if (name === "hub" && !window._hubLoadedOnce) {
    window._hubLoadedOnce = true;
    searchHub(false);
  }
  if (name === "claude") {
    startClaudePolling();
  } else {
    stopClaudePolling();
  }
}

/* ==================== FORM & CONFIG ==================== */
function readForm() {
  const rawConvMib = parseInt(document.getElementById("conversation_cache_mib").value, 10);
  const rawConvSlots = parseInt(document.getElementById("conversation_cache_slots").value, 10);
  const rawConvDiskEl = document.getElementById("cfgConvCacheDiskMib");
  const rawConvDisk = rawConvDiskEl ? parseInt(rawConvDiskEl.value, 10) : 16384;
  const pleEl = document.getElementById("cfgPleIo");
  const pleVal = pleEl && (pleEl.value === "ram" || pleEl.value === "direct") ? pleEl.value : "direct";
  const rawRate = parseFloat((document.getElementById("cfgElectricityRate") || {}).value);
  const rawCurr = String((document.getElementById("cfgElectricityCurrency") || {}).value || "$").trim().slice(0, 4) || "$";
  const rawOverhead = parseInt((document.getElementById("cfgSystemOverheadW") || {}).value, 10);
  const rawPsu = parseFloat((document.getElementById("cfgPsuEfficiency") || {}).value);
  return {
    model: document.getElementById("model").value,
    alias: document.getElementById("alias").value.trim() || "qwen4-35b-a3b",
    port: parseInt(document.getElementById("port").value, 10) || 8080,
    max_context: parseInt(document.getElementById("max_context").value, 10) || 262144,
    kv: document.getElementById("kv").value,
    max_running: parseInt(document.getElementById("cfgMaxRunning").value, 10) || 2,
    ple_io: pleVal,
    answer_room: document.getElementById("answer_room").value,
    vision: document.getElementById("vision").value,
    vram_reserve_mib: parseInt(document.getElementById("vram_reserve_mib").value, 10) || 2048,
    conversation_cache_mib: Number.isFinite(rawConvMib) ? Math.max(0, Math.min(131072, rawConvMib)) : 8192,
    conversation_cache_slots: Number.isFinite(rawConvSlots) ? Math.max(1, Math.min(64, rawConvSlots)) : 12,
    conversation_cache_disk_mib: Number.isFinite(rawConvDisk) ? Math.max(0, Math.min(131072, rawConvDisk)) : 16384,
    vram_elastic: document.getElementById("cfgVramElastic").checked,
    fit_max_tokens: document.getElementById("fit_max_tokens").checked,
    resident_experts: document.getElementById("resident_experts").checked,
    auto_update_engine: document.getElementById("chkAutoUpdateEngine")
      ? document.getElementById("chkAutoUpdateEngine").checked
      : true,
    electricity_rate_kwh: Number.isFinite(rawRate) ? Math.max(0, Math.min(100, rawRate)) : 0.15,
    electricity_currency: rawCurr,
    system_overhead_w: Number.isFinite(rawOverhead) ? Math.max(0, Math.min(500, rawOverhead)) : 65,
    psu_efficiency: Number.isFinite(rawPsu) ? Math.max(0.5, Math.min(1.0, rawPsu)) : 0.9,
    extra_args: document.getElementById("extra_args").value.trim(),
  };
}

function populateForm(cfg, models) {
  const names = (models || []).map((m) => (typeof m === "string" ? m : m.name));
  const list = names.length ? names : cfg.model ? [cfg.model] : [];
  ["model", "topModelSelect"].forEach((id) => {
    const sel = document.getElementById(id);
    sel.innerHTML = "";
    if (!list.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "No local model yet";
      sel.appendChild(opt);
      sel.value = "";
      return;
    }
    list.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m;
      opt.textContent = m;
      sel.appendChild(opt);
    });
    if (cfg.model && list.includes(cfg.model)) {
      sel.value = cfg.model;
    } else if (list.length) {
      sel.value = list[0];
    }
  });
  document.getElementById("alias").value = cfg.alias || "qwen4-35b-a3b";
  document.getElementById("port").value = cfg.port || 8080;
  document.getElementById("max_context").value = String(cfg.max_context || 262144);
  document.getElementById("kv").value = cfg.kv || "int8";
  const maxRunEl = document.getElementById("cfgMaxRunning");
  const maxRunStr = String(cfg.max_running || 2);
  if (maxRunEl) {
    if (maxRunEl.options && !Array.from(maxRunEl.options).some((o) => o.value === maxRunStr)) {
      const opt = document.createElement("option");
      opt.value = maxRunStr;
      opt.textContent = `${maxRunStr} slots`;
      maxRunEl.appendChild(opt);
    }
    maxRunEl.value = maxRunStr;
  }
  const pleEl = document.getElementById("cfgPleIo");
  if (pleEl) pleEl.value = cfg.ple_io === "ram" ? "ram" : "direct";
  document.getElementById("answer_room").value = String(cfg.answer_room || "16384");
  document.getElementById("vision").value = cfg.vision || "dynamic";
  document.getElementById("basicVisionToggle").checked = (cfg.vision || "dynamic") !== "off";
  document.getElementById("vram_reserve_mib").value = cfg.vram_reserve_mib ?? 2048;
  document.getElementById("conversation_cache_mib").value = cfg.conversation_cache_mib ?? 8192;
  document.getElementById("conversation_cache_slots").value = cfg.conversation_cache_slots ?? 12;
  const diskEl = document.getElementById("cfgConvCacheDiskMib");
  if (diskEl) diskEl.value = cfg.conversation_cache_disk_mib ?? 16384;
  document.getElementById("cfgVramElastic").checked = Boolean(cfg.vram_elastic);
  document.getElementById("fit_max_tokens").checked = cfg.fit_max_tokens !== false;
  document.getElementById("resident_experts").checked = Boolean(cfg.resident_experts);
  const autoUp = cfg.auto_update_engine !== false;
  const chkSet = document.getElementById("chkAutoUpdateEngine");
  const chkMod = document.getElementById("chkAutoUpdateEngineModal");
  if (chkSet) chkSet.checked = autoUp;
  if (chkMod) chkMod.checked = autoUp;
  const rateEl = document.getElementById("cfgElectricityRate");
  if (rateEl) rateEl.value = cfg.electricity_rate_kwh != null ? String(cfg.electricity_rate_kwh) : "0.15";
  const currEl = document.getElementById("cfgElectricityCurrency");
  if (currEl) currEl.value = cfg.electricity_currency || "$";
  const ovEl = document.getElementById("cfgSystemOverheadW");
  if (ovEl) ovEl.value = cfg.system_overhead_w != null ? String(cfg.system_overhead_w) : "65";
  const psuEl = document.getElementById("cfgPsuEfficiency");
  if (psuEl) {
    const psuStr = Number(cfg.psu_efficiency != null ? cfg.psu_efficiency : 0.9).toFixed(2);
    if (psuEl.options && !Array.from(psuEl.options).some((o) => o.value === psuStr)) {
      const opt = document.createElement("option");
      opt.value = psuStr;
      opt.textContent = `${Math.round(Number(psuStr) * 100)}%`;
      psuEl.appendChild(opt);
    }
    psuEl.value = psuStr;
  }
  document.getElementById("extra_args").value = cfg.extra_args || "";
  claudeSnippetVariant =
    cfg.workload_mode === "claude_ultra"
      ? "ultracode"
      : cfg.workload_mode === "claude_max_think"
      ? "max_think"
      : "daily";
  syncPreview();
}

function onBasicVisionToggle() {
  const enabled = document.getElementById("basicVisionToggle").checked;
  const adv = document.getElementById("vision");
  if (enabled && adv.value === "off") {
    adv.value = "dynamic";
  } else if (!enabled) {
    adv.value = "off";
  }
  syncPreview();
}

function onAdvancedVisionChange() {
  document.getElementById("basicVisionToggle").checked = document.getElementById("vision").value !== "off";
  syncPreview();
}

function onTopModelChange() {
  const chosen = document.getElementById("topModelSelect").value;
  document.getElementById("model").value = chosen;
  syncPreview();
  fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model: chosen }),
  }).then(() => pollState());
}

function syncPreview() {
  const c = readForm();
  document.getElementById("topModelSelect").value = c.model;
  const engDir = (latestState && latestState.config && latestState.config.engine_dir) || "";
  const isPosix = engDir
    ? engDir.includes("/") && !engDir.includes("\\")
    : /linux|mac|darwin/i.test((latestState && latestState.hardware && latestState.hardware.os) || "");
  const sep = isPosix ? "/" : "\\";
  const binName = isPosix ? "basalt" : "basalt.exe";
  const cleanEng = engDir.replace(/[\\/]+$/, "");
  const exe = cleanEng ? `${cleanEng}${sep}bin${sep}${binName}` : `bin${sep}${binName}`;
  const modelFile = c.model || "<model.basalt>";
  const mod = cleanEng ? `${cleanEng}${sep}models${sep}${modelFile}` : `models${sep}${modelFile}`;
  const parts = [
    `"${exe}" serve "${mod}"`,
    "--kv " + c.kv,
    "--max-context " + c.max_context,
    "--max-running " + c.max_running,
  ];
  if (c.answer_room !== "auto") parts.push("--answer-room " + c.answer_room);
  if (c.vision !== "off") parts.push("--vision " + c.vision);
  parts.push("--vram-reserve-mib " + c.vram_reserve_mib);
  if (c.resident_experts) parts.push("--resident-experts");
  const extraTokens = c.extra_args ? c.extra_args.split(/\s+/) : [];
  if (c.vram_elastic && !extraTokens.includes("--vram-elastic")) {
    parts.push("--vram-elastic");
  }
  if (c.fit_max_tokens && !extraTokens.includes("--fit-max-tokens")) {
    parts.push("--fit-max-tokens");
  }
  if ((c.ple_io === "ram" || c.ple_io === "direct") && !extraTokens.includes("--ple-io")) {
    parts.push("--ple-io " + c.ple_io);
  }
  if (c.conversation_cache_mib > 0) {
    if (!extraTokens.includes("--conversation-cache-mib")) {
      parts.push("--conversation-cache-mib " + c.conversation_cache_mib);
    }
    if (!extraTokens.includes("--conversation-cache-slots")) {
      parts.push("--conversation-cache-slots " + c.conversation_cache_slots);
    }
  }
  if (c.conversation_cache_disk_mib > 0 && !extraTokens.includes("--conversation-cache-disk-mib")) {
    parts.push("--conversation-cache-disk-mib " + c.conversation_cache_disk_mib);
  }
  parts.push("--port " + c.port);
  if (c.alias) parts.push("--alias " + c.alias);
  if (c.extra_args) parts.push(c.extra_args);
  currentCommand = parts.join(" ");
  document.getElementById("cmdPreview").textContent = currentCommand;

  document.getElementById("openaiUrl").textContent = `http://127.0.0.1:${c.port}/v1`;
  const chip = document.getElementById("anthropicChip");
  chip.dataset.url = `http://127.0.0.1:${c.port}`;
  chip.textContent = `Anthropic: http://127.0.0.1:${c.port}`;
  document.getElementById("sideNativeLink").href = `http://127.0.0.1:${c.port}`;

  document.getElementById("savedModelName").textContent = c.model || "No model selected";
  const ramKvTag =
    c.conversation_cache_mib > 0
      ? " · ram-kv " +
        (c.conversation_cache_mib >= 1024 && c.conversation_cache_mib % 1024 === 0
          ? `${c.conversation_cache_mib / 1024}G`
          : `${c.conversation_cache_mib}M`)
      : "";
  const diskKvTag =
    c.conversation_cache_disk_mib > 0
      ? " · disk-kv " +
        (c.conversation_cache_disk_mib >= 1024 && c.conversation_cache_disk_mib % 1024 === 0
          ? `${c.conversation_cache_disk_mib / 1024}G`
          : `${c.conversation_cache_disk_mib}M`)
      : "";
  document.getElementById("savedFlagsSummary").textContent =
    `kv ${c.kv} · ctx ${(c.max_context / 1024).toFixed(0)}K · slots ${c.max_running} · ple ${c.ple_io} · vision ${c.vision} · reserve ${c.vram_reserve_mib}MiB` +
    (c.fit_max_tokens ? " · fit-max-tokens" : "") +
    ramKvTag +
    diskKvTag;

  renderCodeTabs();
  renderCodeBody();
  scheduleConfigValidation();
}

/* ==================== LIVE HARDWARE VALIDATION & PLAIN EXPLANATIONS ==================== */
function renderPlainExplanationsHtml(items) {
  if (!Array.isArray(items) || !items.length) {
    return `<div class="m-sub">Hardware settings summary will appear once hardware scan completes.</div>`;
  }
  return items
    .map(
      (it) => `<div class="wiz-explain-item">
        <div class="wiz-explain-head">
          <span class="wiz-explain-label">${escapeHtml(it.label || it.key || "")}</span>
          <span class="wiz-explain-val">${escapeHtml(it.value || "")}</span>
        </div>
        <div class="wiz-explain-meaning">${escapeHtml(it.simple_meaning || "")}</div>
        <div class="wiz-explain-why">${escapeHtml(it.why_picked || "")}</div>
      </div>`
    )
    .join("");
}

function _encodeFixValue(v) {
  return encodeURIComponent(JSON.stringify(v));
}

function renderConfigWarningsHtml(valRes, fromWizard) {
  if (!valRes || !valRes.ok) return "";
  const warns = Array.isArray(valRes.warnings) ? valRes.warnings : [];
  const isCustom = Boolean(valRes.is_custom);
  const fw = fromWizard ? "true" : "false";
  const parts = [];

  warns.forEach((w) => {
    const sevCls = w.severity === "error" ? "sev-error" : "sev-warn";
    const fixBtn =
      w.fix_field !== undefined && w.fix_value !== undefined
        ? `<button type="button" class="btn-pill sm primary" onclick="applySafeWarningFix('${escapeHtml(
            w.fix_field
          )}', '${_encodeFixValue(w.fix_value)}', ${fw})">Apply Safe Value</button>`
        : "";
    parts.push(`<div class="cfg-warn-card ${sevCls}">
      <div class="cfg-warn-copy">
        <div class="cfg-warn-title">${escapeHtml(w.title || "Hardware warning")}</div>
        <div class="cfg-warn-msg">${escapeHtml(w.message || "")}</div>
      </div>
      <div class="cfg-warn-actions">
        ${fixBtn}
      </div>
    </div>`);
  });

  if (isCustom) {
    const modeName = valRes.mode_name || "Recommended";
    const count = (valRes.custom_fields || []).length;
    const note = warns.length
      ? "You can still keep your manual choices, or reset to auto-tuned values for your PC."
      : `Manual override active (${count} setting${count === 1 ? "" : "s"} changed from ${modeName} auto-preset) — looks safe for ${valRes.hardware_summary || "your PC"}.`;
    parts.push(`<div class="cfg-warn-card sev-custom">
      <div class="cfg-warn-copy">
        <div class="cfg-warn-title">Custom Manual Settings Active</div>
        <div class="cfg-warn-msg">${escapeHtml(note)}</div>
      </div>
      <div class="cfg-warn-actions">
        <button type="button" class="btn-pill sm" onclick="resetToAutoRecommended(${fw})">Reset to Auto-Recommended</button>
      </div>
    </div>`);
  }
  return parts.join("");
}

function applyValidationResult(valRes) {
  if (!valRes || !valRes.ok) return;
  latestValidation = valRes;
  const setWarnEl = document.getElementById("settingsManualWarnings");
  if (setWarnEl) setWarnEl.innerHTML = renderConfigWarningsHtml(valRes, false);

  const setPlainEl = document.getElementById("settingsPlainGrid");
  if (setPlainEl) setPlainEl.innerHTML = renderPlainExplanationsHtml(valRes.plain_explanations);

  const wizWarnEl = document.getElementById("wizManualWarnings");
  if (wizWarnEl) wizWarnEl.innerHTML = renderConfigWarningsHtml(valRes, true);

  const wizExplainEl = document.getElementById("wizExplainGrid");
  if (wizExplainEl) wizExplainEl.innerHTML = renderPlainExplanationsHtml(valRes.plain_explanations);

  const wizResetBtn = document.getElementById("wizBtnResetAuto");
  if (wizResetBtn) wizResetBtn.style.display = valRes.is_custom ? "inline-flex" : "none";

  const wizHwPill = document.getElementById("wizWorkHwPill");
  if (wizHwPill && valRes.hardware_summary) {
    wizHwPill.textContent = valRes.hardware_summary;
  }
}

async function runConfigValidationNow() {
  try {
    const c = readForm();
    const mode = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
    const res = await fetch("/api/optimizer/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode, config: c }),
    });
    if (!res || !res.ok) return null;
    const data = await res.json();
    if (data && data.ok) {
      applyValidationResult(data);
    }
    return data;
  } catch (_) {
    return null;
  }
}

function scheduleConfigValidation() {
  if (validateConfigTimer) clearTimeout(validateConfigTimer);
  validateConfigTimer = setTimeout(() => {
    validateConfigTimer = null;
    runConfigValidationNow();
  }, 90);
}

function _setFormFieldByName(field, value) {
  const idMap = {
    max_context: "max_context",
    kv: "kv",
    max_running: "cfgMaxRunning",
    ple_io: "cfgPleIo",
    answer_room: "answer_room",
    vision: "vision",
    vram_reserve_mib: "vram_reserve_mib",
    conversation_cache_mib: "conversation_cache_mib",
    conversation_cache_disk_mib: "cfgConvCacheDiskMib",
    vram_elastic: "cfgVramElastic",
    resident_experts: "resident_experts",
  };
  const elId = idMap[field];
  if (!elId) return;
  const el = document.getElementById(elId);
  if (!el) return;
  if (el.type === "checkbox") {
    el.checked = Boolean(value);
  } else {
    el.value = String(value);
  }
  if (field === "vision") {
    const bv = document.getElementById("basicVisionToggle");
    if (bv) bv.checked = String(value) !== "off";
  }
}

async function applySafeWarningFix(field, encodedVal, fromWizard) {
  let parsed = null;
  try {
    parsed = JSON.parse(decodeURIComponent(encodedVal));
  } catch (_) {
    parsed = encodedVal;
  }
  _setFormFieldByName(field, parsed);
  syncPreview();
  if (fromWizard) {
    syncWizardManualFieldsFromForm();
    await saveOnly(true);
    renderWizardLaunchAndConnect();
  }
  await runConfigValidationNow();
  showToast("Applied safe hardware setting");
}

async function resetToAutoRecommended(fromWizard) {
  const mode = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
  await selectWorkloadMode(mode);
  if (fromWizard) {
    renderWizardWorkStep();
    renderWizardLaunchAndConnect();
  }
  await runConfigValidationNow();
  showToast("Reset to auto-recommended values for your hardware");
}

/* ==================== CODE EXAMPLES ==================== */
function setCategory(cat, btn) {
  currentCat = cat;
  document.querySelectorAll(".cat-btn").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  currentLang = CAT_LANGS[cat][0].id;
  renderCodeTabs();
  renderCodeBody();
}

function setOS(osName, btn) {
  currentOS = osName;
  document.querySelectorAll("#osTabs .sub-tab").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  renderCodeBody();
}

function renderCodeTabs() {
  const wrap = document.getElementById("langTabs");
  wrap.innerHTML = "";
  CAT_LANGS[currentCat].forEach((item) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "sub-tab" + (item.id === currentLang ? " active" : "");
    b.textContent = item.label;
    b.onclick = () => {
      currentLang = item.id;
      renderCodeTabs();
      renderCodeBody();
    };
    wrap.appendChild(b);
  });
  document.getElementById("osTabs").style.display =
    currentCat === "chat" && currentLang === "curl" ? "flex" : "none";
  const claudeBar = document.getElementById("claudeOptsBar");
  if (claudeBar) {
    claudeBar.style.display = currentCat === "claude" ? "flex" : "none";
    document.getElementById("btnClaudeUltra").classList.toggle("active", claudeSnippetVariant === "ultracode");
    const maxBtn = document.getElementById("btnClaudeMaxThink");
    if (maxBtn) maxBtn.classList.toggle("active", claudeSnippetVariant === "max_think");
    document.getElementById("btnClaudeDaily").classList.toggle("active", claudeSnippetVariant === "daily");
    document.getElementById("dailyWorkflowWrap").style.display = claudeSnippetVariant === "daily" ? "inline-flex" : "none";
  }
}

function setClaudeVariant(variant) {
  claudeSnippetVariant =
    variant === "ultracode" ? "ultracode" : variant === "max_think" ? "max_think" : "daily";
  renderCodeTabs();
  renderCodeBody();
}

function _computeAutoCompactWindow(maxCtx) {
  const n = parseInt(maxCtx, 10) || 262144;
  if (n >= 1048576) return 800000;
  if (n >= 524288) return 400000;
  if (n === 262144) return 200000;
  if (n === 131072) return 105000;
  return Math.max(100000, Math.floor((n * 0.78) / 10000) * 10000);
}

function _computeMaxOutputTokens(maxCtx) {
  const n = parseInt(maxCtx, 10) || 262144;
  if (n >= 262144) return 64000;
  if (n >= 131072) return 32768;
  return 16384;
}

function renderCodeBody() {
  const c = readForm();
  const port = c.port;
  const alias = c.alias;
  const compactWin = _computeAutoCompactWindow(c.max_context);
  const maxOutTok = _computeMaxOutputTokens(c.max_context);
  const isMaxThink = claudeSnippetVariant === "max_think";
  const disableWf =
    isMaxThink ||
    (claudeSnippetVariant === "daily" &&
      document.getElementById("chkDisableWorkflows") &&
      document.getElementById("chkDisableWorkflows").checked);
  const bypassPermEl = document.getElementById("chkBypassPermissions");
  const bypassPerm = Boolean(bypassPermEl && bypassPermEl.checked);
  const ultraModel = (latestState && latestState.config && latestState.config.ultracode_model) || "claude-opus-5-5";
  let code = "";

  if (currentCat === "claude") {
    const isUltra = claudeSnippetVariant === "ultracode";
    const claudeModel = isUltra ? ultraModel : alias;
    const launchCmd =
      "claude" +
      (isUltra ? " --effort ultracode" : isMaxThink ? " --effort max" : "") +
      (bypassPerm ? " --dangerously-skip-permissions" : "");
    if (currentLang === "bash") {
      const lines = [
        `export ANTHROPIC_BASE_URL="http://127.0.0.1:${port}"`,
        `export ANTHROPIC_AUTH_TOKEN="basalt"`,
        `export ANTHROPIC_MODEL="${claudeModel}"`,
        `export CLAUDE_CODE_MAX_OUTPUT_TOKENS="${maxOutTok}"`,
        `export CLAUDE_CODE_AUTO_COMPACT_WINDOW="${compactWin}"`,
      ];
      if (isUltra) lines.push(`export CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS="8"`);
      lines.push(disableWf ? `export CLAUDE_CODE_DISABLE_WORKFLOWS="1"` : `unset CLAUDE_CODE_DISABLE_WORKFLOWS`);
      lines.push(launchCmd);
      if (isUltra) lines.push(`# Or launch 'claude', type /effort, and press Tab to select Ultracode`);
      code = lines.join("\n");
    } else if (currentLang === "ps") {
      const lines = [
        `$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:${port}"`,
        `$env:ANTHROPIC_AUTH_TOKEN = "basalt"`,
        `$env:ANTHROPIC_MODEL = "${claudeModel}"`,
        `$env:CLAUDE_CODE_MAX_OUTPUT_TOKENS = "${maxOutTok}"`,
        `$env:CLAUDE_CODE_AUTO_COMPACT_WINDOW = "${compactWin}"`,
      ];
      if (isUltra) lines.push(`$env:CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS = "8"`);
      lines.push(
        disableWf
          ? `$env:CLAUDE_CODE_DISABLE_WORKFLOWS = "1"`
          : `Remove-Item Env:CLAUDE_CODE_DISABLE_WORKFLOWS -ErrorAction SilentlyContinue`
      );
      lines.push(launchCmd);
      if (isUltra) lines.push(`# Or launch 'claude', type /effort, and press Tab to select Ultracode`);
      code = lines.join("\n");
    } else {
      const lines = [
        `set ANTHROPIC_BASE_URL=http://127.0.0.1:${port}`,
        `set ANTHROPIC_AUTH_TOKEN=basalt`,
        `set ANTHROPIC_MODEL=${claudeModel}`,
        `set CLAUDE_CODE_MAX_OUTPUT_TOKENS=${maxOutTok}`,
        `set CLAUDE_CODE_AUTO_COMPACT_WINDOW=${compactWin}`,
      ];
      if (isUltra) lines.push(`set CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=8`);
      lines.push(disableWf ? `set CLAUDE_CODE_DISABLE_WORKFLOWS=1` : `set CLAUDE_CODE_DISABLE_WORKFLOWS=`);
      lines.push(launchCmd);
      code = lines.join("\n");
    }
  } else if (currentCat === "agents") {
    if (currentLang === "codex") {
      code =
`# Codex CLI (~/.codex/config.toml or env):
$env:OPENAI_BASE_URL = "http://127.0.0.1:${port}/v1"
$env:OPENAI_API_KEY = "basalt"
codex -m "${alias}"`;
    } else if (currentLang === "cline") {
      code =
`Provider Type  : OpenAI Compatible (or Anthropic)
Base URL       : http://127.0.0.1:${port}/v1
API Key        : basalt
Model ID       : ${alias}
Context Window : ${c.max_context}`;
    } else {
      code =
`# Aider:
$env:OPENAI_API_BASE = "http://127.0.0.1:${port}/v1"
$env:OPENAI_API_KEY = "basalt"
aider --model openai/${alias}`;
    }
  } else if (currentCat === "chat") {
    if (currentLang === "curl" && currentOS === "win") {
      code =
`$body = '{"model":"${alias}","messages":[{"role":"user","content":"Hello!"}]}'
Invoke-RestMethod -Uri "http://127.0.0.1:${port}/v1/chat/completions" \`
  -Method Post -ContentType "application/json" \`
  -Headers @{ Authorization = "Bearer basalt" } -Body $body`;
    } else if (currentLang === "curl") {
      code =
`curl http://127.0.0.1:${port}/v1/chat/completions \\
  -H "Authorization: Bearer basalt" \\
  -H "Content-Type: application/json" \\
  -d '{"model":"${alias}","messages":[{"role":"user","content":"Hello!"}]}'`;
    } else if (currentLang === "python") {
      code =
`from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:${port}/v1", api_key="basalt")
res = client.chat.completions.create(
    model="${alias}",
    messages=[{"role": "user", "content": "Hello!"}],
)
print(res.choices[0].message.content)`;
    } else {
      code =
`const res = await fetch("http://127.0.0.1:${port}/v1/chat/completions", {
  method: "POST",
  headers: { "Content-Type": "application/json", "Authorization": "Bearer basalt" },
  body: JSON.stringify({
    model: "${alias}",
    messages: [{ role: "user", content: "Hello!" }]
  })
});
console.log(await res.json());`;
    }
  } else {
    if (currentLang === "python") {
      code =
`import base64
from openai import OpenAI

img_b64 = base64.b64encode(open("screenshot.png", "rb").read()).decode()
client = OpenAI(base_url="http://127.0.0.1:${port}/v1", api_key="basalt")
res = client.chat.completions.create(
    model="${alias}",
    messages=[{"role": "user", "content": [
        {"type": "text", "text": "Describe this image."},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}}
    ]}],
)
print(res.choices[0].message.content)`;
    } else {
      code =
`# Make sure Vision Mode is 'dynamic' (0 MiB idle VRAM).
# You can paste screenshots directly inside Claude Code, Cline, or Open WebUI.
# Endpoint: http://127.0.0.1:${port}/v1/chat/completions`;
    }
  }
  document.getElementById("codeOutput").textContent = code;
}

function copySnippet() {
  copyText(document.getElementById("codeOutput").textContent, "Snippet copied");
}

function toggleExamples() {
  showExamplesManual = !showExamplesManual;
  updateQuickstartVisibility();
}

function updateQuickstartVisibility() {
  const hasReqs = latestRequests.length > 0;
  document.getElementById("reqTableWrap").style.display = hasReqs ? "block" : "none";
  document.getElementById("emptyNotice").style.display = hasReqs ? "none" : "block";
  document.getElementById("quickstartPanel").style.display = !hasReqs || showExamplesManual ? "block" : "none";
  document.getElementById("btnToggleExamples").textContent =
    !hasReqs || showExamplesManual ? "Hide Examples" : "Code Examples";
}

function setFilter(f, btn) {
  currentFilter = f;
  document.querySelectorAll(".fpill").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  renderRequests();
}

function toggleRequestRow(reqKey, ev) {
  if (ev) ev.stopPropagation();
  const key = String(reqKey);
  if (expandedReqIds.has(key)) {
    expandedReqIds.delete(key);
  } else {
    expandedReqIds.add(key);
  }
  renderRequests();
}

function copyRequestError(reqKey, ev) {
  if (ev) ev.stopPropagation();
  const msg = reqErrorStore[String(reqKey)];
  if (msg) copyText(msg, "Error message copied");
}

function renderRequests() {
  const q = document.getElementById("reqSearch").value.trim().toLowerCase();
  const rows = latestRequests.filter((r) => {
    if (currentFilter !== "all" && r.status !== currentFilter) return false;
    if (q) {
      const hay = `${r.ts} ${r.slot} ${r.status} ${r.end} ${r.error}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  reqErrorStore = {};
  const tbody = document.getElementById("reqTableBody");
  tbody.innerHTML = rows
    .map((r, idx) => {
      const rowKey = String(r.id != null ? r.id : `${r.ts || ""}_${r.slot || ""}_${idx}`);
      const isExp = expandedReqIds.has(rowKey);
      const tagCls = r.status === "completed" ? "ok" : r.status === "error" ? "err" : "live";
      const tagTxt = r.status === "in_flight" ? r.phase : r.end || r.status;
      const ppTotal = Number(r.pp_total || 0);
      const ppCached = Number(r.pp_cached || 0);
      const cachePct =
        r.cache_hit_pct != null
          ? Math.round(Number(r.cache_hit_pct))
          : ppTotal > 0
          ? Math.round((ppCached / ppTotal) * 100)
          : 0;
      const tg = Number(r.tg || 0);
      const outStr = r.status === "in_flight" && r.tg_cap ? `${tg}/${r.tg_cap}` : `${tg.toLocaleString()}`;
      const spd = r.tg_tps ? `${Number(r.tg_tps).toFixed(1)} t/s` : r.pp_tps ? `pp ${Math.round(Number(r.pp_tps))} t/s` : "—";
      const hitStr =
        r.hit_pct != null && Number(r.hit_pct) > 0
          ? `${Number(r.hit_pct).toFixed(1)}% / ${Number(r.pcie_pct || 0).toFixed(1)}%`
          : "—";

      const keyArg = escapeHtml(rowKey);
      let detailRow = "";
      if (isExp) {
        const ppMs = r.prompt_ms != null ? `${Number(r.prompt_ms).toFixed(0)} ms` : r.ttft_s ? `~${r.ttft_s}s` : "—";
        const decMs = r.decode_ms != null ? `${Number(r.decode_ms).toFixed(0)} ms` : "—";
        const durStr = r.duration_s != null ? `${Number(r.duration_s).toFixed(2)} s` : "—";
        const ppRate = r.pp_tps ? `${Math.round(Number(r.pp_tps)).toLocaleString()} t/s` : "—";
        const tgRate = r.tg_tps ? `${Number(r.tg_tps).toFixed(1)} t/s` : "—";
        const specStr = r.dl ? `dl ${r.dl} · acc ${Number(r.acc_pct || 0).toFixed(1)}%` : "—";
        const thinkBreak =
          r.thinking_tokens != null || r.answer_tokens != null
            ? `<div class="req-detail-item"><span class="req-detail-k">Thinking / Answer</span><span class="req-detail-v">${Number(r.thinking_tokens || 0).toLocaleString()} / ${Number(r.answer_tokens || 0).toLocaleString()}</span></div>`
            : "";
        let errBox = "";
        if (r.error) {
          reqErrorStore[rowKey] = String(r.error);
          errBox = `<div class="req-error-box">
            <div class="req-error-msg">${escapeHtml(r.error)}</div>
            <button type="button" class="btn-pill sm danger" onclick="copyRequestError('${keyArg}', event)">Copy Error</button>
          </div>`;
        }
        detailRow = `<tr class="req-detail-row">
          <td colspan="8">
            <div class="req-detail-grid">
              <div class="req-detail-item"><span class="req-detail-k">Prefill</span><span class="req-detail-v">${ppTotal.toLocaleString()} tok · ${ppRate} · ${ppMs}</span></div>
              <div class="req-detail-item"><span class="req-detail-k">KV Cache Hit</span><span class="req-detail-v">${ppCached.toLocaleString()} reused (${cachePct}%)</span></div>
              <div class="req-detail-item"><span class="req-detail-k">Decode</span><span class="req-detail-v">${tg.toLocaleString()}${r.tg_cap ? "/" + Number(r.tg_cap).toLocaleString() : ""} tok · ${tgRate} · ${decMs}</span></div>
              <div class="req-detail-item"><span class="req-detail-k">Duration / Stop</span><span class="req-detail-v">${durStr} · ${escapeHtml(r.end || r.phase || r.status)}</span></div>
              <div class="req-detail-item"><span class="req-detail-k">Speculative</span><span class="req-detail-v">${specStr}</span></div>
              <div class="req-detail-item"><span class="req-detail-k">Expert VRAM / PCIe</span><span class="req-detail-v">${hitStr}</span></div>
              ${thinkBreak}
            </div>
            ${errBox}
          </td>
        </tr>`;
      }

      return `<tr class="req-main-row${isExp ? " is-expanded" : ""}" onclick="toggleRequestRow('${keyArg}', event)">
        <td class="col-exp">
          <button type="button" class="req-exp-btn" aria-expanded="${isExp ? "true" : "false"}" aria-label="Toggle request details" onclick="toggleRequestRow('${keyArg}', event)">
            <svg class="req-exp-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </button>
        </td>
        <td>${escapeHtml(r.ts)} <span style="color:var(--soft)">${escapeHtml(r.slot)}</span></td>
        <td><span class="tag ${tagCls}">${escapeHtml(tagTxt)}</span></td>
        <td>${ppTotal.toLocaleString()} <span style="color:var(--soft)">(${cachePct}%)</span></td>
        <td>${escapeHtml(outStr)}</td>
        <td>${r.ttft_s ? r.ttft_s + "s" : "—"}</td>
        <td>${escapeHtml(spd)}</td>
        <td>${escapeHtml(hitStr)}</td>
      </tr>${detailRow}`;
    })
    .join("");
}

/* ==================== WORKLOAD OPTIMIZER ==================== */
async function loadModes() {
  try {
    const res = await fetch("/api/optimizer/modes");
    latestModes = await res.json();
    renderWorkloadViews();
  } catch (_) {}
}

function renderWorkloadViews() {
  if (!latestModes || !latestModes.ok) return;
  const activeMode = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
  const modes = latestModes.modes || [];
  const recs = latestModes.recommendations || {};

  const pillsWrap = document.getElementById("apiModePills");
  pillsWrap.innerHTML = modes
    .map((m) => {
      const cls = m.id === activeMode ? "mode-pill active" : "mode-pill";
      const badge = m.badge === "Recommended" ? `<span class="preset-tag">Recommended</span>` : "";
      return `<button type="button" class="${cls}" onclick="selectWorkloadMode('${m.id}')">${escapeHtml(m.short)} ${badge}</button>`;
    })
    .join("");

  const curRec = recs[activeMode];
  if (curRec) {
    const curMeta = curRec.meta || {};
    const traitsHtml = (curRec.traits || [])
      .map((t) => `<span class="trait-chip">${escapeHtml(t.label)}: <strong>${escapeHtml(t.value)}</strong></span>`)
      .join("");
    const reasonsHtml = (curRec.reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("");
    const tipsHtml = (curRec.tips || []).map((t) => `<div style="margin-top:6px; color:var(--emerald);"><strong>Tip:</strong> ${escapeHtml(t)}</div>`).join("");
    document.getElementById("apiModeWhy").innerHTML = `
      <div>${escapeHtml(curMeta.tagline || "")}</div>
      <div class="trait-chips" style="margin-top:8px;">${traitsHtml}</div>
      ${tipsHtml}
      <details class="inline-details">
        <summary>Technical details</summary>
        <div class="tech-body">
          <div class="preset-flags">${escapeHtml(curRec.summary || "")}</div>
          <ul class="preset-reasons">${reasonsHtml}</ul>
        </div>
      </details>
    `;
  }

  const grid = document.getElementById("workloadsGrid");
  grid.innerHTML = modes
    .map((m) => {
      const rec = recs[m.id] || {};
      const activeCls = m.id === activeMode ? "preset-card active" : "preset-card";
      const traitsHtml = (rec.traits || [])
        .map((t) => `<span class="trait-chip">${escapeHtml(t.label)}: <strong>${escapeHtml(t.value)}</strong></span>`)
        .join("");
      const reasonsHtml = (rec.reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("");
      return `<div class="${activeCls}">
        <div class="preset-select-zone" tabindex="0" role="button" aria-pressed="${m.id === activeMode ? "true" : "false"}" onclick="selectWorkloadMode('${m.id}')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();selectWorkloadMode('${m.id}');}">
          <div class="preset-title">${escapeHtml(m.name)} <span class="preset-tag">${escapeHtml(m.badge)}</span></div>
          <div class="preset-desc">${escapeHtml(m.tagline)}</div>
          <div class="trait-chips">${traitsHtml}</div>
        </div>
        <details class="tech-details">
          <summary>Technical Details &amp; Flags</summary>
          <div class="tech-body">
            <div class="preset-flags">${escapeHtml(rec.summary || "")}</div>
            <ul class="preset-reasons">${reasonsHtml}</ul>
          </div>
        </details>
      </div>`;
    })
    .join("");
}

async function selectWorkloadMode(mode) {
  const res = await fetch("/api/optimizer/apply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, reload: false }),
  });
  const data = await res.json();
  if (data.ok && data.config) {
    claudeSnippetVariant =
      mode === "claude_ultra"
        ? "ultracode"
        : mode === "claude_max_think"
        ? "max_think"
        : "daily";
    populateForm(data.config, latestState ? latestState.models : []);
    await pollState();
    await loadModes();
    showToast("Workload preset applied" + (latestState && latestState.running ? " — click Apply & Reload Model" : ""));
  }
}

async function applySelectedModeAndReload() {
  const mode = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
  showToast("Applying workload & reloading server...");
  await fetch("/api/optimizer/apply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, reload: true }),
  });
  pollState();
}

/* ==================== SERVER ACTIONS ==================== */
async function saveOnly(silent) {
  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(readForm()),
  });
  if (!silent) showToast("Settings saved");
  pollState();
}

async function serverAction(action) {
  const payload = action === "stop" ? {} : readForm();
  const res = await fetch("/api/" + action, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!data.ok && data.error) {
    showToast("Error: " + data.error);
  } else {
    showToast(action === "stop" ? "Model ejected" : action === "restart" ? "Reloading model..." : "Loading model...");
  }
  pollState();
}

async function testApi() {
  const el = document.getElementById("apiPingText");
  el.textContent = "Checking...";
  const res = await fetch("/api/test");
  const d = await res.json();
  if (d.ok) {
    el.style.color = "var(--emerald)";
    el.textContent = `Online · ${d.latency_ms}ms`;
  } else {
    el.style.color = "var(--red)";
    el.textContent = "Offline";
  }
}

async function clearRequests() {
  await fetch("/api/requests/clear", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  latestRequests = [];
  lastReqSig = "";
  renderRequests();
  updateQuickstartVisibility();
  showToast("Traffic log cleared");
}

async function clearLogs() {
  await fetch("/api/logs/clear", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  lastLogCount = -1;
  document.getElementById("consoleBox").innerHTML = "";
}

async function rescanHardware() {
  showToast("Scanning GPU, CPU, RAM & disk...");
  await fetch("/api/hardware?refresh=1");
  await pollState();
  await loadModes();
}

async function runAutoFix(fixId) {
  const res = await fetch("/api/autofix", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fix_id: fixId, reload: true }),
  });
  const d = await res.json();
  if (d.ok) {
    showToast(d.message || "Auto-fix applied");
    if (d.config) populateForm(d.config, latestState ? latestState.models : []);
    pollState();
    loadModes();
  } else {
    showToast("Fix error: " + (d.error || "failed"));
  }
}

function runDetectedFix() {
  if (currentActiveFix) runAutoFix(currentActiveFix);
}

function setRestartStudioBusy(busy) {
  const sideBtn = document.getElementById("btnRestartStudioSide");
  const sideLbl = document.getElementById("restartStudioSideLabel");
  const setBtn = document.getElementById("btnRestartStudioSettings");
  if (sideBtn) {
    sideBtn.disabled = busy;
    sideBtn.classList.toggle("is-restarting", busy);
  }
  if (sideLbl) {
    sideLbl.textContent = busy ? "Restarting..." : "Restart Kuroishi";
  }
  if (setBtn) {
    setBtn.disabled = busy;
    setBtn.classList.toggle("is-restarting", busy);
  }
}

async function restartStudio() {
  if (studioRestarting) return;
  const d = latestState || {};
  const t = d.telemetry || {};
  const am = d.api_metrics || {};
  const isBusy = Boolean(
    (d.running && ["prefill", "decoding", "starting"].includes(t.stage)) ||
      (am.reachable &&
        (Number(am.queued_count || 0) > 0 || ["reading", "generating", "loading"].includes(am.live_state)))
  );

  if (isBusy) {
    const ok = window.confirm(
      "Basalt is actively generating or has queued requests right now. Restarting Kuroishi will stop the managed Basalt engine and interrupt active work.\n\nRestart Kuroishi anyway?"
    );
    if (!ok) return;
  } else if (d.running) {
    const ok = window.confirm(
      "A model is currently loaded by Kuroishi. Restarting will stop the Basalt engine cleanly and reload the dashboard.\n\nRestart Kuroishi now?"
    );
    if (!ok) return;
  }

  studioRestarting = true;
  setRestartStudioBusy(true);
  try {
    const res = await fetch("/api/studio/restart", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_start: false }),
    });
    if (res.status === 404) {
      studioRestarting = false;
      setRestartStudioBusy(false);
      showToast("Older background server running — manual one-time restart needed");
      window.alert(
        "The currently running background server predates 1-click Restart Kuroishi.\n\n" +
          "Close this window once, stop the process listening on port 7860, and relaunch Kuroishi."
      );
      return;
    }
    let data = {};
    try {
      data = await res.json();
    } catch (_) {}
    if (!res.ok || !data.ok) {
      studioRestarting = false;
      setRestartStudioBusy(false);
      showToast("Restart failed: " + (data.error || "HTTP " + res.status));
      return;
    }

    const oldBootId = String(data.boot_id || studioBootId || "");
    showToast("Restarting Kuroishi...");
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      try {
        const hRes = await fetch(`/api/health?_=${Date.now()}`, { cache: "no-store" });
        if (hRes.ok) {
          const hData = await hRes.json();
          if (hData && hData.boot_id && (!oldBootId || String(hData.boot_id) !== oldBootId)) {
            showToast("Kuroishi restarted — reloading...");
            window.location.reload();
            return;
          }
        }
      } catch (_) {}
    }

    studioRestarting = false;
    setRestartStudioBusy(false);
    showToast("Kuroishi restart timed out — refresh this page manually.");
  } catch (e) {
    studioRestarting = false;
    setRestartStudioBusy(false);
    showToast("Restart error: " + String(e));
  }
}

/* ==================== MODEL HUB ==================== */
function renderLocalModels(models, engineDir) {
  const row = document.getElementById("localModelsRow");
  const dirLabel = document.getElementById("localModelsDirLabel");
  const cleanEng = (engineDir || "").replace(/[\\/]+$/, "");
  const sep = cleanEng && cleanEng.includes("/") && !cleanEng.includes("\\") ? "/" : "\\";
  dirLabel.textContent = cleanEng ? `Stored in ${cleanEng}${sep}models` : "Link or install an engine to manage local .basalt files.";
  if (!models || !models.length) {
    row.innerHTML = `<div class="m-sub">No .basalt files found locally yet. Download one below!</div>`;
    return;
  }
  row.innerHTML = models
    .map((m) => {
      const name = typeof m === "string" ? m : m.name;
      const quant = typeof m === "string" ? "" : m.quant;
      const size = typeof m === "string" ? "" : `${m.size_gib} GiB`;
      return `<div class="local-model-pill">
        <div>
          <div class="name">${escapeHtml(name)}</div>
          <div class="meta">${escapeHtml(quant)} · ${escapeHtml(size)}</div>
        </div>
        <button type="button" class="btn-pill emerald" style="padding:5px 11px; font-size:12px;" onclick="loadLocalModel('${escapeHtml(name)}')">Load</button>
      </div>`;
    })
    .join("");
}

async function loadLocalModel(filename) {
  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model: filename }),
  });
  document.getElementById("model").value = filename;
  document.getElementById("topModelSelect").value = filename;
  syncPreview();
  switchView("api");
  serverAction("restart");
}

async function searchHub(forceRefresh) {
  const q = document.getElementById("hubSearchInput").value.trim();
  const grid = document.getElementById("hubGrid");
  grid.innerHTML = `<div class="m-sub">Fetching Basalt repositories from Hugging Face...</div>`;
  try {
    const res = await fetch(`/api/hub/catalog?q=${encodeURIComponent(q)}&refresh=${forceRefresh ? "1" : "0"}`);
    const data = await res.json();
    const repos = data.repos || [];
    if (!repos.length) {
      grid.innerHTML = `<div class="m-sub">No matching repositories found. Paste any Hugging Face <code>owner/repo</code> ID and click Inspect Repo.</div>`;
      return;
    }
    grid.innerHTML = repos
      .map((r) => {
        const badge = r.featured ? `<span class="meta-badge official">Official</span>` : `<span class="meta-badge">HF</span>`;
        const dlText = r.downloads ? `${fmtCompact(r.downloads)} DLs` : "";
        return `<div class="hub-card" tabindex="0" role="button" onclick="openRepoModal('${escapeHtml(r.id)}')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openRepoModal('${escapeHtml(r.id)}');}">
          <div class="hub-card-top">
            <div>
              <div class="hub-card-title">${escapeHtml(r.title)}</div>
              <div class="hub-card-repo">${escapeHtml(r.id)}</div>
            </div>
            ${badge}
          </div>
          <div class="hub-card-desc">${escapeHtml(r.description || "")}</div>
          <div class="hub-card-meta">
            <span class="meta-badge">${escapeHtml(r.arch || "Basalt")}</span>
            <span class="meta-badge">Ctx ${escapeHtml(r.context || "262K")}</span>
            ${r.vision ? `<span class="meta-badge">Vision</span>` : ""}
            ${dlText ? `<span class="meta-badge">${escapeHtml(dlText)}</span>` : ""}
          </div>
        </div>`;
      })
      .join("");
  } catch (e) {
    grid.innerHTML = `<div class="m-sub">Failed to load catalog: ${escapeHtml(String(e))}</div>`;
  }
}

function openDirectRepoFromSearch() {
  const val = document.getElementById("hubSearchInput").value.trim();
  if (!val.includes("/")) {
    showToast("Paste an owner/repo ID (e.g. jesdga/Qwen4-35B-A3B-Basalt)");
    return;
  }
  openRepoModal(val);
}

async function openRepoModal(repoId) {
  const dlg = document.getElementById("repoModal");
  document.getElementById("repoModalTitle").textContent = repoId;
  document.getElementById("repoModalSub").textContent = "Inspecting .basalt quantizations and checking hardware fitment...";
  document.getElementById("repoFilesState").textContent = "Querying Hugging Face tree API...";
  document.getElementById("repoFilesList").innerHTML = "";
  const hw = latestState && latestState.hardware;
  document.getElementById("repoModalDiskNote").textContent = hw
    ? `Free disk on ${hw.disk_drive || "models drive"}: ${hw.disk_free_gib} GiB`
    : "";
  dlg.showModal();

  try {
    const res = await fetch(`/api/hub/files?repo=${encodeURIComponent(repoId)}`);
    const data = await res.json();
    if (!data.ok) {
      document.getElementById("repoFilesState").textContent = data.error || "Could not inspect repository.";
      return;
    }
    const files = data.files || [];
    if (!files.length) {
      document.getElementById("repoFilesState").textContent = "No .basalt files found in main branch.";
      return;
    }
    document.getElementById("repoFilesState").textContent = `Found ${files.length} .basalt file(s):`;
    document.getElementById("repoFilesList").innerHTML = files
      .map((f) => {
        const recBadge = f.recommended ? `<span class="tag ok">Recommended for your GPU</span>` : "";
        const fitCls = f.fitment.tone || "warn";
        const fitTag = `<span class="tag ${fitCls}">${escapeHtml(f.fitment.badge)}</span>`;
        const rowCls = f.recommended ? "file-row recommended" : "file-row";
        let actionBtn = "";
        if (f.downloaded) {
          actionBtn = `<button type="button" class="btn-pill emerald" onclick="document.getElementById('repoModal').close(); loadLocalModel('${escapeHtml(f.filename)}')">Load Model</button>`;
        } else if (f.fitment.status === "too_large") {
          actionBtn = `<button type="button" class="btn-pill" disabled title="${escapeHtml(f.fitment.reason)}">Insufficient Space/RAM</button>`;
        } else {
          const lbl = f.partial_bytes > 0 ? `Resume (${fmtBytes(f.partial_bytes)})` : "Download";
          actionBtn = `<button type="button" class="btn-pill primary" onclick="startHubDownload('${escapeHtml(f.repo_id)}', '${escapeHtml(f.filename)}', ${f.size_bytes})">${lbl}</button>`;
        }
        return `<div class="${rowCls}">
          <div style="flex:1; min-width:220px;">
            <div class="file-title">${escapeHtml(f.filename)}</div>
            <div class="file-badges">
              <span class="meta-badge">${escapeHtml(f.quant)}</span>
              <span class="meta-badge">${f.size_gib} GiB</span>
              ${fitTag}
              ${recBadge}
            </div>
            <div class="m-sub" style="margin-top:4px; white-space:normal;">${escapeHtml(f.quant_note)} · ${escapeHtml(f.fitment.reason)}</div>
          </div>
          <div class="pill-actions">${actionBtn}</div>
        </div>`;
      })
      .join("");
  } catch (e) {
    document.getElementById("repoFilesState").textContent = "Error: " + String(e);
  }
}

async function startHubDownload(repoId, filename, sizeBytes) {
  const res = await fetch("/api/hub/download/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo_id: repoId, filename, size_bytes: sizeBytes }),
  });
  const data = await res.json();
  if (!data.ok) {
    showToast(data.error || "Download failed to start");
    return;
  }
  document.getElementById("repoModal").close();
  showToast(data.already_exists ? "Model already exists locally" : `Downloading ${filename}...`);
  pollState();
}

async function dlAction(action, key) {
  await fetch(`/api/hub/download/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key }),
  });
  pollState();
}

function renderDownloads(downloads) {
  const card = document.getElementById("downloadsCard");
  const list = document.getElementById("downloadsList");
  const badge = document.getElementById("navDlBadge");
  const activeCount = (downloads || []).filter((d) => d.status === "downloading" || d.status === "starting").length;

  badge.style.display = activeCount > 0 ? "inline-flex" : "none";
  badge.textContent = String(activeCount);

  if (!downloads || !downloads.length) {
    card.style.display = "none";
    return;
  }
  card.style.display = "block";
  const rowsHtml = downloads
    .map((d) => {
      let actions = "";
      if (d.status === "downloading" || d.status === "starting") {
        actions = `
          <button type="button" class="btn-pill" style="padding:4px 10px; font-size:12px;" onclick="dlAction('pause','${escapeHtml(d.key)}')">Pause</button>
          <button type="button" class="btn-pill danger" style="padding:4px 10px; font-size:12px;" onclick="dlAction('cancel','${escapeHtml(d.key)}')">Cancel</button>
        `;
      } else if (d.status === "paused" || d.status === "error") {
        actions = `
          <button type="button" class="btn-pill emerald" style="padding:4px 10px; font-size:12px;" onclick="dlAction('resume','${escapeHtml(d.key)}')">Resume</button>
          <button type="button" class="btn-pill danger" style="padding:4px 10px; font-size:12px;" onclick="dlAction('cancel','${escapeHtml(d.key)}')">Cancel</button>
        `;
      } else if (d.status === "completed") {
        actions = `<button type="button" class="btn-pill emerald" style="padding:4px 10px; font-size:12px;" onclick="loadLocalModel('${escapeHtml(d.filename)}')">Load Model</button>`;
      }
      const cls = d.status === "completed" ? "ok" : d.status === "error" ? "err" : d.status === "paused" ? "warn" : "live";
      return `<div class="dl-row">
        <div class="dl-top">
          <div>
            <strong>${escapeHtml(d.filename)}</strong>
            <span class="tag ${cls}" style="margin-left:6px;">${escapeHtml(d.status)}</span>
          </div>
          <div class="pill-actions">${actions}</div>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, d.percent || 0)}%"></div></div>
        <div class="dl-stats">${d.percent || 0}% · ${fmtBytes(d.downloaded_bytes)} / ${fmtBytes(d.total_bytes)} · ${d.speed_mbps || 0} MB/s · ETA ${fmtEta(d.eta_s)}${d.error ? " · " + escapeHtml(d.error) : ""}</div>
      </div>`;
    })
    .join("");
  list.innerHTML = rowsHtml;
  const wizDl = document.getElementById("wizDownloadsList");
  if (wizDl) wizDl.innerHTML = rowsHtml;
}

function toggleTokenPanel() {
  const p = document.getElementById("tokenPanel");
  p.style.display = p.style.display === "none" ? "block" : "none";
}

async function saveToken(clear) {
  const val = clear ? "" : document.getElementById("hfTokenInput").value.trim();
  const res = await fetch("/api/hub/token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: val }),
  });
  const d = await res.json();
  document.getElementById("hfTokenInput").value = "";
  showToast(d.has_token ? "HF token saved locally" : "HF token cleared");
  pollState();
}

/* ==================== ENGINE SETUP WIZARD ==================== */
async function openEngineWizard() {
  const dlg = document.getElementById("engineModal");
  dlg.showModal();
  refreshEngineWizard();
}

async function refreshEngineWizard() {
  const [stRes, relRes] = await Promise.all([
    fetch("/api/engine/status"),
    fetch("/api/engine/latest"),
  ]);
  const st = await stRes.json();
  const rel = await relRes.json();

  document.getElementById("enginePathInput").value = st.engine_dir || (st.candidates && st.candidates[0]) || "";
  document.getElementById("engineInstallTarget").value = st.default_install_dir || "";
  document.getElementById("engineModalStatus").textContent = st.engine_valid
    ? `Linked: ${st.engine_dir}`
    : "No valid engine linked yet";

  const candWrap = document.getElementById("engineCandidatesList");
  const cands = st.candidates || [];
  if (!cands.length) {
    candWrap.innerHTML = `<div class="m-sub">No existing Basalt folder detected automatically.</div>`;
  } else {
    candWrap.innerHTML = cands
      .map((p) => {
        const isCur = p.toLowerCase() === (st.engine_dir || "").toLowerCase();
        return `<div class="cand-row">
          <span class="mono-pill">${escapeHtml(p)}</span>
          <button type="button" class="btn-pill ${isCur ? "emerald" : "primary"}" style="padding:5px 12px; font-size:12px;" onclick="linkEnginePath('${escapeHtml(p.replace(/\\/g, "\\\\"))}')">${isCur ? "Linked" : "Use This Engine"}</button>
        </div>`;
      })
      .join("");
  }

  const relEl = document.getElementById("latestReleaseInfo");
  if (rel.ok) {
    relEl.innerHTML = `Latest release: <strong>${escapeHtml(rel.tag)}</strong> · <code>${escapeHtml(rel.asset_name)}</code> (${rel.asset_size_mb} MB)`;
  } else {
    relEl.textContent = rel.error || "Could not check GitHub release.";
  }

  updateInstallProgress(st.install);
  if (st.engine_update || st.installed_version || st.latest_version) {
    renderEngineUpdateUI({
      engine_update: st.engine_update || st,
      engine_status: st,
    });
  }
}

function isEngineInferenceBusy(d) {
  if (!d) return false;
  const t = d.telemetry || {};
  const am = d.api_metrics || {};
  return Boolean(
    (d.running && ["prefill", "decoding", "starting"].includes(t.stage)) ||
      (am.reachable &&
        (Number(am.queued_count || 0) > 0 || ["reading", "generating", "loading"].includes(am.live_state)))
  );
}

function renderEngineUpdateUI(d) {
  const eu = d && d.engine_update ? d.engine_update : null;
  const pill = document.getElementById("btnEngineUpdatePill");
  const pillText = document.getElementById("engineUpdatePillText");
  const mInst = document.getElementById("engineInstalledVer");
  const mLat = document.getElementById("engineLatestVer");
  const mTag = document.getElementById("engineUpdateTag");
  const mNote = document.getElementById("engineUpdateNote");
  const mRel = document.getElementById("engineReleaseLink");
  const mBtn = document.getElementById("btnEngineUpdateNow");
  const sInst = document.getElementById("settingsEngineInstalledVer");
  const sLat = document.getElementById("settingsEngineLatestVer");
  const sTag = document.getElementById("settingsEngineUpdateTag");
  const sBtn = document.getElementById("btnSettingsEngineUpdate");
  const sDef = document.getElementById("settingsEngineDeferredNote");

  if (!eu) {
    if (pill) pill.hidden = true;
    return;
  }

  const instVer = eu.installed_version || "—";
  const latVer = eu.latest_version || "—";
  const avail = Boolean(eu.update_available);
  const st = String(eu.auto_update_state || "idle");
  const active = Boolean(eu.install_active || st === "updating");
  const deferred = st === "deferred_busy";
  const stage = String(eu.install_stage || "idle");
  const pct = Number(eu.install_percent || 0);

  // Header badge: hidden when up-to-date & idle -> zero clutter!
  if (pill && pillText) {
    const showPill = avail || active;
    pill.hidden = !showPill;
    pill.classList.toggle("is-updating", active);
    if (active) {
      if (stage === "installing_deps") pillText.textContent = "Syncing venv...";
      else if (stage === "extracting") pillText.textContent = "Extracting...";
      else if (pct > 0) pillText.textContent = `Updating ${Math.round(pct)}%`;
      else pillText.textContent = "Updating...";
      pill.title = eu.auto_update_message || "Updating Basalt engine...";
    } else if (deferred) {
      pillText.textContent = latVer !== "—" ? `Update ${latVer}` : "Update queued";
      pill.title = "Update deferred while inference is active — click for details";
    } else if (avail) {
      pillText.textContent = latVer !== "—" ? `Update ${latVer}` : "Update";
      pill.title = `Basalt ${latVer} available (installed: ${instVer})`;
    }
  }

  if (mInst) mInst.textContent = instVer;
  if (mLat) mLat.textContent = latVer;
  if (sInst) sInst.textContent = instVer;
  if (sLat) sLat.textContent = latVer;

  let tagCls = "tag";
  let tagTxt = "Checking...";
  if (active) {
    tagCls = "tag live";
    tagTxt = stage === "installing_deps" ? "Syncing .venv..." : "Updating...";
  } else if (deferred) {
    tagCls = "tag warn";
    tagTxt = "Deferred (busy)";
  } else if (st === "error") {
    tagCls = "tag err";
    tagTxt = "Check failed";
  } else if (avail) {
    tagCls = "tag warn";
    tagTxt = "Update available";
  } else if (instVer !== "—" && (st === "up_to_date" || latVer !== "—")) {
    tagCls = "tag ok";
    tagTxt = "Up to date";
  } else if (st === "checking") {
    tagCls = "tag";
    tagTxt = "Checking...";
  }
  if (mTag) { mTag.className = tagCls; mTag.textContent = tagTxt; }
  if (sTag) { sTag.className = tagCls; sTag.textContent = tagTxt; }

  const btnLabel = latVer !== "—" ? `Update to ${latVer}` : "Update Now";
  if (mBtn) {
    mBtn.style.display = avail && !active ? "inline-flex" : "none";
    mBtn.textContent = btnLabel;
  }
  if (sBtn) {
    sBtn.style.display = avail && !active ? "inline-flex" : "none";
    sBtn.textContent = btnLabel;
  }

  if (sDef) {
    sDef.style.display = deferred ? "block" : "none";
  }

  if (mNote) {
    if (deferred) {
      mNote.textContent = "Deferred while inference is active — will install automatically once idle.";
    } else if (eu.auto_update_message) {
      mNote.textContent = eu.auto_update_message;
    } else if (eu.is_git_repo && avail) {
      mNote.textContent = "Git checkout detected: update will install to Kuroishi's managed engine folder and link models safely.";
    } else {
      mNote.textContent = "Checks GitHub releases automatically when idle.";
    }
  }

  if (mRel) {
    const safeUrl = typeof eu.release_url === "string" && /^https:\/\/github\.com\//.test(eu.release_url) ? eu.release_url : "";
    if (safeUrl) {
      mRel.href = safeUrl;
      mRel.style.display = "inline";
    } else {
      mRel.style.display = "none";
    }
  }

  if (!window._autoUpdateToggling && typeof eu.auto_update_engine === "boolean") {
    const chkSet = document.getElementById("chkAutoUpdateEngine");
    const chkMod = document.getElementById("chkAutoUpdateEngineModal");
    if (chkSet) chkSet.checked = eu.auto_update_engine;
    if (chkMod) chkMod.checked = eu.auto_update_engine;
  }
}

async function onAutoUpdateToggle(enabled) {
  const val = Boolean(enabled);
  window._autoUpdateToggling = true;
  const chkSet = document.getElementById("chkAutoUpdateEngine");
  const chkMod = document.getElementById("chkAutoUpdateEngineModal");
  if (chkSet) chkSet.checked = val;
  if (chkMod) chkMod.checked = val;
  try {
    await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auto_update_engine: val }),
    });
    showToast(val ? "Auto-update Basalt Engine enabled (idle-only)" : "Auto-update Basalt Engine disabled");
    await pollState();
  } catch (_) {
    showToast("Could not save auto-update preference");
  } finally {
    window._autoUpdateToggling = false;
  }
}

async function checkEngineUpdateNow() {
  const btn = document.getElementById("btnCheckEngineUpdate");
  if (btn) { btn.disabled = true; btn.textContent = "Checking..."; }
  try {
    const res = await fetch("/api/engine/check-update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    if (res.status === 404) {
      showToast("Restart Kuroishi once to activate automatic engine updates");
      return;
    }
    const d = await res.json();
    if (!d.ok) {
      showToast(d.error || "Could not check GitHub releases");
      return;
    }
    renderEngineUpdateUI({ engine_update: d });
    if (d.update_available) {
      showToast(`Update available: ${d.latest_version || "new release"}`);
    } else {
      showToast(`Basalt ${d.installed_version || d.latest_version || ""} is up to date`.trim());
    }
    pollState();
  } catch (e) {
    showToast("Update check failed: " + String(e));
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Check"; }
  }
}

async function triggerEngineUpdate(forceOverride) {
  let force = Boolean(forceOverride);
  if (!force && isEngineInferenceBusy(latestState)) {
    const ok = window.confirm(
      "Basalt is actively generating or has queued requests right now. Updating now will stop basalt.exe and interrupt active work.\n\nForce update now? (Click Cancel to wait until idle)"
    );
    if (!ok) {
      showToast("Update deferred until inference is idle");
      return;
    }
    force = true;
  }

  try {
    const res = await fetch("/api/engine/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force }),
    });
    if (res.status === 404) {
      showToast("Restart Kuroishi once to activate 1-click engine updates");
      return;
    }
    let d = {};
    try { d = await res.json(); } catch (_) {}

    if (res.status === 409 && d.deferred_busy) {
      const ok = window.confirm(
        (d.error || "Inference is actively running.") + "\n\nForce stop Basalt and update now? (Cancel to wait until idle)"
      );
      if (ok) return triggerEngineUpdate(true);
      showToast("Update deferred — will install automatically when idle");
      pollState();
      return;
    }
    if (!res.ok || !d.ok) {
      showToast(d.error || "Engine update failed to start");
      return;
    }
    const dlg = document.getElementById("engineModal");
    if (dlg && !dlg.open) {
      dlg.showModal();
      refreshEngineWizard();
    }
    showToast(
      d.redirected_from_git
        ? `Updating to ${d.tag || "latest"} in AppData (git clone preserved)...`
        : `Updating Basalt to ${d.tag || "latest"}...`
    );
    pollState();
  } catch (e) {
    showToast("Engine update error: " + String(e));
  }
}

function updateInstallProgress(inst) {
  if (!inst) return;
  const pairs = [
    ["installProgressWrap", "installProgressBar", "installProgressText"],
    ["wizInstallProgressWrap", "wizInstallProgressBar", "wizInstallProgressText"],
  ];
  const pctVal = Math.min(100, Number(inst.percent || 0));
  let txt = inst.message || inst.stage;
  if (inst.error) {
    txt = inst.error;
  } else if (inst.stage === "downloading") {
    txt = `${inst.message || "Downloading"} (${pctVal.toFixed(0)}% · ${inst.speed_mbps || 0} MB/s)`;
  } else if (inst.stage === "installing_deps") {
    txt = inst.message || "Syncing Python .venv dependencies...";
  } else if (inst.stage === "extracting") {
    txt = inst.message || "Extracting Basalt release...";
  }
  pairs.forEach(([wrapId, barId, txtId]) => {
    const wrap = document.getElementById(wrapId);
    if (!wrap) return;
    if (inst.stage === "idle") {
      wrap.style.display = "none";
      return;
    }
    wrap.style.display = "block";
    const bar = document.getElementById(barId);
    const tEl = document.getElementById(txtId);
    if (bar) bar.style.width = `${pctVal}%`;
    if (tEl) tEl.textContent = txt;
  });
}

async function browseEngineFolder() {
  const res = await fetch("/api/engine/browse", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  const d = await res.json();
  if (d.path) {
    document.getElementById("enginePathInput").value = d.path;
  }
}

async function linkEngineFromInput() {
  const p = document.getElementById("enginePathInput").value.trim();
  if (p) linkEnginePath(p);
}

async function linkEnginePath(pathStr) {
  const res = await fetch("/api/engine/link", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ engine_dir: pathStr }),
  });
  const d = await res.json();
  if (!d.ok) {
    showToast(d.error || "Invalid engine folder");
    return;
  }
  formInit = false;
  showToast(`Linked engine: ${d.engine_dir}`);
  await pollState();
  refreshEngineWizard();
}

async function installLatestEngine() {
  const target = document.getElementById("engineInstallTarget").value.trim();
  const res = await fetch("/api/engine/install", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target_dir: target }),
  });
  const d = await res.json();
  if (!d.ok) {
    showToast(d.error || "Install failed to start");
    return;
  }
  showToast("Downloading official Basalt release...");
}

/* ==================== 5-STEP FIRST-RUN SETUP WIZARD & PREFLIGHT ==================== */
async function fetchPreflight(autoOpenIfNeeded) {
  try {
    const res = await fetch("/api/preflight");
    if (!res.ok) return null;
    const pf = await res.json();
    latestPreflight = pf;
    renderPreflightBanner(pf);
    renderWizardPreflight(pf);
    renderWizardStarterModels(pf);
    syncWizardStepBadges();
    if (autoOpenIfNeeded && !wizardAutoOpened && pf && pf.needs_onboarding) {
      let dismissed = false;
      try {
        dismissed = localStorage.getItem("kuroishi-wizard-dismissed") === "1";
      } catch (_) {}
      if (!dismissed) {
        wizardAutoOpened = true;
        openFirstRunWizard(1);
      }
    }
    return pf;
  } catch (_) {
    return null;
  }
}

async function refreshPreflight(showNotice) {
  const pf = await fetchPreflight(false);
  if (showNotice) {
    showToast(pf ? "System preflight updated" : "Could not run preflight check");
  }
}

function renderPreflightBanner(pf) {
  const banner = document.getElementById("preflightWarnBanner");
  const titleEl = document.getElementById("preflightWarnTitle");
  const textEl = document.getElementById("preflightWarnText");
  if (!banner || !titleEl || !textEl) return;
  if (!pf || !pf.ok) {
    banner.style.display = "none";
    return;
  }
  const gpuOk = Boolean(pf.gpu && pf.gpu.is_blackwell);
  const cudaOk = Boolean(pf.cuda && pf.cuda.ok);
  const pyOk = Boolean(pf.python && pf.python.ok);
  if (gpuOk && cudaOk && pyOk) {
    banner.style.display = "none";
    return;
  }
  banner.style.display = "flex";
  if (!gpuOk) {
    banner.className = "alert-banner err";
    titleEl.textContent = "NVIDIA Blackwell GPU required (sm_120 / sm_121)";
    textEl.textContent =
      (pf.gpu && pf.gpu.message) ||
      "Basalt requires an NVIDIA Blackwell GPU (RTX 50-series, RTX PRO Blackwell, or DGX Spark). RTX 40/30/20, AMD, and Apple Silicon are unsupported.";
  } else {
    banner.className = "alert-banner warn";
    titleEl.textContent = "System preflight attention needed";
    const msgs = [];
    if (!cudaOk && pf.cuda && pf.cuda.message) msgs.push(pf.cuda.message);
    if (!pyOk && pf.python && pf.python.message) msgs.push(pf.python.message);
    textEl.textContent = msgs.join(" · ") || (Array.isArray(pf.warnings) ? pf.warnings.join(" · ") : "Open Setup Wizard for details.");
  }
}

function syncWizardStepBadges() {
  const pf = latestPreflight;
  const hasEngine = Boolean((pf && pf.has_engine) || (latestState && latestState.engine_linked));
  const hasModels = Boolean((pf && pf.has_models) || (latestState && Array.isArray(latestState.models) && latestState.models.length > 0));
  const preflightOk = Boolean(pf && pf.gpu && pf.gpu.is_blackwell && pf.cuda && pf.cuda.ok && pf.python && pf.python.ok);
  const workReady = Boolean(wizardWorkChosen || (latestState && latestState.config && latestState.config.workload_mode));
  const running = Boolean(latestState && (latestState.running || latestState.external_running));
  const doneMap = { 1: preflightOk, 2: hasEngine, 3: hasModels, 4: workReady, 5: running };
  for (let i = 1; i <= 5; i++) {
    const tab = document.getElementById("wizTab" + i);
    if (tab) tab.classList.toggle("is-done", Boolean(doneMap[i]));
  }
}

function setWizardStep(step) {
  const s = Math.max(1, Math.min(5, Number(step) || 1));
  wizardCurrentStep = s;
  for (let i = 1; i <= 5; i++) {
    const pane = document.getElementById("wizStep" + i);
    const tab = document.getElementById("wizTab" + i);
    const active = i === s;
    if (pane) pane.style.display = active ? "block" : "none";
    if (tab) {
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    }
  }
  const btnBack = document.getElementById("wizBtnBack");
  const btnNext = document.getElementById("wizBtnNext");
  const btnFin = document.getElementById("wizBtnFinish");
  if (btnBack) btnBack.style.display = s > 1 ? "inline-flex" : "none";
  if (btnNext) btnNext.style.display = s < 5 ? "inline-flex" : "none";
  if (btnFin) btnFin.style.display = s === 5 ? "inline-flex" : "none";

  syncWizardStepBadges();
  if (s === 2) refreshWizardEngineInfo();
  if (s === 3 && latestPreflight) renderWizardStarterModels(latestPreflight);
  if (s === 4) renderWizardWorkStep();
  if (s === 5) renderWizardLaunchAndConnect();
}

function wizardStepDelta(delta) {
  setWizardStep(wizardCurrentStep + Number(delta || 0));
}

async function openFirstRunWizard(startStep) {
  const dlg = document.getElementById("firstRunWizard");
  if (!dlg) return;
  if (!dlg.open && typeof dlg.showModal === "function") {
    dlg.showModal();
  }
  setWizardStep(startStep || 1);
  await fetchPreflight(false);
  if (!latestModes) await loadModes();
  refreshWizardEngineInfo();
  if (wizardCurrentStep === 4) renderWizardWorkStep();
  renderWizardLaunchAndConnect();
}

function dismissFirstRunWizard() {
  try {
    localStorage.setItem("kuroishi-wizard-dismissed", "1");
  } catch (_) {}
  const dlg = document.getElementById("firstRunWizard");
  if (dlg && typeof dlg.close === "function") dlg.close();
}

function finishFirstRunWizard() {
  try {
    localStorage.setItem("kuroishi-wizard-dismissed", "1");
  } catch (_) {}
  const dlg = document.getElementById("firstRunWizard");
  if (dlg && typeof dlg.close === "function") dlg.close();
  switchView("api");
}

function renderWizardPreflight(pf) {
  const warnBox = document.getElementById("wizBlackwellWarn");
  const warnText = document.getElementById("wizBlackwellWarnText");
  const hwBanner = document.getElementById("wizHwBanner");
  const hwTitle = document.getElementById("wizHwBannerTitle");
  const hwSub = document.getElementById("wizHwBannerSub");
  const hwTier = document.getElementById("wizHwBannerTier");
  const listEl = document.getElementById("wizPreflightList");
  if (!listEl) return;
  if (!pf || !pf.ok) {
    listEl.innerHTML = `<div class="m-sub">Preflight endpoint unavailable.</div>`;
    return;
  }

  const gpu = pf.gpu || {};
  if (warnBox) {
    const showNonBlackwell = !gpu.is_blackwell;
    warnBox.style.display = showNonBlackwell ? "flex" : "none";
    if (showNonBlackwell && warnText && gpu.message) {
      warnText.textContent = gpu.message;
    }
  }

  if (hwBanner && gpu.is_blackwell) {
    const hw = (latestState && latestState.hardware) || {};
    const vramGib = hw.vram_total_mib ? Math.round(hw.vram_total_mib / 1024) : null;
    const ramGib = hw.ram_total_gib ? Math.round(hw.ram_total_gib) : null;
    const gpuName = hw.gpu_name || gpu.gpu_name || "NVIDIA Blackwell GPU";
    hwBanner.style.display = "flex";
    if (hwTitle) {
      hwTitle.textContent =
        gpuName +
        (vramGib ? ` · ${vramGib} GB VRAM` : "") +
        (ramGib ? ` · ${ramGib} GB RAM` : "");
    }
    if (hwSub) {
      hwSub.textContent =
        vramGib && vramGib >= 45
          ? "Workstation tier detected — unlocks full 1M lossless int8 context and 4+ parallel agents."
          : vramGib && vramGib >= 20
          ? "High-memory Blackwell tier — auto-tunes up to 512K lossless solo context (or 1M nvfp4) and 256K multi-agent."
          : "Compact Blackwell tier — auto-tunes safe context lengths and caches to keep your GPU smooth.";
    }
    if (hwTier) {
      hwTier.textContent =
        vramGib && vramGib >= 45 ? "1M Ready" : vramGib && vramGib >= 20 ? "512K–1M Ready" : "Auto-Tuned";
    }
  } else if (hwBanner) {
    hwBanner.style.display = "none";
  }

  const items = [
    { label: "NVIDIA Blackwell GPU (sm_120 / sm_121)", obj: pf.gpu },
    { label: "CUDA 13 Runtime", obj: pf.cuda },
    { label: "NVIDIA Driver (>= R580)", obj: pf.driver },
    { label: "Python >= 3.12 (basalt serve)", obj: pf.python },
    { label: "System RAM & Disk Space", obj: pf.memory },
  ];

  listEl.innerHTML = items
    .map(({ label, obj }) => {
      const o = obj || {};
      const sev = o.severity || (o.ok ? "ok" : "warn");
      const rowCls = sev === "error" ? "is-error" : sev === "warn" ? "is-warn" : "";
      const tagCls = sev === "error" ? "err" : sev === "warn" ? "warn" : "ok";
      const tagTxt = sev === "error" ? "Required" : sev === "warn" ? "Warning" : "OK";
      return `<div class="wiz-check-row ${rowCls}">
        <div>
          <div class="wiz-check-title">${escapeHtml(label)}</div>
          <div class="wiz-check-msg">${escapeHtml(o.message || (o.ok ? "Ready" : "Attention needed"))}</div>
        </div>
        <span class="tag ${tagCls}">${tagTxt}</span>
      </div>`;
    })
    .join("");
}

function syncWizardManualFieldsFromForm() {
  const c = readForm();
  const pairs = [
    ["wizManualCtx", String(c.max_context)],
    ["wizManualKv", String(c.kv)],
    ["wizManualSlots", String(c.max_running)],
    ["wizManualPle", String(c.ple_io)],
    ["wizManualAnswer", String(c.answer_room)],
    ["wizManualReserve", String(c.vram_reserve_mib)],
  ];
  pairs.forEach(([id, val]) => {
    const el = document.getElementById(id);
    if (el) el.value = val;
  });
}

function renderWizardWorkStep() {
  const grid = document.getElementById("wizWorkGrid");
  if (!grid) return;
  const activeMode = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
  const modes = (latestModes && latestModes.modes) || [];
  const recs = (latestModes && latestModes.recommendations) || {};

  if (!modes.length) {
    grid.innerHTML = `<div class="m-sub">Loading hardware-tuned work profiles...</div>`;
    loadModes().then(() => {
      if (wizardCurrentStep === 4) renderWizardWorkStep();
    });
    return;
  }

  grid.innerHTML = modes
    .map((m) => {
      const rec = recs[m.id] || {};
      const fl = rec.flags || {};
      const ctxLabel = fl.max_context >= 1048576 ? "1M" : `${Math.round((fl.max_context || 262144) / 1024)}K`;
      const autoChip = `Auto: ${ctxLabel} ctx · ${fl.kv || "int8"} · ${fl.max_running || 1} slot${(fl.max_running || 1) === 1 ? "" : "s"}`;
      const isAct = m.id === activeMode;
      return `<button type="button" class="wiz-work-card${isAct ? " active" : ""}" onclick="selectWizardWorkMode('${escapeHtml(m.id)}')" aria-pressed="${isAct ? "true" : "false"}">
        <div class="wiz-work-top">
          <span class="wiz-work-name">${escapeHtml(m.name)}</span>
          <span class="preset-tag">${escapeHtml(m.badge || "")}</span>
        </div>
        <div class="wiz-work-best">${escapeHtml(m.best_for || m.tagline || "")}</div>
        <div class="wiz-work-auto">${escapeHtml(autoChip)}</div>
      </button>`;
    })
    .join("");

  const activeRec = recs[activeMode] || {};
  const titleEl = document.getElementById("wizAutoExplainTitle");
  const subEl = document.getElementById("wizAutoExplainSub");
  const activeMeta = modes.find((m) => m.id === activeMode);
  if (titleEl && activeMeta) {
    titleEl.textContent = `Auto-Tuned for "${activeMeta.name}" on Your Hardware`;
  }
  if (subEl && activeMeta) {
    subEl.textContent = activeMeta.tagline || "Every setting below was sized automatically for your detected GPU VRAM and system RAM.";
  }

  syncWizardManualFieldsFromForm();
  if (activeRec.plain_explanations) {
    const explainEl = document.getElementById("wizExplainGrid");
    if (explainEl) explainEl.innerHTML = renderPlainExplanationsHtml(activeRec.plain_explanations);
  }
  runConfigValidationNow();
}

async function selectWizardWorkMode(mode) {
  wizardWorkChosen = true;
  await selectWorkloadMode(mode);
  renderWizardWorkStep();
  renderWizardLaunchAndConnect();
  syncWizardStepBadges();
}

function onWizardManualChange() {
  wizardWorkChosen = true;
  const map = [
    ["wizManualCtx", "max_context"],
    ["wizManualKv", "kv"],
    ["wizManualSlots", "cfgMaxRunning"],
    ["wizManualPle", "cfgPleIo"],
    ["wizManualAnswer", "answer_room"],
    ["wizManualReserve", "vram_reserve_mib"],
  ];
  map.forEach(([srcId, dstId]) => {
    const s = document.getElementById(srcId);
    const d = document.getElementById(dstId);
    if (s && d) d.value = s.value;
  });
  syncPreview();
  renderWizardLaunchAndConnect();
  if (wizardManualSaveTimer) clearTimeout(wizardManualSaveTimer);
  wizardManualSaveTimer = setTimeout(() => {
    wizardManualSaveTimer = null;
    saveOnly(true);
  }, 220);
}

async function refreshWizardEngineInfo() {
  try {
    const [stRes, relRes] = await Promise.all([fetch("/api/engine/status"), fetch("/api/engine/latest")]);
    const st = await stRes.json();
    const rel = await relRes.json();
    const stateEl = document.getElementById("wizEngineState");
    if (stateEl) {
      if (st.engine_valid) {
        stateEl.className = "tag ok";
        stateEl.textContent = "Linked";
      } else {
        stateEl.className = "tag warn";
        stateEl.textContent = "Not linked";
      }
    }
    const candEl = document.getElementById("wizEngineCandidates");
    if (candEl) {
      const cands = st.candidates || [];
      if (!cands.length) {
        candEl.innerHTML = `<div class="m-sub">No existing Basalt folder found automatically — click Download Latest Basalt below.</div>`;
      } else {
        candEl.innerHTML = cands
          .map((p) => {
            const isCur = p.toLowerCase() === (st.engine_dir || "").toLowerCase();
            return `<div class="cand-row">
              <span class="mono-pill">${escapeHtml(p)}</span>
              <button type="button" class="btn-pill ${isCur ? "emerald" : "primary"}" style="padding:5px 12px; font-size:12px;" onclick="linkEngineFromWizard('${escapeHtml(p.replace(/\\/g, "\\\\"))}')">${isCur ? "Linked" : "Link Engine"}</button>
            </div>`;
          })
          .join("");
      }
    }
    const relEl = document.getElementById("wizLatestReleaseInfo");
    if (relEl) {
      if (rel.ok) {
        relEl.innerHTML = `Latest release: <strong>${escapeHtml(rel.tag)}</strong> · <code>${escapeHtml(rel.asset_name)}</code> (${rel.asset_size_mb} MB)`;
      } else {
        relEl.textContent = rel.error || "Could not check latest GitHub release.";
      }
    }
    if (st.install) updateInstallProgress(st.install);
  } catch (_) {}
}

async function linkEngineFromWizard(pathStr) {
  await linkEnginePath(pathStr);
  await fetchPreflight(false);
  refreshWizardEngineInfo();
}

async function installEngineFromWizard() {
  const btn = document.getElementById("wizBtnInstallEngine");
  if (btn) btn.disabled = true;
  try {
    const res = await fetch("/api/engine/install", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_dir: "" }),
    });
    const d = await res.json();
    if (!d.ok) {
      showToast(d.error || "Install failed to start");
      return;
    }
    showToast("Downloading official Basalt release...");
    pollState();
  } catch (e) {
    showToast("Engine install error: " + String(e));
  } finally {
    if (btn) btn.disabled = false;
  }
}

function renderWizardStarterModels(pf) {
  const stateEl = document.getElementById("wizModelState");
  const listEl = document.getElementById("wizStarterModelsList");
  if (!listEl) return;
  const localNames = new Set(
    ((latestState && latestState.models) || []).map((m) => (typeof m === "string" ? m : m.name))
  );
  const count = Math.max(localNames.size, Number((pf && pf.model_count) || 0));
  if (stateEl) {
    if (count > 0) {
      stateEl.className = "tag ok";
      stateEl.textContent = `${count} local model${count === 1 ? "" : "s"} ready`;
    } else {
      stateEl.className = "tag warn";
      stateEl.textContent = "No model yet";
    }
  }

  const starters = (pf && Array.isArray(pf.starter_models) && pf.starter_models) || [];
  if (!starters.length) {
    listEl.innerHTML = `<div class="m-sub">Browse the <button type="button" class="link-inline" onclick="dismissFirstRunWizard(); switchView('hub');">Model Hub</button> to download a <code>.basalt</code> model.</div>`;
    return;
  }

  listEl.innerHTML = starters
    .map((m, idx) => {
      const fit = m.fitment || {};
      const tone = fit.tone === "ok" ? "ok" : fit.tone === "err" ? "err" : "warn";
      const installed = localNames.has(m.filename);
      const isRec = idx === 0 && fit.status !== "too_large";
      const actionHtml = installed
        ? `<span class="tag ok">Installed</span>`
        : `<button type="button" class="btn-pill ${fit.status === "too_large" ? "" : "emerald"}" style="padding:5px 12px; font-size:12px;" onclick="startWizardModelDownload('${escapeHtml(m.repo_id)}','${escapeHtml(m.filename)}',${Number(m.size_bytes || 0)})">Download</button>`;
      return `<div class="wiz-model-card${isRec ? " is-recommended" : ""}">
        <div class="wiz-model-info">
          <div class="wiz-model-title">
            <span>${escapeHtml(m.title || m.filename)}</span>
            <span class="tag ${tone}">${escapeHtml(fit.badge || fit.status || "Check fit")}</span>
          </div>
          <div class="wiz-model-meta">${escapeHtml(m.arch || "")}${m.context ? " · " + escapeHtml(m.context) + " ctx" : ""} · ${Number(m.size_gib || 0).toFixed(1)} GiB${fit.active_gib ? ` (~${Number(fit.active_gib).toFixed(1)} GiB active)` : ""}</div>
          <div class="wiz-model-reason">${escapeHtml(fit.reason || m.recommended_for || "")}</div>
        </div>
        <div class="pill-actions">${actionHtml}</div>
      </div>`;
    })
    .join("");
}

async function startWizardModelDownload(repoId, filename, sizeBytes) {
  try {
    const res = await fetch("/api/hub/download/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_id: repoId, filename, size_bytes: sizeBytes }),
    });
    const data = await res.json();
    if (!data.ok) {
      showToast(data.error || "Download failed to start");
      return;
    }
    showToast(data.already_exists ? "Model already installed" : `Downloading ${filename}...`);
    pollState();
  } catch (e) {
    showToast("Download error: " + String(e));
  }
}

function setWizardConnectTab(tab) {
  wizardConnectTab = tab === "agents" || tab === "api" ? tab : "claude";
  ["claude", "agents", "api"].forEach((k) => {
    const id = k === "claude" ? "wizConnClaude" : k === "agents" ? "wizConnAgents" : "wizConnApi";
    const el = document.getElementById(id);
    if (el) el.classList.toggle("active", k === wizardConnectTab);
  });
  renderWizardConnectSnippet();
}

function renderWizardLaunchAndConnect() {
  const c = readForm();
  const presetNameEl = document.getElementById("wizPresetName");
  const presetSumEl = document.getElementById("wizPresetSummary");
  const modEl = document.getElementById("wizLaunchModelName");
  const stEl = document.getElementById("wizLaunchStatus");
  const btnLaunch = document.getElementById("wizBtnLaunch");

  const activeModeId = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
  const modes = (latestModes && latestModes.modes) || [];
  const modeMeta = modes.find((m) => m.id === activeModeId) || modes[0];
  const isCustom = Boolean(latestValidation && latestValidation.is_custom);
  if (presetNameEl) {
    const label = modeMeta ? modeMeta.name : "Auto-Tuned Blackwell Preset";
    presetNameEl.textContent = `Work Profile: ${label}` + (isCustom ? " (Customized)" : "");
  }
  if (presetSumEl) {
    const ctxDisp = c.max_context >= 1048576 ? "1M" : `${Math.round(c.max_context / 1024)}K`;
    presetSumEl.textContent = `kv ${c.kv} · ctx ${ctxDisp} · ${c.max_running} slot${c.max_running === 1 ? "" : "s"} · ple ${c.ple_io} · reserve ${c.vram_reserve_mib} MiB`;
  }
  const hasModel = Boolean(c.model);
  if (modEl) modEl.textContent = hasModel ? c.model : "No local .basalt model yet (complete Step 3)";

  const running = Boolean(latestState && (latestState.running || latestState.external_running));
  const loaded = Boolean(latestState && latestState.telemetry && latestState.telemetry.model_loaded);
  if (stEl) {
    if (running && loaded) {
      stEl.className = "tag ok";
      stEl.textContent = "Ready";
    } else if (running) {
      stEl.className = "tag live";
      stEl.textContent = "Loading...";
    } else {
      stEl.className = "tag";
      stEl.textContent = "Stopped";
    }
  }
  if (btnLaunch) {
    btnLaunch.disabled = !hasModel;
    btnLaunch.textContent = running ? "Reload Model" : "Load Model";
  }
  renderWizardConnectSnippet();
}

function renderWizardConnectSnippet() {
  const pre = document.getElementById("wizConnCode");
  if (!pre) return;
  const c = readForm();
  const port = c.port || 8080;
  const alias = c.alias || "qwen4-35b-a3b";
  const activeModeId = (latestState && latestState.config && latestState.config.workload_mode) || "claude_balanced";
  const isUltra = activeModeId === "claude_ultra";
  const isMaxThink = activeModeId === "claude_max_think";
  const ultraModel = (latestState && latestState.config && latestState.config.ultracode_model) || "claude-opus-5-5";
  const claudeModel = isUltra ? ultraModel : alias;
  const compactWin = _computeAutoCompactWindow(c.max_context);
  const maxOutTok = _computeMaxOutputTokens(c.max_context);
  const bypassPermEl = document.getElementById("chkBypassPermissions");
  const bypassPerm = Boolean(bypassPermEl && bypassPermEl.checked);
  const isPosix = /linux|mac|darwin/i.test((latestState && latestState.hardware && latestState.hardware.os) || "");

  let snippet = "";
  if (wizardConnectTab === "claude") {
    const launch =
      "claude" +
      (isUltra ? " --effort ultracode" : isMaxThink ? " --effort max" : "") +
      (bypassPerm ? " --dangerously-skip-permissions" : "");
    if (isPosix) {
      const lines = [
        `export ANTHROPIC_BASE_URL="http://127.0.0.1:${port}"`,
        `export ANTHROPIC_AUTH_TOKEN="basalt"`,
        `export ANTHROPIC_MODEL="${claudeModel}"`,
        `export CLAUDE_CODE_MAX_OUTPUT_TOKENS="${maxOutTok}"`,
        `export CLAUDE_CODE_AUTO_COMPACT_WINDOW="${compactWin}"`,
      ];
      if (isUltra) lines.push(`export CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS="8"`);
      if (isMaxThink) lines.push(`export CLAUDE_CODE_DISABLE_WORKFLOWS="1"`);
      lines.push(launch);
      snippet = lines.join("\n");
    } else {
      const lines = [
        `$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:${port}"`,
        `$env:ANTHROPIC_AUTH_TOKEN = "basalt"`,
        `$env:ANTHROPIC_MODEL = "${claudeModel}"`,
        `$env:CLAUDE_CODE_MAX_OUTPUT_TOKENS = "${maxOutTok}"`,
        `$env:CLAUDE_CODE_AUTO_COMPACT_WINDOW = "${compactWin}"`,
      ];
      if (isUltra) lines.push(`$env:CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS = "8"`);
      if (isMaxThink) lines.push(`$env:CLAUDE_CODE_DISABLE_WORKFLOWS = "1"`);
      lines.push(launch);
      snippet = lines.join("\n");
    }
  } else if (wizardConnectTab === "agents") {
    snippet = [
      `# Codex CLI / Cline / Roo Code / Aider:`,
      `Base URL : http://127.0.0.1:${port}/v1`,
      `API Key  : basalt`,
      `Model ID : ${alias}`,
    ].join("\n");
  } else {
    snippet = [
      `OpenAI Base URL    : http://127.0.0.1:${port}/v1`,
      `Anthropic Base URL : http://127.0.0.1:${port}`,
      `API Key            : basalt`,
      `Model              : ${alias}`,
    ].join("\n");
  }
  pre.textContent = snippet;
}

function copyWizardSnippet() {
  const pre = document.getElementById("wizConnCode");
  if (pre && pre.textContent) copyText(pre.textContent, "Connection snippet copied");
}

async function launchFromWizard() {
  const action = latestState && latestState.running ? "restart" : "start";
  await serverAction(action);
  renderWizardLaunchAndConnect();
}

/* ==================== LOGS & POLLING ==================== */
function renderLogs(force) {
  if (!latestState) return;
  const logs = latestState.logs || [];
  const q = (document.getElementById("consoleFilter").value || "").trim().toLowerCase();
  if (!force && logs.length === lastLogCount && !q) return;
  lastLogCount = logs.length;

  const filtered = q ? logs.filter((l) => l.text.toLowerCase().includes(q)) : logs;
  const box = document.getElementById("consoleBox");
  box.innerHTML = filtered
    .map((l) => `<div class="log-row lvl-${escapeHtml(l.level)}"><span class="log-ts">${escapeHtml(l.ts)}</span>${escapeHtml(l.text)}</div>`)
    .join("");
  if (document.getElementById("autoScroll").checked) {
    box.scrollTop = box.scrollHeight;
  }
}

function renderHardwareDiag(hw) {
  if (!hw) return;
  const grid = document.getElementById("hwDiagGrid");
  const cells = [
    { k: "GPU", v: hw.gpu_name || "Unknown" },
    { k: "Architecture", v: hw.is_blackwell ? `Blackwell (sm_${(hw.compute_cap || "12.0").replace(".", "")})` : `sm_${hw.compute_cap || "?"}` },
    { k: "VRAM (Free / Total)", v: `${hw.vram_free_gib} / ${hw.vram_total_gib} GiB` },
    { k: "CUDA Driver", v: hw.cuda_version ? `CUDA ${hw.cuda_version}${hw.cuda_13_ok ? " (OK)" : " (Need 13+)"}` : "Detecting..." },
    { k: "System RAM", v: `${hw.ram_free_gib} free / ${hw.ram_total_gib} GiB` },
    { k: "CPU Features", v: `${hw.cpu_threads} threads · ${hw.avx512 ? "AVX-512" : hw.avx2 ? "AVX2" : "Scalar"}` },
    { k: "Models Disk", v: `${hw.disk_drive || ""} ${hw.disk_free_gib} GiB free` },
    { k: "OS Platform", v: hw.os || "Windows" },
  ];
  grid.innerHTML = cells
    .map((c) => `<div class="hw-cell"><div class="hw-k">${escapeHtml(c.k)}</div><div class="hw-v">${escapeHtml(c.v)}</div></div>`)
    .join("");

  const summary = `${(hw.gpu_name || "GPU").replace("NVIDIA GeForce ", "").replace(" Laptop GPU", "")} · ${Math.round(hw.vram_total_gib)}GB VRAM · ${Math.round(hw.ram_total_gib)}GB RAM · ${hw.disk_free_gib}GB Free`;
  document.getElementById("topHwChip").textContent = summary;
  document.getElementById("hubHwSummary").textContent = summary;
}

async function pollState() {
  try {
    const res = await fetch("/api/state");
    const d = await res.json();
    latestState = d;
    if (d.boot_id) studioBootId = String(d.boot_id);

    if (!formInit) {
      populateForm(d.config, d.models);
      formInit = true;
      loadModes();
    }

    const t = d.telemetry;
    const hw = d.hardware;

    // Engine status
    document.getElementById("engineMissingBanner").style.display = d.engine_linked ? "none" : "flex";
    const edot = document.getElementById("engineDot");
    edot.className = "mini-dot " + (!d.engine_linked ? "err" : (d.engine_update && d.engine_update.update_available ? "warn" : "ok"));

    // Detected issues banner
    const issues = d.detected_issues || {};
    const issueKeys = Object.keys(issues);
    const issueBanner = document.getElementById("detectedIssueBanner");
    const issueBadge = document.getElementById("navIssueBadge");
    if (issueKeys.length > 0) {
      currentActiveFix = issueKeys[0];
      issueBanner.style.display = "flex";
      issueBadge.style.display = "inline-flex";
      document.getElementById("detectedIssueText").textContent = issues[currentActiveFix];
    } else {
      currentActiveFix = "";
      issueBanner.style.display = "none";
      issueBadge.style.display = "none";
    }

    // Apply & Reload button when running & workload mode differs
    document.getElementById("btnApplyReloadMode").style.display =
      d.running && d.mode_differs_from_config ? "inline-flex" : "none";

    // Status pills
    let pillCls = "";
    let pillTxt = "No model loaded";
    if (d.running) {
      if (t.model_loaded) {
        pillCls = "ready";
        pillTxt =
          t.stage === "decoding"
            ? `Decoding · ${d.config.alias}`
            : t.stage === "prefill"
            ? `Reading prompt · ${d.config.alias}`
            : `${d.config.alias} loaded`;
      } else {
        pillCls = "starting";
        pillTxt = "Loading weights...";
      }
    } else if (d.external_running) {
      pillCls = "ready";
      pillTxt = "Running (External)";
    }

    document.getElementById("topStatusPill").className = "status-pill compact " + pillCls;
    document.getElementById("mainStatusPill").className = "status-pill " + pillCls;
    document.getElementById("topStatusText").textContent = pillTxt;
    document.getElementById("mainStatusText").textContent = pillTxt;

    document.getElementById("btnStartMain").style.display = d.running ? "none" : "inline-flex";
    document.getElementById("btnReloadMain").disabled = !d.running;
    document.getElementById("btnEjectMain").disabled = !d.running;

    // Footer summary
    const sumEl = document.getElementById("loadedSummary");
    const kvEl = document.getElementById("kvSummaryPill");
    if (d.running && t.model_loaded) {
      sumEl.innerHTML = `<strong>${escapeHtml(d.config.alias)}</strong> loaded ${t.weights_info ? "· " + escapeHtml(t.weights_info) : ""}`;
      kvEl.textContent = t.kv_info ? `KV: ${t.kv_info}` : "";
    } else if (d.running) {
      sumEl.textContent = "Loading weights into VRAM... watch Engine Console for progress.";
      kvEl.textContent = "";
    } else {
      sumEl.innerHTML = `No models loaded · Pick a workload below or browse <button type="button" class="link-inline" onclick="switchView('hub')">Model Hub</button>`;
      kvEl.textContent = "";
    }

    // 6-Metric Bar (fall back cleanly to api_metrics when attached to an external Basalt instance)
    const am = d.api_metrics || null;
    const extLive = Boolean(!d.running && d.external_running && am && am.reachable);
    const amTotals = (am && am.totals) || {};
    const amSlot = (am && am.active_slot) || {};

    const inFlightVal = extLive ? Number(am.running_slots || 0) : Number(d.in_flight || 0);
    const stageTxt = extLive ? am.live_state || "ready" : t.stage;
    const reqCountVal = extLive ? Number(amTotals.requests || 0) : Number(t.total_requests || 0);
    const errCountVal = extLive ? Number(amTotals.errors || 0) : Number(t.error_count || 0);
    let ttftVal = d.avg_ttft_s;
    if (ttftVal === null && extLive && Array.isArray(d.requests)) {
      const ttfts = d.requests.map((r) => Number(r.ttft_s || 0)).filter((v) => v > 0);
      if (ttfts.length > 0) ttftVal = Number((ttfts.reduce((a, b) => a + b, 0) / ttfts.length).toFixed(2));
    }

    document.getElementById("mInFlight").textContent = String(inFlightVal);
    document.getElementById("mStageSub").textContent = stageTxt;
    document.getElementById("mRequests").textContent = String(reqCountVal);
    const errEl = document.getElementById("mErrors");
    errEl.textContent = String(errCountVal);
    errEl.className = "m-val" + (errCountVal > 0 ? " err" : "");
    document.getElementById("mErrSub").textContent = errCountVal > 0 ? "check Learn & Fix" : "clean";
    document.getElementById("mLatency").textContent = ttftVal !== null ? `${ttftVal}s` : "—";

    const spd = extLive
      ? am.live_state === "generating" && Number(amSlot.tok_s || 0) > 0
        ? Number(amSlot.tok_s)
        : Number(amTotals.avg_decode_tps || amSlot.tok_s || 0)
      : t.stage === "decoding"
      ? t.live_tps
      : t.last_tg_tps || t.live_tps;
    document.getElementById("mSpeed").textContent = spd > 0 ? `${spd.toFixed(1)} t/s` : "—";
    const amHit = am && am.experts && Number(am.experts.hit_pct || 0);
    document.getElementById("mSpeedSub").textContent =
      t.dl > 0
        ? `dl ${t.dl} · acc ${t.acc_pct}% · hit ${t.hit_pct.toFixed(0)}%`
        : extLive && amHit > 0
        ? `external · hit ${amHit.toFixed(0)}%`
        : "while decoding";

    const tokIn = extLive ? Number(amTotals.prompt || 0) : Number(t.tokens_in || 0);
    const tokOut = extLive ? Number(amTotals.written || 0) : Number(t.tokens_out || 0);
    const totalTok = tokIn + tokOut;
    document.getElementById("mTokens").textContent = fmtCompact(totalTok);
    document.getElementById("mTokensSub").textContent = `${fmtCompact(tokIn)} in · ${fmtCompact(tokOut)} out`;

    // Sidebar GPU card (prefer live Basalt NVML ONLY when Basalt /metrics is reachable with valid GPU data)
    const g = d.gpu || {};
    const gl = am && am.reachable && am.gpu_live && Number(am.gpu_live.vram_total_mib || 0) > 0 ? am.gpu_live : null;
    const gpuOk = Boolean(gl || g.ok);
    const gpuTempC = gl && gl.temp_c != null ? gl.temp_c : g.ok ? g.temp_c : null;
    const gpuUsedMib = gl && gl.vram_used_mib != null ? gl.vram_used_mib : g.ok ? g.vram_used_mib : 0;
    const gpuTotalMib = gl && gl.vram_total_mib != null ? gl.vram_total_mib : g.ok ? g.vram_total_mib : 0;
    const gpuUtilPct = gl && gl.util_pct != null ? gl.util_pct : g.ok ? g.util_pct : null;
    const gpuPowerW = gl && gl.power_w != null ? Math.round(Number(gl.power_w)) : g.ok ? g.power_w : null;

    const shortGpuName = (g.name || "GPU").replace("NVIDIA GeForce ", "").replace(" Laptop GPU", "");
    document.getElementById("gpuShortName").textContent = shortGpuName;
    document.getElementById("gpuTemp").textContent = gpuOk && gpuTempC != null ? `${gpuTempC}°C` : "--°C";
    const pct = gpuTotalMib > 0 ? (gpuUsedMib / gpuTotalMib) * 100 : 0;
    document.getElementById("gpuVramText").textContent = gpuOk && gpuTotalMib > 0
      ? `${(gpuUsedMib / 1024).toFixed(2)} / ${(gpuTotalMib / 1024).toFixed(1)} GiB`
      : "nvidia-smi N/A";
    const bar = document.getElementById("gpuVramBar");
    bar.style.width = Math.min(100, pct).toFixed(1) + "%";
    bar.className = "bar-fill" + (pct > 92 ? " high" : pct > 82 ? " warn" : "");
    document.getElementById("gpuExtraText").textContent = gpuOk ? `Util ${gpuUtilPct ?? "--"}% · ${gpuPowerW ?? "--"}W` : "Waiting for GPU";
    document.getElementById("gpuPollNote").textContent = gl
      ? "Live via Basalt NVML · 0 MiB UI VRAM"
      : g.polling_paused
      ? "nvidia-smi paused during inference"
      : "0 MiB UI VRAM · 8s safe poll";
    document.getElementById("gpuChips").innerHTML = [
      g.is_blackwell ? `<span class="mini-chip">Blackwell sm_120</span>` : "",
      g.cuda_version ? `<span class="mini-chip ${g.cuda_13_ok ? "" : "muted"}">CUDA ${escapeHtml(g.cuda_version)}</span>` : "",
    ].join("");

    // Compact sidebar GPU summary card (crisp, zero clutter)
    const sgName = document.getElementById("sideGpuName");
    const sgTemp = document.getElementById("sideGpuTemp");
    const sgBar = document.getElementById("sideGpuVramBar");
    const sgMeta = document.getElementById("sideGpuMeta");
    if (sgName) sgName.textContent = shortGpuName;
    if (sgTemp) sgTemp.textContent = gpuOk && gpuTempC != null ? `${Math.round(gpuTempC)}°C` : "--°C";
    if (sgBar) {
      sgBar.style.width = Math.min(100, pct).toFixed(1) + "%";
      sgBar.className = "bar-fill" + (pct > 92 ? " high" : pct > 82 ? " warn" : "");
    }
    if (sgMeta) {
      sgMeta.textContent =
        gpuOk && gpuTotalMib > 0
          ? `${(gpuUsedMib / 1024).toFixed(1)} / ${(gpuTotalMib / 1024).toFixed(1)} GiB${gpuUtilPct != null ? ` · ${Math.round(gpuUtilPct)}%` : ""}`
          : "Waiting for GPU";
    }

    // Compact unified top-bar telemetry readout (speed · VRAM · temp)
    const hdrTel = document.getElementById("headerLiveTelemetry");
    if (hdrTel) {
      const hBits = [];
      if (spd > 0) hBits.push(`${Math.round(spd)} t/s`);
      if (gpuOk && gpuTotalMib > 0) {
        hBits.push(`${(gpuUsedMib / 1024).toFixed(1)}/${Math.round(gpuTotalMib / 1024)}G`);
      }
      if (gpuOk && gpuTempC != null) hBits.push(`${Math.round(gpuTempC)}°C`);
      hdrTel.textContent = hBits.join(" · ");
    }

    // Live Engine & Context Bar + Electricity + Sparkline + Subagent Speed Split
    renderElectricityMetric(d);
    renderEngineContextBar(d);
    renderThroughputSparkline(d);
    renderAgentsSplit(d);
    if (currentViewName === "claude") {
      syncClaudeLiveChips(d);
      if (claudeLastData) renderClaudeSessionSummary(claudeLastData, d);
      if (claudeInspectorTab === "metrics") renderInspectorMetrics(d);
    }

    // Token status
    const tokBtn = document.getElementById("btnTokenStatus");
    tokBtn.textContent = d.hf_token && d.hf_token.has_token ? `HF Token (${d.hf_token.masked})` : "HF Token";

    // Hardware & Hub local models & Downloads & Engine Auto-Update
    renderHardwareDiag(hw);
    const demoBadge = document.getElementById("demoModeBadge");
    if (demoBadge) demoBadge.hidden = !Boolean(d.demo_mode);
    renderLocalModels(d.models, d.config.engine_dir);
    renderDownloads(d.downloads);
    renderWorkloadViews();
    renderEngineUpdateUI(d);
    const engDlg = document.getElementById("engineModal");
    const wizDlg = document.getElementById("firstRunWizard");
    if (d.engine_status && d.engine_status.install && ((engDlg && engDlg.open) || (wizDlg && wizDlg.open))) {
      updateInstallProgress(d.engine_status.install);
    }
    if (wizDlg && wizDlg.open) {
      renderWizardLaunchAndConnect();
      const prevEng = latestPreflight ? Boolean(latestPreflight.has_engine) : null;
      const prevCnt = latestPreflight ? Number(latestPreflight.model_count || 0) : null;
      const curCnt = Array.isArray(d.models) ? d.models.length : 0;
      if (latestPreflight && (prevEng !== Boolean(d.engine_linked) || prevCnt !== curCnt)) {
        fetchPreflight(false);
      }
    }

    // Requests table
    const sig = JSON.stringify((d.requests || []).slice(0, 15));
    if (sig !== lastReqSig) {
      lastReqSig = sig;
      latestRequests = d.requests || [];
      updateQuickstartVisibility();
      renderRequests();
    }

    // Logs
    renderLogs(false);
  } catch (_) {}
}

/* ==================== ESTIMATED ELECTRICITY COST ==================== */
function fmtEnergyCost(val, currency) {
  const cur = String(currency || "$");
  const n = Math.max(0, Number(val || 0));
  if (n < 0.1) return `${cur}${n.toFixed(3)}`;
  return `${cur}${n.toFixed(2)}`;
}

function fmtEnergyKwh(kwh) {
  const n = Math.max(0, Number(kwh || 0));
  return n >= 0.1 ? `${n.toFixed(2)} kWh` : `${n.toFixed(3)} kWh`;
}

function openElectricitySettings() {
  switchView("settings");
  const card = document.getElementById("electricitySettingsCard");
  if (card && typeof card.scrollIntoView === "function") {
    card.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  const inp = document.getElementById("cfgElectricityRate");
  if (inp && typeof inp.focus === "function") inp.focus();
}

async function saveElectricitySettings() {
  const c = readForm();
  try {
    const res = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        electricity_rate_kwh: c.electricity_rate_kwh,
        electricity_currency: c.electricity_currency,
        system_overhead_w: c.system_overhead_w,
        psu_efficiency: c.psu_efficiency,
      }),
    });
    const d = await res.json();
    if (!d.ok) {
      showToast("Error: " + (d.error || "could not save rate"));
      return;
    }
    showToast("Electricity estimator saved");
    await pollState();
  } catch (e) {
    showToast("Save error: " + String(e));
  }
}

async function resetEnergyStats() {
  try {
    const res = await fetch("/api/energy/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const d = await res.json();
    if (!res.ok || !d.ok) {
      showToast("Reset failed: " + (d.error || "HTTP " + res.status));
      return;
    }
    if (latestState && d.energy) {
      latestState.energy = d.energy;
      renderElectricityMetric(latestState);
      if (currentViewName === "claude") {
        if (claudeLastData) renderClaudeSessionSummary(claudeLastData, latestState);
        if (claudeInspectorTab === "metrics") renderInspectorMetrics(latestState);
      }
    }
    showToast("Energy counters reset");
    pollState();
  } catch (e) {
    showToast("Reset error: " + String(e));
  }
}

function renderElectricityMetric(d) {
  const card = document.getElementById("mElectricityCard");
  const valEl = document.getElementById("mEnergyVal");
  const subEl = document.getElementById("mEnergySub");
  const setSumEl = document.getElementById("energySettingsSummary");
  if (!valEl || !subEl) return;

  const e = (d && (d.energy || (d.api_metrics && d.api_metrics.energy))) || null;
  if (!e || !e.has_power_data) {
    valEl.textContent = "—";
    subEl.textContent = "Waiting for GPU power telemetry";
    if (card) card.title = "Wall W = (GPU W + overhead) / PSU eff · Click to configure electricity rate";
    if (setSumEl) setSumEl.textContent = "Integrated from live NVML GPU board power while Basalt is running.";
    return;
  }

  const cur = e.currency || "$";
  const costStr = fmtEnergyCost(e.est_cost, cur);
  const kwhStr = fmtEnergyKwh(e.est_wall_kwh);
  const gpuW = Math.round(Number(e.gpu_w || 0));
  const wallW = Math.round(Number(e.est_wall_w || 0));
  const perM = Number(e.cost_per_million_tokens || 0);
  const tokCnt = Number(e.total_tokens_counted || 0);
  const perMStr = tokCnt > 0 && perM > 0 ? ` · ${fmtEnergyCost(perM, cur)}/1M tok` : "";

  valEl.textContent = `${costStr} · ${kwhStr}`;
  subEl.textContent = `GPU ${gpuW}W (~${wallW}W wall)${perMStr}`;

  const tip =
    `Wall W = (GPU ${gpuW}W + ${Number(e.system_overhead_w || 65)}W) / ${Number(e.psu_efficiency || 0.9).toFixed(2)} PSU = ~${wallW}W` +
    ` · GPU-only: ${fmtEnergyCost(e.est_cost_gpu_only, cur)} vs Est. wall: ${costStr}` +
    ` · ~${fmtEnergyCost(e.live_cost_per_hour, cur)}/hr · Click to configure`;
  if (card) card.title = tip;
  if (setSumEl) {
    setSumEl.textContent = `Live: ${gpuW}W GPU (~${wallW}W wall) · ${kwhStr} (${costStr} wall / ${fmtEnergyCost(e.est_cost_gpu_only, cur)} GPU-only) · ~${fmtEnergyCost(e.live_cost_per_hour, cur)}/hr`;
  }
}

/* ==================== LIVE ENGINE & CONTEXT BAR ==================== */
function renderEngineContextBar(d) {
  const am = d.api_metrics || {};
  const t = d.telemetry || {};
  const cfg = d.config || {};
  const cs = d.claude_summary || {};
  const slot = am.active_slot || {};
  const ctx = am.context || {};

  // Plain-English "What's happening right now" strip
  const actStrip = document.getElementById("apiActivityStrip");
  const actText = document.getElementById("apiActivityText");
  const isEngineLive = am.live_state === "generating" || am.live_state === "reading" || t.stage === "decoding" || t.stage === "prefill";
  const isActLive = Boolean((cs.available && cs.is_active) || isEngineLive);
  actStrip.className = "api-activity-strip" + (isActLive ? " is-active" : "");
  let headline = cs.available && cs.activity_headline ? String(cs.activity_headline) : "";
  if (!headline) {
    const qCnt = Number(am.queued_count || 0);
    if (isEngineLive) {
      const sp = Number(slot.tok_s || t.live_tps || 0);
      const ph = am.phase || am.live_state || t.stage || "running";
      headline = `${ph}${sp > 0 ? ` · ${sp.toFixed(1)} tok/s` : ""}${qCnt > 0 ? ` · ${qCnt} queued` : ""}`;
    } else if (d.running || d.external_running) {
      headline = `Model ready (${cfg.alias || "Basalt"}) · waiting for requests`;
    } else {
      headline = "Engine stopped · load a model or browse Agent Sessions history";
    }
  }
  actText.textContent = headline;
  actText.title = headline;

  const maxCtx = Number(ctx.max || (am.kv && am.kv.max_context) || cfg.max_context || 262144);
  const compactWin = Number(ctx.auto_compact_window || _computeAutoCompactWindow(maxCtx));
  const usedCtx = Number(
    ctx.used != null
      ? ctx.used
      : slot.ctx_used != null
      ? slot.ctx_used
      : cs.active_context_tokens || 0
  );
  const reusedCtx = Math.min(usedCtx, Number(slot.reused || 0));
  const fillPct = maxCtx > 0 ? Math.min(100, (usedCtx / maxCtx) * 100) : 0;
  const cachedOfFillPct = usedCtx > 0 ? Math.min(100, (reusedCtx / usedCtx) * 100) : 0;
  const compactPct = maxCtx > 0 ? Math.min(94, Math.max(6, (compactWin / maxCtx) * 100)) : 76.3;

  // Phase chip
  const phaseEl = document.getElementById("ctxPhasePill");
  const rawPhase = (am.phase || am.live_state || t.stage || "idle").trim();
  const phaseLow = rawPhase.toLowerCase();
  let phaseCls = "phase-chip";
  if (phaseLow.includes("think")) phaseCls += " thinking";
  else if (phaseLow.includes("read") || phaseLow.includes("prefill")) phaseCls += " reading";
  else if (phaseLow.includes("gen") || phaseLow.includes("answer") || phaseLow.includes("tool") || phaseLow.includes("decod")) phaseCls += " live";
  phaseEl.className = phaseCls;
  phaseEl.textContent = rawPhase || "idle";

  // Usage readout
  document.getElementById("ctxUsageReadout").textContent =
    `${fmtCompact(usedCtx)} / ${fmtCompact(maxCtx)} (${fillPct.toFixed(1)}%)`;
  const reusedEl = document.getElementById("ctxReusedReadout");
  reusedEl.textContent = reusedCtx > 0 ? `· ${fmtCompact(reusedCtx)} KV reused` : "";

  // Gauge track & fill
  const track = document.getElementById("ctxGaugeTrack");
  track.setAttribute("aria-valuemax", String(maxCtx));
  track.setAttribute("aria-valuenow", String(Math.round(usedCtx)));
  const fill = document.getElementById("ctxGaugeFill");
  fill.style.width = `${fillPct.toFixed(2)}%`;
  fill.className = "ctx-gauge-fill" + (fillPct >= 86 ? " high" : fillPct >= Math.min(compactPct, 72) ? " warn" : "");
  document.getElementById("ctxGaugeCached").style.width = `${cachedOfFillPct.toFixed(1)}%`;

  // Compact threshold marker
  const marker = document.getElementById("ctxCompactMarker");
  marker.style.left = `${compactPct.toFixed(2)}%`;
  document.getElementById("ctxCompactLabel").textContent = `${Math.round(compactWin / 1000)}K compact`;
  document.getElementById("ctxMaxLabel").textContent = `${Math.round(maxCtx / 1024)}K max`;

  // Queue & Slots pill
  const runningSlots = am.running_slots != null ? Number(am.running_slots) : Number(d.in_flight || 0);
  const totalSlots = Number(am.total_slots || cfg.max_running || 1);
  const queuedCount = Number(am.queued_count || 0);
  const qPill = document.getElementById("pillQueueSlots");
  qPill.className = "inst-pill" + (queuedCount > 0 ? " queued" : runningSlots > 0 ? " active" : "");
  const qBadge = queuedCount > 0 ? `<span class="queue-chip">+${queuedCount} queued</span>` : "";
  qPill.innerHTML = `<span class="inst-dot"></span><span class="inst-k">Slots</span><span class="inst-v">${runningSlots}/${totalSlots} running</span>${qBadge}`;
  if (Array.isArray(am.queue) && am.queue.length > 0) {
    qPill.title = am.queue
      .map((q, i) => `Queue #${i + 1}: ${fmtCompact(q.prompt_tokens || 0)} tok · waited ${Math.round(q.waited_s || 0)}s`)
      .join("\n");
  } else {
    qPill.title = "Active running and queued inference slots";
  }

  // Experts VRAM vs RAM split pill
  const exp = am.experts || null;
  const expPill = document.getElementById("pillExpertsSplit");
  if (exp && exp.total_slots > 0) {
    const vramPct = Number(exp.vram_pct || 0);
    const ramPct = Math.max(0, 100 - vramPct);
    const hitTxt = exp.hit_pct != null && Number(exp.hit_pct) > 0 ? ` · ${Number(exp.hit_pct).toFixed(1)}% hit` : "";
    expPill.innerHTML = `<span class="inst-k">Experts</span><span class="inst-v">${vramPct.toFixed(0)}% VRAM / ${ramPct.toFixed(0)}% RAM${hitTxt}</span>`;
    const vGib = exp.vram_mib ? (exp.vram_mib / 1024).toFixed(1) : "?";
    const rGib = exp.ram_mib ? (exp.ram_mib / 1024).toFixed(1) : "?";
    expPill.title = `VRAM: ${exp.vram_slots}/${exp.total_slots} slots (${vGib} GiB) · RAM complement: ${rGib} GiB`;
  } else if (t.weights_info) {
    expPill.innerHTML = `<span class="inst-k">Experts</span><span class="inst-v">${escapeHtml(t.weights_info)}</span>`;
  } else {
    expPill.innerHTML = `<span class="inst-k">Experts</span><span class="inst-v">Waiting for load</span>`;
  }

  // KV Allocation pill
  const kv = am.kv || null;
  const kvPill = document.getElementById("pillKvAlloc");
  const kvText = (kv && kv.info) || t.kv_info || `${cfg.kv || "int8"} · ${Math.round(maxCtx / 1024)}K`;
  kvPill.innerHTML = `<span class="inst-k">KV</span><span class="inst-v">${escapeHtml(kvText)}</span>`;

  // GPU Live pill (gate NVML on reachable + valid VRAM so stopped state never renders 0°C/0W/0%)
  const gl = am.reachable && am.gpu_live && Number(am.gpu_live.vram_total_mib || 0) > 0 ? am.gpu_live : null;
  const g = d.gpu || {};
  const gpuPill = document.getElementById("pillGpuLive");
  const temp = gl && gl.temp_c != null ? Math.round(gl.temp_c) : g.ok ? g.temp_c : null;
  const power = gl && gl.power_w != null ? Math.round(gl.power_w) : g.ok ? g.power_w : null;
  const util = gl && gl.util_pct != null ? Math.round(gl.util_pct) : g.ok ? g.util_pct : null;
  const throttle = gl && gl.throttle ? String(gl.throttle) : "";
  gpuPill.className = "inst-pill" + (temp != null && temp >= 84 ? " hot" : util != null && util >= 50 ? " active" : "");
  gpuPill.innerHTML =
    temp != null
      ? `<span class="inst-k">GPU</span><span class="inst-v">${temp}°C · ${power ?? "--"}W · ${util ?? "--"}%</span>`
      : `<span class="inst-k">GPU</span><span class="inst-v">--°C · --W · --%</span>`;
  gpuPill.title = throttle ? `GPU throttle: ${throttle}` : "Live GPU temperature, board power, and utilization";
}

/* ==================== SVG SPARKLINE & BENCHMARK POST ==================== */
function renderThroughputSparkline(d) {
  const am = d.api_metrics || {};
  const t = d.telemetry || {};
  const totals = am.totals || {};
  const best = am.best || {};
  const slot = am.active_slot || {};

  // Build decode samples array from api_metrics.speed_history (fallback to completed requests)
  let samples = [];
  if (Array.isArray(am.speed_history) && am.speed_history.length > 0) {
    samples = am.speed_history
      .filter((s) => s && Number(s.decode_tps || 0) > 0)
      .slice(-45)
      .map((s) => ({
        ts: s.ts || 0,
        decode_tps: Number(s.decode_tps || 0),
        prefill_tps: Number(s.prefill_tps || 0),
        queued: Number(s.queued || 0),
      }));
  }
  if (samples.length < 2 && Array.isArray(d.requests) && d.requests.length > 0) {
    const reqPts = d.requests
      .filter((r) => Number(r.tg_tps || 0) > 0)
      .slice(0, 30)
      .reverse()
      .map((r) => ({
        ts: r.ts || "",
        decode_tps: Number(r.tg_tps || 0),
        prefill_tps: Number(r.pp_tps || 0),
        queued: 0,
      }));
    if (reqPts.length > samples.length) samples = reqPts;
  }
  sparkSamplesCache = samples;

  // Live speed badge (total aggregate across all running slots)
  const liveTps = Number(am.total_decode_tps || slot.tok_s || (t.stage === "decoding" ? t.live_tps : 0) || 0);
  const runningSlots = Number(am.running_slots || 0);
  const badge = document.getElementById("sparkLiveBadge");
  if (liveTps > 0 && (am.live_state === "generating" || slot.state === "decoding" || t.stage === "decoding")) {
    badge.className = "live-speed-badge live";
    badge.textContent =
      runningSlots > 1
        ? `LIVE ${liveTps.toFixed(1)} t/s (${runningSlots} slots)`
        : `LIVE ${liveTps.toFixed(1)} t/s`;
  } else if (samples.length > 0) {
    badge.className = "live-speed-badge";
    badge.textContent = `Last ${samples[samples.length - 1].decode_tps.toFixed(1)} t/s`;
  } else {
    badge.className = "live-speed-badge";
    badge.textContent = "Idle";
  }

  // Callout stats
  const sampleAvg =
    samples.length > 0 ? samples.reduce((a, s) => a + s.decode_tps, 0) / samples.length : 0;
  const samplePeak = samples.length > 0 ? Math.max(...samples.map((s) => s.decode_tps)) : 0;
  const avgDecode = Number(totals.avg_decode_tps || sampleAvg || 0);
  const peakDecode = Math.max(Number(best.decode_tps || 0), samplePeak, liveTps);
  const avgPrefill = Number(totals.avg_prefill_tps || slot.prefill_tps || 0);
  const peakPrefill = Math.max(Number(best.prefill_tps || 0), avgPrefill);

  document.getElementById("statAvgDecode").textContent = avgDecode > 0 ? `${avgDecode.toFixed(1)} t/s` : "—";
  document.getElementById("statPeakDecode").textContent = peakDecode > 0 ? `${peakDecode.toFixed(1)} t/s` : "—";
  document.getElementById("statPrefill").textContent =
    avgPrefill > 0 ? `${Math.round(avgPrefill).toLocaleString()} t/s` : "—";
  document.getElementById("statPrefillSub").textContent =
    peakPrefill > 0 ? `peak ${Math.round(peakPrefill).toLocaleString()} t/s` : "avg / peak";

  const promptTot = Number(totals.prompt || t.tokens_in || 0);
  const reusedTot = Number(totals.reused || 0);
  const cachePct =
    totals.cache_hit_pct != null
      ? Number(totals.cache_hit_pct)
      : promptTot > 0
      ? (reusedTot / promptTot) * 100
      : 0;
  document.getElementById("statCacheReuse").textContent = promptTot > 0 ? `${cachePct.toFixed(1)}%` : "—";
  document.getElementById("statCacheReuseSub").textContent =
    promptTot > 0 ? `${fmtCompact(reusedTot)} / ${fmtCompact(promptTot)}` : "prompt cache";

  // Draw SVG sparkline
  const svg = document.getElementById("sparklineSvg");
  const W = 540;
  const H = 120;
  const padL = 6;
  const padR = 48;
  const padT = 12;
  const padB = 14;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  if (samples.length === 0) {
    svg.setAttribute("aria-label", "No decode throughput samples yet");
    svg.innerHTML = `
      <line x1="${padL}" y1="${H - padB}" x2="${W - padR}" y2="${H - padB}" stroke="var(--border)" stroke-width="1" />
      <text x="${padL + plotW / 2}" y="${padT + plotH / 2 + 4}" text-anchor="middle" fill="var(--soft)" font-size="12" font-family="var(--sans)">Waiting for decode tokens to plot throughput curve...</text>
    `;
    document.getElementById("sparkHoverReadout").textContent = "Run a prompt to see live decode tok/s history";
    return;
  }

  const vals = samples.map((s) => s.decode_tps);
  const maxVal = Math.max(peakDecode || 0, ...vals, 50);
  const yCeil = Math.ceil(maxVal / 50) * 50;
  const toX = (i) => (samples.length === 1 ? padL + plotW : padL + (i / (samples.length - 1)) * plotW);
  const toY = (v) => padT + plotH - Math.max(0, Math.min(1, v / yCeil)) * plotH;

  const pts = samples.map((s, i) => ({ x: toX(i), y: toY(s.decode_tps), s }));
  const polyPoints = pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  const areaPoints = `${pts[0].x.toFixed(1)},${(padT + plotH).toFixed(1)} ${polyPoints} ${pts[pts.length - 1].x.toFixed(1)},${(padT + plotH).toFixed(1)}`;

  const avgY = avgDecode > 0 ? toY(avgDecode) : null;
  let peakIdx = 0;
  for (let i = 1; i < vals.length; i++) {
    if (vals[i] >= vals[peakIdx]) peakIdx = i;
  }
  const peakPt = pts[peakIdx];
  const lastPt = pts[pts.length - 1];

  const avgLineSvg =
    avgY != null
      ? `<line x1="${padL}" y1="${avgY.toFixed(1)}" x2="${W - padR}" y2="${avgY.toFixed(1)}" stroke="var(--soft)" stroke-width="1" stroke-dasharray="4 4" />
         <text x="${W - padR + 5}" y="${(avgY + 3.5).toFixed(1)}" fill="var(--muted)" font-size="10" font-family="var(--mono)">avg ${Math.round(avgDecode)}</text>`
      : "";

  svg.setAttribute(
    "aria-label",
    `Decode throughput sparkline across ${samples.length} samples. Average ${avgDecode.toFixed(1)} tok/s, peak ${peakDecode.toFixed(1)} tok/s.`
  );
  svg.innerHTML = `
    <defs>
      <linearGradient id="sparkFillGrad" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="var(--emerald)" stop-opacity="0.24" />
        <stop offset="100%" stop-color="var(--emerald)" stop-opacity="0.01" />
      </linearGradient>
    </defs>
    <line x1="${padL}" y1="${padT}" x2="${W - padR}" y2="${padT}" stroke="var(--hairline)" stroke-width="1" />
    <line x1="${padL}" y1="${(padT + plotH / 2).toFixed(1)}" x2="${W - padR}" y2="${(padT + plotH / 2).toFixed(1)}" stroke="var(--hairline)" stroke-width="1" />
    <line x1="${padL}" y1="${(padT + plotH).toFixed(1)}" x2="${W - padR}" y2="${(padT + plotH).toFixed(1)}" stroke="var(--border)" stroke-width="1" />
    <text x="${W - padR + 5}" y="${padT + 4}" fill="var(--soft)" font-size="10" font-family="var(--mono)">${yCeil}</text>
    <text x="${W - padR + 5}" y="${(padT + plotH + 3).toFixed(1)}" fill="var(--soft)" font-size="10" font-family="var(--mono)">0</text>
    ${avgLineSvg}
    <polygon points="${areaPoints}" fill="url(#sparkFillGrad)" />
    <polyline points="${polyPoints}" fill="none" stroke="var(--emerald)" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" />
    <circle cx="${peakPt.x.toFixed(1)}" cy="${peakPt.y.toFixed(1)}" r="3.2" fill="var(--amber)" stroke="var(--card)" stroke-width="1.4" />
    <circle cx="${lastPt.x.toFixed(1)}" cy="${lastPt.y.toFixed(1)}" r="4" fill="var(--emerald)" stroke="var(--card)" stroke-width="1.8" />
  `;

  if (!window._sparkHovered) {
    const latest = samples[samples.length - 1];
    document.getElementById("sparkHoverReadout").textContent =
      `${samples.length} samples · latest ${latest.decode_tps.toFixed(1)} t/s` +
      (latest.prefill_tps > 0 ? ` · prefill ${Math.round(latest.prefill_tps).toLocaleString()} t/s` : "") +
      (latest.queued > 0 ? ` · ${latest.queued} queued` : "");
  }
}

function initSparklineHover() {
  const svg = document.getElementById("sparklineSvg");
  if (!svg) return;
  svg.addEventListener("pointermove", (ev) => {
    if (!sparkSamplesCache.length) return;
    window._sparkHovered = true;
    const rect = svg.getBoundingClientRect();
    const relX = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width * (486 / 540))));
    const idx = Math.min(sparkSamplesCache.length - 1, Math.round(relX * (sparkSamplesCache.length - 1)));
    const s = sparkSamplesCache[idx];
    const tStr = s.ts ? fmtShortTime(s.ts) : `#${idx + 1}`;
    document.getElementById("sparkHoverReadout").textContent =
      `${tStr} · decode ${s.decode_tps.toFixed(1)} t/s` +
      (s.prefill_tps > 0 ? ` · prefill ${Math.round(s.prefill_tps).toLocaleString()} t/s` : "") +
      (s.queued > 0 ? ` · ${s.queued} queued` : "");
  });
  svg.addEventListener("pointerleave", () => {
    window._sparkHovered = false;
    if (latestState) renderThroughputSparkline(latestState);
  });
}

function copyBenchmarkPost() {
  if (!latestState) {
    showToast("Waiting for live state...");
    return;
  }
  const d = latestState;
  const hw = d.hardware || {};
  const cfg = d.config || {};
  const am = d.api_metrics || {};
  const t = d.telemetry || {};
  const totals = am.totals || {};
  const best = am.best || {};
  const exp = am.experts || {};
  const cs = d.claude_summary || {};
  const agents = Array.isArray(d.active_agents) ? d.active_agents : [];

  const gpuName = (hw.gpu_name || (d.gpu && d.gpu.name) || "NVIDIA Blackwell GPU").replace("NVIDIA GeForce ", "");
  const vramGb = hw.vram_total_gib ? `${Math.round(hw.vram_total_gib)} GB VRAM` : "";
  const ramGb = hw.ram_total_gib ? `${Math.round(hw.ram_total_gib)} GB RAM` : "";
  const modelName = cfg.model || cfg.alias || "Basalt Model";
  const version = (am.props && am.props.version) ? `Basalt ${am.props.version}` : "Basalt";
  const kvInfo = (am.kv && am.kv.info) || t.kv_info || `${cfg.kv || "int8"} ${Math.round((cfg.max_context || 262144) / 1024)}K ctx`;
  const expStr =
    exp.total_slots > 0
      ? `${Number(exp.vram_pct || 0).toFixed(0)}% VRAM / ${(100 - Number(exp.vram_pct || 0)).toFixed(0)}% RAM` +
        (exp.hit_pct ? ` (${Number(exp.hit_pct).toFixed(2)}% GPU hit)` : "")
      : t.weights_info || "auto";

  const avgDec = Number(totals.avg_decode_tps || t.last_tg_tps || t.live_tps || 0);
  const peakDec = Number(best.decode_tps || avgDec || 0);
  const avgPre = Number(totals.avg_prefill_tps || 0);
  const peakPre = Number(best.prefill_tps || avgPre || 0);
  const promptTok = Number(totals.prompt || t.tokens_in || 0);
  const reusedTok = Number(totals.reused || 0);
  const outTok = Number(totals.written || t.tokens_out || 0);
  const cachePct = totals.cache_hit_pct != null ? Number(totals.cache_hit_pct) : promptTok > 0 ? (reusedTok / promptTok) * 100 : 0;
  const reqCount = Number(totals.requests || t.total_requests || 0);
  const liveTag = am.live_state === "generating" || am.live_state === "reading" ? " (live snapshot — still running)" : "";

  const lines = [
    `**Local Inference Benchmark — ${modelName}**${liveTag}`,
    ``,
    `- **Hardware:** ${gpuName}${vramGb ? ` (${vramGb})` : ""}${ramGb ? ` · ${ramGb}` : ""} · ${hw.os || "Windows"}`,
    `- **Engine:** ${version} (\`--kv ${cfg.kv || "int8"}\`, \`--max-context ${cfg.max_context || 262144}\`, KV: ${kvInfo})`,
    `- **Expert Split:** ${expStr}`,
    `- **Decode Speed:** **${avgDec > 0 ? avgDec.toFixed(1) : "—"} tok/s** avg · **${peakDec > 0 ? peakDec.toFixed(1) : "—"} tok/s** peak`,
    `- **Prefill Speed:** **${avgPre > 0 ? Math.round(avgPre).toLocaleString() : "—"} tok/s** avg · **${peakPre > 0 ? Math.round(peakPre).toLocaleString() : "—"} tok/s** peak`,
    `- **Engine Totals:** ${reqCount} requests · ${fmtCompact(promptTok)} prompt (${cachePct.toFixed(1)}% KV cache reuse) · **${fmtCompact(outTok)}** generated tokens`,
  ];

  if (cs && cs.available) {
    lines.push(
      `- **Agent Session:** \`${cs.project_name || cs.title || cs.session_id}\` · ${cs.total_turns || 0} turns · ${cs.subagent_count || 0} subagents · ${cs.compaction_count || 0} compactions · ${fmtCompact(cs.total_output_tokens || 0)} session output tok (${fmtDuration(cs.elapsed_s || 0)})`
    );
    const timed = agents.filter((a) => Number(a.live_tps || a.avg_tps || 0) > 0).slice(0, 5);
    if (timed.length > 0) {
      const splitTxt = timed
        .map((a) => `${a.label}: ${Number(a.live_tps || a.avg_tps).toFixed(0)} t/s`)
        .join(" · ");
      lines.push(`- **Agent Speed Split:** ${splitTxt}`);
    }
  }

  const energy = d.energy || am.energy || null;
  if (energy && Number(energy.est_wall_kwh || 0) > 0) {
    const cur = energy.currency || "$";
    const perMPart =
      Number(energy.total_tokens_counted || 0) > 0 && Number(energy.cost_per_million_tokens || 0) > 0
        ? ` · ${fmtEnergyCost(energy.cost_per_million_tokens, cur)}/1M tok`
        : "";
    lines.push(
      `- **Est. energy:** ${Number(energy.est_wall_kwh).toFixed(3)} kWh (~${fmtEnergyCost(energy.est_cost, cur)} @ ${cur}${Number(energy.rate_per_kwh ?? 0.15).toFixed(2)}/kWh${perMPart})`
    );
  }

  copyText(lines.join("\n"), "Benchmark Markdown copied!");
}

/* ==================== SUBAGENT & AGENT SPEED SPLIT ==================== */
function toggleShowAllAgents() {
  showAllAgentsSplit = !showAllAgentsSplit;
  if (latestState) renderAgentsSplit(latestState);
}

function agentStateMeta(state, waitedS) {
  switch (state) {
    case "generating":
      return { cls: "generating", label: "Generating", live: true };
    case "thinking":
      return { cls: "thinking", label: "Thinking", live: true };
    case "prefill":
      return { cls: "prefill", label: "Prefill", live: true };
    case "tool_use":
      return { cls: "tool_use", label: "Tool Use", live: true };
    case "queued":
      return { cls: "queued", label: waitedS > 0 ? `Queued · ${Math.round(waitedS)}s` : "Queued", live: false };
    case "done":
      return { cls: "done", label: "Done", live: false };
    default:
      return { cls: "idle", label: "Idle", live: false };
  }
}

function agentSortRank(a) {
  const stOrder = { generating: 0, thinking: 1, prefill: 2, tool_use: 3, queued: 4, idle: 5, done: 6 };
  const s = stOrder[a.state] ?? 7;
  if (a.id === "main" || a.role === "main") return s <= 4 ? -2 : -1;
  return s;
}

function renderAgentsSplit(d) {
  const cs = d.claude_summary || { available: false };
  const agents = Array.isArray(d.active_agents) ? d.active_agents : [];

  // Sidebar Claude live badge
  const navBadge = document.getElementById("navClaudeBadge");
  if (cs.available && cs.is_active) {
    const activeCnt = Number(cs.active_subagent_count || 0);
    navBadge.style.display = "inline-flex";
    navBadge.innerHTML = `<span class="pulse-dot is-live"></span>${activeCnt > 0 ? activeCnt + " live" : "Live"}`;
  } else if (cs.available && cs.subagent_count > 0) {
    navBadge.style.display = "none";
  } else {
    navBadge.style.display = "none";
  }

  // Header session pill
  const sessPill = document.getElementById("agentsSessionPill");
  if (cs.available) {
    const proj = cs.project_name || cs.title || "Session";
    const subCnt = Number(cs.subagent_count || 0);
    const wfCnt = Number(cs.workflow_count || 0);
    sessPill.className = "session-chip" + (cs.is_active ? " active" : "");
    sessPill.innerHTML = `${cs.is_active ? '<span class="pulse-dot is-live"></span>' : ""}${escapeHtml(proj)} · ${subCnt} sub${wfCnt > 0 ? ` · ${wfCnt} wf` : ""}`;
    sessPill.title = cs.cwd || cs.title || proj;
  } else {
    sessPill.className = "session-chip";
    sessPill.textContent = "No active session";
    sessPill.title = "";
  }

  const list = document.getElementById("agentsSplitList");
  const toggleBtn = document.getElementById("btnToggleAllAgents");
  if (!cs.available || agents.length === 0) {
    toggleBtn.style.display = "none";
    list.innerHTML = `<div class="agents-empty">No local Claude Code sessions detected in <code>~/.claude/projects/</code> yet. Launch Claude Code pointing at Basalt to watch live Main + Subagent speed splits.</div>`;
    return;
  }

  const sorted = [...agents].sort((a, b) => {
    const ra = agentSortRank(a);
    const rb = agentSortRank(b);
    if (ra !== rb) return ra - rb;
    return Number(b.updated_at || 0) - Number(a.updated_at || 0);
  });

  const DEFAULT_LIMIT = 6;
  if (sorted.length > DEFAULT_LIMIT) {
    toggleBtn.style.display = "inline-flex";
    toggleBtn.textContent = showAllAgentsSplit ? "Show active" : `Show all (${sorted.length})`;
  } else {
    toggleBtn.style.display = "none";
  }

  const visible = showAllAgentsSplit ? sorted : sorted.slice(0, DEFAULT_LIMIT);
  const maxTps = Math.max(
    80,
    ...sorted.map((a) => Number(a.live_tps || a.avg_tps || 0))
  );

  const sessionId = cs.session_id || "";
  list.innerHTML = visible
    .map((a) => {
      const st = agentStateMeta(a.state, a.waited_s);
      const isLiveSpeed = a.speed_source === "live" && Number(a.live_tps || 0) > 0;
      const tpsVal = isLiveSpeed ? Number(a.live_tps) : Number(a.avg_tps || 0);
      const barPct = tpsVal > 0 ? Math.max(4, Math.min(100, (tpsVal / maxTps) * 100)) : 0;
      const barCls =
        a.state === "thinking"
          ? "thinking"
          : isLiveSpeed
          ? "live"
          : a.state === "queued"
          ? "queued"
          : tpsVal > 0
          ? "measured"
          : "";
      const roleCls = a.role === "main" ? "main" : a.role === "workflow" ? "workflow" : "subagent";
      const roleLabel =
        a.role === "main"
          ? "Main"
          : a.workflow_phase
          ? a.workflow_phase
          : a.role === "workflow"
          ? "Workflow"
          : "Subagent";

      const rowCls =
        "agent-row" +
        (a.state === "generating" || a.state === "prefill" ? " is-live" : a.state === "thinking" ? " is-thinking" : "");
      const tpsHtml =
        tpsVal > 0
          ? `${isLiveSpeed ? '<span class="live-tag">LIVE</span>' : ""}${tpsVal.toFixed(1)} t/s`
          : "—";
      const tpsTitle =
        a.peak_tps > 0
          ? `Avg ${Number(a.avg_tps || 0).toFixed(1)} t/s · Peak ${Number(a.peak_tps).toFixed(1)} t/s (${a.speed_source || "measured"})`
          : "Waiting for measured decode tokens";

      const shareTxt = a.token_share_pct > 0 ? ` (${Number(a.token_share_pct).toFixed(0)}%)` : "";
      const cacheTxt = a.cache_hit_pct != null && Number(a.input_tokens || 0) > 0 ? `cache ${Math.round(a.cache_hit_pct)}%` : "";
      const toolTxt = a.active_tool
        ? `${a.active_tool}${a.active_target ? " · " + a.active_target : ""}`
        : "";

      const displayName = a.short_label || a.label || a.id;
      const fullLabel = a.label || displayName;
      const subStatus = a.status_text || (a.active_tool ? `${a.active_tool}${a.active_target ? " · " + a.active_target : ""}` : "");

      return `<div class="${rowCls}">
        <div class="agent-row-top">
          <div class="agent-id-group">
            ${renderAgentAvatar(a, "xs")}
            <span class="agent-name" title="${escapeHtml(fullLabel)}">${escapeHtml(displayName)}</span>
            <span class="role-badge ${roleCls}">${escapeHtml(roleLabel)}</span>
          </div>
          <span class="agent-state-pill ${st.cls}">
            ${st.live ? '<span class="pulse-dot is-live"></span>' : ""}${escapeHtml(st.label)}
          </span>
        </div>
        <div class="agent-speed-row" title="${escapeHtml(tpsTitle)}">
          <div class="agent-bar-track" role="progressbar" aria-label="${escapeHtml(displayName)} throughput" aria-valuemin="0" aria-valuemax="${Math.round(maxTps)}" aria-valuenow="${Math.round(tpsVal)}">
            <div class="agent-bar-fill ${barCls}" style="width:${barPct.toFixed(1)}%"></div>
          </div>
          <span class="agent-tps-val">${tpsHtml}</span>
        </div>
        <div class="agent-meta-row">
          <div class="agent-meta-chips">
            <span>${fmtCompact(a.output_tokens || 0)} out${shareTxt}</span>
            <span>${fmtCompact(a.input_tokens || 0)} in</span>
            ${cacheTxt ? `<span>${escapeHtml(cacheTxt)}</span>` : ""}
            ${subStatus ? `<span class="agent-tool-chip" title="${escapeHtml(subStatus)}">${escapeHtml(subStatus)}</span>` : ""}
          </div>
          <button type="button" class="agent-jump-btn" data-jump-session="${escapeHtml(sessionId)}" data-jump-agent="${escapeHtml(a.id || "main")}">Chat ${svgIcon("ic-arrow-right", "ic-xs")}</button>
        </div>
      </div>`;
    })
    .join("");
}

function jumpToAgentChat(sessionId, agentId) {
  if (sessionId && sessionId !== claudeSelectedSessionId) {
    claudeSelectedSessionId = sessionId;
    claudeLastInspectorSig = "";
    openDiffFiles.clear();
  }
  claudeSelectedAgent = agentId || "all";
  syncClaudeScopeButtons();
  claudeAutoScroll = true;
  updateClaudeAutoScrollUI();
  resetClaudeStreamForSwitch();
  switchView("claude");
}

/* ==================== AGENT SESSIONS 3-PANE WORKSPACE ==================== */
function _pruneMdCodeStoreByPrefix(keepPlan) {
  for (const ck of mdCodeStore.keys()) {
    const isPlan = ck.startsWith("plan:");
    if (keepPlan ? !isPlan : isPlan) {
      mdCodeStore.delete(ck);
    }
  }
}

function setClaudeRailMode(mode) {
  claudeRailMode = mode === "agents" ? "agents" : "sessions";
  const btnSess = document.getElementById("btnRailSessions");
  const btnAg = document.getElementById("btnRailAgents");
  const listSess = document.getElementById("claudeSessionList");
  const listAg = document.getElementById("claudeAgentRail");
  if (btnSess) {
    btnSess.classList.toggle("active", claudeRailMode === "sessions");
    btnSess.setAttribute("aria-selected", claudeRailMode === "sessions" ? "true" : "false");
  }
  if (btnAg) {
    btnAg.classList.toggle("active", claudeRailMode === "agents");
    btnAg.setAttribute("aria-selected", claudeRailMode === "agents" ? "true" : "false");
  }
  if (listSess) listSess.style.display = claudeRailMode === "sessions" ? "" : "none";
  if (listAg) listAg.style.display = claudeRailMode === "agents" ? "" : "none";
}

function toggleClaudePane(side) {
  const desk = document.getElementById("claudeDesktop");
  if (!desk) return;
  if (side === "left") {
    const next = desk.dataset.leftOpen === "false" ? "true" : "false";
    desk.dataset.leftOpen = next;
    const btn = document.getElementById("btnToggleLeftRail");
    if (btn) btn.setAttribute("aria-pressed", next);
  } else if (side === "right") {
    const next = desk.dataset.rightOpen === "false" ? "true" : "false";
    desk.dataset.rightOpen = next;
    const btn = document.getElementById("btnToggleRightPane");
    if (btn) btn.setAttribute("aria-pressed", next);
  }
}

function closeClaudePanelMenu() {
  const menu = document.getElementById("claudePanelMenu");
  if (!menu) return;
  try {
    if (menu.matches(":popover-open")) menu.hidePopover();
  } catch (_) {}
}

function toggleInspectorTasks() {
  claudeShowTasks = !claudeShowTasks;
  const sec = document.getElementById("inspectorTasksSection");
  if (sec) sec.style.display = claudeShowTasks ? "" : "none";
  const item = document.getElementById("menuToggleTasks");
  if (item) item.setAttribute("aria-checked", claudeShowTasks ? "true" : "false");
  if (claudeShowTasks) {
    const desk = document.getElementById("claudeDesktop");
    if (desk && desk.dataset.rightOpen === "false") {
      desk.dataset.rightOpen = "true";
      const btn = document.getElementById("btnToggleRightPane");
      if (btn) btn.setAttribute("aria-pressed", "true");
    }
  }
  closeClaudePanelMenu();
}

function setInspectorTab(tab, fromUser) {
  if (fromUser !== false) claudeUserPickedInspectorTab = true;
  const next = tab === "diff" || tab === "metrics" ? tab : "plan";
  claudeInspectorTab = next;

  const tabs = [
    ["plan", "tabInspPlan", "menuTabPlan", "claudePlanPane"],
    ["diff", "tabInspDiff", "menuTabDiff", "inspectorDiffBody"],
    ["metrics", "tabInspMetrics", "menuTabMetrics", "inspectorMetricsBody"],
  ];
  tabs.forEach(([key, tabId, menuId, bodyId]) => {
    const active = key === next;
    const tEl = document.getElementById(tabId);
    if (tEl) {
      tEl.classList.toggle("active", active);
      tEl.setAttribute("aria-selected", active ? "true" : "false");
    }
    const mEl = document.getElementById(menuId);
    if (mEl) {
      mEl.classList.toggle("active", active);
      mEl.setAttribute("aria-checked", active ? "true" : "false");
    }
    const bEl = document.getElementById(bodyId);
    if (bEl) bEl.style.display = active ? "" : "none";
  });

  if (fromUser !== false) {
    const desk = document.getElementById("claudeDesktop");
    if (desk && desk.dataset.rightOpen === "false") {
      desk.dataset.rightOpen = "true";
      const btn = document.getElementById("btnToggleRightPane");
      if (btn) btn.setAttribute("aria-pressed", "true");
    }
  }

  if (next === "metrics" && latestState) {
    renderInspectorMetrics(latestState);
  } else if (claudeLastInspectorData) {
    if (next === "plan") renderInspectorPlan(claudeLastInspectorData);
    if (next === "diff") renderInspectorDiff(claudeLastInspectorData);
  }
  closeClaudePanelMenu();
}

function copyInspectorPlan() {
  const md =
    claudeLastInspectorData &&
    claudeLastInspectorData.plan &&
    claudeLastInspectorData.plan.markdown;
  if (!md) {
    showToast("No plan loaded");
    return;
  }
  copyText(md, "Plan copied");
}

/* ==================== CLIENT-SIDE SANITIZERS & STEP SUMMARY FALLBACK ==================== */
function basenameOf(pathStr) {
  const s = String(pathStr || "").trim().replace(/^["']|["']$/g, "").replace(/[\\/]+$/, "");
  if (!s) return "";
  const parts = s.split(/[\\/]/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : s;
}

function resolveProjectName(s) {
  if (!s) return "Workspace";
  let raw = String(s.project_name || "").trim();
  if (!raw && s.cwd) {
    raw = basenameOf(s.cwd);
  }
  if (!raw) return "Workspace";
  if (/^scratch[-_\s]?workspaces?$/i.test(raw)) return "Claude Scratch";
  return raw;
}

function cleanSessionTitle(raw, fallback) {
  let s = String(raw || "").trim();
  if (!s) return fallback || "Untitled session";

  // 1. Format <scheduled-task name="..."> cleanly
  const schedM = s.match(/<scheduled-task\b[^>]*\bname=["']([^"']+)["']/i);
  if (schedM && schedM[1]) {
    return `Scheduled: ${schedM[1].trim()}`.slice(0, 68);
  }

  // 2. Strip <system-reminder>, <task-notification>, and residual XML tags
  s = s.replace(/<system-reminder>[\s\S]*?<\/system-reminder>/gi, " ");
  s = s.replace(/<task-notification>[\s\S]*?<\/task-notification>/gi, " ");
  s = s.replace(/<\/?[a-z][a-z0-9_-]*(?:\s[^>]*)?>/gi, " ");

  // 3. Handle leading @"C:\..." or @'...' or @C:\... file attachments
  let attachedFile = "";
  s = s.replace(/^\s*@(?:["']([^"']+)["']|([^\s]+))\s*/g, (_, quoted, bare) => {
    const p = quoted || bare || "";
    if (!attachedFile && p) attachedFile = basenameOf(p);
    return " ";
  });

  // 4. Strip leading Markdown heading/list/quote markers and non-BMP emojis
  s = s.replace(/^[\s#>*_`~-]+/, "");
  s = s.replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/gu, " ");
  s = s.replace(/\s+/g, " ").trim();

  if (!s && attachedFile) s = attachedFile;
  if (!s) return fallback || "Untitled session";

  // 5. Clean word-boundary truncation <= 66 chars
  if (s.length > 66) {
    const cut = s.slice(0, 66);
    const sp = cut.lastIndexOf(" ");
    s = (sp > 28 ? cut.slice(0, sp) : cut).trimEnd() + "...";
  }
  return s;
}

function fmtRelativeAge(tsVal) {
  if (!tsVal) return "";
  let ms = 0;
  if (typeof tsVal === "number") {
    ms = tsVal > 1e12 ? tsVal : tsVal * 1000;
  } else {
    const parsed = Date.parse(String(tsVal));
    if (!Number.isNaN(parsed)) ms = parsed;
  }
  if (!ms) return "";
  const diffS = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (diffS < 60) return "now";
  if (diffS < 3600) return `${Math.floor(diffS / 60)}m`;
  if (diffS < 86400) return `${Math.floor(diffS / 3600)}h`;
  const days = Math.floor(diffS / 86400);
  if (days < 30) return `${days}d`;
  return `${Math.floor(days / 30)}mo`;
}

const _SHELL_ACTION_VERB_RE = /^(?:read|find|list|check|inspect|verify|search|create|edit|update|fix|build|test|run|install|delete|remove|add|show|get|print|count|compare|parse|write|clean|start|stop|restart|download|extract)\b/i;

function cleanStepSummaryText(raw) {
  let s = String(raw || "").trim();
  if (!s) return "";
  const m = s.match(/^Ran\s+(.+)$/i);
  if (m && m[1] && _SHELL_ACTION_VERB_RE.test(m[1].trim())) {
    s = m[1].trim();
    s = s.charAt(0).toUpperCase() + s.slice(1);
  }
  return s;
}

function shortAgentHandle(raw) {
  let s = String(raw || "").trim();
  if (!s) return "Main";
  const cut = s.split(/\s*(?::|—|–|\s-\s)\s*/)[0].trim();
  s = cut || s;
  if (s.length > 16) s = s.slice(0, 15).trimEnd() + "…";
  return s;
}

function fmtShortHM(tsVal) {
  const t = fmtShortTime(tsVal);
  if (!t) return "";
  return /^\d{2}:\d{2}/.test(t) ? t.slice(0, 5) : t;
}

function sessionAgeSeconds(tsVal) {
  if (!tsVal) return null;
  let ms = 0;
  if (typeof tsVal === "number") {
    ms = tsVal > 1e12 ? tsVal : tsVal * 1000;
  } else {
    const parsed = Date.parse(String(tsVal));
    if (!Number.isNaN(parsed)) ms = parsed;
  }
  if (!ms) return null;
  return Math.max(0, (Date.now() - ms) / 1000);
}

function resolveSessionDotStatus(s) {
  if (!s) return "idle";
  const ageS = sessionAgeSeconds(s.updated_at || s.started_at);
  const stRaw = String(s.status || (s.is_active ? "running" : "done")).toLowerCase();
  if (stRaw === "running" && (ageS === null || ageS < 120)) return "running";
  if (ageS !== null && ageS >= 1800) return "done";
  return stRaw === "done" ? "done" : "idle";
}

function deriveClientStepSummary(tools) {
  if (!Array.isArray(tools) || tools.length === 0) return "";
  const classify = (tl) => {
    const name = String(tl.name || "").toLowerCase();
    const verb = String(tl.verb || "").toLowerCase();
    const cat = String(tl.category || "").toLowerCase();
    const targetRaw = tl.filename || tl.target || tl.headline || tl.summary || "";
    const fname = basenameOf(targetRaw);
    if (cat === "image" || ((name === "read" || cat === "file") && Array.isArray(tl.images) && tl.images.length > 0)) {
      const imName = (Array.isArray(tl.images) && tl.images[0] && tl.images[0].filename) || fname;
      return { kind: "image", label: imName || "image" };
    }
    if (name.includes("plan")) return { kind: "plan", label: "" };
    if (name.includes("todo")) return { kind: "todo", label: "" };
    if (name === "write" || verb.includes("creat") || verb === "wrote") {
      return { kind: "created", label: fname || targetRaw };
    }
    if (cat === "edit" || name.includes("edit") || verb.includes("edit") || verb.includes("updat")) {
      return { kind: "edited", label: fname || targetRaw };
    }
    if (cat === "file" || name === "read" || verb.includes("read") || verb.includes("view")) {
      return { kind: "read", label: fname || targetRaw };
    }
    if (cat === "shell" || name.includes("bash") || name.includes("powershell") || name === "shell") {
      let cmd = String(tl.headline || tl.target || tl.summary || "").trim();
      if (cmd.startsWith("{") || cmd.length > 42) cmd = "";
      return { kind: "shell", label: cmd || (name.includes("powershell") ? "PowerShell" : "command") };
    }
    if (cat === "search" || name.includes("grep") || name.includes("glob") || name.includes("search")) {
      const q = String(tl.target || tl.filename || "").trim().slice(0, 32);
      return { kind: "search", label: q };
    }
    if (cat === "agent" || name.includes("agent") || name.includes("task") || name.includes("workflow")) {
      const ag = String(tl.target || tl.filename || tl.headline || "").trim().slice(0, 32);
      return { kind: "agent", label: ag };
    }
    return { kind: "other", label: `${tl.verb || tl.name || "Ran"}${fname ? " " + fname : ""}`.trim() };
  };

  if (tools.length === 1) {
    const c = classify(tools[0]);
    switch (c.kind) {
      case "image": return `Viewed image ${c.label}`;
      case "plan": return "Entered plan mode";
      case "todo": return "Updated todos";
      case "created": return c.label ? `Created ${c.label}` : "Created a file";
      case "edited": return c.label ? `Edited ${c.label}` : "Edited a file";
      case "read": return c.label ? `Read ${c.label}` : "Read a file";
      case "shell": return cleanStepSummaryText(`Ran ${c.label}`);
      case "search": return c.label ? `Searched ${c.label}` : "Searched codebase";
      case "agent": return c.label ? `Ran agent ${c.label}` : "Ran an agent";
      default: return c.label || "Completed tool call";
    }
  }

  const counts = { read: 0, edited: 0, created: 0, shell: 0, search: 0, agent: 0, image: 0, plan: 0, todo: 0, other: 0 };
  tools.forEach((tl) => {
    const k = classify(tl).kind;
    counts[k] = (counts[k] || 0) + 1;
  });
  const phrases = [];
  if (counts.read) phrases.push(counts.read === 1 ? "read a file" : `read ${counts.read} files`);
  if (counts.edited) phrases.push(counts.edited === 1 ? "edited a file" : `edited ${counts.edited} files`);
  if (counts.created) phrases.push(counts.created === 1 ? "created a file" : `created ${counts.created} files`);
  if (counts.image) phrases.push(counts.image === 1 ? "viewed an image" : `viewed ${counts.image} images`);
  if (counts.shell) phrases.push(counts.shell === 1 ? "ran a command" : `ran ${counts.shell} commands`);
  if (counts.search) phrases.push(counts.search === 1 ? "searched files" : `ran ${counts.search} searches`);
  if (counts.agent) phrases.push(counts.agent === 1 ? "ran an agent" : `ran ${counts.agent} agents`);
  if (counts.plan) phrases.push("updated plan");
  if (counts.todo) phrases.push("updated todos");
  if (counts.other) phrases.push(`used ${counts.other} ${counts.other === 1 ? "tool" : "tools"}`);
  if (!phrases.length) return `Used ${tools.length} tools`;
  const joined = phrases.join(", ");
  return joined.charAt(0).toUpperCase() + joined.slice(1);
}

function synthesizeInspectorFromSession(sessionData) {
  if (!sessionData || !sessionData.available) return null;
  const agents = Array.isArray(sessionData.agents) ? sessionData.agents : [];
  const items = Array.isArray(sessionData.items) ? sessionData.items : [];

  const runningStates = new Set(["generating", "thinking", "prefill", "tool_use", "queued"]);
  const running = [];
  const completed = [];
  agents.forEach((a) => {
    const isMain = a.id === "main" || a.role === "main";
    const isRunning = runningStates.has(a.state);
    if (isMain && !isRunning) return;
    const item = {
      id: a.id,
      label: a.label || a.short_label || a.id,
      short_label: a.short_label || a.label || a.id,
      role: a.role || "subagent",
      badge: a.role === "workflow" ? "Workflow" : isMain ? "Main" : "Agent",
      state: a.state === "queued" ? "queued" : isRunning ? "running" : "completed",
      status_text: a.status_text || "",
      elapsed_s: Number(a.elapsed_s || 0),
      tokens: Number(a.output_tokens || 0),
      tool_calls: Number(a.tool_calls || 0),
      live_tps: Number(a.live_tps || 0),
      avg_tps: Number(a.avg_tps || 0),
      avatar_tone: a.avatar_tone || "indigo",
      _upd: Number(a.updated_at || 0),
    };
    if (isRunning) running.push(item);
    else completed.push(item);
  });
  running.sort((a, b) => b._upd - a._upd);
  completed.sort((a, b) => b._upd - a._upd);

  // Synthesize files_changed from session tool history
  const fileMap = new Map();
  const actionRank = { read: 1, edited: 2, created: 3 };
  items.forEach((it, idx) => {
    if (!Array.isArray(it.tools)) return;
    it.tools.forEach((tl) => {
      const name = String(tl.name || "").toLowerCase();
      const cat = String(tl.category || "").toLowerCase();
      const isFileTool =
        cat === "file" || cat === "edit" ||
        name === "read" || name === "edit" || name === "write" || name === "multiedit" || name === "notebookedit";
      if (!isFileTool) return;
      const rawPath = String(tl.target || tl.filename || "").trim();
      if (!rawPath || rawPath.length > 260) return;
      const key = rawPath.toLowerCase();
      const action =
        name === "write" || String(tl.verb || "").toLowerCase().includes("creat")
          ? "created"
          : cat === "edit" || name.includes("edit")
          ? "edited"
          : "read";
      const prev = fileMap.get(key);
      const addN = Number(tl.added_lines || 0);
      const delN = Number(tl.removed_lines || 0);
      if (prev) {
        if ((actionRank[action] || 0) > (actionRank[prev.action] || 0)) prev.action = action;
        prev.added_lines += addN;
        prev.removed_lines += delN;
        if (action !== "read") prev.edit_count += 1;
        prev.updated_at = idx;
      } else {
        fileMap.set(key, {
          path: rawPath,
          filename: tl.filename || basenameOf(rawPath),
          rel_path: rawPath,
          action,
          added_lines: addN,
          removed_lines: delN,
          edit_count: action === "read" ? 0 : 1,
          agent_id: it.agent_id || "main",
          agent_label: it.agent_label || "Main",
          updated_at: idx,
          diff_preview: "",
        });
      }
    });
  });

  const filesChanged = [...fileMap.values()]
    .sort((a, b) => {
      const aMod = a.action === "read" ? 0 : 1;
      const bMod = b.action === "read" ? 0 : 1;
      if (aMod !== bMod) return bMod - aMod;
      return b.updated_at - a.updated_at;
    })
    .slice(0, 80);

  return {
    ok: true,
    available: true,
    synthesized: true,
    session_id: (sessionData.session && sessionData.session.session_id) || claudeSelectedSessionId,
    session: sessionData.session || null,
    tasks: { running, completed },
    files_changed: filesChanged,
    plan: { available: false, synthesized: true },
  };
}

function autoPickInspectorTab(inspData) {
  if (claudeUserPickedInspectorTab || !inspData) return;
  const hasPlan = Boolean(inspData.plan && inspData.plan.available && inspData.plan.markdown);
  const hasFiles = Array.isArray(inspData.files_changed) && inspData.files_changed.length > 0;
  const best = hasPlan ? "plan" : hasFiles ? "diff" : "metrics";
  if (best !== claudeInspectorTab) {
    setInspectorTab(best, false);
  }
}

function applySynthesizedInspector(isSwitch) {
  const synth = synthesizeInspectorFromSession(claudeLastData);
  if (!synth) return;
  claudeLastInspectorData = synth;
  renderInspectorTasks(synth);
  renderInspectorPlan(synth);
  renderInspectorDiff(synth);
  if (isSwitch || !claudeUserPickedInspectorTab) autoPickInspectorTab(synth);
  if (claudeInspectorTab === "metrics" && latestState) renderInspectorMetrics(latestState);
}

function copyUltracodeQuickCmd() {
  const c = readForm();
  const compactWin = _computeAutoCompactWindow(c.max_context);
  const maxOutTok = _computeMaxOutputTokens(c.max_context);
  const bypassPermEl = document.getElementById("chkBypassPermissions");
  const bypassPerm = Boolean(bypassPermEl && bypassPermEl.checked);
  const ultraModel = (latestState && latestState.config && latestState.config.ultracode_model) || "claude-opus-5-5";
  const cmd = [
    `$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:${c.port}"`,
    `$env:ANTHROPIC_AUTH_TOKEN = "basalt"`,
    `$env:ANTHROPIC_MODEL = "${ultraModel}"`,
    `$env:CLAUDE_CODE_MAX_OUTPUT_TOKENS = "${maxOutTok}"`,
    `$env:CLAUDE_CODE_AUTO_COMPACT_WINDOW = "${compactWin}"`,
    `$env:CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS = "8"`,
    `Remove-Item Env:CLAUDE_CODE_DISABLE_WORKFLOWS -ErrorAction SilentlyContinue`,
    `claude --effort ultracode${bypassPerm ? " --dangerously-skip-permissions" : ""}`,
  ].join("\n");
  copyText(cmd, "Ultracode CLI command copied");
}

function resetClaudeStreamForSwitch() {
  claudeNodeMap.clear();
  _pruneMdCodeStoreByPrefix(true);
  claudeLastRailSig = "";
  const stream = document.getElementById("claudeStream");
  if (stream) stream.replaceChildren();
  const empty = document.getElementById("claudeEmptyState");
  if (empty) empty.style.display = "none";
  const skel = document.getElementById("claudeLoadingSkeleton");
  if (skel) skel.style.display = "flex";
}

function startClaudePolling() {
  stopClaudePolling();
  const now = Date.now();
  if (claudeNodeMap.size === 0) {
    const skel = document.getElementById("claudeLoadingSkeleton");
    if (skel) skel.style.display = "flex";
  }
  if (!claudeSessions.length || now - claudeSessionsLastFetch > 6000) {
    fetchClaudeSessions(true);
  } else {
    fetchClaudeSession(true);
    fetchClaudeInspector(true);
  }
  if (claudeInspectorTab === "metrics" && latestState) {
    renderInspectorMetrics(latestState);
  }
  claudePollTimer = setInterval(() => {
    if (currentViewName !== "claude") return;
    if (Date.now() - claudeSessionsLastFetch > 10000) {
      fetchClaudeSessions(false);
    }
    fetchClaudeSession(false);
    fetchClaudeInspector(false);
  }, 2000);
}

function stopClaudePolling() {
  if (claudePollTimer) {
    clearInterval(claudePollTimer);
    claudePollTimer = null;
  }
}

async function fetchClaudeSessions(alsoFetchTranscript) {
  try {
    claudeSessionsLastFetch = Date.now();
    const res = await fetch("/api/claude/sessions");
    const data = await res.json();
    claudeSessions = Array.isArray(data.sessions) ? data.sessions : [];
    if (
      (!claudeSelectedSessionId || !claudeSessions.some((s) => s.session_id === claudeSelectedSessionId)) &&
      claudeSessions.length > 0
    ) {
      const active = claudeSessions.find((s) => s.is_active || s.status === "running") || claudeSessions[0];
      claudeSelectedSessionId = active.session_id || "";
    }
    renderClaudeSessionList();
    if (alsoFetchTranscript) {
      await Promise.all([fetchClaudeSession(true), fetchClaudeInspector(true)]);
    }
  } catch (_) {
    if (alsoFetchTranscript) renderClaudeEmpty("Could not reach Kuroishi session endpoint.");
  }
}

function renderClaudeSessionList() {
  const listEl = document.getElementById("claudeSessionList");
  if (!listEl) return;

  const sig = JSON.stringify([
    claudeSelectedSessionId,
    claudeSessions.map((s) => [
      s.session_id,
      s.project_name || "",
      s.cwd || "",
      s.title || "",
      resolveSessionDotStatus(s),
      s.updated_at || s.started_at || 0,
    ]),
  ]);
  if (sig === claudeLastSessionsSig) return;
  claudeLastSessionsSig = sig;

  const prevScroll = listEl.scrollTop;
  if (!claudeSessions.length) {
    listEl.innerHTML = `<div class="cd-insp-empty">No local Claude Code sessions found in <code>~/.claude/projects/</code> yet.</div>`;
    return;
  }

  // Group sessions by resolved project name preserving newest-first group order
  const groups = new Map();
  claudeSessions.forEach((s) => {
    const proj = resolveProjectName(s);
    if (!groups.has(proj)) groups.set(proj, { cwd: s.cwd || "", items: [] });
    groups.get(proj).items.push(s);
  });

  const html = [];
  for (const [proj, group] of groups.entries()) {
    html.push(`<div class="cd-proj-header cd-group-header" title="${escapeHtml(group.cwd || proj)}">${escapeHtml(proj)}</div>`);
    group.items.forEach((s) => {
      const isSelected = s.session_id === claudeSelectedSessionId;
      const dotCls = resolveSessionDotStatus(s);
      const titleTxt = cleanSessionTitle(s.title, proj);
      const ageTxt = fmtRelativeAge(s.updated_at || s.started_at);
      html.push(
        `<button type="button" class="cd-session-row${isSelected ? " active" : ""}" data-session-id="${escapeHtml(s.session_id)}" aria-current="${isSelected ? "true" : "false"}" title="${escapeHtml(`${proj} — ${titleTxt}`)}">
          <span class="cd-sess-dot cd-session-dot ${dotCls}" aria-hidden="true"></span>
          <span class="cd-sess-title">${escapeHtml(titleTxt)}</span>
          ${ageTxt ? `<span class="cd-sess-age">${escapeHtml(ageTxt)}</span>` : ""}
        </button>`
      );
    });
  }

  listEl.innerHTML = html.join("");
  listEl.scrollTop = prevScroll;
}

function syncClaudeScopeButtons() {
  const btnMain = document.getElementById("claudeScopeMain");
  const btnAll = document.getElementById("claudeScopeAll");
  const isMain = claudeSelectedAgent === "main";
  const isAll = claudeSelectedAgent === "all";
  if (btnMain) {
    btnMain.classList.toggle("active", isMain);
    btnMain.setAttribute("aria-pressed", isMain ? "true" : "false");
  }
  if (btnAll) {
    btnAll.classList.toggle("active", isAll);
    btnAll.setAttribute("aria-pressed", isAll ? "true" : "false");
  }
}

function selectClaudeSession(sessionId) {
  if (!sessionId) return;
  if (sessionId === claudeSelectedSessionId && claudeNodeMap.size > 0) return;
  claudeSelectedSessionId = sessionId;
  claudeSelectedAgent = "all";
  syncClaudeScopeButtons();
  openClaudeDetails.clear();
  openDiffFiles.clear();
  claudeLastInspectorSig = "";
  claudeUserPickedInspectorTab = false;
  claudeAutoScroll = true;
  updateClaudeAutoScrollUI();
  renderClaudeSessionList();
  resetClaudeStreamForSwitch();
  fetchClaudeSession(true);
  fetchClaudeInspector(true);
}

function selectClaudeAgent(agentId) {
  const next = agentId || "all";
  syncClaudeScopeButtons();
  if (next === claudeSelectedAgent && claudeNodeMap.size > 0) return;
  claudeSelectedAgent = next;
  syncClaudeScopeButtons();
  claudeAutoScroll = true;
  updateClaudeAutoScrollUI();
  resetClaudeStreamForSwitch();
  fetchClaudeSession(true);
}

function onClaudeSearchInput() {
  claudeSearchQuery = (document.getElementById("claudeSearchInput").value || "").trim().toLowerCase();
  if (claudeLastData) reconcileClaudeStream(claudeLastData, false);
}

function resetClaudeFilters() {
  claudeSelectedAgent = "all";
  syncClaudeScopeButtons();
  claudeSearchQuery = "";
  const inp = document.getElementById("claudeSearchInput");
  if (inp) inp.value = "";
  resetClaudeStreamForSwitch();
  fetchClaudeSession(true);
}

function updateClaudeAutoScrollUI() {
  const btn = document.getElementById("claudeAutoScrollBtn");
  const lbl = document.getElementById("claudeAutoScrollLabel");
  const jump = document.getElementById("claudeJumpLatestBtn");
  if (btn) {
    btn.setAttribute("aria-pressed", claudeAutoScroll ? "true" : "false");
  }
  if (lbl) {
    lbl.textContent = claudeAutoScroll ? "Auto-scroll" : "Paused";
  }
  if (jump) {
    jump.style.display = claudeAutoScroll ? "none" : "inline-flex";
  }
}

function toggleClaudeAutoScroll() {
  claudeAutoScroll = !claudeAutoScroll;
  updateClaudeAutoScrollUI();
  if (claudeAutoScroll) jumpClaudeToLatest();
}

function jumpClaudeToLatest() {
  const wrap = document.getElementById("claudeStreamWrap");
  if (!wrap) return;
  claudeAutoScroll = true;
  updateClaudeAutoScrollUI();
  claudeProgrammaticScroll = true;
  wrap.scrollTop = wrap.scrollHeight;
  requestAnimationFrame(() => { claudeProgrammaticScroll = false; });
}

async function fetchClaudeSession(isSwitch) {
  try {
    const params = new URLSearchParams();
    if (claudeSelectedSessionId) params.set("id", claudeSelectedSessionId);
    params.set("agent", claudeSelectedAgent || "all");
    params.set("limit", "150");
    const res = await fetch(`/api/claude/session?${params.toString()}`);
    const data = await res.json();
    claudeLastData = data;
    if (data && data.session && data.session.session_id && !claudeSelectedSessionId) {
      claudeSelectedSessionId = data.session.session_id;
      renderClaudeSessionList();
    }
    renderClaudeHeader(data);
    renderClaudeAgentRail(data);
    reconcileClaudeStream(data, Boolean(isSwitch));
    if (claudeInspectorServerAvailable === false) {
      applySynthesizedInspector(Boolean(isSwitch));
    }
  } catch (_) {
    const skel = document.getElementById("claudeLoadingSkeleton");
    if (skel) skel.style.display = "none";
    if (isSwitch) renderClaudeEmpty("Could not load Claude Code transcript.");
  }
}

async function fetchClaudeInspector(isSwitch) {
  try {
    const params = new URLSearchParams();
    if (claudeSelectedSessionId) params.set("id", claudeSelectedSessionId);
    const qs = params.toString();
    const res = await fetch(`/api/claude/inspector${qs ? "?" + qs : ""}`);
    if (!res.ok) {
      if (res.status === 404) {
        claudeInspectorServerAvailable = false;
        applySynthesizedInspector(Boolean(isSwitch));
      } else if (isSwitch) {
        renderInspectorTasks(null);
        renderInspectorPlan(null);
        renderInspectorDiff(null);
      }
      return;
    }
    claudeInspectorServerAvailable = true;
    const data = await res.json();
    const tasks = (data && data.tasks) || {};
    const running = Array.isArray(tasks.running) ? tasks.running : [];
    const completed = Array.isArray(tasks.completed) ? tasks.completed : [];
    const files = Array.isArray(data && data.files_changed) ? data.files_changed : [];
    const plan = (data && data.plan) || {};
    const sig = JSON.stringify([
      data && data.session_id,
      running.map((t) => [t.id, t.state, t.status_text, Math.round(Number(t.live_tps || 0)), t.tokens, t.tool_calls]),
      completed.map((t) => [t.id, t.state, t.tokens, t.tool_calls, Math.round(Number(t.elapsed_s || 0))]),
      files.map((f) => [f.path, f.action, f.added_lines, f.removed_lines, f.edit_count, f.updated_at]),
      plan.available ? [plan.source_path, plan.updated_at, (plan.markdown || "").length] : null,
    ]);
    if (!isSwitch && sig === claudeLastInspectorSig) return;
    claudeLastInspectorSig = sig;
    claudeLastInspectorData = data;
    renderInspectorTasks(data);
    renderInspectorPlan(data);
    renderInspectorDiff(data);
    autoPickInspectorTab(data);
  } catch (_) {
    if (claudeLastData && claudeLastData.available) {
      claudeInspectorServerAvailable = false;
      applySynthesizedInspector(Boolean(isSwitch));
    } else if (isSwitch) {
      renderInspectorTasks(null);
      renderInspectorPlan(null);
      renderInspectorDiff(null);
    }
  }
}

function renderInspectorTasks(data) {
  const body = document.getElementById("inspectorTasksBody");
  const countEl = document.getElementById("inspectorTasksCount");
  if (!body || !countEl) return;

  const prevScroll = body.scrollTop;
  const tasks = (data && data.available && data.tasks) || {};
  const running = Array.isArray(tasks.running) ? tasks.running : [];
  const completed = Array.isArray(tasks.completed) ? tasks.completed : [];
  const total = running.length + completed.length;
  countEl.textContent = String(total);

  if (total === 0) {
    body.innerHTML = `<div class="cd-insp-empty">No running or completed subagents in this session yet.</div>`;
    return;
  }

  const parts = [];
  if (running.length > 0) {
    parts.push(`<div class="cd-task-group-lbl">Running</div>`);
    running.forEach((t) => {
      const title = t.short_label || t.label || t.id;
      const badge = t.badge || "Agent";
      const isQueued = t.state === "queued";
      const liveTps = Number(t.live_tps || 0);
      let statusTxt = String(t.status_text || "").trim();
      if (liveTps > 0 && statusTxt) {
        statusTxt = statusTxt.replace(/\s*\(\s*\d+(?:\.\d+)?\s*(?:t\/s|tok\/s)\s*\)/gi, "").trim();
      }
      const subParts = [
        statusTxt || (isQueued ? "Queued" : "Running"),
        liveTps > 0 ? `${Math.round(liveTps)} t/s` : "",
        Number(t.elapsed_s || 0) > 0 ? fmtDuration(t.elapsed_s) : "",
        Number(t.tokens || 0) > 0 ? `${fmtCompact(t.tokens)} tok` : "",
      ].filter(Boolean);
      const subLine = subParts.join(" · ");
      parts.push(
        `<button type="button" class="cd-task-card is-running" data-task-agent="${escapeHtml(t.id)}" title="${escapeHtml(t.label || title)}">
          <span class="cd-task-ic-wrap"><span class="cd-task-dot ${isQueued ? "queued" : "live"}"></span></span>
          <span class="cd-task-copy">
            <span class="cd-task-title-row">
              <span class="cd-task-title">${escapeHtml(title)}</span>
              <span class="cd-task-pill">${escapeHtml(badge)}</span>
            </span>
            <span class="cd-task-sub" title="${escapeHtml(subLine)}">${escapeHtml(subLine)}</span>
          </span>
        </button>`
      );
    });
  }

  if (completed.length > 0) {
    parts.push(`<div class="cd-task-group-lbl">Completed</div>`);
    completed.forEach((t) => {
      const title = t.short_label || t.label || t.id;
      const badge = t.badge || "Agent";
      const isErr = t.state === "error";
      const subParts = [
        isErr ? "Error" : "Completed",
        Number(t.elapsed_s || 0) > 0 ? fmtDuration(t.elapsed_s) : "",
        Number(t.tokens || 0) > 0 ? `${fmtCompact(t.tokens)} tok` : "",
        Number(t.tool_calls || 0) > 0 ? `${t.tool_calls} tools` : "",
      ].filter(Boolean);
      const subLine = subParts.join(" · ");
      parts.push(
        `<button type="button" class="cd-task-card" data-task-agent="${escapeHtml(t.id)}" title="${escapeHtml(t.label || title)}">
          <span class="cd-task-ic-wrap">${svgIcon(isErr ? "ic-alert" : "ic-check-circle", "ic-sm")}</span>
          <span class="cd-task-copy">
            <span class="cd-task-title-row">
              <span class="cd-task-title">${escapeHtml(title)}</span>
              <span class="cd-task-pill">${escapeHtml(badge)}</span>
            </span>
            <span class="cd-task-sub" title="${escapeHtml(subLine)}">${escapeHtml(subLine)}</span>
          </span>
        </button>`
      );
    });
  }

  body.innerHTML = parts.join("");
  body.scrollTop = prevScroll;
}

function renderInspectorPlan(data) {
  const body = document.getElementById("inspectorPlanBody");
  const srcEl = document.getElementById("inspectorPlanSource");
  const subbar = document.getElementById("inspectorPlanSubbar");
  if (!body) return;

  const prevScroll = body.scrollTop;
  _pruneMdCodeStoreByPrefix(false);
  const plan = data && data.available ? data.plan : null;

  if (!plan || !plan.available || !plan.markdown) {
    if (subbar) subbar.style.display = "none";
    if (srcEl) {
      srcEl.textContent = "";
      srcEl.title = "";
    }
    if ((plan && plan.synthesized) || (data && data.synthesized)) {
      body.innerHTML = `<div class="cd-plan-hint">Restart Kuroishi when idle to load <code>ARCHITECTURE.md</code> plan &amp; full unified diffs. Live Tasks, Diff files, and Metrics are active now.</div>`;
    } else {
      body.innerHTML = `<div class="cd-insp-empty">No plan or architecture document detected for this session yet.</div>`;
    }
    return;
  }

  if (subbar) subbar.style.display = "flex";
  if (srcEl) {
    srcEl.textContent = plan.source_label || basenameOf(plan.source_path) || "Plan";
    srcEl.title = plan.source_path || plan.source_label || "";
  }
  body.innerHTML = `<div class="cd-plan-doc cd-plan-md">${renderSafeMarkdown(plan.markdown, "plan")}</div>`;
  body.scrollTop = prevScroll;
}

function renderSafeUnifiedDiff(diffText) {
  if (!diffText) return "";
  const lines = String(diffText).replace(/\r\n?/g, "\n").split("\n");
  const rows = lines.map((line) => {
    const safe = escapeHtml(line);
    let cls = "cd-diff-line";
    if (line.startsWith("@@") || line.startsWith("+++") || line.startsWith("---")) {
      cls += " hunk";
    } else if (line.startsWith("+")) {
      cls += " add";
    } else if (line.startsWith("-")) {
      cls += " del";
    }
    return `<div class="${cls}">${safe || " "}</div>`;
  });
  return `<div class="cd-diff-code">${rows.join("")}</div>`;
}

function renderInspectorDiff(data) {
  const body = document.getElementById("inspectorDiffBody");
  const countEl = document.getElementById("inspectorDiffCount");
  if (!body) return;

  const prevScroll = body.scrollTop;
  const files = data && data.available && Array.isArray(data.files_changed) ? data.files_changed : [];
  if (countEl) countEl.textContent = String(files.length);

  if (!files.length) {
    body.innerHTML = `<div class="cd-insp-empty">No files created, edited, or read in this session yet.</div>`;
    return;
  }

  body.innerHTML = files
    .map((f, idx) => {
      const fKey = String(f.path || f.rel_path || f.filename || idx);
      const isOpen = openDiffFiles.has(fKey);
      const action = String(f.action || "read").toLowerCase();
      const actionCls = action === "created" ? "created" : action === "edited" ? "edited" : "";
      const addN = Number(f.added_lines || 0);
      const delN = Number(f.removed_lines || 0);
      const pills =
        addN > 0 || delN > 0
          ? `<span class="diff-pills">${addN > 0 ? `<span class="diff-add">+${addN}</span>` : ""}${delN > 0 ? `<span class="diff-del">-${delN}</span>` : ""}</span>`
          : "";
      const diffBody = f.diff_preview
        ? renderSafeUnifiedDiff(f.diff_preview)
        : `<div class="cd-insp-empty">${action === "read" ? "File read (no edits)" : "No unified diff preview captured"}</div>`;
      const rel = f.rel_path && f.rel_path !== f.filename ? f.rel_path : "";
      return `<details class="cd-diff-file" data-diff-key="${escapeHtml(fKey)}"${isOpen ? " open" : ""}>
        <summary title="${escapeHtml(f.path || f.rel_path || f.filename || "")}">
          <span class="cd-diff-action ${actionCls}">${escapeHtml(action)}</span>
          <span class="cd-diff-name-wrap">
            <span class="cd-diff-fname">${escapeHtml(f.filename || f.rel_path || "file")}</span>
            ${rel ? `<span class="cd-diff-rel">${escapeHtml(rel)}</span>` : ""}
          </span>
          ${pills}
        </summary>
        ${diffBody}
      </details>`;
    })
    .join("");
  body.scrollTop = prevScroll;
}

function renderInspectorMetrics(stateData) {
  const body = document.getElementById("inspectorMetricsBody");
  if (!body) return;
  if (!stateData) {
    body.innerHTML = `<div class="cd-insp-empty">Waiting for live Basalt engine telemetry...</div>`;
    return;
  }

  const am = stateData.api_metrics || {};
  const t = stateData.telemetry || {};
  const cfg = stateData.config || {};
  const ctx = am.context || {};
  const slot = am.active_slot || {};
  const totals = am.totals || {};
  const exp = am.experts || {};
  const gl = am.reachable && am.gpu_live && Number(am.gpu_live.vram_total_mib || 0) > 0 ? am.gpu_live : null;
  const g = stateData.gpu || {};

  const maxCtx = Number(ctx.max || (am.kv && am.kv.max_context) || cfg.max_context || 262144);
  const usedCtx = Number(
    ctx.used != null
      ? ctx.used
      : slot.ctx_used != null
      ? slot.ctx_used
      : (claudeLastData && claudeLastData.session && claudeLastData.session.active_context_tokens) || 0
  );
  const pct = maxCtx > 0 ? Math.min(100, (usedCtx / maxCtx) * 100) : 0;
  const barCls = pct >= 86 ? "high" : pct >= 72 ? "warn" : "";

  const liveTps = Number(slot.tok_s || (t.stage === "decoding" ? t.live_tps : 0) || totals.avg_decode_tps || 0);
  const prefillTps = Number(totals.avg_prefill_tps || slot.prefill_tps || 0);
  const runningSlots = am.running_slots != null ? Number(am.running_slots) : Number(stateData.in_flight || 0);
  const totalSlots = Number(am.total_slots || cfg.max_running || 1);
  const queued = Number(am.queued_count || 0);

  const expVal =
    exp.total_slots > 0
      ? `${Number(exp.vram_pct || 0).toFixed(0)}% VRAM${exp.hit_pct ? ` · ${Number(exp.hit_pct).toFixed(0)}% hit` : ""}`
      : "—";

  const temp = gl && gl.temp_c != null ? Math.round(gl.temp_c) : g.ok ? g.temp_c : null;
  const power = gl && gl.power_w != null ? Math.round(gl.power_w) : g.ok ? g.power_w : null;
  const util = gl && gl.util_pct != null ? Math.round(gl.util_pct) : g.ok ? g.util_pct : null;
  const gpuVal = temp != null ? `${temp}°C · ${power ?? "--"}W` : "—";

  // Compact inline SVG sparkline using CSS variables
  const pts = sparkSamplesCache.slice(-24);
  let miniSvg = `<div class="cd-insp-empty" style="padding:8px 0;">Waiting for decode tokens...</div>`;
  if (pts.length >= 2) {
    const w = 260;
    const h = 44;
    const maxV = Math.max(50, ...pts.map((p) => p.decode_tps));
    const poly = pts
      .map((p, i) => {
        const x = (i / (pts.length - 1)) * (w - 8) + 4;
        const y = h - 4 - Math.max(0, Math.min(1, p.decode_tps / maxV)) * (h - 10);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
    miniSvg = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="44" role="img" aria-label="Compact decode throughput sparkline">
      <line x1="4" y1="${h - 4}" x2="${w - 4}" y2="${h - 4}" stroke="var(--border)" stroke-width="1"/>
      <polyline points="${poly}" fill="none" stroke="var(--emerald)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    </svg>`;
  }

  const convMib = Number(cfg.conversation_cache_mib || 0);
  const convSlots = Number(cfg.conversation_cache_slots || 12);
  const ramKvStr = convMib > 0 ? `${(convMib / 1024).toFixed(convMib % 1024 === 0 ? 0 : 1)} GiB · ${convSlots} slots` : "Disabled";

  let sessionSummaryCard = "";
  const sess = claudeLastData && claudeLastData.available ? claudeLastData.session : null;
  if (sess) {
    const st = extractSessionTotals(sess);
    const actParts = [
      st.agents > 0 ? `${st.agents} agents` : "",
      st.turns > 0 ? `${st.turns.toLocaleString()} turns` : "",
      st.tools > 0 ? `${st.tools.toLocaleString()} tools` : "",
      st.files > 0 ? `${st.files} files` : "",
      st.compactions > 0 ? `${st.compactions} compact` : "",
    ].filter(Boolean);
    sessionSummaryCard = `<div class="cd-mm-card">
      <div class="cd-mm-head"><span>Session Summary</span><span class="cd-mm-val">${fmtCompact(st.totalTok)} tok</span></div>
      <div class="cd-mm-sub">In ${fmtCompact(st.inTok)} · Cached ${fmtCompact(st.cacheTok)} (${st.cachePct.toFixed(1)}%) · Out ${fmtCompact(st.outTok)}</div>
      <div class="cd-mm-sub">Wall ${fmtDuration(st.wallS)} · Active ${fmtDuration(st.activeS)}</div>
      ${actParts.length ? `<div class="cd-mm-sub">${escapeHtml(actParts.join(" · "))}</div>` : ""}
    </div>`;
  }

  let energyCard = "";
  const energy = stateData.energy || am.energy || null;
  if (energy && energy.has_power_data) {
    const cur = energy.currency || "$";
    const perM =
      Number(energy.total_tokens_counted || 0) > 0 && Number(energy.cost_per_million_tokens || 0) > 0
        ? ` · ${fmtEnergyCost(energy.cost_per_million_tokens, cur)}/1M tok`
        : "";
    energyCard = `<div class="cd-mm-card">
      <div class="cd-mm-head"><span>Est. Electricity</span><span class="cd-mm-val">${escapeHtml(fmtEnergyCost(energy.est_cost, cur))} · ${escapeHtml(fmtEnergyKwh(energy.est_wall_kwh))}</span></div>
      <div class="cd-mm-sub">GPU ${Math.round(Number(energy.gpu_w || 0))}W (~${Math.round(Number(energy.est_wall_w || 0))}W wall)${escapeHtml(perM)} · ~${escapeHtml(fmtEnergyCost(energy.live_cost_per_hour, cur))}/hr</div>
    </div>`;
  }

  body.innerHTML = `<div class="cd-mini-metrics">
    ${sessionSummaryCard}
    ${energyCard}
    <div class="cd-mm-card">
      <div class="cd-mm-head"><span>Context Window</span><span class="cd-mm-val">${fmtCompact(usedCtx)} / ${fmtCompact(maxCtx)}</span></div>
      <div class="bar-track" style="margin-top:0;"><div class="bar-fill ${barCls}" style="width:${pct.toFixed(1)}%"></div></div>
      <div class="cd-mm-head" style="margin-top:6px; margin-bottom:0;"><span>${pct.toFixed(1)}% used</span><span>${escapeHtml(am.phase || am.live_state || t.stage || "idle")}</span></div>
    </div>
    <div class="cd-mm-card">
      <div class="cd-mm-head"><span>Decode Speed</span><span class="cd-mm-val">${liveTps > 0 ? liveTps.toFixed(1) + " tok/s" : "—"}</span></div>
      ${miniSvg}
    </div>
    <div class="cd-mm-grid">
      <div class="cd-mm-stat"><div class="k">Slots</div><div class="v">${runningSlots}/${totalSlots}${queued > 0 ? ` (+${queued})` : ""}</div></div>
      <div class="cd-mm-stat"><div class="k">Prefill</div><div class="v">${prefillTps > 0 ? Math.round(prefillTps).toLocaleString() + " t/s" : "—"}</div></div>
      <div class="cd-mm-stat"><div class="k">Experts</div><div class="v">${escapeHtml(expVal)}</div></div>
      <div class="cd-mm-stat"><div class="k">GPU${util != null ? ` (${util}%)` : ""}</div><div class="v">${escapeHtml(gpuVal)}</div></div>
    </div>
    <div class="cd-mm-card">
      <div class="cd-mm-head" style="margin-bottom:0;"><span>RAM KV Cache</span><span class="cd-mm-val">${escapeHtml(ramKvStr)}</span></div>
    </div>
  </div>`;
}

function syncClaudeLiveChips(stateData) {
  const ctxEl = document.getElementById("claudeContextChip");
  const ctxText = document.getElementById("claudeContextText");
  const ctxFill = document.getElementById("claudeContextFill");
  const qEl = document.getElementById("claudeQueueChip");
  if (!ctxEl || !qEl) return;
  const am = (stateData && stateData.api_metrics) || {};
  const ctx = am.context || {};
  const used = Number(ctx.used || (claudeLastData && claudeLastData.session && claudeLastData.session.active_context_tokens) || 0);
  const max = Number(ctx.max || (stateData && stateData.config && stateData.config.max_context) || 262144);
  if (used > 0) {
    const pct = max > 0 ? Math.min(100, (used / max) * 100) : 0;
    ctxEl.style.display = "inline-flex";
    if (ctxText) ctxText.textContent = `CTX ${fmtCompact(used)} / ${fmtCompact(max)}`;
    if (ctxFill) {
      ctxFill.style.width = `${pct.toFixed(1)}%`;
      ctxFill.className = "cd-ctx-fill" + (pct >= 86 ? " high" : pct >= 72 ? " warn" : "");
    }
  } else {
    ctxEl.style.display = "none";
  }
  const q = Number(am.queued_count || 0);
  if (q > 0) {
    qEl.style.display = "inline-flex";
    qEl.textContent = `${q} queued`;
  } else {
    qEl.style.display = "none";
  }
}

function renderClaudeHeader(data) {
  const pill = document.getElementById("claudeLivePill");
  const txt = document.getElementById("claudeLiveText");
  const meta = document.getElementById("claudeSessionMeta");
  const crumbProj = document.getElementById("claudeBreadcrumbProj");
  const crumbTitle = document.getElementById("claudeBreadcrumbTitle");
  const agentChip = document.getElementById("claudeActiveAgentChip");
  const agentChipName = document.getElementById("claudeActiveAgentName");
  const headlineEl = document.getElementById("claudeActivityHeadline");
  const s = data && data.session;

  syncClaudeScopeButtons();

  if (!data || !data.available || !s) {
    if (pill) {
      pill.hidden = true;
      pill.className = "cd-active-strip";
      pill.title = "";
    }
    if (txt) txt.textContent = "Offline";
    if (meta) meta.textContent = "";
    if (crumbProj) crumbProj.textContent = "Agent Sessions";
    if (crumbTitle) {
      crumbTitle.textContent = "Select a session";
      crumbTitle.title = "";
    }
    if (agentChip) agentChip.style.display = "none";
    if (headlineEl) headlineEl.textContent = "";
    renderClaudeSessionSummary(null, latestState);
    return;
  }

  const isLive = resolveSessionDotStatus(s) === "running";
  if (txt) txt.textContent = isLive ? "Live" : s.status === "done" ? "Done" : "Idle";

  const parts = [];
  if (s.total_turns > 0) parts.push(`${Number(s.total_turns).toLocaleString()} turns`);
  if (s.subagent_count > 0) parts.push(`${s.subagent_count} agents`);
  if (s.compaction_count > 0) parts.push(`${s.compaction_count} compact`);
  if (s.total_output_tokens > 0) parts.push(`${fmtCompact(s.total_output_tokens)} out`);
  if (meta) meta.textContent = parts.join(" · ");

  const projName = resolveProjectName(s);
  const sessTitle = cleanSessionTitle(s.title, projName);
  if (crumbProj) crumbProj.textContent = projName;
  if (crumbTitle) {
    crumbTitle.textContent = sessTitle;
    crumbTitle.title = s.cwd || sessTitle;
  }

  const agents = Array.isArray(data.agents) ? data.agents : [];
  const selectedObj = claudeSelectedAgent === "all" ? null : agents.find((a) => a.id === claudeSelectedAgent);

  if (selectedObj && claudeSelectedAgent !== "main") {
    if (agentChip) agentChip.style.display = "inline-flex";
    if (agentChipName) agentChipName.textContent = shortAgentHandle(selectedObj.short_label || selectedObj.label || selectedObj.id);
  } else {
    if (agentChip) agentChip.style.display = "none";
  }

  const queued = Number((latestState && latestState.active_metrics && latestState.active_metrics.queued_count) || 0);
  const activeAgentStates = new Set(["generating", "thinking", "prefill", "tool_use", "queued"]);
  let stripLine = "";
  if (selectedObj && activeAgentStates.has(selectedObj.state)) {
    const tps = Number(selectedObj.live_tps || selectedObj.avg_tps || 0);
    let stTxt = String(selectedObj.status_text || agentStateMeta(selectedObj.state, selectedObj.waited_s).label || "").trim();
    if (tps > 0 && stTxt) {
      stTxt = stTxt.replace(/\s*\(\s*\d+(?:\.\d+)?\s*(?:t\/s|tok\/s)\s*\)/gi, "").trim();
    }
    stripLine = [
      shortAgentHandle(selectedObj.short_label || selectedObj.label || selectedObj.id),
      stTxt,
      tps > 0 ? `${Math.round(tps)} tok/s` : "",
    ]
      .filter(Boolean)
      .join(" · ");
  } else if (isLive || queued > 0) {
    stripLine = String(s.activity_headline || (isLive ? "Active" : "")).trim();
    if (queued > 0 && !/queued/i.test(stripLine)) {
      stripLine = stripLine ? `${stripLine} · ${queued} queued` : `${queued} queued`;
    }
  }

  if (headlineEl) headlineEl.textContent = stripLine;
  if (pill) {
    pill.hidden = !stripLine;
    pill.className = "cd-active-strip" + (isLive ? " ready" : "");
    pill.title = stripLine;
  }

  renderClaudeSessionSummary(data, latestState);
  if (latestState) {
    syncClaudeLiveChips(latestState);
    if (claudeInspectorTab === "metrics") renderInspectorMetrics(latestState);
  }
}

function extractSessionTotals(s) {
  const inTok = Number(s.total_input_tokens || 0);
  const cacheTok = Number(s.total_cache_read_tokens || 0);
  const outTok = Number(s.total_output_tokens || 0);
  const totalTok = s.total_tokens != null ? Number(s.total_tokens) : inTok + cacheTok + outTok;
  const cacheDen = inTok + cacheTok;
  const cachePct =
    s.cache_hit_pct != null ? Number(s.cache_hit_pct) : cacheDen > 0 ? Number(((cacheTok / cacheDen) * 100).toFixed(1)) : 0;
  const wallS = Number(s.elapsed_s || 0);
  const activeS = Number(s.active_work_s || 0);
  const turns = Number(s.total_turns != null ? s.total_turns : s.turns || 0);
  const agents = Number(s.subagent_count || 0);
  const tools = Number(s.total_tool_calls || 0);
  const files = Number(s.files_changed_count || 0);
  const compactions = Number(s.compaction_count != null ? s.compaction_count : s.total_compactions || 0);
  return { inTok, cacheTok, outTok, totalTok, cachePct, wallS, activeS, turns, agents, tools, files, compactions };
}

function renderClaudeSessionSummary(sessionData, stateData) {
  const bar = document.getElementById("claudeSessionSummaryBar");
  if (!bar) return;
  const s = sessionData && sessionData.available ? sessionData.session : null;
  if (!s) {
    bar.hidden = true;
    return;
  }

  bar.hidden = false;
  const st = extractSessionTotals(s);

  const totEl = document.getElementById("csTotalTokens");
  const totWrap = document.getElementById("csTotalTokensWrap");
  if (totEl) totEl.textContent = fmtCompact(st.totalTok);
  if (totWrap) {
    totWrap.title = `Input ${fmtCompact(st.inTok)} · Cached ${fmtCompact(st.cacheTok)} · Output ${fmtCompact(st.outTok)}`;
  }

  const outEl = document.getElementById("csOutTokens");
  const outWrap = document.getElementById("csOutTokensWrap");
  if (outEl) outEl.textContent = fmtCompact(st.outTok);
  if (outWrap) outWrap.title = `${st.outTok.toLocaleString()} generated output tokens`;

  const cacheEl = document.getElementById("csCacheHit");
  const cacheWrap = document.getElementById("csCacheHitWrap");
  if (cacheEl) cacheEl.textContent = `${st.cachePct.toFixed(1)}%`;
  if (cacheWrap) cacheWrap.title = `Prompt cache reuse: ${fmtCompact(st.cacheTok)} cached of ${fmtCompact(st.inTok + st.cacheTok)} prompt tokens`;

  const timeEl = document.getElementById("csTimeSpent");
  const timeWrap = document.getElementById("csTimeSpentWrap");
  const dispS = st.wallS > 0 ? st.wallS : st.activeS;
  if (timeEl) timeEl.textContent = fmtDuration(dispS);
  if (timeWrap) timeWrap.title = `Wall time ${fmtDuration(st.wallS)} · Active work ${fmtDuration(st.activeS)}`;

  const actEl = document.getElementById("csActivity");
  const actWrap = document.getElementById("csActivityWrap");
  const actBits = [
    st.agents > 0 ? `${st.agents} agent${st.agents === 1 ? "" : "s"}` : "",
    st.turns > 0 ? `${st.turns.toLocaleString()} turn${st.turns === 1 ? "" : "s"}` : "",
    st.files > 0 ? `${st.files} file${st.files === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  if (actEl) actEl.textContent = actBits.join(" · ");
  if (actWrap) {
    actWrap.hidden = !actBits.length;
    const extra = [
      st.tools > 0 ? `${st.tools.toLocaleString()} tool calls` : "",
      st.compactions > 0 ? `${st.compactions} compactions` : "",
    ].filter(Boolean);
    actWrap.title = [...actBits, ...extra].join(" · ");
  }

  const pWrap = document.getElementById("csPowerWrap");
  const pVal = document.getElementById("csPowerVal");
  const e = (stateData && (stateData.energy || (stateData.api_metrics && stateData.api_metrics.energy))) || null;
  const isCurrentLive =
    resolveSessionDotStatus(s) === "running" ||
    Boolean(stateData && stateData.claude_summary && stateData.claude_summary.session_id === s.session_id && stateData.claude_summary.is_active);
  if (pWrap && pVal) {
    if (e && e.has_power_data && Number(e.est_wall_kwh || 0) > 0 && isCurrentLive) {
      const cur = e.currency || "$";
      pWrap.hidden = false;
      pVal.textContent = `~${fmtEnergyCost(e.est_cost, cur)} · ${fmtEnergyKwh(e.est_wall_kwh)}`;
      pWrap.title = `Live run est. wall power: GPU ${Math.round(Number(e.gpu_w || 0))}W (~${Math.round(Number(e.est_wall_w || 0))}W wall) · ${fmtEnergyCost(e.cost_per_million_tokens, cur)}/1M tok`;
    } else {
      pWrap.hidden = true;
      pVal.textContent = "";
    }
  }
}

function copySessionSummary() {
  const s = claudeLastData && claudeLastData.available ? claudeLastData.session : null;
  if (!s) {
    showToast("No session selected");
    return;
  }
  const proj = resolveProjectName(s);
  const title = cleanSessionTitle(s.title, proj);
  const st = extractSessionTotals(s);
  const lines = [
    `**Agent Session Summary — ${proj} / ${title}**`,
    ``,
    `- **Tokens:** ${fmtCompact(st.totalTok)} total (${fmtCompact(st.inTok)} input · ${fmtCompact(st.cacheTok)} cached · ${fmtCompact(st.outTok)} output · ${st.cachePct.toFixed(1)}% cache hit)`,
    `- **Time Spent:** ${fmtDuration(st.wallS)} wall · ${fmtDuration(st.activeS)} active work`,
    `- **Activity:** ${st.agents} subagents · ${st.turns.toLocaleString()} turns · ${st.tools.toLocaleString()} tool calls · ${st.files} files changed · ${st.compactions} compactions`,
  ];
  const e = (latestState && (latestState.energy || (latestState.api_metrics && latestState.api_metrics.energy))) || null;
  if (e && e.has_power_data && Number(e.est_wall_kwh || 0) > 0) {
    const cur = e.currency || "$";
    const perM =
      Number(e.total_tokens_counted || 0) > 0 && Number(e.cost_per_million_tokens || 0) > 0
        ? ` · ${fmtEnergyCost(e.cost_per_million_tokens, cur)}/1M tok`
        : "";
    lines.push(
      `- **Est. Energy (live run):** ${Number(e.est_wall_kwh).toFixed(3)} kWh (~${fmtEnergyCost(e.est_cost, cur)} @ ${cur}${Number(e.rate_per_kwh ?? 0.15).toFixed(2)}/kWh${perM})`
    );
  }
  copyText(lines.join("\n"), "Session summary copied");
}

function renderClaudeAgentRail(data) {
  const rail = document.getElementById("claudeAgentRail");
  const countEl = document.getElementById("railAgentsCount");
  if (!rail) return;
  if (!data || !data.available) {
    claudeLastRailSig = "";
    rail.innerHTML = "";
    if (countEl) countEl.textContent = "0";
    return;
  }
  const agents = Array.isArray(data.agents) ? data.agents : [];
  if (countEl) countEl.textContent = String(agents.length);
  const railSig = JSON.stringify([
    claudeSelectedSessionId,
    claudeSelectedAgent,
    data.total_items || 0,
    agents.map((a) => [a.id, a.state, a.status_text, Math.round(Number(a.live_tps || a.avg_tps || 0)), a.tool_calls || 0, a.short_label]),
  ]);
  if (railSig === claudeLastRailSig) return;
  claudeLastRailSig = railSig;

  const prevScroll = rail.scrollTop;
  const activeStates = new Set(["generating", "thinking", "prefill", "tool_use", "queued"]);
  const runningAgents = agents
    .filter((a) => activeStates.has(a.state))
    .sort((a, b) => agentSortRank(a) - agentSortRank(b) || Number(b.updated_at || 0) - Number(a.updated_at || 0));
  const completedAgents = agents
    .filter((a) => !activeStates.has(a.state))
    .sort((a, b) => {
      const aMain = a.id === "main" || a.role === "main" ? 0 : 1;
      const bMain = b.id === "main" || b.role === "main" ? 0 : 1;
      if (aMain !== bMain) return aMain - bMain;
      return Number(b.updated_at || 0) - Number(a.updated_at || 0);
    });

  const parts = [];
  const allActive = claudeSelectedAgent === "all";
  parts.push(`<button type="button" class="rail-agent-row is-compact${allActive ? " active" : ""}" role="option" aria-selected="${allActive ? "true" : "false"}" data-agent-filter="all">
    <svg class="ic-xs" style="color:var(--muted);" aria-hidden="true"><use href="#ic-layers"/></svg>
    <span class="rail-agent-name">All Activity</span>
    <span class="rail-agent-meta">${runningAgents.length > 0 ? `${runningAgents.length} live` : `${agents.length}`}</span>
  </button>`);

  if (runningAgents.length > 0) {
    parts.push(`<div class="rail-group-label">Running (${runningAgents.length})</div>`);
    runningAgents.forEach((a) => {
      const isActive = claudeSelectedAgent === a.id;
      const isLiveState = a.state !== "queued";
      const liveSpeed = a.speed_source === "live" && Number(a.live_tps || 0) > 0;
      const tps = liveSpeed ? Number(a.live_tps) : Number(a.avg_tps || 0);
      const tpsHtml = tps > 0 ? `<span class="rail-agent-tps${liveSpeed ? " is-live" : ""}">${Math.round(tps)} t/s</span>` : "";
      const statusText = a.status_text || agentStateMeta(a.state, a.waited_s).label;
      parts.push(`<button type="button" class="rail-agent-row${isActive ? " active" : ""}" role="option" aria-selected="${isActive ? "true" : "false"}" data-agent-filter="${escapeHtml(a.id)}" title="${escapeHtml(`${a.label || a.id} — ${statusText}`)}">
        <span class="af-dot ${escapeHtml(a.state || "generating")}${isLiveState ? " pulse-dot is-live" : ""}"></span>
        <div class="rail-agent-copy">
          <div class="rail-agent-top">
            <span class="rail-agent-name">${escapeHtml(a.short_label || a.label || a.id)}</span>
            ${tpsHtml}
          </div>
          <div class="rail-agent-sub">
            <span class="rail-agent-status">${escapeHtml(statusText)}</span>
          </div>
        </div>
      </button>`);
    });
  }

  if (completedAgents.length > 0) {
    parts.push(`<div class="rail-group-label">Completed (${completedAgents.length})</div>`);
    completedAgents.forEach((a) => {
      const isActive = claudeSelectedAgent === a.id;
      const tps = Number(a.live_tps || a.avg_tps || 0);
      const tools = Number(a.tool_calls || 0);
      const metaBits = [];
      if (tools > 0) metaBits.push(`${tools}t`);
      if (tps > 0) metaBits.push(`${Math.round(tps)} t/s`);
      const metaTxt = metaBits.join(" · ");
      const dotCls = a.id === "main" || a.role === "main" ? "thinking" : a.state === "done" ? "done" : "idle";
      parts.push(`<button type="button" class="rail-agent-row is-compact${isActive ? " active" : ""}" role="option" aria-selected="${isActive ? "true" : "false"}" data-agent-filter="${escapeHtml(a.id)}" title="${escapeHtml(`${a.label || a.id}${metaTxt ? " · " + metaTxt : ""}`)}">
        <span class="af-dot ${dotCls}" aria-hidden="true"></span>
        <span class="rail-agent-name">${escapeHtml(a.short_label || a.label || a.id)}</span>
        ${metaTxt ? `<span class="rail-agent-meta">${escapeHtml(metaTxt)}</span>` : ""}
      </button>`);
    });
  }

  rail.innerHTML = parts.join("");
  rail.scrollTop = prevScroll;
}

function renderClaudeEmpty(title, sub, showReset) {
  const stream = document.getElementById("claudeStream");
  const empty = document.getElementById("claudeEmptyState");
  const skel = document.getElementById("claudeLoadingSkeleton");
  if (skel) skel.style.display = "none";
  claudeNodeMap.clear();
  _pruneMdCodeStoreByPrefix(true);
  if (stream) stream.replaceChildren();
  if (!empty) return;
  empty.style.display = "block";

  if (showReset) {
    empty.innerHTML = `
      <div class="welcome-hero-row">
        <svg class="welcome-spark" aria-hidden="true"><use href="#ic-search"/></svg>
        <h3>${escapeHtml(title)}</h3>
      </div>
      <p>${escapeHtml(sub || "Try clearing your search query or switching back to All Activity.")}</p>
      <div class="welcome-chips">
        <button type="button" class="welcome-chip-btn" onclick="resetClaudeFilters()">Reset filters</button>
      </div>
    `;
    return;
  }

  empty.innerHTML = `
    <div class="welcome-hero-row">
      <svg class="welcome-spark" aria-hidden="true"><use href="#ic-kuroishi"/></svg>
      <h3>${escapeHtml(title || "Ready for Agent Sessions")}</h3>
    </div>
    <p>${escapeHtml(sub || "Read-only monitor for local coding-agent & Claude Code transcripts — watch live reasoning, tasks, plan updates, file diffs, and inline images here.")}</p>
    <div class="welcome-chips">
      <button type="button" class="welcome-chip-btn" onclick="switchView('api')">${svgIcon("ic-activity", "ic-xs")} API &amp; Traffic</button>
      <button type="button" class="welcome-chip-btn" onclick="switchView('hub')">${svgIcon("ic-download", "ic-xs")} Model Hub</button>
      <button type="button" class="welcome-chip-btn" onclick="copyUltracodeQuickCmd()">${svgIcon("ic-copy", "ic-xs")} Copy Ultracode CLI</button>
    </div>
  `;
}

/* ==================== XSS-SAFE LIGHTWEIGHT MARKDOWN ==================== */
function formatInlineMarkdown(escapedLine) {
  // Input MUST already be HTML-escaped via escapeHtml()!
  const inlineCodes = [];
  let s = escapedLine.replace(/`([^`\n]+)`/g, (_, code) => {
    const idx = inlineCodes.length;
    inlineCodes.push(`<code class="md-inline-code">${code}</code>`);
    return `\u0001IC_${idx}\u0001`;
  });
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s.,;:!?)]|$)/g, "$1<em>$2</em>");
  s = s.replace(/\u0001IC_(\d+)\u0001/g, (_, i) => inlineCodes[Number(i)] || "");
  return s;
}

function renderSafeMarkdown(rawText, itemKey) {
  if (!rawText) return "";
  const text = String(rawText).replace(/\r\n?/g, "\n");
  const prefix = String(itemKey || "md");
  const blocks = [];

  const pushCodeBlock = (lang, code) => {
    const cleanCode = code.replace(/\n$/, "");
    const blockIdx = blocks.length;
    const storeKey = `${prefix}:${blockIdx}`;
    mdCodeStore.set(storeKey, cleanCode);
    const langLabel = lang ? escapeHtml(lang) : "code";
    blocks.push(
      `<div class="md-code-block"><div class="md-code-head"><span class="md-code-lang">${langLabel}</span><button type="button" class="md-code-copy" data-code-key="${escapeHtml(storeKey)}">${svgIcon("ic-copy", "ic-xs")} Copy</button></div><pre class="md-code-pre"><code>${escapeHtml(cleanCode)}</code></pre></div>`
    );
    return `\n\u0000CB_${blockIdx}\u0000\n`;
  };

  // Extract fenced code blocks before inline processing; store raw text for safe Copy
  let withPlaceholders = text.replace(/```([a-zA-Z0-9_+#.-]*)[ \t]*\n([\s\S]*?)```/g, (_, lang, code) => pushCodeBlock(lang, code));
  // Handle an unclosed trailing code fence cleanly while Claude is actively streaming
  withPlaceholders = withPlaceholders.replace(/```([a-zA-Z0-9_+#.-]*)[ \t]*\n([\s\S]+)$/, (_, lang, code) => pushCodeBlock(lang, code));

  // Escape ALL remaining raw text first -> guaranteed zero raw HTML / script execution
  const escaped = escapeHtml(withPlaceholders);
  const lines = escaped.split("\n");
  const out = [];
  let inUl = false;
  let inOl = false;
  let para = [];

  const flushPara = () => {
    if (para.length) {
      out.push(`<p>${para.join("<br>")}</p>`);
      para = [];
    }
  };
  const closeLists = () => {
    if (inUl) { out.push("</ul>"); inUl = false; }
    if (inOl) { out.push("</ol>"); inOl = false; }
  };

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i];
    const trimmed = rawLine.trim();

    const cbMatch = trimmed.match(/^\u0000CB_(\d+)\u0000$/);
    if (cbMatch) {
      flushPara();
      closeLists();
      out.push(blocks[Number(cbMatch[1])] || "");
      continue;
    }

    if (!trimmed) {
      flushPara();
      closeLists();
      continue;
    }

    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      flushPara();
      closeLists();
      out.push("<hr>");
      continue;
    }

    const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (hMatch) {
      flushPara();
      closeLists();
      const lvl = Math.min(4, Math.max(2, hMatch[1].length + 1));
      out.push(`<h${lvl}>${formatInlineMarkdown(hMatch[2])}</h${lvl}>`);
      continue;
    }

    if (trimmed.startsWith("&gt; ")) {
      flushPara();
      closeLists();
      out.push(`<blockquote>${formatInlineMarkdown(trimmed.slice(5))}</blockquote>`);
      continue;
    }

    const ulMatch = rawLine.match(/^\s*[-*]\s+(.+)$/);
    if (ulMatch) {
      flushPara();
      if (inOl) { out.push("</ol>"); inOl = false; }
      if (!inUl) { out.push("<ul>"); inUl = true; }
      out.push(`<li>${formatInlineMarkdown(ulMatch[1])}</li>`);
      continue;
    }

    const olMatch = rawLine.match(/^\s*\d+\.\s+(.+)$/);
    if (olMatch) {
      flushPara();
      if (inUl) { out.push("</ul>"); inUl = false; }
      if (!inOl) { out.push("<ol>"); inOl = true; }
      out.push(`<li>${formatInlineMarkdown(olMatch[1])}</li>`);
      continue;
    }

    closeLists();
    para.push(formatInlineMarkdown(rawLine));
  }

  flushPara();
  closeLists();
  return out.join("");
}

function toolCategoryMeta(tl) {
  const cat = String(tl.category || "").toLowerCase();
  const verb = String(tl.verb || "").toLowerCase();
  const name = String(tl.name || "").toLowerCase();
  if (cat === "image" || (Array.isArray(tl.images) && tl.images.length > 0)) {
    return { catCls: "cat-image", iconId: "ic-image" };
  }
  if (cat === "edit" || name.includes("edit") || name.includes("write")) {
    return { catCls: "cat-edit", iconId: verb.includes("creat") || name === "write" ? "ic-file-plus" : "ic-edit" };
  }
  if (cat === "file" || name.includes("read")) {
    return { catCls: "cat-file", iconId: "ic-file" };
  }
  if (cat === "shell" || name.includes("bash") || name.includes("powershell")) {
    return { catCls: "cat-shell", iconId: "ic-terminal" };
  }
  if (cat === "search" || name.includes("grep") || name.includes("glob")) {
    return { catCls: "cat-search", iconId: "ic-search" };
  }
  if (cat === "agent" || name.includes("workflow") || name.includes("agent") || name.includes("task")) {
    return { catCls: "cat-agent", iconId: "ic-git-branch" };
  }
  return { catCls: "cat-other", iconId: "ic-wrench" };
}

function isSafeImageUrl(url) {
  return typeof url === "string" && /^\/api\/claude\/image\?id=[0-9a-f]{16}$/.test(url);
}

function renderImageCards(images, sourceLabel, extraCls) {
  if (!Array.isArray(images) || images.length === 0) return "";
  const cards = images
    .filter((im) => im && isSafeImageUrl(im.url))
    .map((im) => {
      const fname = im.filename || im.alt || "image";
      const dim = im.width && im.height ? `${im.width}×${im.height}` : (im.media_type || "").replace("image/", "").toUpperCase();
      const meta = [sourceLabel, im.media_type, dim].filter(Boolean).join(" · ");
      return `<button type="button" class="chat-image-btn" data-lightbox-src="${escapeHtml(im.url)}" data-lightbox-title="${escapeHtml(fname)}" data-lightbox-meta="${escapeHtml(meta)}" title="Open full-size preview: ${escapeHtml(fname)}">
        <span class="chat-image-thumb-wrap">
          <img class="chat-image-thumb" src="${escapeHtml(im.url)}" alt="${escapeHtml(im.alt || fname)}" loading="lazy" decoding="async" />
          <span class="chat-image-zoom" aria-hidden="true">${svgIcon("ic-zoom", "ic-sm")}</span>
        </span>
        <span class="chat-image-cap">
          <span class="chat-image-name">${escapeHtml(fname)}</span>
          ${dim ? `<span class="chat-image-dim">${escapeHtml(dim)}</span>` : ""}
        </span>
      </button>`;
    });
  if (!cards.length) return "";
  return `<div class="chat-image-grid${extraCls ? " " + extraCls : ""}">${cards.join("")}</div>`;
}

function openImageLightbox(src, title, meta) {
  if (!isSafeImageUrl(src)) return;
  const dlg = document.getElementById("imageLightbox");
  const img = document.getElementById("lightboxImg");
  const titleEl = document.getElementById("lightboxTitle");
  const metaEl = document.getElementById("lightboxMeta");
  if (!dlg || !img) return;
  titleEl.textContent = title || "Image Preview";
  metaEl.textContent = meta || "";
  img.src = src;
  img.alt = title || "Image Preview";
  if (!dlg.open) dlg.showModal();
}

function formatToolPreview(raw) {
  if (!raw) return "";
  const s = String(raw).trim();
  if ((s.startsWith("{") && s.endsWith("}")) || (s.startsWith("[") && s.endsWith("]"))) {
    try {
      const parsed = JSON.parse(s);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        const entries = Object.entries(parsed);
        if (entries.length > 0 && entries.length <= 10) {
          return entries
            .map(([k, v]) => {
              const valStr = typeof v === "string" ? v : JSON.stringify(v);
              return `${k}: ${valStr}`;
            })
            .join("\n");
        }
      }
      return JSON.stringify(parsed, null, 2);
    } catch (_) {}
  }
  return s;
}

function parseTaskNotification(raw) {
  const s = String(raw || "").trim();
  if (!s.startsWith("<task-notification>")) return null;
  const statusM = s.match(/<status>([\s\S]*?)<\/status>/i);
  const sumM = s.match(/<summary>([\s\S]*?)<\/summary>/i);
  const resM = s.match(/<result>([\s\S]*?)<\/result>/i);
  return {
    status: statusM ? statusM[1].trim() : "update",
    summary: sumM ? sumM[1].trim() : "Background task update",
    detail: resM ? resM[1].trim() : s.replace(/<\/?task-notification>/gi, "").trim(),
  };
}

function matchesClaudeSearch(item, q) {
  if (!q) return true;
  const hay = [
    item.agent_label,
    item.text,
    item.thinking,
    item.step_summary,
    item.running_tool_label,
    item.name,
    item.description,
    ...(Array.isArray(item.images) ? item.images.map((im) => im.filename || "") : []),
    ...(Array.isArray(item.tools)
      ? item.tools.map((t) => `${t.verb || ""} ${t.name || ""} ${t.filename || ""} ${t.target || ""} ${t.headline || ""} ${t.summary || ""} ${t.input_preview || ""} ${t.result_preview || ""}`)
      : []),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return hay.includes(q);
}

function computeClaudeItemSig(item, showAgentTag) {
  return JSON.stringify([
    item.kind,
    showAgentTag ? item.agent_label || "" : "",
    item.ts || "",
    (item.text || "").length,
    (item.thinking || "").length,
    Boolean(item.is_streaming),
    Number(item.tps || 0),
    item.stop_reason || "",
    item.step_summary || "",
    Boolean(item.has_running_tool),
    item.running_tool_label || "",
    item.duration_s ?? null,
    Array.isArray(item.images) ? item.images.map((im) => im.id) : null,
    Array.isArray(item.tools)
      ? item.tools.map((tl) => [
          tl.id,
          tl.status,
          Boolean(tl.is_error),
          tl.added_lines ?? null,
          tl.removed_lines ?? null,
          (tl.result_preview || "").length,
          Array.isArray(tl.images) ? tl.images.map((im) => im.id) : null,
        ])
      : null,
    Array.isArray(item.agents) ? item.agents.map((ag) => [ag.id, ag.state]) : null,
  ]);
}

function buildClaudeItemSpec(item, itemKey, agentMap, showAgentTag) {
  const tsStr = fmtShortTime(item.ts);

  if (item.kind === "user") {
    const raw = String(item.text || "");
    const notif = parseTaskNotification(raw);
    if (notif) {
      const dKey = `tn:${itemKey}`;
      const isOpen = openClaudeDetails.has(dKey);
      const stLow = notif.status.toLowerCase();
      const stCls = stLow.includes("comp") || stLow.includes("done") ? "completed" : stLow.includes("fail") || stLow.includes("err") ? "failed" : "";
      return {
        tag: "div",
        cls: "chat-notif-outer",
        html: `<details class="chat-task-notif" data-dkey="${escapeHtml(dKey)}"${isOpen ? " open" : ""}>
          <summary>
            <span class="task-notif-badge ${stCls}">${escapeHtml(notif.status)}</span>
            <span class="task-notif-summary" title="${escapeHtml(notif.summary)}">${escapeHtml(notif.summary)}</span>
            ${tsStr ? `<span class="cd-turn-footer" style="margin-top:0;">${escapeHtml(tsStr)}</span>` : ""}
          </summary>
          <div class="task-notif-body">${escapeHtml(notif.detail)}</div>
        </details>`,
      };
    }

    const lines = raw.split("\n");
    const isHuge = raw.length > 520 || lines.length > 9 || item.truncated;
    const dKey = `u:${itemKey}`;
    const isOpen = openClaudeDetails.has(dKey);
    let bodyHtml = "";
    if (raw) {
      if (isHuge) {
        const preview = lines.slice(0, 4).join("\n").slice(0, 360);
        const charCount = Number(item.char_count || raw.length);
        bodyHtml = `${escapeHtml(preview)}...
          <details class="chat-user-collapse" data-dkey="${escapeHtml(dKey)}"${isOpen ? " open" : ""}>
            <summary>Show full prompt (${charCount.toLocaleString()} chars)</summary>
            <div class="chat-user-full">${escapeHtml(raw)}</div>
          </details>`;
      } else {
        bodyHtml = escapeHtml(raw);
      }
    }
    const imgsHtml = renderImageCards(item.images, "Attached by user");
    return {
      tag: "article",
      cls: "chat-user-wrap",
      html: `<div class="chat-user-meta">
          ${showAgentTag && item.agent_id && item.agent_id !== "main" ? `<span>to ${escapeHtml(item.agent_label)}</span>·` : ""}
          ${tsStr ? `<span>${escapeHtml(tsStr)}</span>` : ""}
        </div>
        <div class="chat-user-bubble">${bodyHtml}${imgsHtml}</div>`,
    };
  }

  if (item.kind === "compaction") {
    const preVal = Number(item.pre_tokens || 0);
    const postVal = Number(item.post_tokens || 0);
    const pre = fmtCompact(preVal);
    const post = fmtCompact(postVal);
    const saved = preVal > postVal ? ` (−${fmtCompact(preVal - postVal)})` : "";
    const tipParts = [
      item.duration_ms > 0 ? `${(item.duration_ms / 1000).toFixed(1)}s` : "",
      item.trigger ? `trigger: ${item.trigger}` : "",
      item.dropped_tokens > 0 ? `cumulative dropped: ${fmtCompact(item.dropped_tokens)} tokens` : "",
    ].filter(Boolean);
    return {
      tag: "div",
      cls: "chat-compaction",
      role: "separator",
      html: `<span class="compaction-pill" title="${escapeHtml(tipParts.join(" · "))}">Context compacted · ${escapeHtml(pre)} → ${escapeHtml(post)}${escapeHtml(saved)}</span>`,
    };
  }

  if (item.kind === "workflow") {
    const wfAgents = Array.isArray(item.agents) ? item.agents : [];
    const chipsHtml = wfAgents
      .map((wa) => {
        const isLive = wa.state === "generating" || wa.state === "thinking" || wa.state === "prefill" || wa.state === "tool_use";
        return `<button type="button" class="wf-agent-chip" data-agent-filter="${escapeHtml(wa.id)}">
          <span class="af-dot ${escapeHtml(wa.state || "idle")}${isLive ? " pulse-dot is-live" : ""}"></span>
          ${escapeHtml(wa.label || wa.id)}
        </button>`;
      })
      .join("");
    return {
      tag: "div",
      cls: "chat-workflow-banner",
      html: `<div class="wf-head">
          <div class="wf-title-row">
            <span class="wf-badge">${svgIcon("ic-git-branch", "ic-xs")} Workflow</span>
            <span class="wf-name">${escapeHtml(item.name || item.workflow_id || "Multi-Agent Run")}</span>
          </div>
          ${tsStr ? `<span class="cd-turn-footer" style="margin-top:0;">${escapeHtml(tsStr)}</span>` : ""}
        </div>
        ${item.description ? `<div class="wf-desc">${escapeHtml(item.description)}</div>` : ""}
        ${chipsHtml ? `<div class="wf-chips">${chipsHtml}</div>` : ""}`,
    };
  }

  // Default: kind === "assistant" — Bare-canvas agent session turn!
  const agentObj = agentMap.get(item.agent_id || "main") || {
    id: item.agent_id || "main",
    label: item.agent_label || "Main",
    short_label: item.agent_label || "Main",
    role: !item.agent_id || item.agent_id === "main" ? "main" : "subagent",
  };
  const isSubagent = Boolean(item.agent_id && item.agent_id !== "main");
  const whoLabel = agentObj.short_label || item.agent_label || (isSubagent ? item.agent_id : "Claude");
  const hasProse = Boolean(item.text && String(item.text).trim());

  let thinkHtml = "";
  const hasThinking = Boolean(item.thinking && String(item.thinking).trim());
  const activelyThinking = Boolean(item.is_streaming && !hasProse && !(item.tools && item.tools.length));
  const thinkKey = `th:${itemKey}`;
  const thinkOpen = openClaudeDetails.has(thinkKey);
  let thoughtShortLabel = "";
  if (hasThinking || activelyThinking) {
    const estTok = Number(item.thinking_tokens_est || Math.round((item.thinking || "").length / 4));
    const durSec = item.thinking_ms > 0 ? `${(item.thinking_ms / 1000).toFixed(1)}s` : "";
    thoughtShortLabel = activelyThinking
      ? "Thinking…"
      : durSec
      ? `Thought ${durSec}`
      : `Thought ~${fmtCompact(estTok)}`;
    const sumLabel = activelyThinking
      ? "Thinking..."
      : !hasProse && durSec
      ? `Thought ${durSec}`
      : `Thought${durSec ? " for " + durSec : ""} · ~${estTok.toLocaleString()} tok`;
    thinkHtml = `<details class="cd-step-disclosure" data-dkey="${escapeHtml(thinkKey)}"${thinkOpen ? " open" : ""}>
      <summary class="cd-step-summary is-thought${activelyThinking ? " is-running" : ""}">
        ${activelyThinking ? `<span class="cd-running-word">Thinking</span>` : `<span class="cd-step-label">${escapeHtml(sumLabel)}</span>`}
        ${svgIcon("ic-chevron-right", "cd-step-chev")}
      </summary>
      <div class="thinking-content">${escapeHtml(item.thinking || "Reasoning in progress...")}</div>
    </details>`;
  }

  const proseHtml = hasProse
    ? `<div class="chat-prose">${renderSafeMarkdown(item.text, itemKey)}</div>`
    : "";

  let toolsHtml = "";
  let toolStepKey = "";
  let toolStepOpen = false;
  let toolIsRun = false;
  let toolSummaryInner = "";
  let toolStepsJoin = "";
  const hasTools = Array.isArray(item.tools) && item.tools.length > 0;
  const inlineImages = [];
  if (Array.isArray(item.images)) {
    item.images.forEach((im) => inlineImages.push(im));
  }

  if (hasTools) {
    let totalAdd = 0;
    let totalDel = 0;
    const steps = item.tools.map((tl, ti) => {
      if (Array.isArray(tl.images)) {
        tl.images.forEach((im) => inlineImages.push(im));
      }
      const dKey = `tl:${itemKey}:${tl.id || ti}`;
      const isOpen = openClaudeDetails.has(dKey);
      const cm = toolCategoryMeta(tl);
      const status = tl.is_error || tl.status === "error" ? "error" : tl.status === "running" ? "running" : "ok";
      const verb = tl.verb || tl.name || "Tool";
      const targetLine = tl.filename || tl.target || tl.headline || tl.summary || "";
      const addN = tl.added_lines != null ? Number(tl.added_lines) : 0;
      const delN = tl.removed_lines != null ? Number(tl.removed_lines) : 0;
      if (addN > 0) totalAdd += addN;
      if (delN > 0) totalDel += delN;
      const diffHtml =
        addN > 0 || delN > 0
          ? `<span class="diff-pills">${addN > 0 ? `<span class="diff-add">+${addN}</span>` : ""}${delN > 0 ? `<span class="diff-del">-${delN}</span>` : ""}</span>`
          : "";
      const statusIc =
        status === "error"
          ? `<span class="tool-status-ic error" title="Error">${svgIcon("ic-alert", "ic-xs")}</span>`
          : status === "running"
          ? `<span class="tool-status-ic running" title="Running"><span class="tool-spinner" aria-hidden="true"></span></span>`
          : `<span class="tool-status-ic ok" title="Completed">${svgIcon("ic-check", "ic-xs")}</span>`;

      const inputFmt = formatToolPreview(tl.input_preview);
      const resFmt = formatToolPreview(tl.result_preview);
      const hasBody = Boolean(inputFmt || resFmt);
      const inputSec = inputFmt
        ? `<div><div class="tool-sec-label">Input</div><pre class="tool-pre">${escapeHtml(inputFmt)}</pre></div>`
        : "";
      const resSec = resFmt
        ? `<div><div class="tool-sec-label">${status === "error" ? "Error Output" : "Result"}</div><pre class="tool-pre${status === "error" ? " is-err" : ""}">${escapeHtml(resFmt)}</pre></div>`
        : "";

      return `<details class="tool-card${status === "error" ? " is-error" : ""}" data-dkey="${escapeHtml(dKey)}"${isOpen ? " open" : ""}>
        <summary>
          <span class="tool-cat-ic ${cm.catCls}" aria-hidden="true">${svgIcon(cm.iconId, "ic-xs")}</span>
          <span class="tool-verb">${escapeHtml(verb)}</span>
          <span class="tool-target" title="${escapeHtml(tl.headline || tl.target || targetLine)}">${escapeHtml(targetLine)}</span>
          ${diffHtml}
          ${statusIc}
        </summary>
        ${hasBody ? `<div class="tool-body">${inputSec}${resSec}</div>` : `<div class="tool-body"><span class="m-sub">No additional details captured.</span></div>`}
      </details>`;
    });

    toolStepKey = `st:${itemKey}`;
    toolStepOpen = openClaudeDetails.has(toolStepKey);
    toolIsRun = Boolean(item.has_running_tool || item.tools.some((tl) => tl.status === "running"));
    const sumText = cleanStepSummaryText(item.step_summary || deriveClientStepSummary(item.tools));
    const runLabel = cleanStepSummaryText(item.running_tool_label || sumText);
    const sumDiff =
      totalAdd > 0 || totalDel > 0
        ? `<span class="diff-pills">${totalAdd > 0 ? `<span class="diff-add">+${totalAdd}</span>` : ""}${totalDel > 0 ? `<span class="diff-del">-${totalDel}</span>` : ""}</span>`
        : "";
    toolSummaryInner = toolIsRun
      ? `<span class="cd-running-word">Running</span> <span class="cd-step-label">${escapeHtml(runLabel)}</span>${sumDiff}${svgIcon("ic-chevron-right", "cd-step-chev")}`
      : `<span class="cd-step-label">${escapeHtml(sumText)}</span>${sumDiff}${svgIcon("ic-chevron-right", "cd-step-chev")}`;
    toolStepsJoin = steps.join("");

    toolsHtml = `<details class="cd-step-disclosure" data-dkey="${escapeHtml(toolStepKey)}"${toolStepOpen ? " open" : ""}>
      <summary class="cd-step-summary${toolIsRun ? " is-running" : ""}">${toolSummaryInner}</summary>
      <div class="cd-step-expanded">${toolStepsJoin}</div>
    </details>`;
  }

  const inlineImgsHtml = renderImageCards(inlineImages, whoLabel);

  const footerBits = [];
  if (item.duration_s != null && Number(item.duration_s) > 0) {
    footerBits.push(fmtDuration(item.duration_s));
  }
  const u = item.usage || {};
  if (u.output_tokens > 0) footerBits.push(`${fmtCompact(u.output_tokens)} tok`);
  if (item.tps && Number(item.tps) > 0) footerBits.push(`${Number(item.tps).toFixed(0)} t/s`);
  if (u.cache_read_tokens > 0 && u.input_tokens + u.cache_read_tokens > 0) {
    const pct = Math.round((u.cache_read_tokens / (u.input_tokens + u.cache_read_tokens)) * 100);
    if (pct > 0) footerBits.push(`${pct}% cached`);
  }

  // Crisp 1-line horizontally aligned timeline row for tool-only / thought-only steps (zero telemetry noise!)
  if (!hasProse && (hasTools || hasThinking || activelyThinking)) {
    const pillLabel = !isSubagent && whoLabel === "Claude" ? "Main" : shortAgentHandle(whoLabel);
    const pillTone = avatarToneClass(agentObj.avatar_tone, !isSubagent);
    const rowTs = fmtShortHM(item.ts);
    const metaLine = [tsStr, ...footerBits].filter(Boolean).join(" · ");
    const rowTitle = [agentObj.label || whoLabel, metaLine].filter(Boolean).join(" · ");
    const expandedMetaHtml = footerBits.length
      ? `<div class="cd-expanded-meta">${escapeHtml(footerBits.join(" · "))}</div>`
      : "";

    let actionHtml = "";
    let rightThoughtHtml = "";
    if (hasTools) {
      actionHtml = `<details class="cd-step-disclosure cd-row-action" data-dkey="${escapeHtml(toolStepKey)}"${toolStepOpen ? " open" : ""}>
        <summary class="cd-step-summary${toolIsRun ? " is-running" : ""}">${toolSummaryInner}</summary>
        <div class="cd-step-expanded">${toolStepsJoin}${expandedMetaHtml}</div>
      </details>`;
      if (hasThinking || activelyThinking) {
        rightThoughtHtml = `<details class="cd-step-disclosure cd-row-thought" data-dkey="${escapeHtml(thinkKey)}"${thinkOpen ? " open" : ""}>
          <summary class="cd-thought-chip${activelyThinking ? " is-running" : ""}">${escapeHtml(thoughtShortLabel)}</summary>
          <div class="thinking-content">${escapeHtml(item.thinking || "Reasoning in progress...")}</div>
        </details>`;
      }
    } else {
      actionHtml = `<details class="cd-step-disclosure cd-row-action" data-dkey="${escapeHtml(thinkKey)}"${thinkOpen ? " open" : ""}>
        <summary class="cd-step-summary is-thought${activelyThinking ? " is-running" : ""}">
          ${activelyThinking ? `<span class="cd-running-word">Thinking</span>` : `<span class="cd-step-label">${escapeHtml(thoughtShortLabel)}</span>`}
          ${svgIcon("ic-chevron-right", "cd-step-chev")}
        </summary>
        <div class="thinking-content">${escapeHtml(item.thinking || "Reasoning in progress...")}${expandedMetaHtml}</div>
      </details>`;
    }

    return {
      tag: "article",
      cls: "cd-asst-turn is-compact cd-tool-row",
      title: rowTitle,
      html: `<span class="cd-agent-pill ${pillTone}" title="${escapeHtml(agentObj.label || whoLabel)}">${escapeHtml(pillLabel)}</span>${actionHtml}${rightThoughtHtml}${rowTs ? `<span class="cd-row-ts" title="${escapeHtml(metaLine)}">${escapeHtml(rowTs)}</span>` : ""}${inlineImgsHtml}`,
    };
  }

  const eyebrowHtml =
    showAgentTag && isSubagent
      ? `<div class="cd-subagent-eyebrow" title="${escapeHtml(agentObj.label || whoLabel)}">
          <span class="cd-subagent-dot" aria-hidden="true"></span>
          <span>${escapeHtml(whoLabel)}</span>
          ${tsStr ? `<span class="cd-turn-footer" style="margin-top:0;">· ${escapeHtml(tsStr)}</span>` : ""}
        </div>`
      : "";
  const footerHtml = footerBits.length ? `<div class="cd-turn-footer">${escapeHtml(footerBits.join(" · "))}</div>` : "";

  return {
    tag: "article",
    cls: "cd-asst-turn",
    html: `${eyebrowHtml}${thinkHtml}${proseHtml}${toolsHtml}${inlineImgsHtml}${footerHtml}`,
  };
}

function patchNodePreservingImages(el, newHtml) {
  // Reuse already-decoded <img> elements by src so image thumbnails NEVER flicker during live turn streaming
  const existingImgs = new Map();
  el.querySelectorAll("img.chat-image-thumb[src]").forEach((img) => {
    const src = img.getAttribute("src");
    if (src && !existingImgs.has(src)) existingImgs.set(src, img);
  });
  el.innerHTML = newHtml;
  if (existingImgs.size > 0) {
    el.querySelectorAll("img.chat-image-thumb[src]").forEach((freshImg) => {
      const src = freshImg.getAttribute("src");
      const prev = src ? existingImgs.get(src) : null;
      if (prev) {
        freshImg.replaceWith(prev);
        existingImgs.delete(src);
      }
    });
  }
}

function reconcileClaudeStream(data, isSwitch) {
  const stream = document.getElementById("claudeStream");
  const empty = document.getElementById("claudeEmptyState");
  const wrap = document.getElementById("claudeStreamWrap");
  const skel = document.getElementById("claudeLoadingSkeleton");
  if (skel) skel.style.display = "none";

  if (!data || !data.available) {
    renderClaudeEmpty("Ready for Claude Code", "Launch Claude Code pointing at Basalt to watch live reasoning, tasks, plan updates, file diffs, images, and Ultracode subagents.");
    return;
  }

  const allItems = Array.isArray(data.items) ? data.items : [];
  const items = claudeSearchQuery
    ? allItems.filter((it) => matchesClaudeSearch(it, claudeSearchQuery))
    : allItems;

  if (!items.length) {
    renderClaudeEmpty(
      claudeSearchQuery ? "No matching messages" : "No messages for this agent yet",
      claudeSearchQuery
        ? `No messages, tools, or thoughts matched "${claudeSearchQuery}".`
        : "Waiting for the first message or tool call from this agent.",
      Boolean(claudeSearchQuery || claudeSelectedAgent !== "all")
    );
    return;
  }

  empty.style.display = "none";
  const prevScrollTop = wrap.scrollTop;
  const hadNodesBefore = claudeNodeMap.size > 0;
  const showAgentTag = claudeSelectedAgent === "all";
  const agentMap = new Map();
  (Array.isArray(data.agents) ? data.agents : []).forEach((a) => agentMap.set(a.id, a));

  const nextKeys = new Set();
  const ordered = items.map((item, idx) => {
    const key = String(item.id || `${item.kind}_${idx}`);
    nextKeys.add(key);
    return { key, item, sig: computeClaudeItemSig(item, showAgentTag) };
  });

  // 1. Remove stale nodes not present in the next set (and prune their code blocks)
  for (const [oldKey, entry] of claudeNodeMap.entries()) {
    if (!nextKeys.has(oldKey)) {
      if (entry.el && entry.el.parentNode === stream) entry.el.remove();
      claudeNodeMap.delete(oldKey);
      const codePrefix = `${oldKey}:`;
      for (const ck of mdCodeStore.keys()) {
        if (ck.startsWith(codePrefix)) mdCodeStore.delete(ck);
      }
    }
  }

  // 2. Incrementally reconcile in-place: touch ONLY new or mutated items!
  const deferCutoff = Math.max(0, ordered.length - 10);
  let cursor = stream.firstElementChild;
  let mutatedCount = 0;

  for (let i = 0; i < ordered.length; i++) {
    const { key, item, sig } = ordered[i];
    const shouldDefer = i < deferCutoff;
    const existing = claudeNodeMap.get(key);

    if (existing) {
      existing.el.classList.toggle("claude-msg-deferred", shouldDefer);
      if (existing.sig !== sig) {
        const spec = buildClaudeItemSpec(item, key, agentMap, showAgentTag);
        existing.el.classList.toggle("is-compact", spec.cls.includes("is-compact"));
        existing.el.classList.toggle("cd-tool-row", spec.cls.includes("cd-tool-row"));
        if (spec.title) {
          existing.el.title = spec.title;
        } else {
          existing.el.removeAttribute("title");
        }
        patchNodePreservingImages(existing.el, spec.html);
        existing.sig = sig;
        mutatedCount++;
      }
      if (existing.el !== cursor) {
        stream.insertBefore(existing.el, cursor);
      } else if (cursor) {
        cursor = cursor.nextElementSibling;
      }
    } else {
      const spec = buildClaudeItemSpec(item, key, agentMap, showAgentTag);
      const el = document.createElement(spec.tag);
      el.className = spec.cls + (shouldDefer ? " claude-msg-deferred" : "") + (hadNodesBefore && !isSwitch ? " claude-enter" : "");
      el.dataset.itemKey = key;
      if (spec.role) el.setAttribute("role", spec.role);
      if (spec.title) el.title = spec.title;
      el.innerHTML = spec.html;
      stream.insertBefore(el, cursor);
      claudeNodeMap.set(key, { el, sig });
      mutatedCount++;
    }
  }

  if (claudeAutoScroll && (isSwitch || mutatedCount > 0)) {
    claudeProgrammaticScroll = true;
    wrap.scrollTop = wrap.scrollHeight;
    requestAnimationFrame(() => { claudeProgrammaticScroll = false; });
  } else if (!claudeAutoScroll) {
    wrap.scrollTop = prevScrollTop;
  }
}

function initClaudeChatInteractions() {
  // Delegated click for jumping from Subagent Speed Split -> Agent Sessions
  const splitList = document.getElementById("agentsSplitList");
  if (splitList) {
    splitList.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-jump-agent]");
      if (!btn) return;
      jumpToAgentChat(btn.getAttribute("data-jump-session") || "", btn.getAttribute("data-jump-agent") || "all");
    });
  }

  // Delegated click for Project-Grouped Left Sessions Rail
  const sessList = document.getElementById("claudeSessionList");
  if (sessList) {
    sessList.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-session-id]");
      if (!btn) return;
      selectClaudeSession(btn.getAttribute("data-session-id") || "");
    });
  }

  // Delegated click for Left Agents Rail
  const agentRail = document.getElementById("claudeAgentRail");
  if (agentRail) {
    agentRail.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-agent-filter]");
      if (!btn) return;
      selectClaudeAgent(btn.getAttribute("data-agent-filter") || "all");
    });
  }

  // Delegated click for Right Inspector Tasks -> filter stream to that agent
  const tasksBody = document.getElementById("inspectorTasksBody");
  if (tasksBody) {
    tasksBody.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-task-agent]");
      if (!btn) return;
      selectClaudeAgent(btn.getAttribute("data-task-agent") || "all");
    });
  }

  // Delegated click for Copy Code buttons inside Right Inspector Plan Markdown
  const planBody = document.getElementById("inspectorPlanBody");
  if (planBody) {
    planBody.addEventListener("click", (ev) => {
      const copyBtn = ev.target.closest(".md-code-copy[data-code-key]");
      if (!copyBtn) return;
      const key = copyBtn.getAttribute("data-code-key");
      if (key && mdCodeStore.has(key)) {
        copyText(mdCodeStore.get(key), "Code copied");
      }
    });
  }

  // Remember user-toggled Diff file <details> across live 2s inspector refreshes
  const diffBody = document.getElementById("inspectorDiffBody");
  if (diffBody) {
    diffBody.addEventListener(
      "toggle",
      (ev) => {
        const el = ev.target;
        if (!(el instanceof HTMLDetailsElement)) return;
        const key = el.getAttribute("data-diff-key");
        if (!key) return;
        if (el.open) openDiffFiles.add(key);
        else openDiffFiles.delete(key);
      },
      true
    );
  }

  // Delegated clicks inside Claude stream (code copy + lightbox image preview + workflow subagent chips)
  const stream = document.getElementById("claudeStream");
  if (stream) {
    stream.addEventListener("click", (ev) => {
      const copyBtn = ev.target.closest(".md-code-copy[data-code-key]");
      if (copyBtn) {
        const key = copyBtn.getAttribute("data-code-key");
        if (key && mdCodeStore.has(key)) {
          copyText(mdCodeStore.get(key), "Code copied");
        }
        return;
      }
      const imgBtn = ev.target.closest(".chat-image-btn[data-lightbox-src]");
      if (imgBtn) {
        openImageLightbox(
          imgBtn.getAttribute("data-lightbox-src") || "",
          imgBtn.getAttribute("data-lightbox-title") || "Image Preview",
          imgBtn.getAttribute("data-lightbox-meta") || ""
        );
        return;
      }
      const wfChip = ev.target.closest("[data-agent-filter]");
      if (wfChip) {
        selectClaudeAgent(wfChip.getAttribute("data-agent-filter") || "all");
      }
    });

    // Remember user-toggled <details> disclosures across live updates
    stream.addEventListener(
      "toggle",
      (ev) => {
        const el = ev.target;
        if (!(el instanceof HTMLDetailsElement)) return;
        const key = el.getAttribute("data-dkey");
        if (!key) return;
        if (el.open) openClaudeDetails.add(key);
        else openClaudeDetails.delete(key);
      },
      true
    );
  }

  // Smart auto-scroll pause when scrolled up
  const wrap = document.getElementById("claudeStreamWrap");
  if (wrap) {
    wrap.addEventListener("scroll", () => {
      if (claudeProgrammaticScroll) return;
      const distFromBottom = wrap.scrollHeight - wrap.scrollTop - wrap.clientHeight;
      if (distFromBottom > 80 && claudeAutoScroll) {
        claudeAutoScroll = false;
        updateClaudeAutoScrollUI();
      } else if (distFromBottom <= 24 && !claudeAutoScroll) {
        claudeAutoScroll = true;
        updateClaudeAutoScrollUI();
      }
    });
  }
}

/* ==================== MODERN WEB GUIDANCE POLYFILLS & ACCESSIBILITY ==================== */
function initNativeUiEnhancements() {
  // Dialog closedby="any" fallback for older browsers
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e, dlg) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    document.querySelectorAll('dialog[closedby="any"]').forEach((dlg) => {
      let downOutside = false;
      dlg.addEventListener("pointerdown", (e) => { downOutside = outside(e, dlg); });
      dlg.addEventListener("pointerup", (e) => { if (downOutside && outside(e, dlg)) dlg.close(); });
    });
  }

  // Fallback for declarative command="close" on older Chromium builds
  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    document.addEventListener("click", (e) => {
      const btn = e.target.closest("button[command][commandfor]");
      if (!btn) return;
      const target = document.getElementById(btn.getAttribute("commandfor"));
      if (!target) return;
      if (btn.getAttribute("command") === "close" && typeof target.close === "function") {
        target.close();
      }
    });
  }

  // Toggletip fallback when popover="hint" degrades to manual (switch to auto in beforetoggle)
  const probe = document.createElement("div");
  probe.popover = "hint";
  if (probe.popover !== "hint") {
    document.addEventListener(
      "beforetoggle",
      (ev) => {
        const tgt = ev.target;
        if (
          ev.newState === "open" &&
          tgt.getAttribute("popover") === "hint" &&
          document.querySelector(`[popovertarget="${CSS.escape(tgt.id)}"]`)
        ) {
          tgt.popover = "auto";
        }
      },
      true
    );
  }

  // Sync aria-expanded and role="tooltip" for toggletips + viewport-safe fallback positioning
  const hasNativeInterest = "interestForElement" in HTMLButtonElement.prototype;
  const triggers = document.querySelectorAll("[interestfor][popovertarget]");
  triggers.forEach((btn) => {
    const id = btn.getAttribute("interestfor");
    const pop = document.getElementById(id);
    if (!pop) return;
    if (!pop.hasAttribute("role")) pop.setAttribute("role", "tooltip");
    if (!btn.hasAttribute("aria-expanded")) btn.setAttribute("aria-expanded", "false");
    if (!hasNativeInterest) {
      let hideTimer = null;
      const openHint = () => {
        clearTimeout(hideTimer);
        try { if (!pop.matches(":popover-open")) pop.showPopover(); } catch (_) {}
      };
      const closeHint = () => {
        clearTimeout(hideTimer);
        hideTimer = setTimeout(() => {
          try { if (pop.matches(":popover-open")) pop.hidePopover(); } catch (_) {}
        }, 120);
      };
      btn.addEventListener("mouseenter", openHint);
      btn.addEventListener("mouseleave", closeHint);
      btn.addEventListener("focus", openHint);
      btn.addEventListener("blur", closeHint);
      pop.addEventListener("mouseenter", () => clearTimeout(hideTimer));
      pop.addEventListener("mouseleave", closeHint);
    }
  });

  document.addEventListener(
    "toggle",
    (ev) => {
      const pop = ev.target;
      if (!pop || !pop.id) return;
      const open = ev.newState === "open";
      const btns = document.querySelectorAll(`[interestfor="${CSS.escape(pop.id)}"]`);
      btns.forEach((b) => b.setAttribute("aria-expanded", open ? "true" : "false"));

      if (open && !CSS.supports("position-area: block-end")) {
        const anchorBtn =
          (btns.length && btns[0]) ||
          document.querySelector(`[popovertarget="${CSS.escape(pop.id)}"]`);
        if (anchorBtn) {
          const rect = anchorBtn.getBoundingClientRect();
          pop.style.position = "fixed";
          pop.style.margin = "0";
          const isPanelMenu = pop.classList.contains("cd-panel-menu");
          const pw = isPanelMenu ? 184 : Math.min(280, window.innerWidth - 24);
          const rawLeft = isPanelMenu ? rect.right - pw : rect.left;
          const left = Math.max(12, Math.min(rawLeft, window.innerWidth - pw - 12));
          const top = Math.min(rect.bottom + 6, window.innerHeight - (isPanelMenu ? 180 : 110));
          pop.style.left = `${left}px`;
          pop.style.top = `${top}px`;
        }
      }
    },
    true
  );
}

initTheme();
initAppSidebar();
initNativeUiEnhancements();
initSparklineHover();
initClaudeChatInteractions();
renderCodeTabs();
pollState();
fetchPreflight(true);
setInterval(pollState, 1100);
