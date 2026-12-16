// AdversIQ Pro — CDSCO Manufacturing, Analytical QC & Regulatory Intelligence (Dark + Light Dual Theme)
const API_HOST = (window.__ADVERSEIQ_CONFIG__ && window.__ADVERSEIQ_CONFIG__.API_URL)
  ? window.__ADVERSEIQ_CONFIG__.API_URL.replace(/\/+$/, "")
  : "";
const API_BASE = `${API_HOST}/api/v1`;
const ACTIVE_JURISDICTION = "CDSCO";
let activeBatchId = "";

let currentTheme = localStorage.getItem("adversiq_theme") || "dark";
let lastUploadedFile = null;
let lastUploadedDocType = "AUTO";
let cachedCompilerRawOutput = "";

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

// -------------------------------------------------------------
// 1. DARK / LIGHT THEME ENGINE
// -------------------------------------------------------------
function setTheme(theme) {
  currentTheme = theme === "light" ? "light" : "dark";
  localStorage.setItem("adversiq_theme", currentTheme);
  document.documentElement.setAttribute("data-theme", currentTheme);
  document.documentElement.setAttribute("data-bs-theme", currentTheme);

  const isDark = currentTheme === "dark";
  ["btn-theme-dark", "gate-btn-dark"].forEach(id => document.getElementById(id)?.classList.toggle("active", isDark));
  ["btn-theme-light", "gate-btn-light"].forEach(id => document.getElementById(id)?.classList.toggle("active", !isDark));
  const topIcon = document.getElementById("topbar-theme-icon");
  if (topIcon) topIcon.className = isDark ? "ti ti-sun" : "ti ti-moon";
}

function toggleTheme() {
  setTheme(currentTheme === "dark" ? "light" : "dark");
}

// -------------------------------------------------------------
// 2. LOGIN GATE & AUTHENTICATION
// -------------------------------------------------------------
function getAuthToken() {
  return sessionStorage.getItem("adversiq_jwt") || "";
}

function showAuthenticatedApp() {
  const gate = document.getElementById("auth-gate-screen");
  const shell = document.getElementById("app-main-shell");
  if (gate) gate.classList.add("hidden");
  if (shell) shell.classList.remove("hidden");

  const user = sessionStorage.getItem("adversiq_user") || "analyst";
  const pill = document.getElementById("auth-user-pill");
  if (pill) pill.innerHTML = `<i class="ti ti-user-check me-1"></i> ${escapeHtml(user)}`;

  checkBackendHealth();
  loadBatchesList().then(() => loadBatchWorkspace());
  loadSuiteOverview();
}

function showLoginGate(errMsg = "") {
  const gate = document.getElementById("auth-gate-screen");
  const shell = document.getElementById("app-main-shell");
  if (shell) shell.classList.add("hidden");
  if (gate) gate.classList.remove("hidden");
  const errBox = document.getElementById("auth-error-alert");
  if (errBox) {
    if (errMsg) {
      errBox.textContent = errMsg;
      errBox.classList.remove("hidden");
    } else {
      errBox.classList.add("hidden");
    }
  }
}

function logoutAuth() {
  sessionStorage.removeItem("adversiq_jwt");
  sessionStorage.removeItem("adversiq_user");
  lastUploadedFile = null;
  showLoginGate();
}

async function handleLoginSubmit(e) {
  e.preventDefault();
  const u = (document.getElementById("auth-username")?.value || "").trim();
  const p = document.getElementById("auth-password")?.value || "";
  const errBox = document.getElementById("auth-error-alert");
  const btn = document.getElementById("btn-auth-submit");
  if (btn) btn.disabled = true;
  if (errBox) errBox.classList.add("hidden");

  try {
    const res = await fetch(`${API_BASE}/admin/rules/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: u, password: p, role: u === "admin" ? "admin" : "user" })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.access_token) throw new Error(data.detail || "Invalid username or password.");
    sessionStorage.setItem("adversiq_jwt", data.access_token);
    sessionStorage.setItem("adversiq_user", data.username || u);
    showAuthenticatedApp();
  } catch (err) {
    if (errBox) {
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function apiFetch(url, options = {}, timeoutMs = 120000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const headers = new Headers(options.headers || {});
  const token = getAuthToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  try {
    const res = await fetch(url, { ...options, headers, signal: controller.signal });
    if (res.status === 401) {
      sessionStorage.removeItem("adversiq_jwt");
      showLoginGate("Session expired or unauthorized. Please sign in.");
    }
    return res;
  } catch (err) {
    if (err.name === "AbortError") throw new Error("Request timed out waiting for local AI server.");
    throw new Error("Local AI server unreachable. Ensure backend, Ollama, and tunnel are running.");
  } finally {
    clearTimeout(timer);
  }
}

async function checkBackendHealth() {
  const pill = document.getElementById("ai-health-pill");
  if (!pill) return;
  try {
    const res = await apiFetch(`${API_HOST}/health`, {}, 15000);
    if (!res.ok) throw new Error("Offline");
    const h = await res.json();
    const llmOk = h.llm_service_status === "online";
    pill.className = llmOk ? "badge bg-green-lt text-dark font-mono px-2 py-1" : "badge bg-yellow-lt text-dark font-mono px-2 py-1";
    pill.innerHTML = llmOk
      ? `<i class="ti ti-cpu me-1"></i> AI: ${escapeHtml(h.model || "3B")} Online`
      : `<i class="ti ti-alert-triangle me-1"></i> Backend Up • LLM Offline`;
  } catch {
    pill.className = "badge bg-red-lt text-dark font-mono px-2 py-1";
    pill.innerHTML = `<i class="ti ti-plug-off me-1"></i> Local AI Offline`;
  }
}

// -------------------------------------------------------------
// 3. NAVIGATION & GLOBAL SEARCH
// -------------------------------------------------------------
function toggleMobileDrawer(forceState = null) {
  const sb = document.getElementById("suite-sidebar");
  const bd = document.getElementById("mobile-drawer-backdrop");
  if (!sb) return;
  const open = forceState === null ? !sb.classList.contains("mobile-open") : forceState;
  sb.classList.toggle("mobile-open", open);
  if (bd) bd.classList.toggle("open", open);
}

function switchSuiteView(viewId, navEl = null) {
  document.querySelectorAll(".suite-view").forEach(v => v.classList.add("hidden"));
  const target = document.getElementById(viewId);
  if (target) target.classList.remove("hidden");

  document.querySelectorAll(".suite-nav-item").forEach(n => n.classList.remove("active"));
  const activeNav = navEl || document.querySelector(`.suite-nav-item[data-view="${viewId}"]`);
  if (activeNav) activeNav.classList.add("active");

  toggleMobileDrawer(false);

  if (viewId === "view-dashboard") {
    loadSuiteOverview();
    loadBatchWorkspace();
  }
  if (viewId === "view-batch-mgmt") loadBatchMgmt();
  if (viewId === "view-gmp") loadGmpMatrix();
  if (viewId === "view-integrity" || viewId === "view-audit") loadIntegrityVersions();
  if (viewId === "view-ip-rules") searchIpRules();
  if (viewId === "view-submissions") loadSubmissionsView();
  if (viewId === "view-reports") loadReportsView();
  if (viewId === "view-alerts") loadAlertsView();
  if (viewId === "view-settings") loadSettingsView();
}

let activeQualityType = "CAPA";

function switchQualityView(qType, navEl = null) {
  activeQualityType = qType || "CAPA";
  switchSuiteView("view-quality-ops", navEl);
  const title = document.getElementById("quality-ops-title");
  if (title) title.innerHTML = `<i class="ti ti-shield-check text-amber me-1"></i> Quality Operations &mdash; ${escapeHtml(activeQualityType.replace("_", " "))}`;
  loadQualityEvents();
}

async function loadQualityEvents() {
  const tbody = document.getElementById("quality-events-tbody");
  if (!tbody) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/quality/events?event_type=${encodeURIComponent(activeQualityType)}`, {}, 10000);
    const d = await res.json();
    const items = d.items || [];
    tbody.innerHTML = items.length === 0
      ? `<tr><td colspan="8" class="text-center text-secondary py-4">No ${escapeHtml(activeQualityType)} records logged yet.</td></tr>`
      : items.map(it => `
          <tr style="font-size:12px;">
            <td class="font-mono">${escapeHtml(it.id)}</td>
            <td><span class="badge bg-indigo-lt">${escapeHtml(it.event_type)}</span></td>
            <td class="fw-semibold">${escapeHtml(it.title)}</td>
            <td class="font-mono">${escapeHtml(it.batch_number || "-")}</td>
            <td><span class="badge ${it.severity === 'CRITICAL' ? 'bg-red-lt text-red' : 'bg-amber-lt text-amber'}">${escapeHtml(it.severity)}</span></td>
            <td>${escapeHtml(it.owner)}</td>
            <td><span class="badge bg-azure-lt">${escapeHtml(it.status)}</span></td>
            <td class="text-secondary">${escapeHtml(it.timestamp)}</td>
          </tr>
        `).join("");
  } catch {}
}

