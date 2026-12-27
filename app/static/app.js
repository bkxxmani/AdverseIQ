// AdversIQ Pro — CDSCO Manufacturing, Analytical QC & Regulatory Intelligence (Dark + Light Dual Theme)
const API_HOST = (window.__ADVERSEIQ_CONFIG__ && window.__ADVERSEIQ_CONFIG__.API_URL)
  ? window.__ADVERSEIQ_CONFIG__.API_URL.replace(/\/+$/, "")
  : "";
const API_BASE = `${API_HOST}/api/v1`;
let ACTIVE_JURISDICTION = sessionStorage.getItem("adversiq_mode") || "";
let activeBatchId = "";

let currentTheme = localStorage.getItem("adversiq_theme") || "light";
let lastUploadedFile = null;
let lastUploadedDocType = "AUTO";
let cachedCompilerRawOutput = "";

function getActiveModuleDomain() {
  const m = (ACTIVE_JURISDICTION || "").toUpperCase();
  if (m === "BATCH" || m === "BATCHING") return "BATCHING";
  if (m === "ANDA") return "ANDA";
  return "CDSCO";
}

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

function showModeGate() {
  const authGate = document.getElementById("auth-gate-screen");
  const modeGate = document.getElementById("mode-gate-screen");
  const shell = document.getElementById("app-main-shell");
  if (authGate) authGate.classList.add("hidden");
  if (shell) shell.classList.add("hidden");
  if (modeGate) modeGate.classList.remove("hidden");
  const user = sessionStorage.getItem("adversiq_user") || "analyst";
  const pill = document.getElementById("mode-gate-user-pill");
  if (pill) pill.innerHTML = `<i class="ti ti-user-check me-1"></i> ${escapeHtml(user)}`;
}

function applyModeBadge(mode) {
  const m = (mode || "CDSCO").toUpperCase();
  const domain = m === "BATCH" ? "BATCHING" : "REGULATORY";
  const shell = document.getElementById("app-main-shell");
  if (shell) shell.setAttribute("data-module", domain);

  const regNav = document.getElementById("sidebar-nav-regulatory");
  const batchNav = document.getElementById("sidebar-nav-batching");
  if (regNav) regNav.classList.toggle("hidden", domain === "BATCHING");
  if (batchNav) batchNav.classList.toggle("hidden", domain !== "BATCHING");

  // Segregate CDSCO vs ANDA inside Regulatory
  const isAnda = m === "ANDA";
  document.getElementById("nav-reg-cdsco")?.classList.toggle("hidden", isAnda);
  document.getElementById("nav-reg-anda")?.classList.toggle("hidden", !isAnda);
  document.getElementById("nav-reg-submissions")?.classList.toggle("hidden", isAnda);
  document.getElementById("nav-reg-ip-rules")?.classList.toggle("hidden", isAnda);
  document.getElementById("qa-reg-cdsco")?.classList.toggle("hidden", isAnda);
  document.getElementById("qa-reg-anda")?.classList.toggle("hidden", !isAnda);
  document.getElementById("active-batch-select")?.classList.toggle("hidden", domain !== "BATCHING");

  const modName = document.getElementById("sidebar-module-name");
  if (modName) {
    modName.textContent = m === "BATCH" ? "Batching Module" : (m === "ANDA" ? "Regulatory (ANDA)" : "Regulatory (CDSCO)");
  }

  const searchInput = document.getElementById("global-search-input");
  if (searchInput) {
    searchInput.placeholder = domain === "BATCHING"
      ? "Search batch documents, projects, or findings... (Ctrl + K)"
      : "Search regulatory dossiers, rules, or findings... (Ctrl + K)";
  }

  const badge = document.getElementById("active-track-badge");
  const regDashBadge = document.getElementById("reg-dash-track-badge");
  const uploadTitle = document.getElementById("upload-box-title");
  const uploadBtn = document.getElementById("btn-upload-text");

  if (m === "ANDA") {
    if (badge) {
      badge.className = "badge bg-indigo-lt text-indigo px-2 py-1";
      badge.innerHTML = `<i class="ti ti-file-certificate me-1"></i> ANDA &bull; RLD &bull; eCTD`;
    }
    if (regDashBadge) regDashBadge.innerHTML = `<i class="ti ti-file-certificate me-1"></i> Regulatory Module &bull; ANDA (US FDA)`;
    if (uploadTitle) uploadTitle.innerHTML = `<i class="ti ti-cloud-upload text-indigo"></i> Upload Document for ANDA Verification`;
    if (uploadBtn) uploadBtn.textContent = "Upload & Run ANDA Verification";
  } else if (m === "BATCH") {
    if (badge) {
      badge.className = "badge bg-teal-lt text-teal px-2 py-1";
      badge.innerHTML = `<i class="ti ti-box me-1"></i> BATCHING &bull; Market Gate`;
    }
    if (uploadTitle) uploadTitle.innerHTML = `<i class="ti ti-cloud-upload text-teal"></i> Upload Batch Record for Verification`;
    if (uploadBtn) uploadBtn.textContent = "Upload & Run Batch Verification";
  } else {
    if (badge) {
      badge.className = "badge bg-indigo-lt text-indigo px-2 py-1";
      badge.innerHTML = `<i class="ti ti-shield-check me-1"></i> CDSCO &bull; Schedule M &bull; IP`;
    }
    if (regDashBadge) regDashBadge.innerHTML = `<i class="ti ti-certificate me-1"></i> Regulatory Module &bull; CDSCO (India)`;
    if (uploadTitle) uploadTitle.innerHTML = `<i class="ti ti-cloud-upload text-indigo"></i> Upload Document for CDSCO / GMP Verification`;
    if (uploadBtn) uploadBtn.textContent = "Upload & Run CDSCO Verification";
  }
}

function selectAppMode(mode) {
  ACTIVE_JURISDICTION = (mode || "CDSCO").toUpperCase();
  sessionStorage.setItem("adversiq_mode", ACTIVE_JURISDICTION);
  activeBatchId = "";
  const modeGate = document.getElementById("mode-gate-screen");
  const shell = document.getElementById("app-main-shell");
  if (modeGate) modeGate.classList.add("hidden");
  if (shell) shell.classList.remove("hidden");
  applyModeBadge(ACTIVE_JURISDICTION);

  if (ACTIVE_JURISDICTION === "BATCH") {
    switchSuiteView("view-batch-mgmt");
    loadBatchesList().then(() => loadBatchWorkspace());
    loadBatchProjects();
  } else if (ACTIVE_JURISDICTION === "ANDA") {
    switchSuiteView("view-anda-suite");
    loadANDAProjects();
  } else {
    switchSuiteView("view-cdsco-suite");
    loadCDSCOAssessments();
  }
}

function showAuthenticatedApp() {
  const gate = document.getElementById("auth-gate-screen");
  const modeGate = document.getElementById("mode-gate-screen");
  const shell = document.getElementById("app-main-shell");
  if (gate) gate.classList.add("hidden");

  const user = sessionStorage.getItem("adversiq_user") || "analyst";
  const pill = document.getElementById("auth-user-pill");
  if (pill) pill.textContent = user;
  const avatar = document.getElementById("auth-user-avatar");
  if (avatar) avatar.textContent = (user.slice(0, 2) || "AN").toUpperCase();
  ["dash-welcome-user", "batch-dash-welcome-user"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = user.charAt(0).toUpperCase() + user.slice(1);
  });
  updateDashboardClock();

  checkBackendHealth();

  if (!ACTIVE_JURISDICTION) {
    showModeGate();
  } else {
    if (modeGate) modeGate.classList.add("hidden");
    if (shell) shell.classList.remove("hidden");
    applyModeBadge(ACTIVE_JURISDICTION);
    if (ACTIVE_JURISDICTION === "BATCH") {
      switchSuiteView("view-batch-dashboard");
      loadBatchesList().then(() => loadBatchWorkspace());
    } else {
      switchSuiteView("view-dashboard");
    }
  }
}

function showLoginGate(errMsg = "") {
  const gate = document.getElementById("auth-gate-screen");
  const modeGate = document.getElementById("mode-gate-screen");
  const shell = document.getElementById("app-main-shell");
  if (shell) shell.classList.add("hidden");
  if (modeGate) modeGate.classList.add("hidden");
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
  sessionStorage.removeItem("adversiq_mode");
  ACTIVE_JURISDICTION = "";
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

  const activeSidebarId = getActiveModuleDomain() === "BATCHING" ? "sidebar-nav-batching" : "sidebar-nav-regulatory";
  const activeSidebar = document.getElementById(activeSidebarId);
  document.querySelectorAll(".suite-nav-item").forEach(n => n.classList.remove("active"));
  const activeNav = navEl || activeSidebar?.querySelector(`.suite-nav-item[data-view="${viewId}"]`);
  if (activeNav) activeNav.classList.add("active");

  toggleMobileDrawer(false);

  if (viewId === "view-dashboard" || viewId === "view-batch-dashboard") {
    loadSuiteOverview();
    if (viewId === "view-batch-dashboard") {
      loadBatchesList().then(() => loadBatchWorkspace());
    }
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
    const dom = getActiveModuleDomain();
    const res = await apiFetch(`${API_BASE}/suite/quality/events?event_type=${encodeURIComponent(activeQualityType)}&module_domain=${encodeURIComponent(dom)}`, {}, 10000);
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
      module_domain: getActiveModuleDomain(),
    })
  });
  document.getElementById("qe-title").value = "";
  loadQualityEvents();
}