async function createQualityEvent() {
  const title = (document.getElementById("qe-title")?.value || "").trim();
  if (!title) return;
  await apiFetch(`${API_BASE}/suite/quality/events`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      event_type: activeQualityType,
      title,
      batch_number: (document.getElementById("qe-batch")?.value || "").trim(),
      severity: document.getElementById("qe-sev")?.value || "MAJOR",
      owner: (document.getElementById("qe-owner")?.value || "QA Lead").trim(),
      description: title,
    })
  });
  document.getElementById("qe-title").value = "";
  loadQualityEvents();
}

async function loadBatchMgmt() {
  const tbody = document.getElementById("batch-mgmt-tbody");
  if (!tbody) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/batches`, {}, 10000);
    const d = await res.json();
    const batches = d.batches || [];
    tbody.innerHTML = batches.length === 0
      ? `<tr><td colspan="7" class="text-center text-secondary py-4">No batches created yet. Upload a document in QC / Lab to initialize a batch workspace.</td></tr>`
      : batches.map(b => `
          <tr style="font-size:12px;">
            <td class="font-mono fw-semibold">${escapeHtml(b.batch_number)}</td>
            <td>${escapeHtml(b.product_name)}</td>
            <td><span class="badge ${b.status === 'COMPLETED' ? 'bg-green-lt text-green' : 'bg-amber-lt text-amber'}">${escapeHtml(b.status)}</span></td>
            <td>${b.doc_count}</td>
            <td>${b.finding_count}</td>
            <td class="text-secondary">${escapeHtml(b.created_at)}</td>
            <td class="text-end"><button class="btn btn-sm btn-outline-indigo" onclick="activeBatchId='${escapeHtml(b.id)}'; switchSuiteView('view-dashboard')">Open Workspace</button></td>
          </tr>
        `).join("");
  } catch {}
}

async function loadSubmissionsView() {
  const tbody = document.getElementById("submissions-tbody");
  if (!tbody) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/batches`, {}, 10000);
    const d = await res.json();
    const batches = d.batches || [];
    tbody.innerHTML = batches.length === 0
      ? `<tr><td colspan="5" class="text-center text-secondary py-4">No CDSCO / SUGAM dossiers verified yet.</td></tr>`
      : batches.map(b => `
          <tr style="font-size:12px;">
            <td class="font-mono fw-semibold">${escapeHtml(b.case_number)}</td>
            <td>${escapeHtml(b.product_name)}</td>
            <td>${b.doc_count}</td>
            <td>${b.finding_count}</td>
            <td><span class="badge ${b.finding_count === 0 ? 'bg-green-lt text-green' : 'bg-red-lt text-red'}">${b.finding_count === 0 ? 'SUGAM Ready' : 'Gaps Pending'}</span></td>
          </tr>
        `).join("");
  } catch {}
}

async function loadReportsView() {
  const body = document.getElementById("reports-summary-body");
  if (!body) return;
  if (!activeBatchId) {
    body.innerHTML = `<div class="text-secondary">Select a Batch Workspace from the top bar to generate a consolidated report.</div>`;
    return;
  }
  try {
    const res = await apiFetch(`${API_BASE}/suite/batch/${activeBatchId}/workspace`, {}, 10000);
    const w = await res.json();
    body.innerHTML = `
      <div class="mb-3"><strong>Batch:</strong> ${escapeHtml(w.batch.batch_number)} &bull; <strong>Product:</strong> ${escapeHtml(w.batch.product_name)} &bull; <strong>Status:</strong> ${escapeHtml(w.batch.status)}</div>
      <div class="mb-2"><strong>Attached Documents (${w.files.length}):</strong> ${w.files.map(f => `${escapeHtml(f.file_name)} [${escapeHtml(f.document_type)}]`).join(", ") || "None"}</div>
      <div><strong>Findings (${w.findings.length}):</strong></div>
      <ul class="mt-2">${w.findings.map(f => `<li><strong>${escapeHtml(f.check)}</strong> (${escapeHtml(f.status)}) &mdash; ${escapeHtml(f.reasoning)}</li>`).join("") || "<li>0 discrepancies</li>"}</ul>
    `;
  } catch {}
}

async function loadAlertsView() {
  const body = document.getElementById("alerts-list-body");
  const badge = document.getElementById("sidebar-alerts-badge");
  try {
    const res = await apiFetch(`${API_BASE}/suite/overview`, {}, 10000);
    const d = await res.json();
    const alerts = d.ai_insights || [];
    if (badge) badge.textContent = String(d.kpis?.critical_findings || alerts.length || 0);
    if (body) {
      body.innerHTML = alerts.length === 0
        ? `<div class="text-secondary">No active compliance alerts.</div>`
        : alerts.map(a => `<div class="p-2 mb-2 rounded" style="background:var(--bg-card-alt);border-left:3px solid #ef4444;font-size:12px;"><strong>${escapeHtml(a.severity)}</strong> &bull; ${escapeHtml(a.text)}</div>`).join("");
    }
  } catch {}
}

async function loadSettingsView() {
  const body = document.getElementById("settings-info-body");
  if (!body) return;
  try {
    const res = await apiFetch(`${API_HOST}/model/status`, {}, 10000);
    const m = await res.json();
    body.innerHTML = `
      <div class="row g-3">
        <div class="col-md-6"><div class="p-3 rounded" style="background:var(--bg-card-alt);"><strong>Active Local LLM:</strong> ${escapeHtml(m.model)} (${m.available ? 'Online' : 'Offline'})<br><strong>Context Window:</strong> ${m.context_window}<br><strong>Jurisdiction:</strong> CDSCO Only</div></div>
        <div class="col-md-6"><div class="p-3 rounded" style="background:var(--bg-card-alt);"><strong>Signed-in User:</strong> ${escapeHtml(m.requested_by || 'analyst')}<br><strong>Theme:</strong> ${escapeHtml(currentTheme)} <button class="btn btn-sm btn-outline-indigo ms-2" onclick="toggleTheme()">Toggle Theme</button></div></div>
      </div>
    `;
  } catch {}
}

async function loadBatchesList(selectId = null) {
  const sel = document.getElementById("active-batch-select");
  if (!sel) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/batches`, {}, 10000);
    if (!res.ok) return;
    const d = await res.json();
    const batches = d.batches || [];
    if (selectId) activeBatchId = selectId;
    else if (!activeBatchId && batches.length > 0) activeBatchId = batches[0].id;
    sel.innerHTML = `<option value="">New Batch Workspace (Auto)</option>` + batches.map(b =>
      `<option value="${escapeHtml(b.id)}" ${b.id === activeBatchId ? "selected" : ""}>${escapeHtml(b.batch_number)} &bull; ${escapeHtml(b.product_name.slice(0, 22))} (${b.doc_count} docs)</option>`
    ).join("");
  } catch {}
}

function onBatchWorkspaceChange(val) {
  activeBatchId = val || "";
  loadBatchWorkspace();
}

async function loadBatchWorkspace() {
  const fCol = document.getElementById("bw-col-files");
  const eCol = document.getElementById("bw-col-extracted");
  const nCol = document.getElementById("bw-col-findings");
  const sub = document.getElementById("batch-workspace-subtitle");
  if (!fCol || !eCol || !nCol) return;
  if (!activeBatchId) {
    if (sub) sub.textContent = "Select an existing batch above or upload a document to create a connected Batch Workspace.";
    fCol.innerHTML = "No batch selected.";
    eCol.innerHTML = "No parameters extracted yet.";
    nCol.innerHTML = "No findings yet.";
    return;
  }
  try {
    const res = await apiFetch(`${API_BASE}/suite/batch/${activeBatchId}/workspace`, {}, 10000);
    if (!res.ok) return;
    const w = await res.json();
    if (sub && w.batch) sub.textContent = `${w.batch.batch_number} • ${w.batch.product_name} • Status: ${w.batch.status}`;
    fCol.innerHTML = (w.files || []).length === 0 ? "No files attached." : w.files.map(f =>
      `<div class="d-flex justify-content-between py-1 border-bottom"><span>${escapeHtml(f.file_name)}</span><span class="badge bg-indigo-lt" style="font-size:10px;">${escapeHtml(f.document_type)}</span></div>`
    ).join("");
    eCol.innerHTML = (w.extracted || []).length === 0 ? "No parameters extracted." : w.extracted.slice(0, 14).map(p =>
      `<div class="d-flex justify-content-between py-1 border-bottom"><span>${escapeHtml(p.canonical_key)}</span><span class="font-mono fw-semibold">${escapeHtml(p.raw_value)}</span></div>`
    ).join("");
    nCol.innerHTML = (w.findings || []).length === 0 ? `<span class="text-green">0 discrepancies</span>` : w.findings.slice(0, 10).map(f =>
      `<div class="py-1 border-bottom"><span class="badge ${f.severity === 'CRITICAL' ? 'bg-red-lt text-red' : 'bg-amber-lt text-amber'} me-1" style="font-size:9px;">${escapeHtml(f.status)}</span>${escapeHtml(f.check)}</div>`
    ).join("");
  } catch {}
}

function handleGlobalSearch() {
  const q = (document.getElementById("global-search-input")?.value || "").trim();
  if (!q) return;
  const rulesInput = document.getElementById("rules-search-input");
  if (rulesInput) rulesInput.value = q;
  switchSuiteView("view-ip-rules");
}

// -------------------------------------------------------------
// 4. REAL DB-DRIVEN SESSION OVERVIEW (ZERO STATIC DATA)
// -------------------------------------------------------------
async function loadSuiteOverview() {
  try {
    const res = await apiFetch(`${API_BASE}/suite/overview`, {}, 10000);
    if (!res.ok) return;
    const data = await res.json();
    const k = data.kpis || {};

    const grid = document.getElementById("dashboard-kpi-grid");
    if (grid) {
      const cards = [
        { lbl: "Batches / Cases", val: k.total_batches || 0, icon: "ti-box", bg: "bg-blue-lt text-blue" },
        { lbl: "Documents Verified", val: k.documents_verified || 0, icon: "ti-file-check", bg: "bg-indigo-lt text-indigo" },
        { lbl: "Compliant (PASS)", val: k.compliant_records || 0, icon: "ti-circle-check", bg: "bg-green-lt text-green" },
        { lbl: "Non-Compliant (FAIL)", val: k.non_compliant_records || 0, icon: "ti-alert-octagon", bg: "bg-red-lt text-red" },
        { lbl: "Critical Findings", val: k.critical_findings || 0, icon: "ti-alert-triangle", bg: "bg-amber-lt text-amber" },
        { lbl: "Total Findings", val: k.total_findings || 0, icon: "ti-bell-ringing", bg: "bg-cyan-lt text-cyan" },
      ];
      grid.innerHTML = cards.map(c => `
        <div class="kpi-tile">
          <div class="kpi-icon ${c.bg}"><i class="ti ${c.icon}"></i></div>
          <div>
            <div class="kpi-lbl">${c.lbl}</div>
            <div class="kpi-val">${c.val}</div>
          </div>
        </div>
      `).join("");
    }

    const tbody = document.getElementById("dash-recent-verifications-tbody");
    if (tbody) {
      const rows = data.recent_verifications || [];
      tbody.innerHTML = rows.length === 0
        ? `<tr><td colspan="6" class="text-center text-secondary py-4">No documents verified yet. Upload a document in Upload &amp; Verify to begin.</td></tr>`
        : rows.map(r => `
            <tr style="font-size:12px;">
              <td class="fw-semibold">${escapeHtml(r.file_name)}</td>
              <td><span class="badge bg-indigo-lt">${escapeHtml(r.document_type)}</span></td>
              <td class="font-mono">${escapeHtml(r.ai_model)}</td>
              <td><span class="badge ${r.verdict === 'PASS' ? 'bg-green-lt text-green' : 'bg-red-lt text-red'}">${escapeHtml(r.verdict)}</span></td>
              <td>${r.error_count}</td>
              <td class="text-secondary">${escapeHtml(r.timestamp)}</td>
            </tr>
          `).join("");
    }

    const ins = document.getElementById("dash-ai-insights");
    if (ins) {
      const fList = data.ai_insights || [];
      ins.innerHTML = fList.length === 0
        ? `<div class="text-secondary" style="font-size:13px;">No findings logged yet.</div>`
        : fList.map(i => `
            <div class="d-flex justify-content-between align-items-start gap-2 pb-2 mb-2" style="border-bottom:1px solid var(--border-color);font-size:12px;">
              <div>${escapeHtml(i.text)}</div>
              <span class="badge ${i.severity === 'CRITICAL' ? 'bg-red-lt text-red' : 'bg-yellow-lt text-yellow'}" style="font-size:10px;">${escapeHtml(i.severity)}</span>
            </div>
          `).join("");
    }
  } catch {}
}

// -------------------------------------------------------------
// 5. UPLOAD & VERIFY STUDIO (CDSCO / SCHEDULE M / IP)
// -------------------------------------------------------------
function setProcessingUIState(filename) {
  const badge = `<span class="text-indigo d-inline-flex align-items-center gap-2"><span class="spinner-border spinner-border-sm"></span> Processing...</span>`;
  ["stat-kv-status", "stat-graph-status", "stat-math-status"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = badge;
  });
  ["compilation-verdict-banner", "active-doc-inspection-panel", "calculation-breakdown-panel"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.add("hidden");
  });
  const cards = document.getElementById("compiler-cards-container");
  if (cards) cards.innerHTML = "";
  const term = document.getElementById("compiler-terminal-pre");
  if (term) term.textContent = "Processing...";
  const box = document.getElementById("consistency-results-container");
  if (box) {
    box.innerHTML = `<div class="alert alert-info mb-0"><span class="spinner-border spinner-border-sm me-2"></span>Analyzing <strong>${escapeHtml(filename)}</strong> under CDSCO / Schedule M / IP rules...</div>`;
  }
  const tbody = document.getElementById("documents-tbody");
  if (tbody) {
    tbody.innerHTML = `<tr><td colspan="7" class="text-center text-indigo py-3"><span class="spinner-border spinner-border-sm me-2"></span>Processing <strong>${escapeHtml(filename)}</strong>...</td></tr>`;
  }
}

async function executeVerificationOperation(formData) {
  formData.set("async_mode", "true");
  formData.set("jurisdiction", ACTIVE_JURISDICTION);
  if (activeBatchId) formData.set("case_id", activeBatchId);
  const res = await apiFetch(`${API_HOST}/operations`, { method: "POST", body: formData }, 120000);
  if (!res.ok) {
    const errData = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(errData.detail || "Verification request failed.");
  }
  const jobMeta = await res.json();
  if (!jobMeta.job_id) return jobMeta;

  const box = document.getElementById("consistency-results-container");
  for (let i = 0; i < 120; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const pollRes = await apiFetch(`${API_HOST}/jobs/${jobMeta.job_id}`, {}, 30000);
    if (!pollRes.ok) throw new Error("Failed polling AI job status.");
    const job = await pollRes.json();
    if (box && job.status === "QUEUED") {
      box.innerHTML = `<div class="alert alert-info mb-0"><span class="spinner-border spinner-border-sm me-2"></span>Queued for local 3B GPU (position ${job.position})...</div>`;
    } else if (box && job.status === "PROCESSING") {
      box.innerHTML = `<div class="alert alert-info mb-0"><span class="spinner-border spinner-border-sm me-2"></span>Local 3B LLM &amp; CDSCO RAG analyzing document...</div>`;
    }
    if (job.status === "COMPLETED") {
      if (job.result && job.result.case_id) {
        loadBatchesList(job.result.case_id);
      }
      return job.result;
    }
    if (job.status === "FAILED") throw new Error(job.error || "AI processing failed.");
  }
  throw new Error("Verification job timed out.");
}

function toggleCompilerView(mode) {
  const ev = document.getElementById("compiler-evidence-view");
  const cards = document.getElementById("compiler-cards-view");
  const term = document.getElementById("compiler-terminal-view");
  const bE = document.getElementById("btn-tab-compiler-evidence");
  const bC = document.getElementById("btn-tab-compiler-cards");
  const bT = document.getElementById("btn-tab-compiler-terminal");
  if (!cards || !term) return;
  [ev, cards, term].forEach(el => el && el.classList.add("hidden"));
  [bE, bC, bT].forEach(b => b && (b.className = "btn btn-outline-secondary btn-sm"));
  if (mode === "terminal") {
    term.classList.remove("hidden");
    if (bT) bT.className = "btn btn-indigo btn-sm";
  } else if (mode === "cards") {
    cards.classList.remove("hidden");
    if (bC) bC.className = "btn btn-indigo btn-sm";
  } else {
    if (ev) ev.classList.remove("hidden");
    if (bE) bE.className = "btn btn-indigo btn-sm";
  }
}

function copyCompilerConsole() {
  if (cachedCompilerRawOutput) navigator.clipboard.writeText(cachedCompilerRawOutput);
}

function renderCompilerDiagnostics(diagData) {
  const banner = document.getElementById("compilation-verdict-banner");
  const badge = document.getElementById("compilation-verdict-badge");
  const clsBadge = document.getElementById("compilation-classification-badge");
  const summary = document.getElementById("compilation-summary-text");
  const pills = document.getElementById("compilation-category-pills");
  const term = document.getElementById("compiler-terminal-pre");
  const cards = document.getElementById("compiler-cards-container");
  if (!banner) return;

  banner.classList.remove("hidden");
  const isFail = diagData.verdict === "FAIL" || (diagData.error_count || 0) > 0;
  if (badge) {
    badge.className = isFail ? "badge bg-danger" : "badge bg-success";
    badge.textContent = `VERDICT: ${diagData.verdict || (isFail ? "FAIL" : "PASS")}`;
  }
  const outcome = diagData.compliance_classification || (isFail ? "Non-Compliant" : "Compliant");
  if (clsBadge) {
    const cStyle = outcome === "Compliant" ? "bg-green-lt text-green" : (outcome.startsWith("Inconclusive") || outcome.startsWith("Partially") ? "bg-amber-lt text-amber" : "bg-red-lt text-red");
    clsBadge.className = `badge ${cStyle}`;
    clsBadge.textContent = outcome;
  }
  if (summary) summary.textContent = `${diagData.error_count || 0} Errors, ${diagData.warning_count || 0} Warnings`;
  if (pills && diagData.category_counts) {
    pills.innerHTML = Object.entries(diagData.category_counts).map(([k, v]) => `<span class="badge bg-secondary-lt" style="font-size:10px;">${escapeHtml(k)}: ${v}</span>`).join("");
  }
  cachedCompilerRawOutput = diagData.raw_compiler_output || "";
  if (term) term.textContent = cachedCompilerRawOutput;
  const evTbody = document.getElementById("evidence-findings-tbody");
  if (evTbody) {
    const evRows = diagData.evidence_rows || [];
    evTbody.innerHTML = evRows.length === 0
      ? `<tr><td colspan="5" class="text-center text-green py-3">0 discrepancies detected. All checks meet CDSCO / IP criteria.</td></tr>`
      : evRows.map((row, idx) => {
          const stCls = row.status === "Discrepancy" ? "bg-red-lt text-red" : "bg-amber-lt text-amber";
          const evLoc = `${escapeHtml(row.evidence?.document || "Document")} (P.${row.evidence?.page || 1})`;
          const fid = row.finding_id || "";
          return `
            <tr style="font-size:12px;">
              <td>
                <div class="fw-bold">${escapeHtml(row.check)}</div>
                <div class="text-secondary" style="font-size:11px;">${evLoc} &bull; ${escapeHtml(row.reasoning || "")}</div>
              </td>
              <td class="font-mono">${escapeHtml(row.observed || "-")}</td>
              <td>${escapeHtml(row.criterion_source || "-")}</td>
              <td><span class="badge ${stCls}" id="ev-status-${idx}">${escapeHtml(row.review_status === "NEW" ? row.status : row.review_status)}</span></td>
              <td>
                ${fid ? `
                  <div class="btn-group btn-group-sm">
                    <button type="button" class="btn btn-outline-success btn-sm" onclick="reviewFindingItem('${fid}','ACCEPTED',${idx})">Accept</button>
                    <button type="button" class="btn btn-outline-danger btn-sm" onclick="reviewFindingItem('${fid}','REJECTED',${idx})">Reject</button>
                  </div>
                ` : `<span class="text-secondary" style="font-size:11px;">Logged</span>`}
              </td>
            </tr>
          `;
        }).join("");
  }
  if (cards) {
    const list = diagData.diagnostics || [];
    if (list.length === 0) {
      cards.innerHTML = `<div class="col-12"><div class="alert alert-success mb-0">0 discrepancies detected. Document is Compliant under CDSCO / IP rules.</div></div>`;
    } else {
      cards.innerHTML = list.map(d => {
        const isErr = d.level === "error";
        return `
          <div class="col-md-6">
            <div class="flash-error-card p-3 h-100" style="border-left: 4px solid ${isErr ? '#ef4444' : '#f59e0b'};">
              <div class="d-flex justify-content-between align-items-center mb-2">
                <span class="badge ${isErr ? 'bg-red-lt text-red' : 'bg-yellow-lt text-yellow'} font-mono">${escapeHtml(d.code)} &bull; ${escapeHtml(d.category)}</span>
                <span class="text-secondary font-mono" style="font-size:11px;">${escapeHtml(d.doc_a)} P.${d.page_a || 1}</span>
              </div>
              <div class="fw-bold mb-1" style="font-size:14px;">${escapeHtml(d.title)}</div>
              <div class="text-secondary mb-2" style="font-size:12px;">${escapeHtml(d.description)}</div>
              ${d.reason ? `<div class="p-2 rounded mb-2" style="background:var(--bg-card-alt);font-size:12px;"><strong>Reason:</strong> ${escapeHtml(d.reason)}</div>` : ""}
              <div class="text-secondary" style="font-size:11px;"><strong>Clause:</strong> ${escapeHtml(d.clause || "")}</div>
            </div>
          </div>
        `;
      }).join("");
    }
  }
}

function renderCalculationBreakdown(data) {
  const panel = document.getElementById("calculation-breakdown-panel");
  const body = document.getElementById("calculation-breakdown-body");
  const badge = document.getElementById("calc-panel-badge");
  if (!panel || !body) return;

  const cb = data.calculation_breakdown || {};
  if (!cb.has_hplc && !cb.has_tlc) {
    panel.classList.add("hidden");
    return;
  }

  let html = "";
  if (cb.has_hplc && cb.hplc) {
    const h = cb.hplc;
    const isMatch = h.delta === null || h.delta <= 0.1;
    if (badge) {
      badge.className = isMatch ? "badge bg-green-lt text-green font-mono" : "badge bg-red-lt text-red font-mono";
      badge.textContent = h.calculated_assay !== null ? `Assay: ${h.calculated_assay}%` : "Peaks Extracted";
    }

    const stepsHtml = (h.steps || []).map((s, i) => `
      <div class="d-flex align-items-start gap-2 mb-2">
        <span class="badge bg-indigo-lt font-mono">${i + 1}</span>
        <code style="color:var(--accent-cyan);font-size:12px;">${escapeHtml(s)}</code>
      </div>
    `).join("");

    let svgHtml = "";
    const peaks = h.peaks || [];
    if (peaks.length > 0) {
      const maxArea = Math.max(...peaks.map(p => p.peak_area || 0), 1);
      const w = 580, hSvg = 175, padX = 42, baseY = 140;
      const plotW = w - padX * 2;
      const stepW = plotW / peaks.length;

      let pathD = `M ${padX} ${baseY}`;
      const markers = [];
      peaks.forEach((p, idx) => {
        const cx = padX + idx * stepW + stepW * 0.5;
        const amp = Math.max(18, ((p.peak_area || 0) / maxArea) * 105);
        const py = baseY - amp;
        const hw = Math.min(28, stepW * 0.38);
        pathD += ` L ${cx - hw} ${baseY} Q ${cx - hw * 0.4} ${baseY} ${cx} ${py} Q ${cx + hw * 0.4} ${baseY} ${cx + hw} ${baseY}`;
        markers.push(`
          <circle cx="${cx}" cy="${py}" r="3.5" fill="#22d3ee" />
          <text x="${cx}" y="${py - 8}" text-anchor="middle" font-size="10" fill="currentColor" font-family="monospace">${(p.peak_area || 0).toLocaleString()}</text>
          <text x="${cx}" y="${baseY + 14}" text-anchor="middle" font-size="10" fill="#94a3b8">${escapeHtml(String(p.peak_name || "Peak").split(" ")[0])}</text>
          <text x="${cx}" y="${baseY + 26}" text-anchor="middle" font-size="9" fill="#64748b" font-family="monospace">${p.retention_time || 0}m</text>
        `);
      });
      pathD += ` L ${w - padX} ${baseY}`;

      svgHtml = `
        <div class="p-3 rounded mt-3" style="background:var(--bg-card-alt);border:1px solid var(--border-color);">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <span class="fw-bold text-uppercase text-secondary" style="font-size:11px;">HPLC Chromatogram Signal &amp; Peak Integration</span>
            <span class="badge bg-cyan-lt text-cyan font-mono" style="font-size:10px;">${peaks.length} Peak(s)</span>
          </div>
          <svg viewBox="0 0 ${w} ${hSvg}" class="w-100" style="max-height:190px;">
            <defs>
              <linearGradient id="chromGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.35"/>
                <stop offset="100%" stop-color="#22d3ee" stop-opacity="0.02"/>
              </linearGradient>
            </defs>
            <line x1="${padX}" y1="${baseY}" x2="${w - padX}" y2="${baseY}" stroke="#334155" stroke-width="1.2" />
            <path d="${pathD} L ${w - padX} ${baseY} Z" fill="url(#chromGrad)" />
            <path d="${pathD}" fill="none" stroke="#22d3ee" stroke-width="2" />
            ${markers.join("")}
          </svg>
        </div>
      `;
    }

    const compareHtml = h.calculated_assay !== null ? `
      <div class="row g-2 mt-2">
        <div class="col-md-4"><div class="p-2 rounded" style="background:var(--bg-card-alt);border:1px solid var(--border-color);"><div class="text-secondary" style="font-size:11px;">Recalculated Assay</div><div class="fw-bold fs-3 text-indigo">${h.calculated_assay}%</div></div></div>
        <div class="col-md-4"><div class="p-2 rounded" style="background:var(--bg-card-alt);border:1px solid var(--border-color);"><div class="text-secondary" style="font-size:11px;">Reported Assay</div><div class="fw-bold fs-3">${h.reported_assay !== null ? h.reported_assay + "%" : "N/A"}</div></div></div>
        <div class="col-md-4"><div class="p-2 rounded" style="background:var(--bg-card-alt);border:1px solid var(--border-color);"><div class="text-secondary" style="font-size:11px;">Calculation Delta</div><div class="fw-bold fs-3 ${isMatch ? 'text-success' : 'text-danger'}">${h.delta !== null ? h.delta + "%" : "0.00%"}</div></div></div>
      </div>
    ` : "";

    const inferenceHtml = h.inference ? `
      <div class="mt-3 p-3 rounded" style="background:var(--bg-card-alt);border-left:4px solid ${h.calculated_assay !== null && isMatch ? '#10b981' : '#3b82f6'};">
        <div class="fw-bold text-uppercase mb-1" style="font-size:11px;"><i class="ti ti-bulb me-1"></i> What Is Inferred &amp; How It Is Verified</div>
        <p class="mb-0" style="font-size:13px;line-height:1.55;">${escapeHtml(h.inference)}</p>
      </div>
    ` : "";

    html += `
      <div class="p-3 rounded mb-2" style="background:var(--bg-card-alt);border:1px solid var(--border-color);">
        ${stepsHtml || '<span class="text-secondary">Peak integration rows extracted.</span>'}
      </div>
      ${compareHtml}
      ${svgHtml}
      ${inferenceHtml}
    `;
  }

  if (cb.has_tlc && Array.isArray(cb.tlc)) {
    html += cb.tlc.map(t => `
      <div class="p-2 rounded mt-2" style="background:var(--bg-card-alt);border:1px solid var(--border-color);font-size:12px;">
        <strong>${escapeHtml(t.sample_id)}</strong>: <code>${escapeHtml(t.formula)}</code>
      </div>
    `).join("");
  }

  body.innerHTML = html;
  panel.classList.remove("hidden");
}

function renderStatelessUploadResult(data) {
  if (!data) return;
  renderCompilerDiagnostics(data.compiler_diagnostics || data);
  renderCalculationBreakdown(data);
  loadSuiteOverview();

  const tbody = document.getElementById("documents-tbody");
  if (tbody) {
    const shortHash = data.sha256 ? `${data.sha256.substring(0, 12)}...` : "N/A";
    tbody.innerHTML = `
      <tr>
        <td class="fw-semibold">${escapeHtml(data.file_name)}</td>
        <td><span class="badge bg-indigo-lt">${escapeHtml(data.document_type || "COA")}</span></td>
        <td class="font-mono">${escapeHtml((data.file_name || "PDF").split(".").pop().toUpperCase())}</td>
        <td>${data.page_count || 1}</td>
        <td class="font-mono">${shortHash}</td>
        <td><span class="badge bg-green-lt text-green">Verified (${escapeHtml(data.ai_engine?.model || "AI")})</span></td>
        <td class="text-end"><button class="btn btn-sm btn-outline-secondary" onclick="document.getElementById('active-doc-inspection-panel')?.classList.remove('hidden')">Inspect</button></td>
      </tr>
    `;
  }

  const panel = document.getElementById("active-doc-inspection-panel");
  const title = document.getElementById("inspect-doc-title");
  const paramsTbody = document.getElementById("inspect-params-tbody");
  if (panel && title && paramsTbody) {
    title.textContent = `${data.file_name} (${data.parameters?.length || 0} fields extracted)`;
    panel.classList.remove("hidden");
    const params = data.parameters || [];
    paramsTbody.innerHTML = params.map(p => {
      const confPct = Math.round((p.confidence || 0.95) * 100);
      const lowConf = confPct < 80;
      return `
        <tr>
          <td class="fw-semibold text-cyan">${escapeHtml(p.canonical_key)}</td>
          <td class="text-secondary">${escapeHtml(p.raw_key)}</td>
          <td>${escapeHtml(p.raw_value)}</td>
          <td class="font-mono">${p.normalized_numeric_value ?? "-"}</td>
          <td>P.${p.page_number || 1}</td>
          <td><span class="badge ${lowConf ? 'bg-amber-lt text-amber' : 'bg-green-lt text-green'}">${confPct}% ${lowConf ? '(Check)' : ''}</span></td>
        </tr>
      `;
    }).join("");
  }

  const diags = (data.compiler_diagnostics && data.compiler_diagnostics.diagnostics) || data.diagnostics || [];
  const kvErr = diags.filter(d => d.category === "CROSS_DOCUMENTATION").length;
  const gErr = diags.filter(d => d.category === "GRAPH_VS_TABLE").length;
  const mErr = diags.filter(d => d.category === "FORMULATION_CALCULATION").length;

  const setStat = (id, errs, okTxt, errTxt) => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = errs > 0 ? `<span class="text-danger">${errTxt}</span>` : `<span class="text-success">${okTxt}</span>`;
  };
  setStat("stat-kv-status", kvErr, "Consistent (100%)", `${kvErr} Mismatch(es)`);
  setStat("stat-graph-status", gErr, "Peak Areas Match", "Area Mismatch");
  setStat("stat-math-status", mErr, "Formulas Verified", `${mErr} Calculation Delta`);

  const box = document.getElementById("consistency-results-container");
  if (box) {
    box.innerHTML = diags.length === 0
      ? `<div class="alert alert-success mb-0">Compliant: 0 discrepancies detected in <strong>${escapeHtml(data.file_name)}</strong> under CDSCO / IP rules.</div>`
      : `<div class="alert alert-danger mb-0"><strong>${diags.length}</strong> issue(s) flagged in <strong>${escapeHtml(data.file_name)}</strong>. See Error Cards below.</div>`;
  }
}

// -------------------------------------------------------------
// 6. P0 / P1 EXPANSION MODULE CONTROLLERS (ZERO STATIC DATA)
// -------------------------------------------------------------
async function reviewFindingItem(findingId, statusVal, rowIdx) {
  const comment = prompt(`Optional QA review note for marking finding as ${statusVal}:`, "") || "";
  try {
    const res = await apiFetch(`${API_BASE}/findings/${findingId}/review`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: statusVal, comment, justification_reason: comment || `QA marked ${statusVal}` })
    });
    if (res.ok) {
      const badge = document.getElementById(`ev-status-${rowIdx}`);
      if (badge) {
        badge.textContent = statusVal;
        badge.className = `badge ${statusVal === 'ACCEPTED' ? 'bg-green-lt text-green' : 'bg-secondary-lt'}`;
      }
    }
  } catch (e) {
    alert(e.message);
  }
}

async function runBatchCrossDoc() {
  const out = document.getElementById("cross-doc-results");
  if (!activeBatchId) {
    alert("Select an active Batch Workspace from the top bar (with at least 2 uploaded documents) first.");
    return;
  }
  out.innerHTML = `<div class="alert alert-info">Reconciling documents in active Batch Workspace...</div>`;
  try {
    const res = await apiFetch(`${API_BASE}/suite/batch/${activeBatchId}/cross-doc`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Batch cross-doc check failed.");
    if (data.conflict_count === 0) {
      out.innerHTML = `<div class="alert alert-success">No cross-document mismatches detected across ${data.documents_compared.length} batch documents.</div>`;
    } else {
      out.innerHTML = data.findings.map(f => `
        <div class="suite-card mb-2 p-3" style="border-left:4px solid #ef4444;">
          <div class="fw-bold text-danger">${escapeHtml(f.rule_id)} &bull; ${escapeHtml(f.severity)}</div>
          <div class="mt-1">${escapeHtml(f.description)}</div>
          <div class="text-secondary mt-1" style="font-size:12px;">${escapeHtml(f.decision_impact || "")}</div>
        </div>
      `).join("");
    }
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

async function runCrossDocCompare() {
  const input = document.getElementById("cross-doc-files");
  const out = document.getElementById("cross-doc-results");
  if (!input?.files || input.files.length < 2) {
    alert("Please select at least 2 PDF files to compare.");
    return;
  }
  const fd = new FormData();
  for (const f of input.files) fd.append("files", f);
  out.innerHTML = `<div class="alert alert-info">Comparing ${input.files.length} documents under CDSCO rules...</div>`;
  try {
    const res = await apiFetch(`${API_BASE}/suite/cross-doc/compare?jurisdiction=CDSCO`, { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Cross-document comparison failed.");
    if (data.conflict_count === 0) {
      out.innerHTML = `<div class="alert alert-success">No cross-document mismatches detected across ${data.documents_compared.length} documents.</div>`;
    } else {
      out.innerHTML = data.findings.map(f => `
        <div class="suite-card mb-2 p-3" style="border-left:4px solid #ef4444;">
          <div class="fw-bold text-danger">${escapeHtml(f.rule_id)} &bull; ${escapeHtml(f.severity)}</div>
          <div class="mt-1">${escapeHtml(f.description)}</div>
          <div class="text-secondary mt-1" style="font-size:12px;">${escapeHtml(f.decision_impact || "")}</div>
        </div>
      `).join("");
    }
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

async function loadIntegrityVersions() {
  try {
    const res = await apiFetch(`${API_BASE}/suite/integrity/versions`, {}, 10000);
    if (!res.ok) return;
    const data = await res.json();
    const docTbody = document.getElementById("integrity-docs-tbody");
    const audTbody = document.getElementById("audit-trail-tbody");
    if (docTbody) {
      docTbody.innerHTML = (data.documents || []).map(d => `
        <tr style="font-size:12px;">
          <td class="fw-semibold">${escapeHtml(d.file_name)}</td>
          <td><span class="badge bg-indigo-lt">${escapeHtml(d.document_type)}</span></td>
          <td>v${d.version_number || 1}</td>
          <td class="font-mono text-secondary">${escapeHtml((d.sha256 || "").slice(0, 16))}...</td>
          <td><span class="badge bg-green-lt text-green">${escapeHtml(d.status)}</span></td>
          <td class="text-secondary">${escapeHtml(d.created_at)}</td>
        </tr>
      `).join("") || `<tr><td colspan="6" class="text-center text-secondary py-3">No persisted versions yet.</td></tr>`;
    }
    if (audTbody) {
      audTbody.innerHTML = (data.audit_logs || []).map(l => `
        <tr style="font-size:12px;">
          <td>${escapeHtml(l.user_email)}</td>
          <td><span class="badge bg-azure-lt">${escapeHtml(l.action)}</span></td>
          <td>${escapeHtml(l.entity_name)} (${escapeHtml(l.entity_id)})</td>
          <td class="text-secondary">${escapeHtml(l.justification_reason || "")}</td>
          <td class="text-secondary">${escapeHtml(l.timestamp)}</td>
        </tr>
      `).join("") || `<tr><td colspan="5" class="text-center text-secondary py-3">No audit events recorded yet.</td></tr>`;
    }
  } catch {}
}

function renderStabilityResult(d, out) {
  const limit = d.spec_limit;
  const maxY = Math.max(limit * 1.25, ...d.points.map(p => p.value), ...d.forecast.map(f => f.value));
  const maxX = Math.max(24, ...d.points.map(p => p.month));
  const toX = m => 45 + (m / maxX) * 500;
  const toY = v => 150 - (v / maxY) * 120;
  const ptsStr = d.points.map(p => `${toX(p.month)},${toY(p.value)}`).join(" ");
  const fcStr = d.forecast.map(p => `${toX(p.month)},${toY(p.value)}`).join(" ");
  const limY = toY(limit);
  const badge = d.oos_alert ? `<span class="badge bg-red-lt text-red me-2">OOS ALERT</span>` : (d.oot_alert ? `<span class="badge bg-amber-lt text-amber me-2">OOT WARNING</span>` : `<span class="badge bg-green-lt text-green me-2">TREND STABLE</span>`);
  out.innerHTML = `
    <div class="alert ${d.oos_alert ? 'alert-danger' : (d.oot_alert ? 'alert-warning' : 'alert-success')} mb-3">${badge}${escapeHtml(d.interpretation)}</div>
    <div class="p-3 rounded" style="background:var(--bg-card-alt);border:1px solid var(--border-color);">
      <svg viewBox="0 0 580 180" class="w-100" style="max-height:220px;">
        <line x1="45" y1="${limY}" x2="545" y2="${limY}" stroke="#ef4444" stroke-dasharray="5,4" stroke-width="1.5" />
        <text x="50" y="${limY - 5}" fill="#ef4444" font-size="10">Spec Limit: ${limit}</text>
        <polyline fill="none" stroke="#10b981" stroke-width="2.5" points="${ptsStr}" />
        <polyline fill="none" stroke="#f59e0b" stroke-dasharray="4,3" stroke-width="2" points="${fcStr}" />
        ${d.points.map(p => `<circle cx="${toX(p.month)}" cy="${toY(p.value)}" r="4" fill="#10b981" />`).join("")}
        <text x="45" y="170" fill="#94a3b8" font-size="10">0 mo</text>
        <text x="520" y="170" fill="#94a3b8" font-size="10">${maxX} mo</text>
      </svg>
    </div>
  `;
}

async function importStabilityDataset() {
  const fileEl = document.getElementById("stab-import-file");
  const out = document.getElementById("stability-chart-output");
  if (!fileEl?.files?.[0]) { alert("Select a CSV or XLSX stability dataset first."); return; }
  const limit = parseFloat(document.getElementById("stab-limit")?.value || "0.5");
  const fd = new FormData();
  fd.append("file", fileEl.files[0]);
  try {
    const res = await apiFetch(`${API_BASE}/suite/stability/import?spec_limit=${encodeURIComponent(limit)}&limit_type=NMT`, { method: "POST", body: fd });
    const d = await res.json();
    if (!res.ok) throw new Error(d.detail || "Import failed.");
    renderStabilityResult(d, out);
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

async function runStabilityAnalysis() {
  const out = document.getElementById("stability-chart-output");
  if (!out) return;
  const months = (document.getElementById("stab-months")?.value || "").split(",").map(x => parseFloat(x.trim())).filter(x => !isNaN(x));
  const values = (document.getElementById("stab-values")?.value || "").split(",").map(x => parseFloat(x.trim())).filter(x => !isNaN(x));
  const limit = parseFloat(document.getElementById("stab-limit")?.value || "0");
  if (months.length < 2 || values.length !== months.length || !limit) {
    out.innerHTML = `<div class="alert alert-warning mb-0">Please enter at least 2 matching months, values, and a specification limit.</div>`;
    return;
  }

  try {
    const res = await apiFetch(`${API_BASE}/suite/stability/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ months, values, spec_limit: limit, limit_type: "NMT" })
    });
    const d = await res.json();
    if (!d.valid) {
      out.innerHTML = `<div class="alert alert-warning">${escapeHtml(d.error)}</div>`;
      return;
    }
    renderStabilityResult(d, out);
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