async function loadBatchMgmt() {
  const tbody = document.getElementById("batch-mgmt-tbody");
  if (!tbody) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/batches?module_domain=BATCHING`, {}, 10000);
    const d = await res.json();
    const batches = d.batches || [];
    tbody.innerHTML = batches.length === 0
      ? `<tr><td colspan="7" class="text-center text-secondary py-4">No batches created yet. Upload a document in Batch QC / Lab to initialize a batch workspace.</td></tr>`
      : batches.map(b => `
          <tr style="font-size:12px;">
            <td class="font-mono fw-semibold">${escapeHtml(b.batch_number)}</td>
            <td>${escapeHtml(b.product_name)}</td>
            <td><span class="badge ${b.status === 'COMPLETED' ? 'bg-green-lt text-green' : 'bg-amber-lt text-amber'}">${escapeHtml(b.status)}</span></td>
            <td>${b.doc_count}</td>
            <td>${b.finding_count}</td>
            <td class="text-secondary">${escapeHtml(b.created_at)}</td>
            <td class="text-end"><button class="btn btn-sm btn-outline-indigo" onclick="activeBatchId='${escapeHtml(b.id)}'; switchSuiteView('view-batch-dashboard')">Open Workspace</button></td>
          </tr>
        `).join("");
  } catch {}
}

async function loadSubmissionsView() {
  const tbody = document.getElementById("submissions-tbody");
  if (!tbody) return;
  try {
    const res = await apiFetch(`${API_BASE}/suite/batches?module_domain=REGULATORY`, {}, 10000);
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
  const dom = getActiveModuleDomain();
  if (dom === "REGULATORY") {
    try {
      const res = await apiFetch(`${API_BASE}/suite/batches?module_domain=REGULATORY`, {}, 10000);
      const d = await res.json();
      const cases = d.batches || [];
      if (cases.length === 0) {
        body.innerHTML = `<div class="text-secondary">No Regulatory verification reports yet. Verify a regulatory document or CDSCO/ANDA dossier to generate reports.</div>`;
        return;
      }
      body.innerHTML = `
        <div class="mb-3 fw-semibold">Regulatory Verification Reports (${cases.length} Dossiers)</div>
        <div class="table-responsive">
          <table class="table table-vcenter mb-0">
            <thead><tr><th>Dossier Ref</th><th>Product</th><th>Documents</th><th>Findings</th><th>Status</th></tr></thead>
            <tbody>
              ${cases.map(c => `
                <tr>
                  <td class="font-mono fw-semibold">${escapeHtml(c.case_number)}</td>
                  <td>${escapeHtml(c.product_name)}</td>
                  <td>${c.doc_count}</td>
                  <td>${c.finding_count}</td>
                  <td><span class="badge ${c.finding_count === 0 ? 'bg-green-lt text-green' : 'bg-amber-lt text-amber'}">${escapeHtml(c.status)}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      `;
    } catch {}
    return;
  }
  if (!activeBatchId) {
    body.innerHTML = `<div class="text-secondary">Select a Batch Workspace on the Batching Dashboard to view its consolidated release report.</div>`;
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
  try {
    const dom = getActiveModuleDomain();
    const res = await apiFetch(`${API_BASE}/suite/overview?module_domain=${encodeURIComponent(dom)}`, {}, 10000);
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
    const res = await apiFetch(`${API_BASE}/suite/batches?module_domain=BATCHING`, {}, 10000);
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
  if (getActiveModuleDomain() === "BATCHING") {
    switchSuiteView("view-integrity");
    return;
  }
  const rulesInput = document.getElementById("rules-search-input");
  if (rulesInput) rulesInput.value = q;
  switchSuiteView("view-ip-rules");
}

function formatShortDateTime(isoOrStr) {
  if (!isoOrStr) return "-";
  const d = new Date(isoOrStr);
  if (isNaN(d.getTime())) return String(isoOrStr);
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) + ", " +
    d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: true });
}

function updateDashboardClock() {
  const now = new Date();
  const dStr = now.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
  const tStr = now.toLocaleDateString("en-US", { weekday: "short" }) + ", " +
    now.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: true });
  ["dash-date-str", "batch-dash-date-str"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = dStr;
  });
  ["dash-time-str", "batch-dash-time-str"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = tStr;
  });
}

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    document.getElementById("global-search-input")?.focus();
  }
});

function buildSparklineSvg(strokeColor) {
  return `<svg width="64" height="26" viewBox="0 0 64 26" fill="none" aria-hidden="true">
    <path d="M2 20 C12 20, 16 12, 24 14 C32 16, 38 7, 46 10 C53 12, 57 5, 62 4" stroke="${strokeColor}" stroke-width="2" stroke-linecap="round"/>
  </svg>`;
}