async function runValidationFileUpload() {
  const pFile = document.getElementById("val-protocol-file")?.files?.[0];
  const rFile = document.getElementById("val-report-file")?.files?.[0];
  const out = document.getElementById("validation-compare-output");
  if (!pFile || !rFile) { alert("Select both Protocol and Report files (PDF/CSV/JSON)."); return; }
  const fd = new FormData();
  fd.append("protocol_file", pFile);
  fd.append("report_file", rFile);
  out.innerHTML = `<div class="alert alert-info">Extracting and comparing Protocol vs Report clauses...</div>`;
  try {
    const res = await apiFetch(`${API_BASE}/suite/validation/upload-compare`, { method: "POST", body: fd });
    const d = await res.json();
    if (!res.ok) throw new Error(d.detail || "Validation comparison failed.");
    out.innerHTML = `
      <div class="alert ${d.divergences > 0 ? 'alert-warning' : 'alert-success'} mb-2">${escapeHtml(d.verdict)}</div>
      <table class="table table-sm">
        <thead><tr><th>Clause</th><th>Approved Protocol</th><th>Final Report</th><th>Status</th></tr></thead>
        <tbody>
          ${d.comparisons.map(c => `
            <tr>
              <td class="fw-semibold">${escapeHtml(c.parameter)}</td>
              <td>${escapeHtml(c.protocol_value)}</td>
              <td>${escapeHtml(c.report_value)}</td>
              <td><span class="badge ${c.status === 'MATCH' ? 'bg-green-lt text-green' : 'bg-red-lt text-red'}">${c.status}</span></td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

async function runValidationCompare() {
  const out = document.getElementById("validation-compare-output");
  if (!out) return;
  try {
    const pRaw = (document.getElementById("val-protocol-json")?.value || "").trim();
    const rRaw = (document.getElementById("val-report-json")?.value || "").trim();
    if (!pRaw || !rRaw) {
      out.innerHTML = `<div class="alert alert-warning mb-0">Please provide both Protocol and Final Report JSON clauses.</div>`;
      return;
    }
    const protocol_clauses = JSON.parse(pRaw);
    const report_clauses = JSON.parse(rRaw);
    const res = await apiFetch(`${API_BASE}/suite/validation/compare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ protocol_clauses, report_clauses })
    });
    const d = await res.json();
    out.innerHTML = `
      <div class="alert ${d.divergences > 0 ? 'alert-warning' : 'alert-success'} mb-2">${escapeHtml(d.verdict)}</div>
      <table class="table table-sm">
        <thead><tr><th>Clause</th><th>Approved Protocol</th><th>Final Report</th><th>Status</th></tr></thead>
        <tbody>
          ${d.comparisons.map(c => `
            <tr>
              <td class="fw-semibold">${escapeHtml(c.parameter)}</td>
              <td>${escapeHtml(c.protocol_value)}</td>
              <td>${escapeHtml(c.report_value)}</td>
              <td><span class="badge ${c.status === 'MATCH' ? 'bg-green-lt text-green' : 'bg-red-lt text-red'}">${c.status}</span></td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">Invalid JSON or request error: ${escapeHtml(e.message)}</div>`;
  }
}

async function loadGmpMatrix() {
  const tbody = document.getElementById("gmp-matrix-tbody");
  if (!tbody) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/gmp/matrix`, {}, 10000);
    const d = await res.json();
    const items = d.items || [];
    const pill = s => s === "PASS" ? `<span class="badge bg-green-lt text-green">✓</span>` : `<span class="badge bg-red-lt text-red">!</span>`;
    tbody.innerHTML = items.length === 0
      ? `<tr><td colspan="7" class="text-center text-secondary py-4">No GMP qualification records added yet. Add a requirement with evidence above.</td></tr>`
      : items.map(it => `
          <tr>
            <td class="fw-semibold">${escapeHtml(it.requirement)}</td>
            <td>${pill(it.site)}</td>
            <td>${pill(it.sop)}</td>
            <td>${pill(it.records)}</td>
            <td class="font-mono text-secondary" style="font-size:11px;">${escapeHtml(it.evidence_ref || "Unlinked")}</td>
            <td>${escapeHtml(it.owner)}</td>
            <td class="text-secondary">${escapeHtml(it.due_date)}</td>
          </tr>
        `).join("");
  } catch {}
}

async function addGmpItem() {
  const req = (document.getElementById("gmp-req")?.value || "").trim();
  if (!req) return;
  await apiFetch(`${API_BASE}/suite/gmp/matrix`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      requirement: req,
      site: document.getElementById("gmp-site")?.value || "PASS",
      sop: document.getElementById("gmp-sop")?.value || "PASS",
      records: document.getElementById("gmp-rec")?.value || "GAP",
      evidence_ref: (document.getElementById("gmp-evidence")?.value || "").trim() || null,
      owner: (document.getElementById("gmp-owner")?.value || "QA Lead").trim(),
      due_date: "Pending",
    })
  });
  document.getElementById("gmp-req").value = "";
  if (document.getElementById("gmp-evidence")) document.getElementById("gmp-evidence").value = "";
  loadGmpMatrix();
}

async function reviewLearnedRuleItem(ruleId, statusVal) {
  try {
    const res = await apiFetch(`${API_BASE}/suite/rules/${ruleId}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval_status: statusVal, note: `QA ${statusVal} via Rules Governance` })
    });
    if (res.ok) searchIpRules();
  } catch (e) {
    alert(e.message);
  }
}

async function searchIpRules() {
  const out = document.getElementById("ip-rules-results");
  if (!out) return;
  const q = (document.getElementById("rules-search-input")?.value || "").trim();
  try {
    const res = await apiFetch(`${API_BASE}/suite/rules/search?q=${encodeURIComponent(q)}&jurisdiction=CDSCO`, {}, 15000);
    const d = await res.json();
    const counts = d.counts || {};
    const renderRuleCard = r => {
      const isVerified = r.verification_status === "VERIFIED";
      const appCls = r.approval_status === "APPROVED" ? "bg-green-lt text-green" : (r.approval_status === "REJECTED" ? "bg-red-lt text-red" : "bg-amber-lt text-amber");
      return `
        <div class="col-md-6">
          <div class="p-3 rounded h-100" style="background:var(--bg-card-alt);border:1px solid var(--border-color);">
            <div class="d-flex justify-content-between align-items-center mb-1 gap-1 flex-wrap">
              <span class="badge bg-indigo-lt" style="font-size:10px;">${escapeHtml(r.authority)} &bull; ${escapeHtml(r.applicability?.document_type || r.target_document || "ALL")}</span>
              <div class="d-flex gap-1">
                <span class="badge ${isVerified ? 'bg-teal-lt text-teal' : 'bg-yellow-lt text-yellow'}" style="font-size:10px;">${isVerified ? "VERIFIED SOURCE" : "INFERRED GUIDANCE"}</span>
                <span class="badge ${appCls}" style="font-size:10px;">${escapeHtml(r.approval_status || "APPROVED")}</span>
              </div>
            </div>
            <div class="fw-bold mb-1" style="font-size:13px;">${escapeHtml(r.title)}</div>
            <div class="text-secondary mb-1" style="font-size:12px;">${escapeHtml(r.requirement)}</div>
            <div class="text-muted font-mono mb-2" style="font-size:10px;">Source: ${escapeHtml(r.source_file || "CDSCO")} | ${escapeHtml(r.clause_citation || "")}</div>
            <div class="d-flex gap-2">
              <button type="button" class="btn btn-outline-success btn-sm py-0" onclick="reviewLearnedRuleItem('${escapeHtml(r.rule_id)}','APPROVED')">Approve</button>
              <button type="button" class="btn btn-outline-danger btn-sm py-0" onclick="reviewLearnedRuleItem('${escapeHtml(r.rule_id)}','REJECTED')">Reject</button>
            </div>
          </div>
        </div>
      `;
    };
    out.innerHTML = `
      <div class="d-flex gap-2 flex-wrap mb-3" style="font-size:12px;">
        <span class="badge bg-teal-lt text-teal">Verified Rules: ${counts.verified || 0}</span>
        <span class="badge bg-amber-lt text-amber">Inferred Guidance (Needs Review): ${counts.inferred || 0}</span>
        <span class="badge bg-green-lt text-green">Active Approved: ${counts.approved || 0}</span>
      </div>
      <h4 class="mb-2" style="font-size:13px;">Verified Requirements</h4>
      <div class="row g-2 mb-3">${(d.verified_rules || []).slice(0, 12).map(renderRuleCard).join("") || '<div class="col-12 text-secondary">No verified matches.</div>'}</div>
      <h4 class="mb-2" style="font-size:13px;">Inferred Guidance (Requires Human Approval)</h4>
      <div class="row g-2">${(d.inferred_rules || []).slice(0, 8).map(renderRuleCard).join("") || '<div class="col-12 text-secondary">No inferred guidance matches.</div>'}</div>
    `;
  } catch (e) {
    out.innerHTML = `<div class="alert alert-danger">${escapeHtml(e.message)}</div>`;
  }
}