// -------------------------------------------------------------
// 4. REAL DB-DRIVEN SESSION OVERVIEW (ZERO STATIC DATA)
// -------------------------------------------------------------
async function loadSuiteOverview() {
  updateDashboardClock();
  const dom = getActiveModuleDomain();
  const isBatch = dom === "BATCHING";
  try {
    const res = await apiFetch(`${API_BASE}/suite/overview?module_domain=${encodeURIComponent(dom)}`, {}, 10000);
    if (!res.ok) return;
    const data = await res.json();
    const k = data.kpis || {};

    const totalBatches = k.total_batches || 0;
    const docsVerified = k.documents_verified || 0;
    const passCount = k.compliant_records || 0;
    const failCount = k.non_compliant_records || 0;
    const critCount = k.critical_findings || 0;
    const totalFindings = k.total_findings || 0;

    ["topbar-alerts-badge", isBatch ? "sidebar-alerts-badge-batch" : "sidebar-alerts-badge-reg"].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.textContent = String(totalFindings);
    });

    const grid = document.getElementById(isBatch ? "batch-dashboard-kpi-grid" : "dashboard-kpi-grid");
    if (grid) {
      const totalEval = passCount + failCount;
      const compRate = totalEval > 0 ? Math.round((passCount / totalEval) * 100) + "%" : "—";
      const cards = [
        { lbl: isBatch ? "Batch Documents" : "Regulatory Documents", val: docsVerified, icon: "ti-file-text", bg: "bg-blue-lt text-blue", spark: "#4F46E5" },
        { lbl: isBatch ? "Active Batches" : "Active Dossiers", val: totalBatches, icon: isBatch ? "ti-building-factory-2" : "ti-certificate", bg: "bg-teal-lt text-teal", spark: "#0D9488" },
        { lbl: "Open Findings", val: totalFindings, icon: "ti-alert-triangle", bg: "bg-amber-lt text-amber", spark: "#F59E0B" },
        { lbl: "Compliance Score", val: compRate, icon: "ti-circle-check", bg: "bg-green-lt text-green", spark: "#10B981" },
      ];
      grid.innerHTML = cards.map(c => `
        <div class="dash-kpi-card">
          <div class="dash-kpi-left">
            <div class="kpi-icon ${c.bg}"><i class="ti ${c.icon}"></i></div>
            <div>
              <div class="kpi-lbl">${c.lbl}</div>
              <div class="kpi-val">${c.val}</div>
            </div>
          </div>
          ${buildSparklineSvg(c.spark)}
        </div>
      `).join("");
    }

    const donutHost = document.getElementById(isBatch ? "batch-dash-compliance-overview" : "dash-compliance-overview");
    if (donutHost) {
      const totalEval = passCount + failCount;
      const passPct = totalEval > 0 ? Math.round((passCount / totalEval) * 100) : 0;
      const failPct = totalEval > 0 ? 100 - passPct : 0;
      const radius = 52;
      const circumference = 2 * Math.PI * radius;
      const passArc = totalEval > 0 ? (passPct / 100) * circumference : 0;
      const failArc = totalEval > 0 ? circumference - passArc : 0;

      donutHost.innerHTML = `
        <div class="compliance-donut-grid">
          <div class="position-relative d-inline-flex align-items-center justify-content-center" style="width:140px;height:140px;">
            <svg width="140" height="140" viewBox="0 0 140 140">
              <circle cx="70" cy="70" r="${radius}" fill="none" stroke="var(--bg-card-alt)" stroke-width="16"/>
              ${totalEval > 0 ? `
                <circle cx="70" cy="70" r="${radius}" fill="none" stroke="#EF4444" stroke-width="16"
                  stroke-dasharray="${failArc} ${circumference}" stroke-dashoffset="${-passArc}" transform="rotate(-90 70 70)"/>
                <circle cx="70" cy="70" r="${radius}" fill="none" stroke="#10B981" stroke-width="16"
                  stroke-dasharray="${passArc} ${circumference}" stroke-linecap="round" transform="rotate(-90 70 70)"/>
              ` : ""}
            </svg>
            <div class="position-absolute text-center">
              <div style="font-size:22px;font-weight:700;line-height:1.1;">${passPct}%</div>
              <div class="text-secondary" style="font-size:10.5px;">${isBatch ? "Batch<br>Readiness" : "Regulatory<br>Readiness"}</div>
            </div>
          </div>
          <div style="min-width:170px;flex:1;max-width:220px;">
            <div class="compliance-legend-row">
              <span><span class="compliance-dot" style="background:#10B981;"></span>Compliant</span>
              <span class="fw-semibold font-mono">${passCount} <span class="text-secondary ms-2">${passPct}%</span></span>
            </div>
            <div class="compliance-legend-row">
              <span><span class="compliance-dot" style="background:#EF4444;"></span>Non-Compliant</span>
              <span class="fw-semibold font-mono">${failCount} <span class="text-secondary ms-2">${failPct}%</span></span>
            </div>
          </div>
        </div>
        <div class="compliance-insight-bar">
          <span><i class="ti ti-shield-check text-green me-2"></i>${totalEval > 0 ? `${passCount} of ${totalEval} ${isBatch ? "batch" : "regulatory"} documents passed checks.` : `Upload and verify ${isBatch ? "batch" : "regulatory"} documents to compute rate.`}</span>
          <a href="#" class="text-blue text-decoration-none" onclick="switchSuiteView('view-qc-studio');return false;"><i class="ti ti-arrow-up-right"></i></a>
        </div>
      `;
    }

    const tbody = document.getElementById(isBatch ? "batch-dash-recent-verifications-tbody" : "dash-recent-verifications-tbody");
    if (tbody) {
      const rows = (data.recent_verifications || []).slice(0, 6);
      tbody.innerHTML = rows.length === 0
        ? `<tr><td colspan="5" class="text-center text-secondary py-4">No ${isBatch ? "batch" : "regulatory"} documents verified yet.</td></tr>`
        : rows.map(r => `
            <tr>
              <td class="fw-semibold">${escapeHtml(r.file_name)}</td>
              <td><span class="badge bg-indigo-lt">${escapeHtml(r.document_type)}</span></td>
              <td><span class="badge ${r.verdict === 'PASS' ? 'bg-green-lt text-green' : 'bg-red-lt text-red'}">${escapeHtml(r.verdict)}</span></td>
              <td class="text-secondary font-mono" style="font-size:12px;">${escapeHtml(formatShortDateTime(r.timestamp))}</td>
              <td><button type="button" class="btn btn-sm btn-outline-secondary" onclick="switchSuiteView('view-integrity')">View</button></td>
            </tr>
          `).join("");
    }

    const ins = document.getElementById(isBatch ? "batch-dash-ai-insights" : "dash-ai-insights");
    if (ins) {
      const fList = (data.ai_insights || []).slice(0, 6);
      ins.innerHTML = fList.length === 0
        ? `<tr><td colspan="3" class="text-center text-secondary py-4">No findings logged yet.</td></tr>`
        : fList.map(i => {
            const sev = (i.severity || "MAJOR").toUpperCase();
            const sevCls = sev === "CRITICAL" ? "bg-red-lt text-red" : (sev === "MINOR" ? "bg-indigo-lt" : "bg-amber-lt text-amber");
            return `
              <tr>
                <td>${escapeHtml(i.text)}</td>
                <td><span class="badge ${sevCls}">${escapeHtml(sev)}</span></td>
                <td class="text-secondary font-mono" style="font-size:12px;white-space:nowrap;">${escapeHtml(i.time || "-")}</td>
              </tr>
            `;
          }).join("");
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
  ["compilation-verdict-banner", "visual-evidence-viewer-panel", "active-doc-inspection-panel", "calculation-breakdown-panel"].forEach(id => {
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
  formData.set("module_domain", getActiveModuleDomain());
  if (activeBatchId && getActiveModuleDomain() === "BATCHING") formData.set("case_id", activeBatchId);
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
        const issueText = d.reason || d.description || "";
        const fixText = d.rectification || d.impact || "";
        return `
          <div class="col-md-6">
            <div class="flash-error-card p-3 h-100" style="border-left: 4px solid ${isErr ? '#ef4444' : '#f59e0b'};">
              <div class="d-flex justify-content-between align-items-center mb-2">
                <span class="badge ${isErr ? 'bg-red-lt text-red' : 'bg-yellow-lt text-yellow'} font-mono">${escapeHtml(d.code)} &bull; ${escapeHtml(d.category)}</span>
                <span class="text-secondary font-mono" style="font-size:11px;">${escapeHtml(d.doc_a)} P.${d.page_a || 1}</span>
              </div>
              <div class="fw-bold mb-2" style="font-size:14px;">${escapeHtml(d.title)}</div>
              ${issueText ? `<div class="p-2 rounded mb-2" style="background:var(--bg-card-alt);font-size:12px;"><strong>Error:</strong> ${escapeHtml(issueText)}</div>` : ""}
              ${fixText ? `<div class="p-2 rounded" style="background:var(--accent-success-soft);color:var(--accent-success-text);font-size:12px;"><strong>How to Correct:</strong> ${escapeHtml(fixText)}</div>` : ""}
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
  const paramsList = data.parameters || [];
  const numericParams = paramsList.filter(p => p.normalized_numeric_value !== null && p.normalized_numeric_value !== undefined);

  if (!cb.has_hplc && !cb.has_tlc && numericParams.length === 0) {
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

    const suitTableHtml = peaks.length > 0 ? `
      <div class="table-responsive mt-3">
        <table class="table table-vcenter mb-0" style="font-size:12px;">
          <thead><tr><th>Peak</th><th>RT (min)</th><th>Area</th><th>Plates (N &ge; 2000)</th><th>Tailing (T &le; 2.0)</th><th>Resolution (Rs &ge; 1.5)</th></tr></thead>
          <tbody>
            ${peaks.map(pk => {
              const nOk = !pk.theoretical_plates || pk.theoretical_plates >= 2000;
              const tOk = !pk.tailing_factor || pk.tailing_factor <= 2.0;
              const rOk = !pk.resolution || pk.resolution === 0 || pk.resolution >= 1.5;
              return `
                <tr>
                  <td class="fw-semibold">${escapeHtml(pk.peak_name || `Peak ${pk.peak_number}`)}</td>
                  <td class="font-mono">${pk.retention_time ?? "-"}</td>
                  <td class="font-mono">${(pk.peak_area || 0).toLocaleString()}</td>
                  <td class="font-mono ${nOk ? 'text-success' : 'text-danger fw-bold'}">${pk.theoretical_plates ?? "-"} ${nOk ? "" : "(FAIL)"}</td>
                  <td class="font-mono ${tOk ? 'text-success' : 'text-danger fw-bold'}">${pk.tailing_factor ?? "-"} ${tOk ? "" : "(FAIL)"}</td>
                  <td class="font-mono ${rOk ? 'text-success' : 'text-danger fw-bold'}">${pk.resolution ?? "-"} ${rOk ? "" : "(FAIL)"}</td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      </div>
    ` : "";

    html += `
      <div class="p-3 rounded mb-2" style="background:var(--bg-card-alt);border:1px solid var(--border-color);">
        ${stepsHtml || '<span class="text-secondary">Peak integration rows extracted.</span>'}
      </div>
      ${compareHtml}
      ${svgHtml}
      ${suitTableHtml}
      ${inferenceHtml}
    `;
  }

  if (cb.has_tlc && Array.isArray(cb.tlc)) {
    html += cb.tlc.map(t => {
      const calcRf = Number(t.calculated_rf || 0);
      const repRf = t.reported_rf !== null && t.reported_rf !== undefined ? Number(t.reported_rf) : null;
      const deltaRf = repRf !== null ? Math.abs(calcRf - repRf).toFixed(4) : "0.0000";
      const rfOk = repRf === null || Math.abs(calcRf - repRf) <= 0.01;
      const frontY = 25;
      const baseY = 175;
      const plateH = baseY - frontY;
      const spotY = Math.max(frontY, Math.min(baseY, baseY - calcRf * plateH));
      const specTopY = baseY - 0.60 * plateH;
      const specBotY = baseY - 0.50 * plateH;

      return `
        <div class="p-3 rounded mt-3" style="background:var(--bg-card-alt);border:1px solid var(--border-color);">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <span class="fw-bold text-uppercase" style="font-size:11px;">TLC Retardation Factor (Rf) &amp; Virtual Plate</span>
            <span class="badge ${rfOk ? 'bg-green-lt text-green' : 'bg-red-lt text-red'} font-mono">Delta Rf: ${deltaRf}</span>
          </div>
          <div class="row g-3 align-items-center">
            <div class="col-md-5 text-center">
              <svg viewBox="0 0 220 200" style="max-height:190px;width:100%;">
                <rect x="45" y="15" width="130" height="175" rx="6" fill="#ffffff" stroke="#94a3b8" stroke-width="1.5"/>
                <rect x="47" y="${specTopY}" width="126" height="${specBotY - specTopY}" fill="rgba(16,185,129,0.14)" />
                <line x1="50" y1="${frontY}" x2="170" y2="${frontY}" stroke="#0284c7" stroke-width="1.5" stroke-dasharray="4 3"/>
                <text x="176" y="${frontY + 4}" font-size="9" fill="#0284c7" font-family="monospace">Front (${t.solvent_front_mm}mm)</text>
                <line x1="50" y1="${baseY}" x2="170" y2="${baseY}" stroke="#64748b" stroke-width="1.5"/>
                <text x="176" y="${baseY + 3}" font-size="9" fill="#64748b" font-family="monospace">Origin (0mm)</text>
                <circle cx="110" cy="${spotY}" r="9" fill="${rfOk ? '#0f766e' : '#dc2626'}" fill-opacity="0.85"/>
                <text x="110" y="${spotY - 13}" text-anchor="middle" font-size="10" font-family="monospace" fill="currentColor">Rf ${calcRf.toFixed(4)}</text>
              </svg>
            </div>
            <div class="col-md-7">
              <div class="p-2 rounded mb-2" style="background:var(--bg-card);border:1px solid var(--border-color);font-size:12px;">
                <strong>${escapeHtml(t.sample_id || "TLC Sample")}</strong><br/>
                <code style="font-size:12px;">${escapeHtml(t.formula)}</code>
              </div>
              <div class="row g-2">
                <div class="col-4"><div class="p-2 rounded" style="background:var(--bg-card);border:1px solid var(--border-color);"><div class="text-secondary" style="font-size:10px;">Calculated Rf</div><div class="fw-bold font-mono text-indigo">${calcRf.toFixed(4)}</div></div></div>
                <div class="col-4"><div class="p-2 rounded" style="background:var(--bg-card);border:1px solid var(--border-color);"><div class="text-secondary" style="font-size:10px;">Reported Rf</div><div class="fw-bold font-mono">${repRf !== null ? repRf.toFixed(4) : "N/A"}</div></div></div>
                <div class="col-4"><div class="p-2 rounded" style="background:var(--bg-card);border:1px solid var(--border-color);"><div class="text-secondary" style="font-size:10px;">Delta</div><div class="fw-bold font-mono ${rfOk ? 'text-success' : 'text-danger'}">${deltaRf}</div></div></div>
              </div>
            </div>
          </div>
        </div>
      `;
    }).join("");
  }

  if (!cb.has_hplc && !cb.has_tlc && numericParams.length > 0) {
    if (badge) {
      badge.className = "badge bg-indigo-lt font-mono";
      badge.textContent = `${numericParams.length} Numeric Fields`;
    }
    html += `
      <div class="table-responsive">
        <table class="table table-vcenter mb-0" style="font-size:12px;">
          <thead><tr><th>Parameter</th><th>Raw Value</th><th>Normalized Numeric</th><th>Unit</th><th>Page</th></tr></thead>
          <tbody>
            ${numericParams.slice(0, 12).map(p => `
              <tr>
                <td class="fw-semibold">${escapeHtml(p.canonical_key)}</td>
                <td>${escapeHtml(p.raw_value)}</td>
                <td class="font-mono fw-bold text-indigo">${p.normalized_numeric_value}</td>
                <td class="font-mono">${escapeHtml(p.unit || "-")}</td>
                <td class="font-mono">P.${p.page_number || 1}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  body.innerHTML = html;
  panel.classList.remove("hidden");
}

let _visualPdfDoc = null;
let _visualPdfPage = 1;
let _visualDiags = [];

async function renderVisualPdfPage(pageNum, highlightIdx = -1) {
  if (!_visualPdfDoc) return;
  const total = _visualPdfDoc.numPages || 1;
  _visualPdfPage = Math.max(1, Math.min(total, pageNum));
  const lbl = document.getElementById("visual-pdf-page-label");
  if (lbl) lbl.textContent = `Page ${_visualPdfPage} / ${total}`;

  const page = await _visualPdfDoc.getPage(_visualPdfPage);
  const viewport = page.getViewport({ scale: 1.35 });
  const canvas = document.getElementById("pdf-render-canvas");
  const overlays = document.getElementById("pdf-red-overlays");
  if (!canvas || !overlays) return;

  canvas.width = viewport.width;
  canvas.height = viewport.height;
  const ctx = canvas.getContext("2d");
  await page.render({ canvasContext: ctx, viewport }).promise;

  overlays.innerHTML = "";
  let fallbackSlot = 0;
  let activeBox = null;
  _visualDiags.forEach((d, idx) => {
    const targetPage = Number(d.page_a || 1);
    if (targetPage !== _visualPdfPage) return;

    let [x0, y0, x1, y1] = Array.isArray(d.bbox) && d.bbox.length >= 4
      ? d.bbox.map(Number)
      : [0, 0, 0, 0];

    if (!isFinite(x0) || !isFinite(y0) || !isFinite(x1) || !isFinite(y1) || x1 <= x0 || y1 <= y0) {
      const top = Math.min(0.86, 0.04 + fallbackSlot * 0.055);
      x0 = 0.04;
      y0 = top;
      x1 = 0.96;
      y1 = top + 0.04;
      fallbackSlot += 1;
    }

    const box = document.createElement("div");
    const isActive = idx === highlightIdx;
    box.className = "pdf-red-box" + (isActive ? " active-pulse" : "");
    box.style.left = `${(Math.max(0, x0) * 100).toFixed(2)}%`;
    box.style.top = `${(Math.max(0, y0) * 100).toFixed(2)}%`;
    box.style.width = `${Math.max(6, (x1 - x0) * 100).toFixed(2)}%`;
    box.style.height = `${Math.max(2.6, (y1 - y0) * 100).toFixed(2)}%`;
    box.title = `#${idx + 1} ${d.title || ""}: ${d.reason || d.description || ""}`;
    box.onclick = () => focusVisualFinding(idx);

    const tag = document.createElement("span");
    tag.className = "pdf-error-tag";
    tag.textContent = `#${idx + 1} ${d.code || "ERR"}`;
    box.appendChild(tag);

    overlays.appendChild(box);
    if (isActive) activeBox = box;
  });

  if (activeBox) {
    activeBox.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

function changeVisualPdfPage(delta) {
  if (_visualPdfDoc) renderVisualPdfPage(_visualPdfPage + delta);
}

function focusVisualFinding(idx) {
  const d = _visualDiags[idx];
  if (!d) return;
  document.querySelectorAll("#visual-error-sidebar .visual-error-card").forEach((el, i) => {
    el.classList.toggle("active", i === idx);
  });
  if (_visualPdfDoc) {
    renderVisualPdfPage(d.page_a || 1, idx);
  }
  const docxWrap = document.getElementById("docx-preview-container");
  if (docxWrap && !docxWrap.classList.contains("hidden") && d.block_id) {
    docxWrap.querySelectorAll(".docx-block-error").forEach(el => el.style.boxShadow = "");
    const target = docxWrap.querySelector(`[data-block-id="${CSS.escape(d.block_id)}"]`);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      target.style.boxShadow = "0 0 0 4px rgba(239, 68, 68, 0.4)";
    }
  }
}

async function renderVisualEvidenceViewer(data) {
  const panel = document.getElementById("visual-evidence-viewer-panel");
  const pdfStage = document.getElementById("pdf-canvas-stage");
  const docxWrap = document.getElementById("docx-preview-container");
  const fallback = document.getElementById("visual-fallback-msg");
  const sidebar = document.getElementById("visual-error-sidebar");
  if (!panel || !sidebar) return;

  _visualDiags = (data.compiler_diagnostics && data.compiler_diagnostics.diagnostics) || data.diagnostics || [];
  _visualPdfDoc = null;

  panel.classList.remove("hidden");
  [pdfStage, docxWrap, fallback].forEach(el => el && el.classList.add("hidden"));

  sidebar.innerHTML = _visualDiags.length === 0
    ? `<div class="alert alert-success mb-0">0 errors to highlight. Document passed visual inspection.</div>`
    : _visualDiags.map((d, idx) => `
        <div class="visual-error-card ${idx === 0 ? "active" : ""}" onclick="focusVisualFinding(${idx})">
          <div class="d-flex justify-content-between align-items-center mb-1">
            <span class="badge bg-red-lt text-red font-mono">#${idx + 1} &bull; ${escapeHtml(d.code)} &bull; P.${d.page_a || 1}</span>
            <span class="badge bg-secondary-lt" style="font-size:10px;">${escapeHtml(d.source_type || "RULE")}</span>
          </div>
          <div class="fw-bold mb-1" style="font-size:13px;">${escapeHtml(d.title)}</div>
          <div class="text-secondary mb-1" style="font-size:12px;"><strong>Reason:</strong> ${escapeHtml(d.reason || d.description || "")}</div>
          <div class="text-teal" style="font-size:12px;"><strong>Rectification:</strong> ${escapeHtml(d.rectification || "Review and attach missing evidence.")}</div>
        </div>
      `).join("");

  const fmt = (data.file_format || (data.file_name || "").split(".").pop() || "").toUpperCase();
  if (fmt === "PDF" && data.document_id && window.pdfjsLib) {
    pdfStage.classList.remove("hidden");
    pdfjsLib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
    try {
      const token = getAuthToken();
      const resp = await fetch(`${API_BASE}/documents/${data.document_id}/file`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {}
      });
      if (!resp.ok) throw new Error("PDF stream unavailable");
      const buf = await resp.arrayBuffer();
      _visualPdfDoc = await pdfjsLib.getDocument({ data: buf }).promise;
      const firstErrPage = _visualDiags.length > 0 ? (_visualDiags[0].page_a || 1) : 1;
      await renderVisualPdfPage(firstErrPage, _visualDiags.length > 0 ? 0 : -1);
    } catch (e) {
      pdfStage.classList.add("hidden");
      if (fallback) {
        fallback.textContent = `Could not render PDF preview: ${e.message}`;
        fallback.classList.remove("hidden");
      }
    }
  } else if (fmt === "DOCX" && (data.preview_html || data.document_id)) {
    docxWrap.classList.remove("hidden");
    let htmlStr = data.preview_html || "";
    if (!htmlStr && data.document_id) {
      const r = await apiFetch(`${API_BASE}/documents/${data.document_id}/preview-html`);
      if (r.ok) {
        const j = await r.json();
        htmlStr = j.html || "";
      }
    }
    docxWrap.innerHTML = htmlStr || "<div class='text-secondary'>Empty Word document.</div>";
    _visualDiags.forEach(d => {
      if (d.block_id) {
        const blk = docxWrap.querySelector(`[data-block-id="${CSS.escape(d.block_id)}"]`);
        if (blk) blk.classList.add("docx-block-error");
      }
    });
  } else if (fallback) {
    fallback.classList.remove("hidden");
  }
}

function renderStatelessUploadResult(data) {
  if (!data) return;
  renderCompilerDiagnostics(data.compiler_diagnostics || data);
  renderVisualEvidenceViewer(data);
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
    const aiNote = data.ai_summary ? `<div class="mt-2 pt-2 border-top"><strong>AI QA Narrative:</strong> ${escapeHtml(data.ai_summary)}</div>` : "";
    box.innerHTML = diags.length === 0
      ? `<div class="alert alert-success mb-0">Compliant: 0 discrepancies detected in <strong>${escapeHtml(data.file_name)}</strong> under CDSCO / IP rules.${aiNote}</div>`
      : `<div class="alert alert-danger mb-0"><strong>${diags.length}</strong> issue(s) flagged in <strong>${escapeHtml(data.file_name)}</strong>. See Error Cards below.${aiNote}</div>`;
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
    const dom = getActiveModuleDomain();
    const res = await apiFetch(`${API_BASE}/suite/integrity/versions?module_domain=${encodeURIComponent(dom)}`, {}, 10000);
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
  const dropzone = document.getElementById("upload-dropzone");
  const fileInputEl = document.getElementById("upload-file-input");
  const selectedPill = document.getElementById("upload-selected-file-pill");

  function updateSelectedFilePill(file) {
    if (!selectedPill) return;
    if (!file) {
      selectedPill.classList.add("hidden");
      selectedPill.innerHTML = "";
      return;
    }
    const kb = Math.max(1, Math.round(file.size / 1024));
    selectedPill.classList.remove("hidden");
    selectedPill.innerHTML = `<i class="ti ti-file-check"></i> ${escapeHtml(file.name)} (${kb} KB)`;
  }

  if (fileInputEl) {
    fileInputEl.addEventListener("change", () => {
      updateSelectedFilePill(fileInputEl.files?.[0]);
    });
  }

  if (dropzone && fileInputEl) {
    ["dragenter", "dragover"].forEach(ev => {
      dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropzone.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach(ev => {
      dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropzone.classList.remove("drag-over");
      });
    });
    dropzone.addEventListener("drop", (e) => {
      const files = e.dataTransfer?.files;
      if (files && files.length > 0) {
        fileInputEl.files = files;
        updateSelectedFilePill(files[0]);
      }
    });
  }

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
        updateSelectedFilePill(null);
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

// -------------------------------------------------------------
// PHASE 2: MODULAR PRODUCT PROJECTS & 10-MODULE BATCHING UI
// -------------------------------------------------------------
let _activeBatchProjectId = "";
let _activeBatchProjectRules = [];
let _activeBatchDossierId = "";

function toggleNewProjectForm() {
  document.getElementById("new-project-form-box")?.classList.toggle("hidden");
}

function toggleNewBatchForm() {
  document.getElementById("new-batch-form-box")?.classList.toggle("hidden");
}

async function loadBatchProjects() {
  const listEl = document.getElementById("batch-projects-list");
  if (!listEl) return;
  try {
    const res = await apiFetch(`${API_BASE}/batching/projects`);
    if (!res.ok) return;
    const projs = await res.json();
    listEl.innerHTML = projs.length === 0
      ? `<div class="text-secondary" style="font-size:12px;">No product projects yet. Click + New to create one.</div>`
      : projs.map(p => `
          <button type="button" class="btn btn-sm text-start ${p.id === _activeBatchProjectId ? 'btn-indigo' : 'btn-outline-secondary'}" onclick="selectBatchProject('${p.id}')">
            <div class="fw-bold">${escapeHtml(p.name)}</div>
            <div style="font-size:11px;opacity:0.8;">${escapeHtml(p.dosage_form || '')} &bull; ${p.custom_rules?.length || 0} rules &bull; ${p.batch_count || 0} batches</div>
          </button>
        `).join("");
    if (projs.length > 0 && !_activeBatchProjectId) {
      selectBatchProject(projs[0].id);
    }
  } catch (e) {}
}

async function createBatchProductProject() {
  const name = (document.getElementById("bp-name")?.value || "").trim();
  if (!name) return alert("Product Name is required.");
  const payload = {
    name,
    product_code: document.getElementById("bp-code")?.value || null,
    dosage_form: document.getElementById("bp-dosage")?.value || "Tablet",
    strength: document.getElementById("bp-strength")?.value || null,
    master_formula_ref: document.getElementById("bp-mfr")?.value || null,
    custom_rules: []
  };
  const res = await apiFetch(`${API_BASE}/batching/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (res.ok) {
    const created = await res.json();
    document.getElementById("new-project-form-box")?.classList.add("hidden");
    _activeBatchProjectId = created.id;
    await loadBatchProjects();
    await selectBatchProject(created.id);
  }
}

async function selectBatchProject(projectId) {
  _activeBatchProjectId = projectId;
  const res = await apiFetch(`${API_BASE}/batching/projects/${projectId}/batches`);
  if (!res.ok) return;
  const data = await res.json();
  const proj = data.project;
  _activeBatchProjectRules = proj.custom_rules || [];

  const titleEl = document.getElementById("active-project-title");
  const metaEl = document.getElementById("active-project-meta");
  if (titleEl) titleEl.innerHTML = `<i class="ti ti-box text-teal me-1"></i> ${escapeHtml(proj.name)}`;
  if (metaEl) metaEl.textContent = `${proj.dosage_form || ""} ${proj.strength || ""} | MFR: ${proj.master_formula_ref || "-"}`;
  document.getElementById("btn-new-batch-reg")?.classList.remove("hidden");
  document.getElementById("btn-save-project-rules")?.classList.remove("hidden");

  renderBatchCustomRules();

  const streamEl = document.getElementById("project-batches-stream");
  if (streamEl) {
    const batches = data.batches || [];
    streamEl.innerHTML = batches.length === 0
      ? `<div class="text-secondary" style="font-size:12px;">No batches registered in this product stream yet.</div>`
      : batches.map(b => `
          <button type="button" class="btn btn-sm ${b.id === _activeBatchDossierId ? 'btn-teal' : 'btn-outline-secondary'}" onclick="loadBatchDossier('${b.id}')">
            <span class="font-mono fw-bold">${escapeHtml(b.batch_number)}</span>
            <span class="badge bg-secondary-lt ms-1">${escapeHtml(b.overall_status)}</span>
          </button>
        `).join("");
    if (batches.length > 0) loadBatchDossier(batches[0].id);
    else document.getElementById("batch-dossier-panel")?.classList.add("hidden");
  }
}

function renderBatchCustomRules() {
  const box = document.getElementById("batch-custom-rules-list");
  if (!box) return;
  box.innerHTML = _activeBatchProjectRules.length === 0
    ? `<div class="text-secondary" style="font-size:12px;">No custom rules yet. Click + Rule to add product specs.</div>`
    : _activeBatchProjectRules.map((r, idx) => `
        <div class="p-2 rounded" style="background:var(--bg-card-alt);border:1px solid var(--border-color);font-size:12px;">
          <div class="d-flex justify-content-between align-items-center mb-1">
            <strong>${escapeHtml(r.name)}</strong>
            <button type="button" class="btn btn-sm btn-outline-danger py-0 px-1" onclick="removeBatchCustomRule(${idx})">&times;</button>
          </div>
          <div class="text-secondary font-mono">${escapeHtml(r.parameter)} ${escapeHtml(r.operator)} ${r.operator === 'RANGE' ? `[${r.min_value} - ${r.max_value}]` : (r.threshold_value ?? r.text_requirement ?? '')}</div>
        </div>
      `).join("");
}

function addBatchCustomRuleRow() {
  if (!_activeBatchProjectId) return alert("Select a Product Project first.");
  const name = prompt("Rule Name (e.g. Assay Limits):", "Assay Specification");
  if (!name) return;
  const parameter = prompt("Canonical Parameter Key (e.g. assay_percentage, water_content, batch_number):", "assay_percentage");
  if (!parameter) return;
  const operator = prompt("Operator (RANGE, >=, <=, REQUIRED, CONTAINS):", "RANGE") || "RANGE";
  let min_value = null, max_value = null, threshold_value = null;
  if (operator.toUpperCase() === "RANGE") {
    min_value = parseFloat(prompt("Minimum value:", "98.0") || "98.0");
    max_value = parseFloat(prompt("Maximum value:", "102.0") || "102.0");
  } else if ([">=", "<=", "=="].includes(operator)) {
    threshold_value = parseFloat(prompt("Threshold value:", "2.0") || "2.0");
  }
  _activeBatchProjectRules.push({ name, parameter, operator: operator.toUpperCase(), min_value, max_value, threshold_value, severity: "CRITICAL" });
  renderBatchCustomRules();
}

function removeBatchCustomRule(idx) {
  _activeBatchProjectRules.splice(idx, 1);
  renderBatchCustomRules();
}

async function saveBatchProjectRules() {
  if (!_activeBatchProjectId) return;
  const res = await apiFetch(`${API_BASE}/batching/projects/${_activeBatchProjectId}/rules`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ custom_rules: _activeBatchProjectRules })
  });
  if (res.ok) {
    alert("Product custom rules saved.");
    loadBatchProjects();
  }
}

async function registerBatchInProject() {
  if (!_activeBatchProjectId) return;
  const batch_number = (document.getElementById("br-num")?.value || "").trim();
  if (!batch_number) return alert("Batch Number is required.");
  const res = await apiFetch(`${API_BASE}/batching/projects/${_activeBatchProjectId}/batches`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      batch_number,
      batch_size: document.getElementById("br-size")?.value || null,
      mfg_site: document.getElementById("br-site")?.value || null,
      mfg_date: document.getElementById("br-mfg")?.value || null,
      expiry_date: document.getElementById("br-exp")?.value || null
    })
  });
  if (res.ok) {
    const b = await res.json();
    document.getElementById("new-batch-form-box")?.classList.add("hidden");
    _activeBatchDossierId = b.identification.id;
    await selectBatchProject(_activeBatchProjectId);
    await loadBatchDossier(b.identification.id);
  } else {
    const err = await res.json().catch(() => ({}));
    alert(err.detail || "Failed to register batch.");
  }
}

async function loadBatchDossier(batchId) {
  _activeBatchDossierId = batchId;
  const res = await apiFetch(`${API_BASE}/batching/batches/${batchId}`);
  if (!res.ok) return;
  const dash = await res.json();
  renderBatchDossier(dash);
}

function renderBatchDossier(dash) {
  const panel = document.getElementById("batch-dossier-panel");
  if (!panel) return;
  panel.classList.remove("hidden");

  const id = dash.identification;
  document.getElementById("bd-title").textContent = `Batch ${id.batch_number} — ${id.product_name}`;
  document.getElementById("bd-ident-meta").textContent = `Site: ${id.mfg_site || '-'} | Mfg: ${id.mfg_date || '-'} | Exp: ${id.expiry_date || '-'} | Registered by: ${id.registered_by}`;
  const stBadge = document.getElementById("bd-status-badge");
  if (stBadge) stBadge.textContent = id.overall_status;

  const modTbody = document.getElementById("bd-modules-tbody");
  if (modTbody) {
    modTbody.innerHTML = (dash.module_summary || []).map(m => `
      <tr>
        <td><span class="font-mono fw-bold">${escapeHtml(m.module_code)}</span> ${escapeHtml(m.module_name)}</td>
        <td>${m.documents_received?.length || 0}</td>
        <td>${m.checks_performed}</td>
        <td class="text-green">${m.passed}</td>
        <td class="text-red">${m.failed}</td>
        <td class="text-amber">${m.missing_records}</td>
        <td><span class="badge bg-secondary-lt">${escapeHtml(m.verification_status)}</span></td>
      </tr>
    `).join("");
  }

  const rec = dash.reconciliation || {};
  document.getElementById("rec-theo").value = rec.theoretical_yield || "";
  document.getElementById("rec-actual").value = rec.actual_yield || "";
  document.getElementById("rec-rej").value = rec.rejected_quantity || "";
  document.getElementById("rec-loss").value = rec.recorded_losses || "";
  document.getElementById("rec-summary-text").textContent = `Yield: ${rec.percentage_yield || 0}% | Unexplained: ${rec.unexplained_discrepancies || 0}`;

  const yChart = document.getElementById("bd-yield-chart");
  if (yChart) {
    const theo = Number(rec.theoretical_yield || 0);
    const act = Number(rec.actual_yield || 0);
    const rej = Number(rec.rejected_quantity || 0);
    const los = Number(rec.recorded_losses || 0);
    const maxV = Math.max(theo, act, rej, los, 1);
    const bars = [
      { label: "Theoretical", val: theo, color: "#1d4ed8" },
      { label: "Actual", val: act, color: "#059669" },
      { label: "Rejected", val: rej, color: "#dc2626" },
      { label: "Losses", val: los, color: "#d97706" },
    ];
    yChart.innerHTML = theo <= 0 ? "" : `
      <svg viewBox="0 0 360 110" class="w-100 mt-2" style="max-height:110px;">
        ${bars.map((b, i) => {
          const bw = 54, gap = 28, x = 22 + i * (bw + gap);
          const bh = Math.max(4, (b.val / maxV) * 65);
          const y = 85 - bh;
          return `
            <rect x="${x}" y="${y}" width="${bw}" height="${bh}" rx="4" fill="${b.color}" fill-opacity="0.85"/>
            <text x="${x + bw / 2}" y="${y - 4}" text-anchor="middle" font-size="9" font-family="monospace" fill="currentColor">${b.val}</text>
            <text x="${x + bw / 2}" y="100" text-anchor="middle" font-size="9" fill="#64748b">${b.label}</text>
          `;
        }).join("")}
      </svg>
    `;
  }

  const qaBox = document.getElementById("bd-qa-summary-body");
  if (qaBox) {
    const qa = dash.qa_assessment || {};
    qaBox.innerHTML = `
      <div><strong>Critical Unresolved:</strong> ${qa.critical_unresolved_findings ?? 0} &bull; <strong>Open Investigations:</strong> ${qa.open_investigations ?? 0} &bull; <strong>Missing Modules:</strong> ${(qa.missing_mandatory_documents || []).length}</div>
      ${dash.ai_summary ? `<div class="mt-1 text-indigo"><strong>AI QA Summary:</strong> ${escapeHtml(dash.ai_summary)}</div>` : ""}
      ${qa.authorized_qa_signatory ? `<div class="text-success mt-1">Signed by <strong>${escapeHtml(qa.authorized_qa_signatory)}</strong> (${escapeHtml(qa.signed_at || "")})</div>` : ""}
    `;
  }

  const anaTbody = document.getElementById("bd-analytical-tbody");
  if (anaTbody) {
    const aList = dash.analytical_results || [];
    anaTbody.innerHTML = aList.length === 0
      ? `<tr><td colspan="4" class="text-center text-secondary py-2">No HPLC/TLC analytical results extracted yet.</td></tr>`
      : aList.map(a => `
          <tr>
            <td><div class="fw-semibold">${escapeHtml(a.sample_id)}</div><div class="text-secondary" style="font-size:11px;">${escapeHtml(a.test_name)}</div></td>
            <td class="font-mono">${escapeHtml(a.actual_result)}</td>
            <td class="font-mono">${escapeHtml(a.system_suitability)}</td>
            <td><span class="badge ${a.final_test_status === 'Passed' ? 'bg-green-lt text-green' : 'bg-red-lt text-red'}">${escapeHtml(a.final_test_status)}</span></td>
          </tr>
        `).join("");
  }

  const invTbody = document.getElementById("bd-investigations-tbody");
  if (invTbody) {
    const iList = dash.investigations || [];
    invTbody.innerHTML = iList.length === 0
      ? `<tr><td colspan="4" class="text-center text-secondary py-2">No open OOS/OOT/Deviations or CAPAs for this batch.</td></tr>`
      : iList.map(i => `
          <tr>
            <td class="font-mono">${escapeHtml(i.event_type)}</td>
            <td>${escapeHtml(i.title)}</td>
            <td>${escapeHtml(i.responsible_person)}</td>
            <td><span class="badge bg-amber-lt text-amber">${escapeHtml(i.investigation_status)}</span></td>
          </tr>
        `).join("");
  }

  const fTbody = document.getElementById("bd-findings-tbody");
  if (fTbody) {
    const flist = dash.detailed_findings || [];
    fTbody.innerHTML = flist.length === 0
      ? `<tr><td colspan="5" class="text-center text-secondary py-3">No findings recorded yet. Attach documents and run 10-Module Verify.</td></tr>`
      : flist.map(f => `
          <tr>
            <td>${escapeHtml(f.module_name)}</td>
            <td class="font-mono">${escapeHtml(f.field_checked)}</td>
            <td><strong>${escapeHtml(f.actual)}</strong> vs ${escapeHtml(f.expected)}</td>
            <td><span class="badge ${f.severity === 'CRITICAL' ? 'bg-red-lt text-red' : 'bg-amber-lt text-amber'}">${escapeHtml(f.severity)}</span></td>
            <td>${escapeHtml(f.recommended_action)}</td>
          </tr>
        `).join("");
  }
}

async function uploadBatchModuleFile() {
  if (!_activeBatchDossierId) return;
  const fInput = document.getElementById("bd-upload-file");
  const modCode = document.getElementById("bd-upload-module")?.value || "M05";
  if (!fInput || !fInput.files.length) return alert("Select a file to attach.");
  const fd = new FormData();
  fd.append("module_code", modCode);
  fd.append("document_type", "AUTO");
  fd.append("file", fInput.files[0]);
  const res = await apiFetch(`${API_BASE}/batching/batches/${_activeBatchDossierId}/upload`, { method: "POST", body: fd });
  if (res.ok) {
    fInput.value = "";
    await loadBatchDossier(_activeBatchDossierId);
  } else {
    const err = await res.json().catch(() => ({}));
    alert(err.detail || "Upload failed.");
  }
}

async function runSelectedBatchVerify() {
  if (!_activeBatchDossierId) return;
  const res = await apiFetch(`${API_BASE}/batching/batches/${_activeBatchDossierId}/verify`, { method: "POST" });
  if (res.ok) {
    const dash = await res.json();
    renderBatchDossier(dash);
  }
}

async function saveBatchReconciliation() {
  if (!_activeBatchDossierId) return;
  const payload = {
    theoretical_yield: parseFloat(document.getElementById("rec-theo")?.value || "0"),
    actual_yield: parseFloat(document.getElementById("rec-actual")?.value || "0"),
    rejected_quantity: parseFloat(document.getElementById("rec-rej")?.value || "0"),
    recorded_losses: parseFloat(document.getElementById("rec-loss")?.value || "0"),
  };
  const res = await apiFetch(`${API_BASE}/batching/batches/${_activeBatchDossierId}/reconciliation`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (res.ok) await loadBatchDossier(_activeBatchDossierId);
}

async function submitQADisposition() {
  if (!_activeBatchDossierId) return;
  const payload = {
    final_disposition: document.getElementById("qa-disp-select")?.value || "On Hold",
    qa_comments: document.getElementById("qa-disp-comment")?.value || "",
    password: document.getElementById("qa-disp-pw")?.value || "",
  };
  const res = await apiFetch(`${API_BASE}/batching/batches/${_activeBatchDossierId}/dispose`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (res.ok) {
    const dash = await res.json();
    renderBatchDossier(dash);
    alert(`Batch disposition recorded: ${dash.identification.overall_status}`);
  } else {
    const err = await res.json().catch(() => ({}));
    alert(err.detail || "QA Disposition blocked.");
  }
}

async function downloadBatchExport(fmt) {
  if (!_activeBatchDossierId) return;
  const res = await apiFetch(`${API_BASE}/batching/batches/${_activeBatchDossierId}/export/${fmt}`);
  if (!res.ok) return alert("Export failed.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `Batch_Report.${fmt === 'excel' ? 'xlsx' : fmt}`;
  a.click();
  URL.revokeObjectURL(url);
}

// -------------------------------------------------------------
// PHASE 3: CDSCO 10-MODULE REGULATORY COMPLIANCE UI
// -------------------------------------------------------------
let _activeCdscoId = "";

async function loadCDSCOAssessments() {
  const listEl = document.getElementById("cdsco-assessments-list");
  if (!listEl) return;
  const res = await apiFetch(`${API_BASE}/cdsco/assessments`);
  if (!res.ok) return;
  const items = await res.json();
  listEl.innerHTML = items.length === 0
    ? `<div class="text-secondary" style="font-size:12px;">No CDSCO assessments yet. Click + New to start.</div>`
    : items.map(a => `
        <button type="button" class="btn btn-sm text-start ${a.id === _activeCdscoId ? 'btn-indigo' : 'btn-outline-secondary'}" onclick="loadCDSCODetail('${a.id}')">
          <div class="fw-bold">${escapeHtml(a.application_ref)}</div>
          <div style="font-size:11px;opacity:0.8;">${escapeHtml(a.company_name)} &bull; ${escapeHtml(a.overall_status)}</div>
        </button>
      `).join("");
  if (items.length > 0 && !_activeCdscoId) loadCDSCODetail(items[0].id);
}

async function createCDSCOAssessment() {
  const application_ref = (document.getElementById("cd-ref")?.value || "").trim();
  const company_name = (document.getElementById("cd-comp")?.value || "").trim();
  if (!application_ref || !company_name) return alert("Application Ref and Company Name are required.");
  const res = await apiFetch(`${API_BASE}/cdsco/assessments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      application_ref,
      company_name,
      licence_number: document.getElementById("cd-lic")?.value || null,
      site_address: document.getElementById("cd-site")?.value || null,
      responsible_officer: document.getElementById("cd-officer")?.value || null
    })
  });
  if (res.ok) {
    const d = await res.json();
    document.getElementById("new-cdsco-form")?.classList.add("hidden");
    _activeCdscoId = d.registration.id;
    await loadCDSCOAssessments();
    renderCDSCODetail(d);
  }
}

async function loadCDSCODetail(id) {
  _activeCdscoId = id;
  const res = await apiFetch(`${API_BASE}/cdsco/assessments/${id}`);
  if (res.ok) renderCDSCODetail(await res.json());
}

function renderCDSCODetail(d) {
  document.getElementById("cdsco-detail-panel")?.classList.remove("hidden");
  const r = d.registration;
  document.getElementById("cd-detail-title").textContent = `${r.application_ref} — ${r.company_name}`;
  document.getElementById("cd-detail-meta").textContent = `Licence: ${r.licence_number || '-'} | Officer: ${r.responsible_officer || '-'}`;
  document.getElementById("cd-detail-status").textContent = r.overall_status;

  const modTbody = document.getElementById("cd-modules-tbody");
  if (modTbody) {
    modTbody.innerHTML = (d.module_states || []).map(m => `
      <tr>
        <td><span class="font-mono fw-bold">${escapeHtml(m.module_code)}</span> ${escapeHtml(m.module_name)}</td>
        <td>${escapeHtml(m.regulation_source)} <span class="text-secondary">(${escapeHtml(m.regulation_version)})</span></td>
        <td class="font-mono">${escapeHtml(m.effective_date)}</td>
        <td>${m.documents_received?.length || 0}</td>
        <td><span class="badge bg-secondary-lt">${escapeHtml(m.status)}</span></td>
      </tr>
    `).join("");
  }

  const smTbody = document.getElementById("cd-schedm-tbody");
  if (smTbody) {
    smTbody.innerHTML = (d.schedule_m_matrix || []).map(s => `
      <tr>
        <td class="fw-semibold">${escapeHtml(s.area)}</td>
        <td class="font-mono">${escapeHtml(s.clause)}</td>
        <td>${escapeHtml(s.uploaded_evidence)}</td>
        <td><span class="badge ${s.assessment === 'Compliant' ? 'bg-green-lt text-green' : 'bg-amber-lt text-amber'}">${escapeHtml(s.assessment)}</span></td>
      </tr>
    `).join("");
  }

  const defTbody = document.getElementById("cd-deficiencies-tbody");
  if (defTbody) {
    const defs = d.deficiencies || [];
    defTbody.innerHTML = defs.length === 0
      ? `<tr><td colspan="4" class="text-center text-secondary py-2">0 deficiencies logged.</td></tr>`
      : defs.map(x => `
          <tr>
            <td class="font-mono">${escapeHtml(x.module_code)}</td>
            <td>${escapeHtml(x.deficiency_description)}</td>
            <td><span class="badge bg-red-lt text-red">${escapeHtml(x.severity)}</span></td>
            <td>${escapeHtml(x.recommended_action)}</td>
          </tr>
        `).join("");
  }

  const missTbody = document.getElementById("cd-missing-tbody");
  if (missTbody) {
    const miss = d.missing_register || [];
    missTbody.innerHTML = miss.length === 0
      ? `<tr><td colspan="3" class="text-center text-green py-2">All mandatory modules have evidence.</td></tr>`
      : miss.map(m => `
          <tr>
            <td class="font-mono">${escapeHtml(m.module_code)}</td>
            <td>${escapeHtml(m.missing_item)}</td>
            <td class="text-secondary">${escapeHtml(m.regulation_ref)}</td>
          </tr>
        `).join("");
  }
}

async function uploadCDSCOEvidence() {
  if (!_activeCdscoId) return;
  const fIn = document.getElementById("cd-upload-file");
  const mod = document.getElementById("cd-upload-mod")?.value || "C03";
  if (!fIn || !fIn.files.length) return alert("Select an evidence file.");
  const fd = new FormData();
  fd.append("module_code", mod);
  fd.append("document_type", "AUTO");
  fd.append("file", fIn.files[0]);
  const res = await apiFetch(`${API_BASE}/cdsco/assessments/${_activeCdscoId}/upload`, { method: "POST", body: fd });
  if (res.ok) {
    fIn.value = "";
    await loadCDSCODetail(_activeCdscoId);
  }
}

async function verifyCDSCOAssessment() {
  if (!_activeCdscoId) return;
  const res = await apiFetch(`${API_BASE}/cdsco/assessments/${_activeCdscoId}/verify`, { method: "POST" });
  if (res.ok) renderCDSCODetail(await res.json());
}

async function downloadCDSCOReport(reportType) {
  if (!_activeCdscoId) return;
  const res = await apiFetch(`${API_BASE}/cdsco/assessments/${_activeCdscoId}/export/${reportType}`);
  if (!res.ok) return alert("Report export failed.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `CDSCO_${reportType}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}

// -------------------------------------------------------------
// PHASE 4: ANDA 10-MODULE REGULATORY INTELLIGENCE UI
// -------------------------------------------------------------
let _activeAndaId = "";

async function loadANDAProjects() {
  const listEl = document.getElementById("anda-projects-list");
  if (!listEl) return;
  const res = await apiFetch(`${API_BASE}/anda/projects`);
  if (!res.ok) return;
  const items = await res.json();
  listEl.innerHTML = items.length === 0
    ? `<div class="text-secondary" style="font-size:12px;">No ANDA dossiers yet. Click + New to create one.</div>`
    : items.map(p => `
        <button type="button" class="btn btn-sm text-start ${p.id === _activeAndaId ? 'btn-indigo' : 'btn-outline-secondary'}" onclick="loadANDADetail('${p.id}')">
          <div class="fw-bold">${escapeHtml(p.application_number)}</div>
          <div style="font-size:11px;opacity:0.8;">${escapeHtml(p.generic_product_name)} &bull; ${escapeHtml(p.overall_status)}</div>
        </button>
      `).join("");
  if (items.length > 0 && !_activeAndaId) loadANDADetail(items[0].id);
}

async function createANDAProject() {
  const application_number = (document.getElementById("an-num")?.value || "").trim();
  const generic_product_name = (document.getElementById("an-gen")?.value || "").trim();
  const active_ingredient = (document.getElementById("an-api")?.value || "").trim();
  if (!application_number || !generic_product_name || !active_ingredient) {
    return alert("ANDA No., Generic Name, and Active Ingredient are required.");
  }
  const res = await apiFetch(`${API_BASE}/anda/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      application_number,
      generic_product_name,
      active_ingredient,
      rld_name: document.getElementById("an-rld")?.value || null,
      rld_application_number: document.getElementById("an-rld-app")?.value || null,
      patent_certification: document.getElementById("an-pat")?.value || "Paragraph I"
    })
  });
  if (res.ok) {
    const d = await res.json();
    document.getElementById("new-anda-form")?.classList.add("hidden");
    _activeAndaId = d.project.id;
    await loadANDAProjects();
    renderANDADetail(d);
  }
}

async function loadANDADetail(id) {
  _activeAndaId = id;
  const res = await apiFetch(`${API_BASE}/anda/projects/${id}`);
  if (res.ok) renderANDADetail(await res.json());
}

function renderANDADetail(d) {
  document.getElementById("anda-detail-panel")?.classList.remove("hidden");
  const p = d.project;
  document.getElementById("an-detail-title").textContent = `${p.application_number} — ${p.generic_product_name}`;
  document.getElementById("an-detail-meta").textContent = `RLD: ${p.rld_name || '-'} (${p.rld_application_number || '-'}) | Patent: ${p.patent_certification} (${p.legal_review_status})`;
  document.getElementById("an-detail-status").textContent = p.overall_status;

  const modTbody = document.getElementById("an-modules-tbody");
  if (modTbody) {
    modTbody.innerHTML = (d.module_states || []).map(m => `
      <tr>
        <td><span class="font-mono fw-bold">${escapeHtml(m.module_code)}</span> ${escapeHtml(m.module_name)}</td>
        <td><div>${escapeHtml(m.binding_regulation)}</div><div class="text-secondary" style="font-size:11px;">${escapeHtml(m.nonbinding_guidance)}</div></td>
        <td>${m.documents_received?.length || 0}</td>
        <td><span class="badge bg-secondary-lt">${escapeHtml(m.status)}</span></td>
      </tr>
    `).join("");
  }

  const defTbody = document.getElementById("an-deficiencies-tbody");
  if (defTbody) {
    const defs = d.deficiencies || [];
    defTbody.innerHTML = defs.length === 0
      ? `<tr><td colspan="4" class="text-center text-secondary py-2">0 ANDA deficiencies logged.</td></tr>`
      : defs.map(x => `
          <tr>
            <td class="font-mono">${escapeHtml(x.module_code)}</td>
            <td>${escapeHtml(x.description)}</td>
            <td><span class="badge bg-red-lt text-red">${escapeHtml(x.severity)}</span></td>
            <td>${escapeHtml(x.recommended_action)}</td>
          </tr>
        `).join("");
  }

  const missTbody = document.getElementById("an-missing-tbody");
  if (missTbody) {
    const miss = d.missing_register || [];
    missTbody.innerHTML = miss.length === 0
      ? `<tr><td colspan="3" class="text-center text-green py-2">All ANDA modules covered.</td></tr>`
      : miss.map(m => `
          <tr>
            <td class="font-mono">${escapeHtml(m.module_code)}</td>
            <td>${escapeHtml(m.missing_item)}</td>
            <td class="text-secondary">${escapeHtml(m.binding_regulation)}</td>
          </tr>
        `).join("");
  }
}

async function approveANDALegalReview() {
  if (!_activeAndaId) return;
  const note = prompt("Enter legal counsel review note for A03 Patent Certification:", "Patent certification verified by legal counsel.");
  if (!note) return;
  const res = await apiFetch(`${API_BASE}/anda/projects/${_activeAndaId}/legal-review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ legal_review_status: "Legal Approved", counsel_note: note })
  });
  if (res.ok) renderANDADetail(await res.json());
}

async function uploadANDAModuleDoc() {
  if (!_activeAndaId) return;
  const fIn = document.getElementById("an-upload-file");
  const mod = document.getElementById("an-upload-mod")?.value || "A05";
  const seq = document.getElementById("an-upload-seq")?.value || "0000";
  if (!fIn || !fIn.files.length) return alert("Select an eCTD/ANDA document.");
  const fd = new FormData();
  fd.append("module_code", mod);
  fd.append("ectd_sequence", seq);
  fd.append("document_type", "AUTO");
  fd.append("file", fIn.files[0]);
  const res = await apiFetch(`${API_BASE}/anda/projects/${_activeAndaId}/upload`, { method: "POST", body: fd });
  if (res.ok) {
    fIn.value = "";
    await loadANDADetail(_activeAndaId);
  }
}

async function verifyANDAProject() {
  if (!_activeAndaId) return;
  const res = await apiFetch(`${API_BASE}/anda/projects/${_activeAndaId}/verify`, { method: "POST" });
  if (res.ok) renderANDADetail(await res.json());
}

async function downloadANDAReport(reportType) {
  if (!_activeAndaId) return;
  const res = await apiFetch(`${API_BASE}/anda/projects/${_activeAndaId}/export/${reportType}`);
  if (!res.ok) return alert("Report export failed.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `ANDA_${reportType}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}