// -------------------------------------------------------------
// 7. INITIALIZATION
// -------------------------------------------------------------
document.addEventListener("DOMContentLoaded", () => {
  setTheme(currentTheme);

  const loginForm = document.getElementById("login-gate-form");
  if (loginForm) loginForm.addEventListener("submit", handleLoginSubmit);

  if (getAuthToken()) {
    showAuthenticatedApp();
  } else {
    showLoginGate();
  }

  const docsTbody = document.getElementById("documents-tbody");
  if (docsTbody) {
    docsTbody.innerHTML = `<tr><td colspan="7" class="text-center text-secondary py-3">No active file analyzed yet. Upload a document above to begin.</td></tr>`;
  }

  const reverifyBtn = document.getElementById("btn-run-consistency");
  if (reverifyBtn) {
    reverifyBtn.addEventListener("click", async () => {
      if (!lastUploadedFile) return;
      setProcessingUIState(lastUploadedFile.name);
      const fd = new FormData();
      fd.append("file", lastUploadedFile);
      fd.append("document_type", lastUploadedDocType || "COA");
      try {
        const data = await executeVerificationOperation(fd);
        renderStatelessUploadResult(data);
      } catch (err) {
        const box = document.getElementById("consistency-results-container");
        if (box) box.innerHTML = `<div class="alert alert-danger mb-0">${escapeHtml(err.message)}</div>`;
      }
    });
  }

  const uploadForm = document.getElementById("upload-form");
  if (uploadForm) {
    uploadForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fileInput = document.getElementById("upload-file-input");
      const docTypeSelect = document.getElementById("upload-doc-type");
      const btnUpload = document.getElementById("btn-upload-submit");
      if (!fileInput?.files || fileInput.files.length === 0) {
        alert("Please select an analytical or manufacturing file (PDF, XLSX, CSV, DOCX).");
        return;
      }
      const file = fileInput.files[0];
      setProcessingUIState(file.name);

      const formData = new FormData();
      formData.append("file", file);
      formData.append("document_type", docTypeSelect.value);

      btnUpload.disabled = true;
      btnUpload.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span> Verifying...`;
      try {
        const data = await executeVerificationOperation(formData);
        lastUploadedFile = file;
        lastUploadedDocType = docTypeSelect.value;
        fileInput.value = "";
        renderStatelessUploadResult(data);
      } catch (err) {
        const box = document.getElementById("consistency-results-container");
        if (box) box.innerHTML = `<div class="alert alert-danger mb-0">${escapeHtml(err.message)}</div>`;
      } finally {
        btnUpload.disabled = false;
        btnUpload.innerHTML = `<i class="ti ti-bolt me-1"></i> <span id="btn-upload-text">Upload &amp; Run CDSCO Verification</span>`;
      }
    });
  }
});
