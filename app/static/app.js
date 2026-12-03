// AdversIQ Pro - Dual Role (User / Admin) Pharmaceutical Verification Engine
const API_HOST = (window.__ADVERSEIQ_CONFIG__ && window.__ADVERSEIQ_CONFIG__.API_URL)
  ? window.__ADVERSEIQ_CONFIG__.API_URL.replace(/\/+$/, "")
  : "";
const API_BASE = `${API_HOST}/api/v1`;

function getAuthToken() {
  return sessionStorage.getItem("adversiq_jwt") || "";
}

function updateAuthUI() {
  const token = getAuthToken();
  const user = sessionStorage.getItem("adversiq_user") || "";
  const label = document.getElementById("auth-btn-label");
  const logoutBtn = document.getElementById("btn-auth-logout");
  if (label) label.textContent = token && user ? `${user}` : "Sign In";
  if (logoutBtn) logoutBtn.classList.toggle("hidden", !token);
}

function openAuthModal(errMsg = "") {
  const modal = document.getElementById("modal-auth-login");
  const errBox = document.getElementById("auth-error-alert");
  if (errBox) {
    if (errMsg) {
      errBox.textContent = errMsg;
      errBox.classList.remove("hidden");
    } else {
      errBox.classList.add("hidden");
    }
  }
  if (modal) modal.classList.remove("hidden");
}

function logoutAuth() {
  sessionStorage.removeItem("adversiq_jwt");
  sessionStorage.removeItem("adversiq_user");
  updateAuthUI();
  closeModal("modal-auth-login");
}

async function submitAuthLogin() {
  const u = (document.getElementById("auth-username")?.value || "").trim();
  const p = document.getElementById("auth-password")?.value || "";
  const errBox = document.getElementById("auth-error-alert");
  const btn = document.getElementById("btn-auth-submit");
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`${API_BASE}/admin/rules/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: u, password: p, role: u === "admin" ? "admin" : "user" })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.access_token) {
      throw new Error(data.detail || "Authentication failed.");
    }
    sessionStorage.setItem("adversiq_jwt", data.access_token);
    sessionStorage.setItem("adversiq_user", data.username || u);
    setRoleUI(data.role || "user");
    updateAuthUI();
    closeModal("modal-auth-login");
  } catch (e) {
    if (errBox) {
      errBox.textContent = e.message;
      errBox.classList.remove("hidden");
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function apiFetch(url, options = {}, timeoutMs = 45000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const headers = new Headers(options.headers || {});
  const token = getAuthToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  try {
    const res = await fetch(url, { ...options, headers, signal: controller.signal });
    if (res.status === 401) {
      openAuthModal("Please sign in to access the local AI verification engine.");
    }
    return res;
  } catch (err) {
    if (err.name === "AbortError") {
      throw new Error("Request timed out while waiting for local AI server.");
    }
    throw new Error("Local AI server unreachable. Ensure laptop, Ollama, and Cloudflare Tunnel are online.");
  } finally {
    clearTimeout(timer);
  }
}

async function checkBackendHealth() {
  const pill = document.getElementById("ai-health-pill");
  if (!pill) return;
  try {
    const res = await apiFetch(`${API_HOST}/health`, {}, 8000);
    if (!res.ok) throw new Error("Offline");
    const h = await res.json();
    const llmOk = h.llm_service_status === "online";
    pill.className = llmOk ? "badge bg-green-lt text-dark font-mono px-2 py-1" : "badge bg-yellow-lt text-dark font-mono px-2 py-1";
    pill.innerHTML = llmOk
      ? `<i class="ti ti-cpu me-1"></i> Local AI: ${escapeHtml(h.model || "3B")} Online`
      : `<i class="ti ti-alert-triangle me-1"></i> Backend Up • LLM Offline`;
  } catch {
    pill.className = "badge bg-red-lt text-dark font-mono px-2 py-1";
    pill.innerHTML = `<i class="ti ti-plug-off me-1"></i> Local AI Offline`;
  }
}

async function executeVerificationOperation(formData) {
  formData.set("async_mode", "true");
  const res = await apiFetch(`${API_HOST}/operations`, { method: "POST", body: formData }, 30000);
  if (!res.ok) {
    const errData = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(errData.detail || "Verification request failed.");
  }
  const jobMeta = await res.json();
  if (!jobMeta.job_id) return jobMeta;

  const box = document.getElementById("consistency-results-container");
  for (let i = 0; i < 120; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const pollRes = await apiFetch(`${API_HOST}/jobs/${jobMeta.job_id}`, {}, 15000);
    if (!pollRes.ok) {
      const errData = await pollRes.json().catch(() => ({}));
      throw new Error(errData.detail || "Failed polling AI job status.");
    }
    const job = await pollRes.json();
    if (box && job.status === "QUEUED") {
      box.innerHTML = `<div class="alert alert-info mb-0"><span class="spinner-border spinner-border-sm me-2"></span>Queued for local 3B GPU (position ${job.position})...</div>`;
    } else if (box && job.status === "PROCESSING") {
      box.innerHTML = `<div class="alert alert-info mb-0"><span class="spinner-border spinner-border-sm me-2"></span>Local 3B LLM &amp; RAG analyzing document...</div>`;
    }
    if (job.status === "COMPLETED") return job.result;
    if (job.status === "FAILED") throw new Error(job.error || "AI processing failed.");
  }
  throw new Error("Verification job timed out.");
}

let currentRole = localStorage.getItem("adversiq_role") || "user"; // "user" or "admin"
let currentJurisdiction = localStorage.getItem("adversiq_jurisdiction") || "FDA"; // "FDA" or "CDSCO"
let activeDocumentId = null;
let activeCaseId = null;
let lastUploadedFile = null;
let lastUploadedDocType = "COA";
let currentFindingForReview = null;
let cachedDocuments = [];
let cachedAdminBooks = [];
let activeAdminBookId = null;
let activeBookChunks = [];

// -------------------------------------------------------------
// PIXEL CARD ENGINE (Pure Vanilla JS port of React Bits PixelCard)
// -------------------------------------------------------------
const PIXEL_SHAPES = { square: 0, circle: 1, diamond: 2 };
const PIXEL_APPEAR = 0.26;
const PIXEL_EXIT = 0.22;

function clampVal(v, min, max) {
  return Math.min(Math.max(v, min), max);
}

function smoothstepVal(edge0, edge1, value) {
  const t = clampVal((value - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

function easeOutBackVal(t) {
  const c = 1.9;
  const u = t - 1;
  return 1 + (c + 1) * u * u * u + c * u * u;
}

function hexToRgbArr(hex) {
  let c = hex.replace('#', '');
  if (c.length === 3) c = c.split('').map(x => x + x).join('');
  const num = parseInt(c, 16);
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

function attachPixelCard(container, options = {}) {
  const canvas = container.querySelector('.pixel-card-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const colors = options.colors || ['#f43f5e', '#fb7185', '#fda4af'];
  const glowColorHex = options.glowColor || colors[0];
  const glowColorRgb = hexToRgbArr(glowColorHex);
  const gap = Math.max(3, options.gap || 7);
  const speed = clampVal(options.speed ?? 40, 0, 100);
  const pixelSize = Math.max(1, options.pixelSize || 2.4);
  const shape = PIXEL_SHAPES[options.shape || 'square'] ?? 0;
  const revealDuration = Math.max(50, options.revealDuration || 600);
  const spotlight = clampVal(options.spotlight ?? 0.6, 0, 1);
  const glow = clampVal(options.glow ?? 0.5, 0, 1);
  const opacity = clampVal(options.opacity ?? 0.45, 0, 1);
  const fade = clampVal(options.fade ?? 0.2, 0, 1);
  const clickPulse = options.clickPulse ?? true;

  const state = {
    alive: true,
    raf: 0,
    last: 0,
    time: 0,
    visible: true,
    width: 0,
    height: 0,
    ratio: 1,
    key: '',
    count: 0,
    x: new Float32Array(0),
    y: new Float32Array(0),
    tint: new Uint8Array(0),
    size: new Float32Array(0),
    phase: new Float32Array(0),
    rate: new Float32Array(0),
    jitter: new Float32Array(0),
    presence: new Float32Array(0),
    delay: new Float32Array(0),
    mask: new Float32Array(0),
    maskKey: '',
    active: false,
    changedAt: 0,
    originX: 0,
    originY: 0,
    maxDistance: 1,
    pointerX: 0,
    pointerY: 0,
    spotX: 0,
    spotY: 0,
    spotVX: 0,
    spotVY: 0,
    spotPower: 0,
    hovering: false,
    pulses: [],
    dt: 1 / 60
  };

  const schedule = () => {
    const span = revealDuration / 1000;
    let far = 1;
    for (let i = 0; i < state.count; i++) {
      far = Math.max(far, Math.hypot(state.x[i] - state.originX, state.y[i] - state.originY));
    }
    state.maxDistance = far;
    for (let i = 0; i < state.count; i++) {
      const distance = Math.hypot(state.x[i] - state.originX, state.y[i] - state.originY) / far;
      state.delay[i] = state.active
        ? distance * span * 0.82 + state.jitter[i] * span * 0.18
        : (1 - distance) * span * 0.45 + state.jitter[i] * span * 0.1;
    }
  };

  const build = () => {
    const rect = container.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width));
    const height = Math.max(1, Math.round(rect.height));
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const key = [width, height, ratio, gap, pixelSize].join('|');
    if (key === state.key) return;
    state.key = key;
    state.width = width;
    state.height = height;
    state.ratio = ratio;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);

    const columns = Math.floor((width - 1) / gap) + 1;
    const rows = Math.floor((height - 1) / gap) + 1;
    const offsetX = (width - (columns - 1) * gap) / 2;
    const offsetY = (height - (rows - 1) * gap) / 2;
    const count = columns * rows;
    const previous = state.presence;
    state.count = count;
    state.x = new Float32Array(count);
    state.y = new Float32Array(count);
    state.tint = new Uint8Array(count);
    state.size = new Float32Array(count);
    state.phase = new Float32Array(count);
    state.rate = new Float32Array(count);
    state.jitter = new Float32Array(count);
    state.presence = new Float32Array(count);
    state.delay = new Float32Array(count);
    let i = 0;
    for (let column = 0; column < columns; column++) {
      for (let row = 0; row < rows; row++) {
        state.x[i] = offsetX + column * gap;
        state.y[i] = offsetY + row * gap;
        state.tint[i] = Math.floor(Math.random() * colors.length);
        state.size[i] = pixelSize * (0.25 + Math.random() * 0.75);
        state.phase[i] = Math.random() * Math.PI * 2;
        state.rate[i] = 0.55 + Math.random() * 0.9;
        state.jitter[i] = Math.random();
        if (previous.length) state.presence[i] = previous[Math.min(i, previous.length - 1)];
        i++;
      }
    }
    state.maxDistance = Math.hypot(width, height);
    schedule();
  };

  const setActiveState = (value, x, y) => {
    if (state.active === value) return;
    state.active = value;
    state.changedAt = state.time;
    if (value) {
      state.originX = x !== undefined ? x : state.width / 2;
      state.originY = y !== undefined ? y : state.height / 2;
    }
    schedule();
    container.setAttribute('data-active', value ? 'true' : '');
    wake();
  };

  const draw = () => {
    const { width, height, ratio } = state;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const maskKey = `${state.count}|${width}|${height}|${fade}`;
    if (state.maskKey !== maskKey) {
      state.maskKey = maskKey;
      state.mask = new Float32Array(state.count);
      const near = Math.min(width, height) * 0.05;
      const far = Math.min(width, height) * 0.42;
      for (let i = 0; i < state.count; i++) {
        const edge = Math.min(state.x[i], width - state.x[i], state.y[i], height - state.y[i]);
        const t = clampVal((edge - near) / (far - near), 0, 1);
        state.mask[i] = 1 - fade * t * t * t * (t * (t * 6 - 15) + 10);
      }
    }

    let presenceSum = 0;
    const elapsed = state.time - state.changedAt;
    const appearStep = state.dt / PIXEL_APPEAR;
    const exitStep = state.dt / PIXEL_EXIT;
    for (let i = 0; i < state.count; i++) {
      const current = state.presence[i];
      const ready = elapsed >= state.delay[i];
      const target = state.active ? (ready ? 1 : 0) : ready ? 0 : current;
      if (target > current) state.presence[i] = Math.min(1, current + appearStep);
      else if (target < current) state.presence[i] = Math.max(0, current - exitStep);
      presenceSum += state.presence[i];
    }
    const presenceAvg = state.count ? presenceSum / state.count : 0;

    if (glow > 0 && presenceAvg > 0.001) {
      const [r, g, b] = glowColorRgb;
      const cx = state.spotPower > 0.01 ? state.spotX : state.originX;
      const cy = state.spotPower > 0.01 ? state.spotY : state.originY;
      const reach = Math.max(width, height) * 0.85;
      const gradient = ctx.createRadialGradient(cx, cy, 0, cx, cy, reach);
      const strength = glow * opacity * 0.45 * Math.min(1, presenceAvg * 1.5);
      gradient.addColorStop(0, `rgba(${r}, ${g}, ${b}, ${strength})`);
      gradient.addColorStop(0.45, `rgba(${r}, ${g}, ${b}, ${strength * 0.35})`);
      gradient.addColorStop(1, `rgba(${r}, ${g}, ${b}, 0)`);
      ctx.fillStyle = gradient;
      ctx.fillRect(0, 0, width, height);
    }

    const spotRadius = Math.min(width, height) * 0.38 + 30;
    const spotStrength = spotlight * state.spotPower;
    const pulses = state.pulses;
    const twinkle = smoothstepVal(0, 100, speed) > 0 ? 1 : 0;
    const frequency = (speed / 35) * 1.35;

    for (let colIdx = 0; colIdx < colors.length; colIdx++) {
      ctx.fillStyle = colors[colIdx];
      for (let i = 0; i < state.count; i++) {
        if (state.tint[i] !== colIdx) continue;
        const presence = state.presence[i];
        if (presence <= 0.002) continue;
        const x = state.x[i];
        const y = state.y[i];
        let size = state.size[i];
        let alpha = 0.5 + presence * 0.38;
        if (twinkle) {
          const wave = Math.sin(state.phase[i] + state.time * frequency * state.rate[i]);
          size *= 0.62 + 0.38 * wave;
          alpha += 0.12 * wave + (state.jitter[i] > 0.92 ? 0.35 * Math.max(0, wave) : 0);
        }
        size *= easeOutBackVal(presence);
        const flash = presence < 1 && state.active ? Math.sin(presence * Math.PI) : 0;
        size *= 1 + flash * 0.9;
        alpha += flash * 0.6;
        if (spotStrength > 0.001) {
          const near = smoothstepVal(spotRadius, 0, Math.hypot(x - state.spotX, y - state.spotY));
          size *= 1 + spotStrength * near * near * 2.4;
          alpha += spotStrength * near * 0.45;
        }
        alpha = Math.min(1, alpha) * state.mask[i] * opacity;
        if (alpha <= 0.004) continue;
        for (let p = 0; p < pulses.length; p++) {
          const pulse = pulses[p];
          const band = (Math.hypot(x - pulse.x, y - pulse.y) - pulse.radius) / 26;
          const wave = Math.exp(-band * band) * pulse.power;
          size *= 1 + wave * 1.4;
          alpha = Math.min(1, alpha + wave * 0.5);
        }
        if (size <= 0.05) continue;
        ctx.globalAlpha = alpha;
        if (shape === 1) {
          ctx.beginPath();
          ctx.arc(x, y, size * 0.5, 0, Math.PI * 2);
          ctx.fill();
        } else if (shape === 2) {
          const half = size * 0.62;
          ctx.beginPath();
          ctx.moveTo(x, y - half);
          ctx.lineTo(x + half, y);
          ctx.lineTo(x, y + half);
          ctx.lineTo(x - half, y);
          ctx.closePath();
          ctx.fill();
        } else {
          ctx.fillRect(x - size * 0.5, y - size * 0.5, size, size);
        }
      }
    }
    ctx.globalAlpha = 1;
    return presenceSum;
  };

  const frame = now => {
    state.raf = 0;
    if (!state.alive) return;
    const dt = state.last ? Math.min(0.05, (now - state.last) / 1000) : 1 / 60;
    state.last = now;
    state.dt = dt;
    state.time += dt;
    build();

    const want = state.hovering ? 1 : 0;
    state.spotPower += (want - state.spotPower) * (1 - Math.exp(-(want ? 6 : 3) * dt));
    const stiffness = 120;
    const damping = 2 * Math.sqrt(stiffness) * 0.9;
    state.spotVX += (stiffness * (state.pointerX - state.spotX) - damping * state.spotVX) * dt;
    state.spotVY += (stiffness * (state.pointerY - state.spotY) - damping * state.spotVY) * dt;
    state.spotX += state.spotVX * dt;
    state.spotY += state.spotVY * dt;

    const pulseSpeed = state.maxDistance / Math.max(0.35, (revealDuration / 1000) * 0.9);
    state.pulses = state.pulses.filter(pulse => {
      pulse.radius += pulseSpeed * dt;
      pulse.power = Math.max(0, 1 - pulse.radius / (state.maxDistance + 40));
      return pulse.power > 0;
    });

    const presence = draw();
    const settling =
      state.active ||
      presence > 0 ||
      state.pulses.length > 0 ||
      state.spotPower > 0.002 ||
      Math.abs(state.spotVX) + Math.abs(state.spotVY) > 0.5;
    if (settling && state.visible) state.raf = requestAnimationFrame(frame);
    else state.last = 0;
  };

  const wake = () => {
    if (!state.raf && state.alive && state.visible) state.raf = requestAnimationFrame(frame);
  };

  const local = event => {
    const rect = container.getBoundingClientRect();
    return [event.clientX - rect.left, event.clientY - rect.top];
  };

  container.addEventListener('pointerenter', e => {
    const [x, y] = local(e);
    state.hovering = true;
    state.pointerX = x;
    state.pointerY = y;
    if (state.spotPower < 0.01) {
      state.spotX = x;
      state.spotY = y;
      state.spotVX = 0;
      state.spotVY = 0;
    }
    setActiveState(true, x, y);
    wake();
  });

  container.addEventListener('pointermove', e => {
    const [x, y] = local(e);
    state.pointerX = x;
    state.pointerY = y;
    wake();
  });

  container.addEventListener('pointerleave', () => {
    state.hovering = false;
    setActiveState(false);
    wake();
  });

  container.addEventListener('pointerdown', e => {
    const [x, y] = local(e);
    if (clickPulse) {
      state.pulses.push({ x, y, radius: 0, power: 1 });
    }
    wake();
  });

  const resizeObserver = new ResizeObserver(() => {
    build();
    wake();
  });
  resizeObserver.observe(container);

  build();
  state.pointerX = state.width / 2;
  state.pointerY = state.height / 2;
  state.spotX = state.pointerX;
  state.spotY = state.pointerY;
  state.originX = state.width / 2;
  state.originY = state.height / 2;

  // Initial intro reveal
  setTimeout(() => {
    if (state.alive) {
      setActiveState(true);
      setTimeout(() => {
        if (state.alive && !state.hovering) setActiveState(false);
      }, revealDuration + 500);
    }
  }, 100);
}

// Initialize on page load
document.addEventListener("DOMContentLoaded", () => {
  initRoleState();
  initJurisdictionState();
  updateAuthUI();
  checkBackendHealth();
  initNavigation();
  initEventListeners();

  // Keep workspace clean — only show data for the currently analyzed file
  const docsTbody = document.getElementById("documents-tbody");
  if (docsTbody) {
    docsTbody.innerHTML = `<tr><td colspan="7" class="text-center text-secondary py-3">No active file analyzed yet. Upload a document above to begin.</td></tr>`;
  }
  loadRegulatoryRules();
  loadAuditTrail();
  loadAdminBooks();
  loadAdminRuleCatalog();
});

// -------------------------------------------------------------
// 0. JURISDICTION STATE & SWITCHING (FDA VS CDSCO)
// -------------------------------------------------------------
function initJurisdictionState() {
  setJurisdiction(currentJurisdiction, false);
}

function setJurisdiction(jur, triggerReAudit = true) {
  currentJurisdiction = jur.toUpperCase();
  localStorage.setItem("adversiq_jurisdiction", currentJurisdiction);

  const isFda = currentJurisdiction === "FDA";

  // 1. Update Segmented Switch Buttons
  const btnFda = document.getElementById("btn-toggle-fda");
  const btnCdsco = document.getElementById("btn-toggle-cdsco");

  if (btnFda && btnCdsco) {
    if (isFda) {
      btnFda.className = "btn btn-light btn-sm fw-semibold text-indigo font-saas";
      btnCdsco.className = "btn btn-ghost-light btn-sm text-white font-saas";
    } else {
      btnCdsco.className = "btn btn-warning btn-sm fw-semibold text-dark font-saas";
      btnFda.className = "btn btn-ghost-light btn-sm text-white font-saas";
    }
  }

  // 2. Update Studio Title & Badges
  const title = document.getElementById("studio-main-title");
  const badge = document.getElementById("studio-jurisdiction-badge");
  const subtitle = document.getElementById("studio-main-subtitle");
  const uploadTitle = document.getElementById("upload-box-title");
  const uploadBtnText = document.getElementById("btn-upload-text");
  const reverifyBtnText = document.getElementById("btn-reverify-text");

  if (title) title.textContent = isFda ? "FDA Laboratory Verification Studio" : "CDSCO Laboratory Verification Studio";
  if (badge) {
    badge.className = isFda
      ? "badge bg-indigo text-white font-mono"
      : "badge bg-amber text-dark font-mono";
    badge.innerHTML = isFda
      ? '<i class="ti ti-shield-check me-1"></i> US FDA &amp; USP Enforced'
      : '<i class="ti ti-shield-check me-1"></i> CDSCO &amp; IP Enforced';
  }
  if (subtitle) {
    subtitle.textContent = isFda
      ? "Upload an analytical report (CoA, HPLC, TLC) for instant compliance checks against US FDA 21 CFR § 211 / USP <621>. Files are processed in memory and never saved."
      : "Upload an analytical report (CoA, HPLC, TLC) for instant compliance checks against CDSCO Schedule M / IP limits. Files are processed in memory and never saved.";
  }
  if (uploadTitle) {
    uploadTitle.innerHTML = isFda
      ? '<i class="ti ti-cloud-upload text-indigo"></i> Upload Document for FDA Verification'
      : '<i class="ti ti-cloud-upload text-amber"></i> Upload Document for CDSCO Verification';
  }
  if (uploadBtnText) uploadBtnText.textContent = isFda ? "Upload & Run FDA Verification" : "Upload & Run CDSCO Verification";
  if (reverifyBtnText) reverifyBtnText.textContent = isFda ? "Re-Verify FDA Rules" : "Re-Verify CDSCO Rules";

  // 3. Update Left Sidebar Labels
  const sidebarBadge = document.getElementById("sidebar-jurisdiction-mode-badge");
  const sidebarNav = document.getElementById("sidebar-studio-nav-label");
  const sidebarScope = document.getElementById("sidebar-scope-text");
  const sidebarSub = document.getElementById("sidebar-scope-subtext");

  if (sidebarBadge) {
    sidebarBadge.textContent = isFda ? "FDA" : "CDSCO";
    sidebarBadge.className = isFda
      ? "badge bg-indigo-lt font-mono"
      : "badge bg-amber-lt font-mono";
  }
  if (sidebarNav) sidebarNav.textContent = isFda ? "FDA Verification Studio" : "CDSCO Verification Studio";
  if (sidebarScope) {
    sidebarScope.innerHTML = isFda
      ? 'Enforcing <strong class="text-white">US FDA 21 CFR</strong> (Part 11, § 211.165, § 211.194) and <strong class="text-white">USP &lt;621&gt;</strong>.'
      : 'Enforcing <strong class="text-white">CDSCO Schedule M</strong> (Part I, Item 17), GLP, and <strong class="text-white">Indian Pharmacopoeia (IP)</strong>.';
  }
  if (sidebarSub) {
    sidebarSub.innerHTML = isFda ? "&bull; CDSCO / IP rules filtered out" : "&bull; US FDA / 21 CFR rules filtered out";
  }

  // 4. Trigger Instant Re-Audit if User requested switch
  if (triggerReAudit) {
    triggerJurisdictionReAudit();
  }
}

async function triggerJurisdictionReAudit() {
  const reverifyBtn = document.getElementById("btn-run-consistency");
  if (reverifyBtn) {
    reverifyBtn.disabled = true;
    reverifyBtn.innerHTML = `<i class="ti ti-loader me-1"></i> Re-Verifying under ${currentJurisdiction}...`;
  }

  try {
    // If a file was uploaded in this session, re-verify it statelessly under the new jurisdiction
    if (lastUploadedFile) {
      setProcessingUIState(lastUploadedFile.name);
      const formData = new FormData();
      formData.append("file", lastUploadedFile);
      formData.append("document_type", lastUploadedDocType || "COA");
      formData.append("jurisdiction", currentJurisdiction);

      const data = await executeVerificationOperation(formData);
      renderStatelessUploadResult(data);
      return;
    }

    if (activeCaseId) {
      const verifyRes = await fetch(`${API_BASE}/cases/${activeCaseId}/verify?jurisdiction=${currentJurisdiction}`, { method: "POST" });
      if (verifyRes.ok) {
        const verifyData = await verifyRes.json();
        renderCompilerDiagnostics(verifyData);
      }
      await loadConsistencyView();
      loadFindings();
      loadAuditTrail();
    }
  } catch (err) {
    console.error("Jurisdiction switch audit error:", err);
  } finally {
    if (reverifyBtn) {
      reverifyBtn.disabled = false;
      const isFda = currentJurisdiction === "FDA";
      reverifyBtn.innerHTML = `<i class="ti ti-refresh me-1"></i> <span id="btn-reverify-text">${isFda ? "Re-Verify FDA Rules" : "Re-Verify CDSCO Rules"}</span>`;
    }
  }
}

function renderCompilerDiagnostics(diagData) {
  if (!diagData) return;

  const verdictBanner = document.getElementById("compilation-verdict-banner");
  const verdictBadge = document.getElementById("compilation-verdict-badge");
  const verdictText = document.getElementById("compilation-verdict-text");
  const verdictSub = document.getElementById("compilation-verdict-subtitle");
  const catPills = document.getElementById("compilation-categories-pills");
  const terminalPre = document.getElementById("compiler-terminal-pre");
  const cardsContainer = document.getElementById("compiler-cards-container");

  if (verdictBanner) {
    verdictBanner.classList.remove("hidden");
    cachedCompilerRawOutput = diagData.raw_compiler_output || "";

    const isFail = diagData.verdict === "FAIL";
    const statusBar = document.getElementById("compilation-verdict-status-bar");
    if (statusBar) {
      statusBar.className = isFail ? "card-status-top bg-danger" : "card-status-top bg-success";
    }

    if (isFail) {
      verdictBanner.className = "card card-md mb-4 compilation-banner-fail";
    } else {
      verdictBanner.className = "card card-md mb-4 compilation-banner-pass";
    }

    if (verdictBadge) {
      verdictBadge.className = isFail
        ? "badge badge-lg bg-red-lt font-digital fw-bold px-3 py-2 d-inline-flex align-items-center gap-2"
        : "badge badge-lg bg-green-lt font-digital fw-bold px-3 py-2 d-inline-flex align-items-center gap-2";
      verdictBadge.innerHTML = isFail
        ? `<span class="status-dot status-dot-animated bg-red"></span><span id="compilation-verdict-text">VERDICT: ${diagData.verdict}</span>`
        : `<span class="status-dot status-dot-animated bg-green"></span><span id="compilation-verdict-text">VERDICT: ${diagData.verdict}</span>`;
    }

    if (verdictSub) {
      const errCount = diagData.error_count || 0;
      const warnCount = diagData.warning_count || 0;
      verdictSub.innerHTML = `<span class="text-danger fw-bold">${errCount} Errors</span>, <span class="text-warning fw-semibold">${warnCount} Warnings</span> under <span class="badge bg-teal-lt font-mono ms-1">${currentJurisdiction}</span>`;
    }

    // Render Tabler Category Pills
    if (catPills && diagData.category_counts) {
      catPills.innerHTML = Object.entries(diagData.category_counts).map(([cat, count]) => {
        let color = "bg-red-lt";
        if (cat === "QUANTITATIVE_LIMIT") color = "bg-yellow-lt";
        if (cat === "STATUTORY_COMPLETENESS") color = "bg-indigo-lt";
        if (cat === "FORMULATION_CALCULATION") color = "bg-orange-lt";
        return `<span class="badge ${color} font-mono py-1 px-2 d-inline-flex align-items-center gap-1"><i class="ti ti-tag"></i> ${cat.replace(/_/g, ' ')}: ${count}</span>`;
      }).join(" ");
    }

    // Render Raw Monospace Pre with Syntax Highlighting & animated cursor
    if (terminalPre) {
      const highlighted = syntaxHighlightCompilerOutput(diagData.raw_compiler_output);
      terminalPre.innerHTML = highlighted + '<span class="cli-cursor"></span>';
    }

    // Render Flashy Tabler Separate Error Cards
    if (cardsContainer && diagData.diagnostics) {
      cardsContainer.innerHTML = diagData.diagnostics.map((d, index) => {
        const isErr = d.level === "error";

        let statusBarColor = "bg-danger";
        let ribbonColor = "bg-red";
        let badgeColor = "bg-red-lt";
        let categoryIcon = "ti-alert-circle";

        if (d.category === "STATUTORY_COMPLETENESS") {
          statusBarColor = "bg-danger";
          ribbonColor = "bg-red";
          badgeColor = "bg-red-lt";
          categoryIcon = "ti-file-alert";
        } else if (d.category === "FORMULATION_CALCULATION") {
          statusBarColor = "bg-orange";
          ribbonColor = "bg-orange";
          badgeColor = "bg-orange-lt";
          categoryIcon = "ti-calculator";
        } else if (d.category === "CROSS_DOCUMENTATION" || d.category === "CROSS_DOC_MISMATCH") {
          statusBarColor = "bg-azure";
          ribbonColor = "bg-azure";
          badgeColor = "bg-azure-lt";
          categoryIcon = "ti-arrows-diff";
        } else if (d.category === "QUANTITATIVE_LIMIT") {
          statusBarColor = "bg-yellow";
          ribbonColor = "bg-yellow";
          badgeColor = "bg-yellow-lt";
          categoryIcon = "ti-chart-line";
        }

        return `
          <div class="col-md-6">
            <div class="card flash-error-card h-100 ${isErr ? '' : 'flash-warn'}" style="animation: flashSlideIn 0.38s var(--apple-ease) ${index * 0.06}s both;">
              <div class="card-status-top ${statusBarColor}"></div>
              <div class="ribbon ribbon-top ${ribbonColor}" title="${escapeHtml(d.code)}">
                <i class="ti ${categoryIcon} fs-2"></i>
              </div>

              <div class="card-body d-flex flex-column justify-content-between gap-3">
                <div>
                  <!-- Top Row: Code, Category & Location -->
                  <div class="d-flex align-items-center flex-wrap gap-2 mb-2 pe-5">
                    <span class="badge ${badgeColor} font-mono fw-bold">${escapeHtml(d.code)}</span>
                    <span class="text-secondary fw-semibold fs-5 font-saas">${(d.category || 'COMPLIANCE').replace(/_/g, ' ')}</span>
                  </div>

                  <div class="mb-3">
                    <span class="badge bg-secondary-lt font-mono fs-5">
                      <i class="ti ti-file-text me-1"></i>${escapeHtml(d.location)}
                    </span>
                  </div>

                  <!-- Bold Error Title -->
                  <h4 class="card-title font-display fw-bold text-dark mb-3">${escapeHtml(d.title)}</h4>

                  <!-- Flashy Root Cause / Finding Callout -->
                  ${d.reason ? `
                    <div class="${isErr ? 'flash-error-callout' : 'flash-warn-callout'} mb-3">
                      <div class="text-uppercase fw-bold fs-5 mb-1 font-saas ${isErr ? 'text-danger' : 'text-warning'} d-flex align-items-center gap-1">
                        <i class="ti ti-alert-triangle"></i> Observation &amp; Root Cause
                      </div>
                      <div class="text-dark fw-medium fs-4 font-tech lh-base">${escapeHtml(d.reason)}</div>
                    </div>
                  ` : `
                    <div class="${isErr ? 'flash-error-callout' : 'flash-warn-callout'} mb-3">
                      <div class="text-uppercase fw-bold fs-5 mb-1 font-saas ${isErr ? 'text-danger' : 'text-warning'} d-flex align-items-center gap-1">
                        <i class="ti ti-exclamation-circle"></i> Finding Detail
                      </div>
                      <div class="text-dark fw-medium fs-4 font-tech lh-base">${escapeHtml(d.description)}</div>
                    </div>
                  `}

                  <!-- Standard / Impact -->
                  ${d.impact ? `
                    <div class="p-2 px-3 rounded-2 bg-body-tertiary border fs-5 text-secondary d-flex align-items-start gap-2">
                      <i class="ti ti-shield-exclamation text-danger mt-1"></i>
                      <span>${escapeHtml(d.impact)}</span>
                    </div>
                  ` : (d.clause ? `
                    <div class="p-2 px-3 rounded-2 bg-body-tertiary border fs-5 text-secondary">
                      <strong class="font-mono text-dark me-1">STANDARD:</strong> ${escapeHtml(d.clause)}
                    </div>
                  ` : '')}

                  ${d.formula ? `
                    <div class="mt-2 p-2 px-3 rounded-2 bg-green-lt border font-mono fs-5">
                      <strong>FORMULA:</strong> ${escapeHtml(d.formula)}
                    </div>
                  ` : ''}
                </div>
              </div>

              <div class="card-footer d-flex align-items-center justify-content-between fs-5">
                <span class="d-inline-flex align-items-center gap-2">
                  <span class="status-dot status-dot-animated ${isErr ? 'bg-red' : 'bg-yellow'}"></span>
                  <span class="text-secondary">Severity: <strong class="${isErr ? 'text-danger' : 'text-warning'} font-digital">${d.level.toUpperCase()}</strong></span>
                </span>
                <span class="text-muted font-mono">AdversIQ Audit</span>
              </div>
            </div>
          </div>
        `;
      }).join("");
    }
  }
}

function setProcessingUIState(filename) {
  const processingBadge = `<span class="text-indigo d-inline-flex align-items-center gap-2"><span class="spinner-border spinner-border-sm"></span> Processing...</span>`;
  const statKv = document.getElementById("stat-kv-status");
  const statGraph = document.getElementById("stat-graph-status");
  const statMath = document.getElementById("stat-math-status");
  if (statKv) statKv.innerHTML = processingBadge;
  if (statGraph) statGraph.innerHTML = processingBadge;
  if (statMath) statMath.innerHTML = processingBadge;

  const banner = document.getElementById("compilation-verdict-banner");
  if (banner) banner.classList.add("hidden");

  const inspectPanel = document.getElementById("active-doc-inspection-panel");
  if (inspectPanel) inspectPanel.classList.add("hidden");

  const calcPanel = document.getElementById("calculation-breakdown-panel");
  if (calcPanel) calcPanel.classList.add("hidden");

  const cardsContainer = document.getElementById("compiler-cards-container");
  if (cardsContainer) cardsContainer.innerHTML = "";

  const terminalPre = document.getElementById("compiler-terminal-pre");
  if (terminalPre) terminalPre.textContent = "Processing...";

  const consistencyBox = document.getElementById("consistency-results-container");
  if (consistencyBox) {
    consistencyBox.innerHTML = `
      <div class="alert alert-info mb-0 d-flex align-items-center gap-2">
        <span class="spinner-border spinner-border-sm text-indigo"></span>
        <span>Analyzing <strong>${escapeHtml(filename || "document")}</strong> with AI &amp; RAG knowledge base...</span>
      </div>
    `;
  }

  const tbody = document.getElementById("documents-tbody");
  if (tbody) {
    tbody.innerHTML = `
      <tr>
        <td colspan="7" class="text-center text-indigo py-3">
          <span class="spinner-border spinner-border-sm me-2"></span>
          Processing <strong>${escapeHtml(filename || "document")}</strong>...
        </td>
      </tr>
    `;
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
      badge.className = isMatch ? "badge bg-green-lt font-mono" : "badge bg-red-lt font-mono";
      badge.textContent = h.calculated_assay !== null ? `Assay: ${h.calculated_assay}%` : "Peaks Extracted";
    }

    const stepsHtml = (h.steps || []).map((s, i) => `
      <div class="d-flex align-items-start gap-2 mb-2">
        <span class="badge bg-indigo-lt font-mono">${i + 1}</span>
        <code class="text-dark fs-4">${escapeHtml(s)}</code>
      </div>
    `).join("");

    // Interactive SVG Chromatogram Bar/Peak Visualization
    let svgHtml = "";
    const peaks = h.peaks || [];
    if (peaks.length > 0) {
      const maxArea = Math.max(...peaks.map(p => p.peak_area || 0), 1);
      const width = 560;
      const height = 160;
      const padX = 40;
      const plotW = width - padX * 2;
      const stepW = plotW / peaks.length;

      const bars = peaks.map((p, idx) => {
        const area = p.peak_area || 0;
        const barH = Math.max(12, Math.round((area / maxArea) * 100));
        const x = Math.round(padX + idx * stepW + stepW * 0.25);
        const barW = Math.max(22, Math.round(stepW * 0.5));
        const y = 125 - barH;
        const isStd = String(p.peak_name || "").toLowerCase().includes("std");
        const color = isStd ? "#4f46e5" : "#0ca678";
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${barH}" rx="4" fill="${color}" opacity="0.88" />
          <text x="${x + barW / 2}" y="${y - 5}" text-anchor="middle" font-size="10" fill="#1e293b" font-family="monospace">${area.toLocaleString()}</text>
          <text x="${x + barW / 2}" y="142" text-anchor="middle" font-size="10" fill="#475569" font-family="sans-serif">${escapeHtml(String(p.peak_name || "Peak").split(" ")[0])}</text>
          <text x="${x + barW / 2}" y="154" text-anchor="middle" font-size="9" fill="#64748b" font-family="monospace">${p.retention_time || 0}m</text>
        `;
      }).join("");

      svgHtml = `
        <div class="border rounded p-3 bg-light mt-3">
          <div class="d-flex justify-content-between align-items-center mb-2">
            <span class="fw-bold text-uppercase fs-5 text-secondary">Chromatogram Peak Integration Graph</span>
            <span class="fs-5 text-secondary"><span class="badge bg-indigo-lt me-1">Standard</span><span class="badge bg-teal-lt">Sample</span></span>
          </div>
          <svg viewBox="0 0 ${width} ${height}" class="w-100" style="max-height:180px;">
            <line x1="${padX}" y1="125" x2="${width - padX}" y2="125" stroke="#cbd5e1" stroke-width="1.5" />
            ${bars}
          </svg>
        </div>
      `;
    }

    const compareHtml = h.calculated_assay !== null ? `
      <div class="row g-2 mt-2">
        <div class="col-md-4"><div class="p-2 border rounded bg-white"><div class="text-secondary fs-5">Recalculated Assay</div><div class="fw-bold fs-3 text-indigo">${h.calculated_assay}%</div></div></div>
        <div class="col-md-4"><div class="p-2 border rounded bg-white"><div class="text-secondary fs-5">Reported Assay</div><div class="fw-bold fs-3">${h.reported_assay !== null ? h.reported_assay + "%" : "N/A"}</div></div></div>
        <div class="col-md-4"><div class="p-2 border rounded bg-white"><div class="text-secondary fs-5">Calculation Delta</div><div class="fw-bold fs-3 ${isMatch ? 'text-success' : 'text-danger'}">${h.delta !== null ? h.delta + "%" : "0.00%"}</div></div></div>
      </div>
    ` : "";

    const inferenceHtml = h.inference ? `
      <div class="mt-3 p-3 rounded border-start border-4 ${h.calculated_assay !== null && isMatch ? 'border-success bg-green-lt' : 'border-azure bg-azure-lt'}">
        <div class="fw-bold text-uppercase fs-5 mb-1 d-flex align-items-center gap-1">
          <i class="ti ti-bulb"></i> What Is Inferred &amp; How It Is Verified
        </div>
        <p class="mb-0 text-dark fs-4" style="line-height: 1.55;">${escapeHtml(h.inference)}</p>
      </div>
    ` : "";

    html += `
      <div class="mb-3">
        <div class="fw-bold text-uppercase fs-5 text-secondary mb-2">HPLC Potency Step-by-Step Calculation</div>
        <div class="p-3 border rounded bg-white">${stepsHtml || '<span class="text-secondary">Peak integration rows extracted.</span>'}</div>
        ${compareHtml}
        ${svgHtml}
        ${inferenceHtml}
      </div>
    `;
  }

  if (cb.has_tlc && Array.isArray(cb.tlc)) {
    const tlcHtml = cb.tlc.map(t => `
      <div class="p-2 border rounded bg-white mb-2">
        <strong>${escapeHtml(t.sample_id)}</strong>: <code>${escapeHtml(t.formula)}</code>
        ${t.reported_rf !== null ? `<span class="ms-2 badge ${t.delta > 0.01 ? 'bg-red-lt' : 'bg-green-lt'}">Reported Rf: ${t.reported_rf} (Delta: ${t.delta})</span>` : ""}
      </div>
    `).join("");
    html += `
      <div class="mt-3">
        <div class="fw-bold text-uppercase fs-5 text-secondary mb-2">TLC Retardation Factor (Rf) Calculation</div>
        ${tlcHtml}
      </div>
    `;
  }

  body.innerHTML = html;
  panel.classList.remove("hidden");
}

function renderStatelessUploadResult(data) {
  if (!data) return;

  // 1. Render Compiler Diagnostic Cards & Banner
  renderCompilerDiagnostics(data.compiler_diagnostics || data);

  // 1b. Render Live HPLC / TLC Calculation & Graph Breakdown
  renderCalculationBreakdown(data);

  // 2. Render In-Memory Session Document Row (Not saved to disk or DB)
  const tbody = document.getElementById("documents-tbody");
  if (tbody) {
    const typeBadge = getTypeBadge(data.document_type || "COA");
    const shortHash = data.sha256 ? `${data.sha256.substring(0, 10)}...` : "N/A";
    tbody.innerHTML = `
      <tr>
        <td class="fw-semibold text-dark">
          <i class="ti ti-file-text text-teal me-1"></i>
          <span>${escapeHtml(data.file_name || "Uploaded Document")}</span>
        </td>
        <td>${typeBadge}</td>
        <td class="font-mono text-secondary fs-5">${escapeHtml((data.file_name || "PDF").split(".").pop().toUpperCase())}</td>
        <td class="text-secondary">${data.page_count || 1}</td>
        <td class="font-mono text-secondary fs-5" title="${escapeHtml(data.sha256 || "")}">${shortHash}</td>
        <td>
          <span class="badge bg-green-lt">Processed (Stateless)</span>
        </td>
        <td class="text-end">
          <button onclick="document.getElementById('active-doc-inspection-panel')?.classList.remove('hidden')" class="btn btn-outline-secondary btn-sm">
            <i class="ti ti-search me-1"></i> Inspect
          </button>
        </td>
      </tr>
    `;
  }

  // 3. Populate Extracted Parameters Inspection Panel directly from response
  const panel = document.getElementById("active-doc-inspection-panel");
  const title = document.getElementById("inspect-doc-title");
  const paramsTbody = document.getElementById("inspect-params-tbody");
  if (panel && title && paramsTbody) {
    const shortSha = data.sha256 ? `${data.sha256.substring(0, 12)}...` : "N/A";
    title.innerHTML = `${escapeHtml(data.file_name || "Document")} <span class="text-xs font-normal text-slate-500 ml-2">(${escapeHtml(data.document_type || "COA")} - SHA-256: ${shortSha})</span>`;
    panel.classList.remove("hidden");

    const params = data.parameters || [];
    if (params.length === 0) {
      paramsTbody.innerHTML = `<tr><td colspan="6" class="px-3 py-4 text-center text-slate-400">No key-value parameters detected in this document.</td></tr>`;
    } else {
      paramsTbody.innerHTML = params.map(p => {
        const confPct = Math.round((p.confidence || 0.95) * 100);
        return `
          <tr class="hover:bg-slate-50">
            <td class="px-3 py-2 font-semibold text-teal-800">${escapeHtml(p.canonical_key)}</td>
            <td class="px-3 py-2 text-slate-600">${escapeHtml(p.raw_key)}</td>
            <td class="px-3 py-2 text-slate-900 font-semibold">${escapeHtml(p.raw_value)}</td>
            <td class="px-3 py-2 text-indigo-700 font-medium">${p.normalized_numeric_value !== null && p.normalized_numeric_value !== undefined ? p.normalized_numeric_value : "-"}</td>
            <td class="px-3 py-2 text-slate-500">P.${p.page_number || 1}</td>
            <td class="px-3 py-2">
              <span class="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] bg-slate-100 text-slate-700">
                ${confPct}%
              </span>
            </td>
          </tr>
        `;
      }).join("");
    }
  }

  // 4. Update Consistency Stat Cards & Cross-Doc Findings directly from diagnostics
  const diagnostics = (data.compiler_diagnostics && data.compiler_diagnostics.diagnostics) || data.diagnostics || [];
  const statKv = document.getElementById("stat-kv-status");
  const statGraph = document.getElementById("stat-graph-status");
  const statMath = document.getElementById("stat-math-status");
  const container = document.getElementById("consistency-results-container");

  const kvMismatches = diagnostics.filter(d => d.category === "CROSS_DOCUMENTATION" || d.category === "CROSS_DOC_MISMATCH");
  const graphMismatches = diagnostics.filter(d => d.category === "GRAPH_VS_TABLE" || d.category === "CHROMATOGRAM_GRAPH_VERIFICATION");
  const mathErrors = diagnostics.filter(d => d.category === "FORMULATION_CALCULATION" || d.category === "CALCULATION_ERROR");

  if (statKv) {
    statKv.innerHTML = kvMismatches.length > 0
      ? `<span class="text-danger"><i class="ti ti-alert-triangle me-1"></i> ${kvMismatches.length} Mismatches</span>`
      : `<span class="text-success"><i class="ti ti-circle-check me-1"></i> Consistent (100%)</span>`;
  }
  if (statGraph) {
    statGraph.innerHTML = graphMismatches.length > 0
      ? `<span class="text-danger"><i class="ti ti-alert-triangle me-1"></i> Area Mismatch</span>`
      : `<span class="text-success"><i class="ti ti-circle-check me-1"></i> Peak Areas Match</span>`;
  }
  if (statMath) {
    statMath.innerHTML = mathErrors.length > 0
      ? `<span class="text-danger"><i class="ti ti-calculator me-1"></i> ${mathErrors.length} Calculation Delta</span>`
      : `<span class="text-success"><i class="ti ti-circle-check me-1"></i> Formulas Verified</span>`;
  }

  if (container) {
    if (diagnostics.length === 0) {
      container.innerHTML = `
        <div class="alert alert-success mb-0">
          <div class="d-flex align-items-center gap-2">
            <i class="ti ti-circle-check fs-2"></i>
            <div>
              <h4 class="alert-title">Full Compliance Confirmed</h4>
              <div class="text-secondary">No regulatory errors or analytical discrepancies detected in ${escapeHtml(data.file_name || "this document")}.</div>
            </div>
          </div>
        </div>
      `;
    } else {
      container.innerHTML = `
        <div class="alert alert-danger mb-0 d-flex align-items-center justify-content-between">
          <span><strong>${diagnostics.length}</strong> unique issue(s) detected in <strong>${escapeHtml(data.file_name || "document")}</strong> — displayed in the error cards above.</span>
          <span class="badge bg-secondary-lt font-mono">Zero disk storage &bull; Zero duplication</span>
        </div>
      `;
    }
  }
}

// -------------------------------------------------------------
// 0. ROLE STATE & SWITCHING (USER VS ADMIN)
// -------------------------------------------------------------
function initRoleState() {
  setRoleUI(currentRole);
}

function setRoleUI(role) {
  currentRole = role;
  localStorage.setItem("adversiq_role", role);

  const topLabel = document.getElementById("top-role-label");
  const avatarBadge = document.getElementById("user-avatar-badge");
  const nameLabel = document.getElementById("user-display-name");
  const emailLabel = document.getElementById("user-display-email");

  const sidebarUser = document.getElementById("sidebar-user-nav");
  const sidebarAdmin = document.getElementById("sidebar-admin-nav");

  const userButtons = document.querySelectorAll(".user-only");
  const adminButtons = document.querySelectorAll(".admin-only");

  if (role === "admin") {
    if (topLabel) topLabel.textContent = "Mode: Admin (Regulatory Lead)";
    if (avatarBadge) {
      avatarBadge.textContent = "ADM";
      avatarBadge.className = "avatar avatar-sm bg-indigo-lt fw-bold";
    }
    if (nameLabel) nameLabel.textContent = "Regulatory QA Administrator";
    if (emailLabel) {
      emailLabel.textContent = "admin_regulatory_lead@adversiq.local";
      emailLabel.className = "text-indigo fs-5 font-mono";
    }

    if (sidebarUser) sidebarUser.classList.add("hidden");
    if (sidebarAdmin) sidebarAdmin.classList.remove("hidden");

    userButtons.forEach(b => b.classList.add("hidden"));
    adminButtons.forEach(b => b.classList.remove("hidden"));

    // Check modal radio
    const radioAdmin = document.querySelector('input[name="login_role_choice"][value="admin"]');
    if (radioAdmin) radioAdmin.checked = true;

  } else {
    // User / Analyst mode
    if (topLabel) topLabel.textContent = "Mode: User (QA Analyst)";
    if (avatarBadge) {
      avatarBadge.textContent = "QA";
      avatarBadge.className = "avatar avatar-sm bg-teal-lt fw-bold";
    }
    if (nameLabel) nameLabel.textContent = "Analytical QA Analyst";
    if (emailLabel) {
      emailLabel.textContent = "qa_analyst@adversiq.local";
      emailLabel.className = "text-muted fs-5 font-mono";
    }

    if (sidebarAdmin) sidebarAdmin.classList.add("hidden");
    if (sidebarUser) sidebarUser.classList.remove("hidden");

    adminButtons.forEach(b => b.classList.add("hidden"));
    userButtons.forEach(b => b.classList.remove("hidden"));

    // Check modal radio
    const radioUser = document.querySelector('input[name="login_role_choice"][value="user"]');
    if (radioUser) radioUser.checked = true;
  }
}

function switchRole(newRole) {
  setRoleUI(newRole);
  if (newRole === "admin") {
    switchTab("admin-books");
    loadAdminBooks();
    loadAdminRuleCatalog();
  } else {
    switchTab("upload");
    loadDocuments();
  }
}

// -------------------------------------------------------------
// NAVIGATION HANDLING
// -------------------------------------------------------------
function initNavigation() {
  document.querySelectorAll(".nav-link[data-tab]").forEach(item => {
    item.addEventListener("click", (e) => {
      e.preventDefault();
      const tabName = item.getAttribute("data-tab");
      switchTab(tabName);
    });
  });
}

function switchTab(tabName) {
  document.querySelectorAll(".nav-link[data-tab]").forEach(i => i.classList.remove("active"));
  document.querySelectorAll(".tab-view").forEach(v => {
    v.classList.remove("active");
    v.classList.add("hidden");
  });

  const targetNav = document.querySelector(`.nav-link[data-tab="${tabName}"]`);
  const targetView = document.getElementById(`view-${tabName}`);

  if (targetNav) targetNav.classList.add("active");
  if (targetView) {
    targetView.classList.remove("hidden");
    targetView.classList.add("active");
  }

  // Refresh tab-specific data
  if (tabName === "upload") {
    loadDocuments();
    loadConsistencyView();
  }
  if (tabName === "consistency") loadConsistencyView();
  if (tabName === "hplc") populateHplcSelect();
  if (tabName === "tlc") populateTlcSelect();
  if (tabName === "findings") loadFindings();
  if (tabName === "regulatory") loadRegulatoryRules();
  if (tabName === "audit") loadAuditTrail();
  if (tabName === "admin-books") loadAdminBooks();
  if (tabName === "admin-chunking") populateChunkingBookSelect();
  if (tabName === "admin-catalog") loadAdminRuleCatalog();
}

// -------------------------------------------------------------
// EVENT LISTENERS FOR BUTTONS & FORMS
// -------------------------------------------------------------
function initEventListeners() {
  // Confirm Role Switch Button
  const btnRoleSwitch = document.getElementById("btn-confirm-role-switch");
  if (btnRoleSwitch) {
    btnRoleSwitch.addEventListener("click", () => {
      const selected = document.querySelector('input[name="login_role_choice"]:checked')?.value || "user";
      switchRole(selected);
      closeModal("modal-login-role");
    });
  }

  // Drag & Drop + File Label Preview for Upload Dropzone
  const uploadInput = document.getElementById("upload-file-input");
  const uploadDropzone = document.getElementById("upload-dropzone");
  const uploadFileLabel = document.getElementById("upload-file-name-label");

  const updateDropzoneLabel = (file) => {
    if (!uploadFileLabel) return;
    if (file) {
      const sizeKb = Math.max(1, Math.round(file.size / 1024));
      uploadFileLabel.innerHTML = `<span class="text-indigo"><i class="ti ti-file-check me-1"></i>${escapeHtml(file.name)}</span> <span class="text-secondary font-mono fs-5 ms-1">(${sizeKb} KB)</span>`;
    } else {
      uploadFileLabel.textContent = "Click to choose a file or drag & drop here";
    }
  };

  if (uploadInput) {
    uploadInput.addEventListener("change", () => {
      updateDropzoneLabel(uploadInput.files?.[0] || null);
    });
  }

  if (uploadDropzone && uploadInput) {
    ["dragenter", "dragover"].forEach(evt => {
      uploadDropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        uploadDropzone.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach(evt => {
      uploadDropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        uploadDropzone.classList.remove("drag-over");
      });
    });
    uploadDropzone.addEventListener("drop", (e) => {
      const files = e.dataTransfer?.files;
      if (files && files.length > 0) {
        uploadInput.files = files;
        updateDropzoneLabel(files[0]);
      }
    });
  }

  // User: Document Upload Submit
  const btnUpload = document.getElementById("btn-upload-submit");
  if (btnUpload) {
    btnUpload.addEventListener("click", async () => {
      const fileInput = document.getElementById("upload-file-input");
      const docTypeSelect = document.getElementById("upload-doc-type");

      if (!fileInput.files || fileInput.files.length === 0) {
        alert("Please select an analytical document file (PDF, XLSX, CSV, DOCX).");
        return;
      }

      const file = fileInput.files[0];
      setProcessingUIState(file.name);
      const formData = new FormData();
      formData.append("file", file);
      formData.append("document_type", docTypeSelect.value);
      formData.append("jurisdiction", currentJurisdiction);

      btnUpload.disabled = true;
      btnUpload.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1.5"></i> Running ${currentJurisdiction} Analysis & Compiling...`;

      try {
        const data = await executeVerificationOperation(formData);
        activeDocumentId = null;
        activeCaseId = null;
        lastUploadedFile = file;
        lastUploadedDocType = docTypeSelect.value;

        fileInput.value = "";
        renderStatelessUploadResult(data);

        // Smooth scroll to compilation verdict banner
        const banner = document.getElementById("compilation-verdict-banner");
        if (banner) {
          banner.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }

      } catch (err) {
        const box = document.getElementById("consistency-results-container");
        if (box) {
          box.innerHTML = `<div class="alert alert-danger mb-0"><i class="ti ti-alert-triangle me-2"></i><strong>Error:</strong> ${escapeHtml(err.message)}</div>`;
        }
        alert(`Ingestion Error: ${err.message}`);
      } finally {
        btnUpload.disabled = false;
        const isFda = currentJurisdiction === "FDA";
        btnUpload.innerHTML = `<i class="ti ti-bolt me-1"></i> <span id="btn-upload-text">${isFda ? "Upload & Run FDA Verification" : "Upload & Run CDSCO Verification"}</span>`;
      }
    });
  }

  // Admin: Upload Regulatory Rule Book
  const btnAdminUpload = document.getElementById("btn-upload-admin-book");
  if (btnAdminUpload) {
    btnAdminUpload.addEventListener("click", async () => {
      const fileInput = document.getElementById("admin-book-file");
      const authorityInput = document.getElementById("admin-book-authority");
      const codeInput = document.getElementById("admin-book-code");
      const titleInput = document.getElementById("admin-book-title");

      if (!fileInput.files || fileInput.files.length === 0) {
        alert("Please select a regulatory rule PDF file.");
        return;
      }

      const file = fileInput.files[0];
      const title = titleInput.value.trim() || file.name.replace(".pdf", "");
      const authority = authorityInput.value;
      const code = codeInput.value.trim() || "21 CFR / Statutory Guideline";

      const formData = new FormData();
      formData.append("file", file);
      formData.append("title", title);
      formData.append("authority", authority);
      formData.append("regulation_code", code);

      btnAdminUpload.disabled = true;
      btnAdminUpload.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1.5"></i> Ingesting & Computing SHA-256...`;

      try {
        const res = await fetch(`${API_BASE}/admin/rules/upload-book`, {
          method: "POST",
          body: formData
        });

        if (!res.ok) throw new Error("Failed to upload regulatory rule book.");

        const data = await res.json();
        alert(`Rule Book Ingested Successfully: ${data.title} (${data.page_count} Pages)`);

        fileInput.value = "";
        titleInput.value = "";
        codeInput.value = "";

        await loadAdminBooks();
        populateChunkingBookSelect();

      } catch (err) {
        alert("Error uploading rule book: " + err.message);
      } finally {
        btnAdminUpload.disabled = false;
        btnAdminUpload.innerHTML = `<i class="fa-solid fa-cloud-arrow-up mr-1.5"></i> Ingest Regulatory Rule Book`;
      }
    });
  }

  // Admin: 1-Click All-in-One Pipeline (Ingest, Chunk & Activate Rules)
  const btnProcessAllInOne = document.getElementById("btn-process-all-in-one");
  if (btnProcessAllInOne) {
    btnProcessAllInOne.addEventListener("click", async () => {
      const fileInput = document.getElementById("admin-book-file");
      const titleInput = document.getElementById("admin-book-title");
      const authorityInput = document.getElementById("admin-book-authority");
      const codeInput = document.getElementById("admin-book-code");

      const file = fileInput.files[0];
      if (!file) {
        alert("Please select a regulatory PDF document first.");
        return;
      }

      const title = titleInput.value.trim() || file.name.replace(".pdf", "");
      const authority = authorityInput.value;
      const code = codeInput.value.trim() || "21 CFR / Statutory Guideline";

      const formData = new FormData();
      formData.append("file", file);
      formData.append("title", title);
      formData.append("authority", authority);
      formData.append("regulation_code", code);

      btnProcessAllInOne.disabled = true;
      btnProcessAllInOne.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-2 text-amber-300"></i> Processing 900+ Pages: Ingesting, Chunking & Activating Rules...`;

      try {
        const res = await fetch(`${API_BASE}/admin/rules/process-book-all-in-one`, {
          method: "POST",
          body: formData
        });

        if (!res.ok) {
          let errorDetail = "Pipeline execution failed.";
          try {
            const errData = await res.json();
            if (typeof errData.detail === "string") errorDetail = errData.detail;
            else if (Array.isArray(errData.detail)) errorDetail = errData.detail.map(d => d.msg || JSON.stringify(d)).join(", ");
            else if (errData.message) errorDetail = errData.message;
          } catch (_) {
            errorDetail = `Server error HTTP ${res.status}: ${res.statusText}`;
          }
          throw new Error(errorDetail);
        }

        const data = await res.json();

        // Populate Structured Result Card
        const resultCard = document.getElementById("all-in-one-result-card");
        if (resultCard) {
          document.getElementById("res-card-pages").textContent = data.pages_processed || 1;
          document.getElementById("res-card-chunks").textContent = data.total_chunks_saved || 0;
          document.getElementById("res-card-rules").textContent = data.active_rules_promoted || 0;
          
          const breakdown = data.rules_breakdown || {};
          document.getElementById("res-card-breakdown").textContent = 
            `Completeness: ${breakdown.completeness_checks || 0} | Bounds: ${breakdown.numerical_bounds || 0}`;
          
          const shaEl = document.getElementById("res-card-sha");
          if (shaEl && data.sha256) {
            shaEl.textContent = `SHA-256: ${data.sha256}`;
          }

          const advEl = document.getElementById("res-card-advisory");
          if (advEl) {
            if ((data.active_rules_promoted || 0) === 0) {
              advEl.classList.remove("hidden");
            } else {
              advEl.classList.add("hidden");
            }
          }

          resultCard.classList.remove("hidden");
        }

        fileInput.value = "";
        titleInput.value = "";
        codeInput.value = "";

        // Refresh all tables and state simultaneously
        await loadAdminBooks();
        populateChunkingBookSelect();
        await loadRegulatoryRules();
        await loadAdminRuleCatalog();
        await loadAuditTrail();

        if (data.book_id) {
          loadBookChunks(data.book_id);
        }

      } catch (err) {
        alert("1-Click Ingestion Error: " + err.message);
      } finally {
        btnProcessAllInOne.disabled = false;
        btnProcessAllInOne.innerHTML = `<i class="fa-solid fa-bolt mr-2 text-amber-300"></i> Ingest, Chunk & Activate Rules (1-Click Pipeline)`;
      }
    });
  }

  // Admin: Dismiss Result Card
  const btnDismissResultCard = document.getElementById("btn-dismiss-result-card");
  if (btnDismissResultCard) {
    btnDismissResultCard.addEventListener("click", () => {
      document.getElementById("all-in-one-result-card")?.classList.add("hidden");
    });
  }

  // Admin: Trigger Chunking (Manual re-chunking of existing book)
  const btnTriggerChunk = document.getElementById("btn-trigger-chunking");
  if (btnTriggerChunk) {
    btnTriggerChunk.addEventListener("click", async () => {
      const select = document.getElementById("chunking-book-select");
      const bookId = select?.value;
      if (!bookId) {
        alert("Please select a regulatory rule book to chunk.");
        return;
      }

      btnTriggerChunk.disabled = true;
      btnTriggerChunk.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1.5"></i> Parsing Sections & Chunking (this may take a few moments for large PDFs)...`;

      try {
        const res = await fetch(`${API_BASE}/admin/rules/books/${bookId}/chunk`, { method: "POST" });
        if (!res.ok) {
          let errorDetail = "Chunking execution failed.";
          try {
            const errData = await res.json();
            if (typeof errData.detail === "string") errorDetail = errData.detail;
            else if (Array.isArray(errData.detail)) errorDetail = errData.detail.map(d => d.msg || JSON.stringify(d)).join(", ");
            else if (errData.message) errorDetail = errData.message;
          } catch (_) {
            errorDetail = `Server error HTTP ${res.status}: ${res.statusText}`;
          }
          throw new Error(errorDetail);
        }
        const data = await res.json();

        alert(`Chunking Complete! Generated ${data.total_chunks} structured clauses (${data.rule_candidates_found} candidate rules identified).`);
        await loadAdminBooks();
        loadBookChunks(bookId);
        await loadRegulatoryRules();
        await loadAdminRuleCatalog();

      } catch (err) {
        alert("Error executing chunking: " + err.message);
      } finally {
        btnTriggerChunk.disabled = false;
        btnTriggerChunk.innerHTML = `<i class="fa-solid fa-gears mr-1.5"></i> Run Chunking`;
      }
    });
  }

  // Admin: Chunk Search Input Filter
  const chunkSearch = document.getElementById("chunk-search-input");
  if (chunkSearch) {
    chunkSearch.addEventListener("input", (e) => {
      const q = e.target.value.toLowerCase().trim();
      filterChunksLocally(q);
    });
  }

  // Admin: Chunk Book Select Change
  const chunkBookSelect = document.getElementById("chunking-book-select");
  if (chunkBookSelect) {
    chunkBookSelect.addEventListener("change", (e) => {
      activeAdminBookId = e.target.value;
      loadBookChunks(activeAdminBookId);
    });
  }

  // Admin: Toggle Candidates Only
  const btnToggleCand = document.getElementById("btn-toggle-candidates-only");
  const btnShowAll = document.getElementById("btn-show-all-chunks");
  if (btnToggleCand) {
    btnToggleCand.addEventListener("click", () => {
      filterCandidatesOnly = true;
      btnToggleCand.classList.add("hidden");
      btnShowAll?.classList.remove("hidden");
      if (activeAdminBookId) loadBookChunks(activeAdminBookId);
    });
  }
  if (btnShowAll) {
    btnShowAll.addEventListener("click", () => {
      filterCandidatesOnly = false;
      btnShowAll.classList.add("hidden");
      btnToggleCand?.classList.remove("hidden");
      if (activeAdminBookId) loadBookChunks(activeAdminBookId);
    });
  }

  // Admin: Batch Promote Candidate Rules
  const btnBatchPromote = document.getElementById("btn-batch-promote-rules");
  if (btnBatchPromote) {
    btnBatchPromote.addEventListener("click", async () => {
      if (!activeAdminBookId) {
        alert("Please select a book first.");
        return;
      }
      if (!confirm("Do you want to batch-promote all detected candidate rules from this book into the active regulatory catalog?")) return;

      btnBatchPromote.disabled = true;
      btnBatchPromote.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1.5"></i> Promoting Rules...`;
      try {
        const res = await fetch(`${API_BASE}/admin/rules/books/${activeAdminBookId}/batch-promote-candidates`, { method: "POST" });
        if (!res.ok) throw new Error("Batch promotion failed.");
        const data = await res.json();
        alert(`Success! ${data.promoted_rules_count} candidate rules promoted to active regulatory enforcement.`);
        loadAdminRuleCatalog();
        loadRegulatoryRules();
        loadBookChunks(activeAdminBookId);
      } catch (err) {
        alert("Error batch promoting: " + err.message);
      } finally {
        btnBatchPromote.disabled = false;
        btnBatchPromote.innerHTML = `<i class="fa-solid fa-wand-magic-sparkles mr-1.5"></i> Batch Promote Detected Rules`;
      }
    });
  }

  // Admin: Save Rule into Active Catalog
  const btnSaveCatalogRule = document.getElementById("btn-save-rule-catalog");
  if (btnSaveCatalogRule) {
    btnSaveCatalogRule.addEventListener("click", saveRuleToCatalog);
  }

  // User: Re-run Consistency Audit
  const btnConsistency = document.getElementById("btn-run-consistency");
  if (btnConsistency) {
    btnConsistency.addEventListener("click", async () => {
      btnConsistency.disabled = true;
      btnConsistency.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1.5"></i> Re-Verifying under ${currentJurisdiction}...`;
      try {
        if (activeCaseId) {
          await fetch(`${API_BASE}/cases/${activeCaseId}/verify?jurisdiction=${currentJurisdiction}`, { method: "POST" });
        } else {
          const casesRes = await fetch(`${API_BASE}/cases`);
          const cases = await casesRes.json();
          for (const c of cases) {
            await fetch(`${API_BASE}/cases/${c.id}/verify?jurisdiction=${currentJurisdiction}`, { method: "POST" });
          }
        }
        await loadConsistencyView();
        await loadFindings();
        await loadAuditTrail();
      } catch (err) {
        alert(`Verification Error: ${err.message}`);
      } finally {
        btnConsistency.disabled = false;
        const isFda = currentJurisdiction === "FDA";
        btnConsistency.innerHTML = `<i class="fa-solid fa-play mr-1.5 text-amber-300"></i> <span id="btn-reverify-text">${isFda ? "Re-Verify FDA Rules" : "Re-Verify CDSCO Rules"}</span>`;
      }
    });
  }

  // User: Export Findings CSV
  const btnExportCsv = document.getElementById("btn-export-findings-csv");
  if (btnExportCsv) {
    btnExportCsv.addEventListener("click", exportFindingsCsv);
  }

  // User: Save Finding Review Disposition
  const btnSaveReview = document.getElementById("btn-save-finding-review");
  if (btnSaveReview) {
    btnSaveReview.addEventListener("click", submitFindingReview);
  }

  // User: HPLC Doc Select Change
  const hplcSelect = document.getElementById("hplc-doc-select");
  if (hplcSelect) {
    hplcSelect.addEventListener("change", (e) => {
      loadHplcDocumentData(e.target.value);
    });
  }

  // User: TLC Doc Select Change
  const tlcSelect = document.getElementById("tlc-doc-select");
  if (tlcSelect) {
    tlcSelect.addEventListener("change", (e) => {
      loadTlcDocumentData(e.target.value);
    });
  }
}

// -------------------------------------------------------------
// 1. ADMIN: RULE BOOKS MANAGEMENT
// -------------------------------------------------------------
async function loadAdminBooks() {
  const tbody = document.getElementById("admin-books-tbody");
  if (!tbody) return;

  try {
    const res = await fetch(`${API_BASE}/admin/rules/books`);
    const books = await res.json();
    cachedAdminBooks = books;

    if (!books || books.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="px-4 py-8 text-center text-slate-400">No regulatory rule books uploaded yet. Ingest a rule book above.</td></tr>`;
      return;
    }

    tbody.innerHTML = books.map(b => {
      const statusBadge = b.status === "CHUNKED"
        ? `<span class="px-2 py-0.5 rounded text-[10px] bg-emerald-100 text-emerald-800 font-semibold">Chunked (${b.chunk_count})</span>`
        : `<span class="px-2 py-0.5 rounded text-[10px] bg-amber-100 text-amber-800 font-semibold">Uploaded</span>`;

      return `
        <tr class="hover:bg-slate-50 transition">
          <td class="px-4 py-3 font-semibold text-slate-800">
            <div class="flex items-center space-x-2">
              <i class="fa-solid fa-file-pdf text-rose-500"></i>
              <span>${escapeHtml(b.title)}</span>
            </div>
            <div class="text-[10px] text-slate-400 font-mono mt-0.5">${escapeHtml(b.file_name)}</div>
          </td>
          <td class="px-4 py-3 text-slate-700 font-medium">${escapeHtml(b.authority)}</td>
          <td class="px-4 py-3 font-mono text-[11px] text-slate-600">${escapeHtml(b.regulation_code || "-")}</td>
          <td class="px-4 py-3 text-slate-600">${b.page_count}</td>
          <td class="px-4 py-3 font-semibold text-indigo-700">${b.chunk_count}</td>
          <td class="px-4 py-3">${statusBadge}</td>
          <td class="px-4 py-3 text-right space-x-1">
            <button onclick="inspectBookChunksDirectly('${b.id}')" class="bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-xs px-2.5 py-1 rounded transition font-medium border border-indigo-200">
              <i class="fa-solid fa-layer-group mr-1"></i> Chunks
            </button>
            <button onclick="deleteAdminBook('${b.id}')" class="text-rose-500 hover:text-rose-700 text-xs p-1">
              <i class="fa-solid fa-trash"></i>
            </button>
          </td>
        </tr>
      `;
    }).join("");

    populateChunkingBookSelect();

  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" class="px-4 py-6 text-center text-rose-500">Error loading rule books: ${err.message}</td></tr>`;
  }
}

function populateChunkingBookSelect() {
  const select = document.getElementById("chunking-book-select");
  if (!select) return;

  if (!cachedAdminBooks || cachedAdminBooks.length === 0) {
    select.innerHTML = `<option value="">No books uploaded</option>`;
    return;
  }

  select.innerHTML = cachedAdminBooks.map(b => `
    <option value="${b.id}" ${b.id === activeAdminBookId ? "selected" : ""}>${escapeHtml(b.title)} (${b.chunk_count} chunks)</option>
  `).join("");

  if (!activeAdminBookId && cachedAdminBooks.length > 0) {
    activeAdminBookId = cachedAdminBooks[0].id;
    loadBookChunks(activeAdminBookId);
  }
}

function inspectBookChunksDirectly(bookId) {
  activeAdminBookId = bookId;
  switchTab("admin-chunking");
  const select = document.getElementById("chunking-book-select");
  if (select) select.value = bookId;
  loadBookChunks(bookId);
}

async function deleteAdminBook(bookId) {
  if (!confirm("Are you sure you want to delete this regulatory rule book and all its extracted chunks?")) return;
  try {
    const res = await fetch(`${API_BASE}/admin/rules/books/${bookId}`, { method: "DELETE" });
    if (res.ok) {
      loadAdminBooks();
    }
  } catch (err) {
    alert("Error deleting book: " + err.message);
  }
}

let filterCandidatesOnly = false;

// -------------------------------------------------------------
// 2. ADMIN: CHUNKING & EXTRACTION WORKBENCH
// -------------------------------------------------------------
async function loadBookChunks(bookId, searchQuery = "") {
  const container = document.getElementById("chunks-cards-container");
  const countBadge = document.getElementById("chunk-count-badge");
  const coverageBadge = document.getElementById("chunk-coverage-badge");
  const btnBatchPromote = document.getElementById("btn-batch-promote-rules");
  const btnToggleCandidates = document.getElementById("btn-toggle-candidates-only");
  const btnShowAll = document.getElementById("btn-show-all-chunks");

  if (!container || !bookId) return;

  container.innerHTML = `<div class="text-center py-10 text-slate-400 text-xs"><i class="fa-solid fa-spinner fa-spin mr-1.5"></i> Loading structured clauses...</div>`;

  try {
    const url = `${API_BASE}/admin/rules/books/${bookId}/chunks?limit=150${filterCandidatesOnly ? '&candidates_only=true' : ''}${searchQuery ? `&q=${encodeURIComponent(searchQuery)}` : ''}`;
    const res = await fetch(url);
    const data = await res.json();
    activeBookChunks = data.chunks || [];

    if (countBadge) {
      countBadge.textContent = `${data.total} chunks ${filterCandidatesOnly ? '(Candidates)' : 'available'}`;
    }

    if (coverageBadge && data.coverage) {
      const cov = data.coverage;
      coverageBadge.innerHTML = `<i class="fa-solid fa-check-double mr-1"></i> Coverage: ${cov.coverage_percentage}% (${cov.unique_pages_covered} / ${cov.total_book_pages} Pages)`;
    }

    if (activeBookChunks.length === 0) {
      container.innerHTML = `
        <div class="text-center py-12 text-slate-400 text-xs bg-white rounded-lg border">
          No chunks found matching current filter. Click "Show All Chunks" to view general clauses.
        </div>
      `;
      return;
    }

    renderChunkCards(activeBookChunks);

  } catch (err) {
    container.innerHTML = `<div class="text-center py-6 text-rose-500 text-xs">Error loading chunks: ${err.message}</div>`;
  }
}

function renderChunkCards(chunks) {
  const container = document.getElementById("chunks-cards-container");
  if (!container) return;

  container.innerHTML = chunks.map(c => {
    const candidate = c.detected_rule_candidate;
    const hasCandidate = candidate && candidate.rule_type;
    const chunkTypeBadge = getChunkTypeBadge(c.chunk_type);

    return `
      <div class="bg-white p-4 rounded-lg border border-slate-200 shadow-xs hover:border-indigo-300 transition space-y-2.5">
        <div class="flex items-start justify-between">
          <div class="flex items-center space-x-2">
            ${chunkTypeBadge}
            <span class="font-mono text-xs font-bold text-slate-800">${escapeHtml(c.section_header || 'General Section')}</span>
            <span class="text-[11px] text-slate-400 bg-slate-100 px-1.5 py-0.5 rounded font-mono">Page ${c.page_number}</span>
          </div>
          <button onclick="openPromoteChunkModal('${c.id}')" class="bg-teal-50 hover:bg-teal-100 text-teal-700 text-xs px-2.5 py-1 rounded font-semibold transition border border-teal-200 flex items-center shadow-2xs">
            <i class="fa-solid fa-bolt mr-1 text-teal-600"></i> Promote to Active Rule
          </button>
        </div>

        <p class="text-xs text-slate-700 leading-relaxed font-sans bg-slate-50/70 p-2.5 rounded border border-slate-100">
          ${escapeHtml(c.content_text)}
        </p>

        ${hasCandidate ? `
          <div class="p-2 bg-emerald-50/70 border border-emerald-200 rounded text-[11px] flex items-center justify-between">
            <div class="flex items-center space-x-2">
              <span class="font-semibold text-emerald-800"><i class="fa-solid fa-wand-magic-sparkles mr-1"></i> Detected Candidate Rule:</span>
              <span class="text-slate-700">${escapeHtml(candidate.summary || candidate.rule_type)}</span>
            </div>
            <span class="px-1.5 py-0.2 rounded font-mono text-[10px] font-bold ${candidate.severity === 'CRITICAL' ? 'bg-rose-100 text-rose-800' : 'bg-amber-100 text-amber-800'}">
              ${candidate.severity || 'MAJOR'}
            </span>
          </div>
        ` : ''}
      </div>
    `;
  }).join("");
}

function filterChunksLocally(query) {
  if (!query) {
    renderChunkCards(activeBookChunks);
    return;
  }
  const filtered = activeBookChunks.filter(c => 
    (c.content_text && c.content_text.toLowerCase().includes(query)) ||
    (c.section_header && c.section_header.toLowerCase().includes(query))
  );
  renderChunkCards(filtered);
}

function openPromoteChunkModal(chunkId) {
  const chunk = activeBookChunks.find(c => c.id === chunkId);
  if (!chunk) return;

  const currentBook = cachedAdminBooks.find(b => b.id === activeAdminBookId);

  document.getElementById("form-rule-book-id").value = activeAdminBookId || "";
  document.getElementById("form-rule-chunk-id").value = chunk.id;
  document.getElementById("form-rule-page").value = chunk.page_number;

  document.getElementById("form-rule-authority").value = currentBook?.authority || "US FDA";
  document.getElementById("form-rule-code").value = currentBook?.regulation_code || `Clause P.${chunk.page_number}`;
  document.getElementById("form-rule-name").value = chunk.section_header || "Statutory Requirement";
  document.getElementById("form-rule-text").value = chunk.content_text;

  const candidate = chunk.detected_rule_candidate || {};
  const ruleTypeSelect = document.getElementById("form-rule-type");
  ruleTypeSelect.value = candidate.rule_type || "COMPLETENESS";
  toggleRuleTypeInputs(ruleTypeSelect.value);

  if (candidate.rule_type === "BOUNDARY") {
    document.getElementById("form-rule-param").value = candidate.parameter_target || "";
    document.getElementById("form-rule-op").value = candidate.operator || "<=";
    document.getElementById("form-rule-thresh").value = candidate.threshold_value || "";
    document.getElementById("form-rule-min").value = candidate.min_value || "";
    document.getElementById("form-rule-max").value = candidate.max_value || "";
  } else if (candidate.mandatory_fields) {
    document.getElementById("form-rule-mandatory-fields").value = candidate.mandatory_fields.join(", ");
  }

  document.getElementById("form-rule-severity").value = candidate.severity || "MAJOR";
  document.getElementById("form-rule-doc-type").value = candidate.target_document || "ALL";

  document.getElementById("modal-rule-title").textContent = `Promote Chunk (Page ${chunk.page_number}) to Active Rule`;
  openModal("modal-create-rule");
}

function toggleRuleTypeInputs(type) {
  const compCont = document.getElementById("rule-type-completeness-container");
  const boundCont = document.getElementById("rule-type-boundary-container");
  if (type === "BOUNDARY") {
    compCont?.classList.add("hidden");
    boundCont?.classList.remove("hidden");
  } else {
    compCont?.classList.remove("hidden");
    boundCont?.classList.add("hidden");
  }
}

// -------------------------------------------------------------
// 3. ADMIN: ACTIVE RULE CATALOG MANAGEMENT
// -------------------------------------------------------------
async function loadAdminRuleCatalog() {
  const tbody = document.getElementById("admin-rules-catalog-tbody");
  if (!tbody) return;

  try {
    const res = await fetch(`${API_BASE}/regulatory/rules`);
    const rules = await res.json();

    if (!rules || rules.length === 0) {
      tbody.innerHTML = `<tr><td colspan="8" class="px-4 py-8 text-center text-slate-400">No active regulatory rules in catalog. Add a rule or promote a chunk.</td></tr>`;
      return;
    }

    tbody.innerHTML = rules.map(r => {
      const typeBadge = r.rule_type === "BOUNDARY"
        ? `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-purple-100 text-purple-800">Numerical Bound</span>`
        : `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-teal-100 text-teal-800">Completeness</span>`;

      const statusToggle = r.is_active
        ? `<button onclick="toggleRuleActive('${r.id}')" class="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-100 text-emerald-800 hover:bg-emerald-200">Active</button>`
        : `<button onclick="toggleRuleActive('${r.id}')" class="px-2 py-0.5 rounded text-[10px] font-semibold bg-slate-200 text-slate-600 hover:bg-slate-300">Disabled</button>`;

      let conditionText = r.rule_type === "BOUNDARY"
        ? `${r.parameter_target} ${r.operator || '<='} ${r.threshold_value !== null ? r.threshold_value : `[${r.min_value} - ${r.max_value}]`}`
        : (r.mandatory_fields && r.mandatory_fields.length > 0 ? `Required: ${r.mandatory_fields.join(", ")}` : escapeHtml(r.title));

      return `
        <tr class="hover:bg-slate-50 transition text-xs">
          <td class="px-3 py-2.5 font-bold text-slate-800">${escapeHtml(r.authority)}</td>
          <td class="px-3 py-2.5 font-mono text-[11px] text-indigo-700 font-semibold">${escapeHtml(r.regulation_code)}</td>
          <td class="px-3 py-2.5">${typeBadge}</td>
          <td class="px-3 py-2.5 font-semibold text-slate-700">${escapeHtml(r.document_type_applied)}</td>
          <td class="px-3 py-2.5 max-w-xs truncate text-slate-800" title="${escapeHtml(conditionText)}">
            <span class="font-semibold">${escapeHtml(r.title)}</span>
            <div class="text-[10px] font-mono text-slate-500 truncate">${escapeHtml(conditionText)}</div>
          </td>
          <td class="px-3 py-2.5">${getSeverityBadge(r.severity_if_missing)}</td>
          <td class="px-3 py-2.5">${statusToggle}</td>
          <td class="px-3 py-2.5 text-right">
            <button onclick="deleteCatalogRule('${r.id}')" class="text-rose-500 hover:text-rose-700 text-xs p-1">
              <i class="fa-solid fa-trash"></i>
            </button>
          </td>
        </tr>
      `;
    }).join("");

  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="8" class="px-4 py-6 text-center text-rose-500">Error loading rule catalog: ${err.message}</td></tr>`;
  }
}

async function saveRuleToCatalog() {
  const authority = document.getElementById("form-rule-authority").value.trim();
  const code = document.getElementById("form-rule-code").value.trim();
  const title = document.getElementById("form-rule-name").value.trim();
  const docType = document.getElementById("form-rule-doc-type").value;
  const ruleType = document.getElementById("form-rule-type").value;
  const text = document.getElementById("form-rule-text").value.trim();
  const severity = document.getElementById("form-rule-severity").value;
  const pageNum = parseInt(document.getElementById("form-rule-page").value) || 1;
  const bookId = document.getElementById("form-rule-book-id").value || null;
  const chunkId = document.getElementById("form-rule-chunk-id").value || null;

  if (!authority || !code || !title || !text) {
    alert("Please fill in Authority, Regulation Code, Title, and Requirement text.");
    return;
  }

  const payload = {
    book_id: bookId,
    chunk_id: chunkId,
    authority: authority,
    regulation_code: code,
    title: title,
    section: `Page ${pageNum}`,
    document_type_applied: docType,
    requirement_text: text,
    rule_type: ruleType,
    severity_if_missing: severity,
    source_page_number: pageNum
  };

  if (ruleType === "BOUNDARY") {
    payload.parameter_target = document.getElementById("form-rule-param").value.trim();
    payload.operator = document.getElementById("form-rule-op").value;
    payload.threshold_value = parseFloat(document.getElementById("form-rule-thresh").value) || null;
    payload.min_value = parseFloat(document.getElementById("form-rule-min").value) || null;
    payload.max_value = parseFloat(document.getElementById("form-rule-max").value) || null;
  } else {
    const rawFields = document.getElementById("form-rule-mandatory-fields").value;
    payload.mandatory_fields = rawFields.split(",").map(f => f.trim().toLowerCase()).filter(f => f.length > 0);
  }

  try {
    const res = await fetch(`${API_BASE}/admin/rules/create-rule`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) throw new Error("Failed to create rule.");

    closeModal("modal-create-rule");
    alert("Regulatory Rule Saved into Active Catalog!");

    loadAdminRuleCatalog();
    loadRegulatoryRules();

  } catch (err) {
    alert("Error saving rule: " + err.message);
  }
}

async function toggleRuleActive(ruleId) {
  try {
    await fetch(`${API_BASE}/admin/rules/${ruleId}/toggle`, { method: "PUT" });
    loadAdminRuleCatalog();
    loadRegulatoryRules();
  } catch (err) {
    alert("Error toggling rule status: " + err.message);
  }
}

async function deleteCatalogRule(ruleId) {
  if (!confirm("Are you sure you want to delete this regulatory rule?")) return;
  try {
    await fetch(`${API_BASE}/admin/rules/${ruleId}`, { method: "DELETE" });
    loadAdminRuleCatalog();
    loadRegulatoryRules();
  } catch (err) {
    alert("Error deleting rule: " + err.message);
  }
}

// -------------------------------------------------------------
// 4. USER: INGESTION & DOCUMENT EXTRACTION
// -------------------------------------------------------------
async function loadDocuments() {
  const tbody = document.getElementById("documents-tbody");
  if (!tbody) return;

  try {
    const res = await fetch(`${API_BASE}/documents`);
    const docs = await res.json();
    cachedDocuments = docs;

    if (!docs || docs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="px-4 py-8 text-center text-slate-400">No documents uploaded yet. Upload an analytical report above to begin verification.</td></tr>`;
      return;
    }

    if (!activeDocumentId && docs.length > 0) {
      activeDocumentId = docs[0].id;
      activeCaseId = docs[0].case_id;
    }

    tbody.innerHTML = docs.map(doc => {
      const typeBadge = getTypeBadge(doc.document_type);
      const shortHash = doc.sha256 ? `${doc.sha256.substring(0, 10)}...` : "N/A";
      const statusBadge = doc.processing_status === "EXTRACTED"
        ? `<span class="px-2 py-0.5 rounded text-[10px] bg-emerald-100 text-emerald-800 font-semibold">Extracted</span>`
        : `<span class="px-2 py-0.5 rounded text-[10px] bg-amber-100 text-amber-800 font-semibold">${escapeHtml(doc.processing_status)}</span>`;

      return `
        <tr class="hover:bg-slate-50 transition">
          <td class="px-4 py-3 font-semibold text-slate-800 flex items-center space-x-2">
            <i class="fa-regular fa-file-lines text-teal-600"></i>
            <span>${escapeHtml(doc.file_name)}</span>
          </td>
          <td class="px-4 py-3">${typeBadge}</td>
          <td class="px-4 py-3 font-mono text-[11px] text-slate-500">${escapeHtml(doc.file_format || "PDF")}</td>
          <td class="px-4 py-3 text-slate-600">${doc.page_count || 1}</td>
          <td class="px-4 py-3 font-mono text-[11px] text-slate-500" title="${escapeHtml(doc.sha256)}">${shortHash}</td>
          <td class="px-4 py-3">${statusBadge}</td>
          <td class="px-4 py-3 text-right">
            <button onclick="inspectDocument('${doc.id}')" class="bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs px-2.5 py-1 rounded transition font-medium">
              <i class="fa-solid fa-magnifying-glass mr-1"></i> Inspect
            </button>
          </td>
        </tr>
      `;
    }).join("");

  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" class="px-4 py-6 text-center text-rose-500">Error loading documents: ${err.message}</td></tr>`;
  }
}

async function inspectDocument(documentId) {
  const panel = document.getElementById("active-doc-inspection-panel");
  const title = document.getElementById("inspect-doc-title");
  const tbody = document.getElementById("inspect-params-tbody");
  if (!panel || !tbody) return;

  activeDocumentId = documentId;

  try {
    const res = await fetch(`${API_BASE}/documents/${documentId}`);
    if (!res.ok) throw new Error("Document details not found.");
    const data = await res.json();
    const doc = data.document;
    const params = data.parameters || [];

    activeCaseId = doc.case_id;

    title.innerHTML = `${escapeHtml(doc.file_name)} <span class="text-xs font-normal text-slate-500 ml-2">(${escapeHtml(doc.document_type)} - SHA-256: ${doc.sha256.substring(0, 12)}...)</span>`;
    panel.classList.remove("hidden");

    if (params.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" class="px-3 py-4 text-center text-slate-400">No key-value parameters detected in this document.</td></tr>`;
      return;
    }

    tbody.innerHTML = params.map(p => {
      const confPct = Math.round((p.confidence || 0.95) * 100);
      return `
        <tr class="hover:bg-slate-50">
          <td class="px-3 py-2 font-semibold text-teal-800">${escapeHtml(p.canonical_key)}</td>
          <td class="px-3 py-2 text-slate-600">${escapeHtml(p.raw_key)}</td>
          <td class="px-3 py-2 text-slate-900 font-semibold">${escapeHtml(p.raw_value)}</td>
          <td class="px-3 py-2 text-indigo-700 font-medium">${p.normalized_numeric_value !== null ? p.normalized_numeric_value : "-"}</td>
          <td class="px-3 py-2 text-slate-500">P.${p.page_number}</td>
          <td class="px-3 py-2">
            <span class="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] bg-slate-100 text-slate-700">
              ${confPct}%
            </span>
          </td>
        </tr>
      `;
    }).join("");

    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });

  } catch (err) {
    alert("Failed to inspect document: " + err.message);
  }
}

// -------------------------------------------------------------
// COMPILER DIAGNOSTIC CONSOLE & VIEWER HELPERS
// -------------------------------------------------------------
let cachedCompilerRawOutput = "";

function toggleCompilerView(mode) {
  const terminalView = document.getElementById("compiler-terminal-view");
  const cardsView = document.getElementById("compiler-cards-view");
  const btnTerminal = document.getElementById("btn-tab-compiler-terminal");
  const btnCards = document.getElementById("btn-tab-compiler-cards");

  if (!terminalView || !cardsView) return;

  if (mode === "terminal") {
    terminalView.classList.remove("hidden");
    terminalView.classList.add("block");
    cardsView.classList.add("hidden");
    cardsView.classList.remove("block");

    if (btnTerminal) {
      btnTerminal.className = "btn btn-dark btn-sm";
    }
    if (btnCards) {
      btnCards.className = "btn btn-outline-secondary btn-sm";
    }
  } else {
    cardsView.classList.remove("hidden");
    cardsView.classList.add("block");
    terminalView.classList.add("hidden");
    terminalView.classList.remove("block");

    if (btnCards) {
      btnCards.className = "btn btn-dark btn-sm";
    }
    if (btnTerminal) {
      btnTerminal.className = "btn btn-outline-secondary btn-sm";
    }
  }
}

function copyCompilerOutput() {
  if (!cachedCompilerRawOutput) {
    const pre = document.getElementById("compiler-terminal-pre");
    cachedCompilerRawOutput = pre ? pre.textContent : "";
  }
  if (!cachedCompilerRawOutput) {
    alert("No compiler diagnostics output to copy.");
    return;
  }
  navigator.clipboard.writeText(cachedCompilerRawOutput).then(() => {
    alert("Compiler diagnostics copied to clipboard!");
  }).catch(() => {
    alert("Failed to copy diagnostics.");
  });
}

function syntaxHighlightCompilerOutput(rawText) {
  if (!rawText) return "";
  let escaped = escapeHtml(rawText);

  // Highlight Error and Warning codes
  escaped = escaped.replace(/(error\[[A-Z0-9]+\]:?)/g, '<span class="text-rose-400 font-bold">$1</span>');
  escaped = escaped.replace(/(warning\[[A-Z0-9]+\]:?)/g, '<span class="text-amber-400 font-bold">$1</span>');

  // Highlight Location Pointers
  escaped = escaped.replace(/(--&gt;\s+[^\n]+)/g, '<span class="text-cyan-300 font-bold">$1</span>');

  // Highlight ASCII Pointer Carets
  escaped = escaped.replace(/(\^[\^]+[^\n]*)/g, '<span class="text-rose-400 font-bold font-mono">$1</span>');

  // Highlight Meta Lines (= prefix)
  escaped = escaped.replace(/(= formula:[^\n]+)/g, '<span class="text-emerald-300 font-semibold">$1</span>');
  escaped = escaped.replace(/(= inputs:[^\n]+)/g, '<span class="text-teal-300 font-semibold">$1</span>');
  escaped = escaped.replace(/(= clause:[^\n]+)/g, '<span class="text-indigo-300 font-semibold">$1</span>');
  escaped = escaped.replace(/(= citation:[^\n]+)/g, '<span class="text-indigo-300 font-semibold">$1</span>');
  escaped = escaped.replace(/(= impact:[^\n]+)/g, '<span class="text-amber-300 font-semibold">$1</span>');

  // Highlight REASON and IMPACT lines (! prefix) — most important, most eye-catching
  escaped = escaped.replace(/(! reason:\s+)([^\n]+)/g,
    '<span class="text-orange-300 font-bold">$1</span><span class="text-orange-200 font-bold bg-orange-950/50 px-1 rounded">$2</span>');
  escaped = escaped.replace(/(! impact:\s+)([^\n]+)/g,
    '<span class="text-rose-300 font-bold">$1</span><span class="text-rose-200 font-bold bg-rose-950/60 px-1 rounded">$2</span>');

  // Highlight Verdicts
  escaped = escaped.replace(/(\[FAIL\])/g, '<span class="text-rose-400 font-bold bg-rose-950/80 px-1 rounded border border-rose-700/60">$1</span>');
  escaped = escaped.replace(/(\[PASS\])/g, '<span class="text-emerald-400 font-bold bg-emerald-950/80 px-1 rounded border border-emerald-700/60">$1</span>');

  return escaped;
}

// -------------------------------------------------------------
// 5. USER: DATA CONSISTENCY VIEW & AUDIT
// -------------------------------------------------------------
async function loadConsistencyView() {
  const container = document.getElementById("consistency-results-container");
  const statKv = document.getElementById("stat-kv-status");
  const statGraph = document.getElementById("stat-graph-status");
  const statMath = document.getElementById("stat-math-status");
  const verdictBanner = document.getElementById("compilation-verdict-banner");

  if (!container) return;

  try {
    // 1. Ensure activeCaseId is resolved
    if (!activeCaseId) {
      if (cachedDocuments && cachedDocuments.length > 0) {
        activeDocumentId = cachedDocuments[0].id;
        activeCaseId = cachedDocuments[0].case_id;
      } else {
        const docsRes = await fetch(`${API_BASE}/documents`);
        const docs = await docsRes.json();
        if (docs && docs.length > 0) {
          cachedDocuments = docs;
          activeDocumentId = docs[0].id;
          activeCaseId = docs[0].case_id;
        }
      }
    }

    if (!activeCaseId) {
      const casesRes = await fetch(`${API_BASE}/cases`);
      const cases = await casesRes.json();
      if (cases && cases.length > 0) {
        activeCaseId = cases[0].id;
      }
    }

    if (!cachedDocuments || cachedDocuments.length === 0) {
      container.innerHTML = `<div class="text-center py-8 text-slate-400 text-xs">No documents uploaded yet. Upload a document to perform consistency checks.</div>`;
      if (statKv) statKv.innerHTML = `<span class="text-slate-400">Awaiting Upload</span>`;
      if (statGraph) statGraph.innerHTML = `<span class="text-slate-400">Awaiting Upload</span>`;
      if (statMath) statMath.innerHTML = `<span class="text-slate-400">Awaiting Upload</span>`;
      if (verdictBanner) verdictBanner.classList.add("hidden");
      return;
    }

    // 2. Fetch scoped findings for active case
    const findingsUrl = activeCaseId ? `${API_BASE}/findings?case_id=${activeCaseId}` : `${API_BASE}/findings`;
    const res = await fetch(findingsUrl);
    const findings = await res.json();

    // 3. Fetch rich compiler diagnostics from active case
    if (activeCaseId) {
      try {
        const diagRes = await fetch(`${API_BASE}/cases/${activeCaseId}/compiler-diagnostics`);
        if (diagRes.ok) {
          const diagData = await diagRes.json();
          renderCompilerDiagnostics(diagData);
        }
      } catch (_) {}
    }

    const kvMismatches = findings.filter(f => f.category === "CROSS_DOC_MISMATCH" || f.category === "METADATA_MISMATCH");
    const graphMismatches = findings.filter(f => f.category === "CHROMATOGRAM_GRAPH_VERIFICATION");
    const mathErrors = findings.filter(f => f.category === "CALCULATION_ERROR" || f.category === "ANALYTICAL_DISCREPANCY");

    if (statKv) {
      statKv.innerHTML = kvMismatches.length > 0
        ? `<span class="text-rose-600"><i class="fa-solid fa-triangle-exclamation mr-1"></i> ${kvMismatches.length} Mismatches</span>`
        : `<span class="text-emerald-600"><i class="fa-solid fa-circle-check mr-1"></i> Consistent (100%)</span>`;
    }

    if (statGraph) {
      statGraph.innerHTML = graphMismatches.length > 0
        ? `<span class="text-rose-600"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Area Mismatch Detected</span>`
        : `<span class="text-emerald-600"><i class="fa-solid fa-circle-check mr-1"></i> Peak Areas Match</span>`;
    }

    if (statMath) {
      statMath.innerHTML = mathErrors.length > 0
        ? `<span class="text-rose-600"><i class="fa-solid fa-calculator mr-1"></i> ${mathErrors.length} Calculation Delta</span>`
        : `<span class="text-emerald-600"><i class="fa-solid fa-circle-check mr-1"></i> Formulas Verified</span>`;
    }

    if (findings.length === 0) {
      container.innerHTML = `
        <div class="text-center py-10 bg-emerald-50/50 rounded-lg border border-emerald-200">
          <i class="fa-solid fa-circle-check text-3xl text-emerald-500 mb-2"></i>
          <h4 class="font-bold text-slate-800 text-sm">Full Data Consistency Confirmed</h4>
          <p class="text-xs text-slate-600 mt-1 max-w-md mx-auto">
            All repeated key-values (Batch, Product, Sample ID), chromatographic peak areas vs recorded worksheet values, and deterministic Assay % / Rf formulas match across all pages and documents without variance.
          </p>
        </div>
      `;
      return;
    }

    container.innerHTML = `
      <div class="space-y-3">
        ${findings.map(f => {
          const sevBadge = getSeverityBadge(f.severity);
          const hasComparison = f.value_a || f.value_b;
          return `
            <div class="p-4 bg-white border border-slate-200 rounded-lg shadow-xs hover:border-slate-300 transition">
              <div class="flex items-start justify-between">
                <div class="flex items-center space-x-2">
                  ${sevBadge}
                  <span class="font-mono text-[11px] text-slate-500">${escapeHtml(f.rule_id || f.category)}</span>
                </div>
                <span class="text-[11px] font-semibold ${f.status === 'NEW' ? 'text-amber-600' : 'text-slate-500'}">
                  Status: ${escapeHtml(f.status)}
                </span>
              </div>
              <p class="text-xs font-semibold text-slate-900 mt-2">${escapeHtml(f.description)}</p>

              ${hasComparison ? `
                <div class="grid grid-cols-1 md:grid-cols-2 gap-3 mt-3 bg-slate-50 p-2.5 rounded border border-slate-100 text-xs">
                  <div class="border-l-2 border-teal-500 pl-2">
                    <span class="text-[10px] font-semibold text-slate-500 block uppercase">${escapeHtml(f.doc_a_name || 'Document A')} ${f.doc_a_page ? `(Page ${f.doc_a_page})` : ''}</span>
                    <span class="font-mono font-bold text-slate-800">${escapeHtml(f.value_a || '-')}</span>
                  </div>
                  <div class="border-l-2 border-rose-500 pl-2">
                    <span class="text-[10px] font-semibold text-slate-500 block uppercase">${escapeHtml(f.doc_b_name || 'Document B / Graph / Calculated')} ${f.doc_b_page ? `(Page ${f.doc_b_page})` : ''}</span>
                    <span class="font-mono font-bold text-rose-700">${escapeHtml(f.value_b || '-')}</span>
                  </div>
                </div>
              ` : ''}

              <div class="mt-2.5 text-[11px] text-slate-500 flex items-center justify-between">
                <div><strong class="text-slate-700">Decision Impact:</strong> ${escapeHtml(f.decision_impact || 'Requires analytical verification.')}</div>
                <button onclick="openReviewModal('${f.id}')" class="text-teal-600 hover:text-teal-700 font-semibold underline text-xs">
                  Review
                </button>
              </div>
            </div>
          `;
        }).join("")}
      </div>
    `;

  } catch (err) {
    container.innerHTML = `<div class="text-center py-6 text-rose-500 text-xs">Error loading consistency findings: ${err.message}</div>`;
  }
}

// -------------------------------------------------------------
// 6. USER: HPLC PEAKS & ASSAY
// -------------------------------------------------------------
async function populateHplcSelect() {
  const select = document.getElementById("hplc-doc-select");
  if (!select) return;

  try {
    const res = await fetch(`${API_BASE}/documents`);
    const docs = await res.json();
    const hplcDocs = docs.filter(d => d.document_type === "HPLC_REPORT" || d.document_type === "COA" || d.file_format === "PDF");

    if (hplcDocs.length === 0) {
      select.innerHTML = `<option value="">No HPLC documents available</option>`;
      return;
    }

    select.innerHTML = hplcDocs.map(d => `
      <option value="${d.id}" ${d.id === activeDocumentId ? "selected" : ""}>${escapeHtml(d.file_name)} (${escapeHtml(d.document_type)})</option>
    `).join("");

    const targetId = select.value || hplcDocs[0].id;
    loadHplcDocumentData(targetId);

  } catch (err) {
    console.error("Error populating HPLC select:", err);
  }
}

async function loadHplcDocumentData(docId) {
  if (!docId) return;

  const paramsContainer = document.getElementById("hplc-params-container");
  const recalcOutput = document.getElementById("hplc-recalc-output");
  const peaksTbody = document.getElementById("hplc-peaks-tbody");

  try {
    const res = await fetch(`${API_BASE}/documents/${docId}`);
    if (!res.ok) throw new Error("Document details not found.");
    const data = await res.json();
    const params = data.parameters || [];
    const peaks = data.peaks || [];

    if (paramsContainer) {
      const paramMap = {};
      params.forEach(p => paramMap[p.canonical_key] = p.normalized_numeric_value !== null ? p.normalized_numeric_value : p.raw_value);

      paramsContainer.innerHTML = `
        <div class="flex justify-between py-1 border-b border-slate-100">
          <span class="text-slate-500">Sample Area (A_sample):</span>
          <span class="font-mono font-semibold text-slate-800">${paramMap['sample_area'] || (peaks[0]?.peak_area || '-')}</span>
        </div>
        <div class="flex justify-between py-1 border-b border-slate-100">
          <span class="text-slate-500">Standard Area (A_std):</span>
          <span class="font-mono font-semibold text-slate-800">${paramMap['standard_area'] || '-'}</span>
        </div>
        <div class="flex justify-between py-1 border-b border-slate-100">
          <span class="text-slate-500">Sample Weight (W_sample):</span>
          <span class="font-mono font-semibold text-slate-800">${paramMap['sample_weight'] ? `${paramMap['sample_weight']} mg` : '-'}</span>
        </div>
        <div class="flex justify-between py-1 border-b border-slate-100">
          <span class="text-slate-500">Standard Weight (W_std):</span>
          <span class="font-mono font-semibold text-slate-800">${paramMap['standard_weight'] ? `${paramMap['standard_weight']} mg` : '-'}</span>
        </div>
        <div class="flex justify-between py-1 border-b border-slate-100">
          <span class="text-slate-500">Reported Assay %:</span>
          <span class="font-mono font-bold text-teal-700">${paramMap['assay_percentage'] ? `${paramMap['assay_percentage']}%` : '-'}</span>
        </div>
      `;

      const sArea = paramMap['sample_area'] || (peaks[0]?.peak_area);
      const stdArea = paramMap['standard_area'];
      const sWt = paramMap['sample_weight'];
      const stdWt = paramMap['standard_weight'];
      const repAssay = paramMap['assay_percentage'];

      if (sArea && stdArea && sWt && stdWt) {
        try {
          const calcRes = await fetch(`${API_BASE}/analytical/hplc/calculate-assay`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              sample_area: parseFloat(sArea),
              std_area: parseFloat(stdArea),
              std_weight: parseFloat(stdWt),
              std_dilution: 100.0,
              sample_weight: parseFloat(sWt),
              sample_dilution: 100.0,
              std_purity: 99.8
            })
          });
          const calcData = await calcRes.json();
          if (calcData.success) {
            const delta = repAssay ? Math.abs(calcData.calculated_assay - parseFloat(repAssay)).toFixed(2) : null;
            recalcOutput.innerHTML = `
              <div class="space-y-1">
                <div>Deterministic Recalculated Assay: <strong class="text-teal-800">${calcData.calculated_assay}%</strong></div>
                <div>Specification (98.0 - 102.0%): <strong class="${calcData.in_specification ? 'text-emerald-600' : 'text-rose-600'}">${calcData.in_specification ? 'PASSED' : 'OUT OF SPEC'}</strong></div>
                ${delta !== null ? `<div>Delta vs Reported: <strong class="${delta > 0.1 ? 'text-rose-600' : 'text-emerald-600'}">${delta}% ${delta > 0.1 ? '(Discrepancy)' : '(Concordant)'}</strong></div>` : ''}
              </div>
            `;
          }
        } catch (calcErr) {
          recalcOutput.innerHTML = `<span class="text-slate-400">Calculation error: ${calcErr.message}</span>`;
        }
      } else {
        recalcOutput.innerHTML = `<span class="text-slate-400">Incomplete parameters for automated formula recalculation.</span>`;
      }
    }

    if (peaksTbody) {
      if (peaks.length === 0) {
        peaksTbody.innerHTML = `<tr><td colspan="8" class="px-4 py-6 text-center text-slate-400">No chromatographic peaks parsed in this document.</td></tr>`;
      } else {
        peaksTbody.innerHTML = peaks.map(pk => {
          const tailingPass = pk.tailing_factor <= 2.0;
          const platesPass = pk.theoretical_plates >= 2000.0;
          const suitPass = tailingPass && platesPass;

          return `
            <tr class="hover:bg-slate-50 font-mono text-[11px]">
              <td class="px-3 py-2 font-bold text-slate-800">${pk.peak_number}</td>
              <td class="px-3 py-2 font-sans font-semibold text-teal-800">${escapeHtml(pk.peak_name)}</td>
              <td class="px-3 py-2 text-slate-700">${pk.retention_time.toFixed(3)}</td>
              <td class="px-3 py-2 font-semibold text-slate-900">${pk.peak_area.toLocaleString()}</td>
              <td class="px-3 py-2 ${tailingPass ? 'text-slate-700' : 'text-rose-600 font-bold'}">${pk.tailing_factor.toFixed(2)}</td>
              <td class="px-3 py-2 ${platesPass ? 'text-slate-700' : 'text-rose-600 font-bold'}">${Math.round(pk.theoretical_plates).toLocaleString()}</td>
              <td class="px-3 py-2 text-slate-600">${pk.area_percent ? `${pk.area_percent.toFixed(2)}%` : '-'}</td>
              <td class="px-3 py-2 font-sans">
                <span class="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold ${suitPass ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-800'}">
                  ${suitPass ? 'Conforms' : 'Fail Suitability'}
                </span>
              </td>
            </tr>
          `;
        }).join("");
      }
    }

    renderChromatogramSvg(peaks);

  } catch (err) {
    console.error("Error loading HPLC document data:", err);
  }
}

function renderChromatogramSvg(peaks) {
  const container = document.getElementById("chromatogram-svg-container");
  if (!container) return;

  if (!peaks || peaks.length === 0) {
    container.innerHTML = `<span class="text-xs text-slate-400">No chromatographic peaks to plot.</span>`;
    return;
  }

  const width = 600;
  const height = 140;
  const padding = 30;

  const maxRt = Math.max(...peaks.map(p => p.retention_time), 8.0) * 1.15;
  const maxArea = Math.max(...peaks.map(p => p.peak_area), 1000);

  let pathD = `M ${padding} ${height - padding}`;
  const points = [];
  const numSteps = 200;

  for (let i = 0; i <= numSteps; i++) {
    const t = (i / numSteps) * maxRt;
    const x = padding + (t / maxRt) * (width - 2 * padding);
    let yVal = 0;

    peaks.forEach(pk => {
      const rt = pk.retention_time;
      const sigma = 0.15;
      const amp = (pk.peak_area / maxArea) * (height - 2 * padding - 15);
      const g = amp * Math.exp(-0.5 * Math.pow((t - rt) / sigma, 2));
      yVal += g;
    });

    const y = height - padding - yVal;
    points.push({ x, y, t });
  }

  pathD = `M ${points[0].x} ${points[0].y} ` + points.slice(1).map(p => `L ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");

  const annotations = peaks.map(pk => {
    const x = padding + (pk.retention_time / maxRt) * (width - 2 * padding);
    const amp = (pk.peak_area / maxArea) * (height - 2 * padding - 15);
    const y = height - padding - amp - 5;
    return `
      <circle cx="${x.toFixed(1)}" cy="${(y + 5).toFixed(1)}" r="3" fill="#14b8a6"/>
      <text x="${x.toFixed(1)}" y="${y.toFixed(1)}" fill="#99f6e4" font-size="10" font-family="monospace" text-anchor="middle">
        ${escapeHtml(pk.peak_name)} (${pk.retention_time}m)
      </text>
    `;
  }).join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" class="w-full h-full">
      <line x1="${padding}" y1="${height - padding}" x2="${width - padding}" y2="${height - padding}" stroke="#475569" stroke-width="1"/>
      <line x1="${padding}" y1="${padding}" x2="${padding}" y2="${height - padding}" stroke="#475569" stroke-width="1"/>
      <path d="${pathD}" fill="none" stroke="#2dd4bf" stroke-width="2"/>
      ${annotations}
      <text x="${width / 2}" y="${height - 8}" fill="#94a3b8" font-size="9" text-anchor="middle">Retention Time (Minutes)</text>
      <text x="${padding + 5}" y="${padding + 10}" fill="#94a3b8" font-size="9">Response (uV)</text>
    </svg>
  `;
}

// -------------------------------------------------------------
// 7. USER: TLC REPORT & RF
// -------------------------------------------------------------
async function populateTlcSelect() {
  const select = document.getElementById("tlc-doc-select");
  if (!select) return;

  try {
    const res = await fetch(`${API_BASE}/documents`);
    const docs = await res.json();
    const tlcDocs = docs.filter(d => d.document_type === "TLC_REPORT" || d.document_type === "COA" || d.file_format === "PDF");

    if (tlcDocs.length === 0) {
      select.innerHTML = `<option value="">No TLC documents available</option>`;
      return;
    }

    select.innerHTML = tlcDocs.map(d => `
      <option value="${d.id}" ${d.id === activeDocumentId ? "selected" : ""}>${escapeHtml(d.file_name)} (${escapeHtml(d.document_type)})</option>
    `).join("");

    const targetId = select.value || tlcDocs[0].id;
    loadTlcDocumentData(targetId);

  } catch (err) {
    console.error("Error populating TLC select:", err);
  }
}

async function loadTlcDocumentData(docId) {
  if (!docId) return;

  const content = document.getElementById("tlc-parameters-content");
  const breakdown = document.getElementById("tlc-calc-breakdown");
  const visualizer = document.getElementById("tlc-plate-visualizer");

  try {
    const res = await fetch(`${API_BASE}/documents/${docId}`);
    if (!res.ok) throw new Error("Document details not found.");
    const data = await res.json();
    const tlcRecords = data.tlc_records || [];

    if (tlcRecords.length === 0) {
      if (content) content.innerHTML = `<div class="text-slate-400">No TLC measurement data found in this document.</div>`;
      if (breakdown) breakdown.innerHTML = `Awaiting TLC report data...`;
      if (visualizer) visualizer.innerHTML = `<span class="text-xs text-slate-400">No TLC data to visualize</span>`;
      return;
    }

    const rec = tlcRecords[0];
    const calcRf = rec.calculated_rf;
    const repRf = rec.reported_rf;
    const delta = repRf !== null ? Math.abs(calcRf - repRf) : null;
    const isDiscrepant = delta !== null && delta > 0.01;

    if (content) {
      content.innerHTML = `
        <div class="space-y-1.5">
          <div class="flex justify-between py-1 border-b border-slate-100">
            <span class="text-slate-500">Sample ID / Description:</span>
            <span class="font-semibold text-slate-800">${escapeHtml(rec.sample_id || 'Sample Spot')}</span>
          </div>
          <div class="flex justify-between py-1 border-b border-slate-100">
            <span class="text-slate-500">Substance Distance (d_substance):</span>
            <span class="font-mono font-semibold text-slate-800">${rec.substance_distance_mm} mm</span>
          </div>
          <div class="flex justify-between py-1 border-b border-slate-100">
            <span class="text-slate-500">Solvent Front Distance (d_front):</span>
            <span class="font-mono font-semibold text-slate-800">${rec.solvent_front_distance_mm} mm</span>
          </div>
          <div class="flex justify-between py-1 border-b border-slate-100">
            <span class="text-slate-500">Reported Rf in Document:</span>
            <span class="font-mono font-bold ${isDiscrepant ? 'text-rose-600' : 'text-slate-800'}">${repRf !== null ? repRf.toFixed(4) : 'Not Reported'}</span>
          </div>
          <div class="flex justify-between py-1 border-b border-slate-100">
            <span class="text-slate-500">Deterministic Calculated Rf:</span>
            <span class="font-mono font-bold text-teal-700">${calcRf.toFixed(4)}</span>
          </div>
        </div>
      `;
    }

    if (breakdown) {
      breakdown.innerHTML = `
        <div class="space-y-1">
          <div>Formula Calculation: <strong>${rec.substance_distance_mm} mm / ${rec.solvent_front_distance_mm} mm = ${calcRf.toFixed(4)}</strong></div>
          ${delta !== null ? `
            <div>Calculation Concordance: <strong class="${isDiscrepant ? 'text-rose-600' : 'text-emerald-600'}">Delta = ${delta.toFixed(4)} ${isDiscrepant ? '(Calculation Discrepancy Flagged)' : '(Exact Match)'}</strong></div>
          ` : ''}
          <div>Monograph Specification (0.50 - 0.60): <strong class="${calcRf >= 0.50 && calcRf <= 0.60 ? 'text-emerald-600' : 'text-amber-600'}">${calcRf >= 0.50 && calcRf <= 0.60 ? 'Passes Identification' : 'Review Required'}</strong></div>
        </div>
      `;
    }

    if (visualizer) {
      const plateHeight = 280;
      const frontY = 30;
      const originY = plateHeight - 30;
      const travelRange = originY - frontY;
      const spotY = originY - (calcRf * travelRange);

      visualizer.innerHTML = `
        <div class="w-full h-full relative p-4 flex flex-col justify-between">
          <div class="absolute left-4 right-4 border-t-2 border-dashed border-teal-600 flex justify-between text-[10px] text-teal-700 font-mono" style="top: ${frontY}px;">
            <span>Solvent Front</span>
            <span>${rec.solvent_front_distance_mm} mm</span>
          </div>
          <div class="absolute left-1/2 -translate-x-1/2 flex items-center space-x-2" style="top: ${spotY - 12}px;">
            <div class="w-6 h-6 rounded-full bg-teal-600 shadow-md flex items-center justify-center text-white text-[9px] font-bold">
              Rf
            </div>
            <div class="text-[10px] font-mono font-bold text-slate-800 bg-white/80 px-1 rounded shadow-xs">
              ${calcRf.toFixed(3)} (${rec.substance_distance_mm}mm)
            </div>
          </div>
          <div class="absolute left-4 right-4 border-t-2 border-slate-400 flex justify-between text-[10px] text-slate-600 font-mono" style="top: ${originY}px;">
            <span>Origin Baseline</span>
            <span>0 mm</span>
          </div>
        </div>
      `;
    }

  } catch (err) {
    console.error("Error loading TLC data:", err);
  }
}

// -------------------------------------------------------------
// 8. USER: DISCREPANCY FINDINGS & REVIEW
// -------------------------------------------------------------
async function loadFindings() {
  const tbody = document.getElementById("findings-tbody");
  if (!tbody) return;

  try {
    const res = await fetch(`${API_BASE}/findings`);
    const findings = await res.json();

    if (!findings || findings.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" class="px-4 py-8 text-center text-slate-400">No findings detected yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = findings.map(f => {
      const sevBadge = getSeverityBadge(f.severity);
      const compText = f.value_a || f.value_b ? `${f.value_a || '-'} vs ${f.value_b || '-'}` : "Missing Field";
      return `
        <tr class="hover:bg-slate-50 transition">
          <td class="px-3 py-2.5">${sevBadge}</td>
          <td class="px-3 py-2.5 font-mono text-[11px] text-slate-600">${escapeHtml(f.category)}</td>
          <td class="px-3 py-2.5 text-slate-900 font-medium max-w-xs">${escapeHtml(f.description)}</td>
          <td class="px-3 py-2.5 text-slate-600">${escapeHtml(f.doc_a_name || 'N/A')} ${f.doc_a_page ? `(P.${f.doc_a_page})` : ''}</td>
          <td class="px-3 py-2.5 font-mono text-[11px] text-slate-700 max-w-xs truncate" title="${escapeHtml(compText)}">${escapeHtml(compText)}</td>
          <td class="px-3 py-2.5">
            <span class="inline-flex items-center px-2 py-0.5 rounded text-[10px] font-semibold ${f.status === 'NEW' ? 'bg-amber-100 text-amber-800' : 'bg-slate-100 text-slate-700'}">
              ${escapeHtml(f.status)}
            </span>
          </td>
          <td class="px-3 py-2.5 text-right">
            <button onclick="openReviewModal('${f.id}')" class="bg-teal-50 hover:bg-teal-100 text-teal-700 text-xs px-2.5 py-1 rounded transition font-medium border border-teal-200">
              Review
            </button>
          </td>
        </tr>
      `;
    }).join("");

  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="7" class="px-4 py-6 text-center text-rose-500">Error loading findings: ${err.message}</td></tr>`;
  }
}

async function openReviewModal(findingId) {
  try {
    const res = await fetch(`${API_BASE}/findings`);
    const findings = await res.json();
    const finding = findings.find(f => f.id === findingId);
    if (!finding) return;

    currentFindingForReview = finding;

    const details = document.getElementById("modal-finding-details");
    const statusSelect = document.getElementById("review-disposition-status");
    const justInput = document.getElementById("review-justification");

    details.innerHTML = `
      <div class="font-bold text-slate-900 mb-1">${escapeHtml(finding.category)} (${escapeHtml(finding.severity)})</div>
      <div class="text-slate-600 mb-2">${escapeHtml(finding.description)}</div>
      <div class="text-[11px] text-slate-500">Source: ${escapeHtml(finding.doc_a_name || 'Unknown')} | Rule: ${escapeHtml(finding.rule_id || 'N/A')}</div>
    `;

    statusSelect.value = finding.status === "NEW" ? "ACCEPTED" : finding.status;
    justInput.value = finding.resolution_reason || "";

    openModal("modal-review-finding");

  } catch (err) {
    alert("Error preparing review modal: " + err.message);
  }
}

async function submitFindingReview() {
  if (!currentFindingForReview) return;

  const status = document.getElementById("review-disposition-status").value;
  const justification = document.getElementById("review-justification").value.trim();

  if (!justification) {
    alert("Please provide a mandatory justification reason for regulatory compliance (ALCOA+).");
    return;
  }

  try {
    const res = await fetch(`${API_BASE}/findings/${currentFindingForReview.id}/review`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        status: status,
        comment: `Disposition set to ${status}`,
        justification_reason: justification
      })
    });

    if (!res.ok) throw new Error("Failed to submit review.");

    closeModal("modal-review-finding");
    await loadFindings();
    await loadConsistencyView();
    await loadAuditTrail();

  } catch (err) {
    alert("Error updating finding: " + err.message);
  }
}

function exportFindingsCsv() {
  fetch(`${API_BASE}/findings`)
    .then(r => r.json())
    .then(findings => {
      if (!findings || findings.length === 0) {
        alert("No findings available to export.");
        return;
      }

      const headers = ["ID", "Severity", "Category", "Description", "Source_Doc", "Source_Page", "Value_A", "Compare_Doc", "Value_B", "Status", "Decision_Impact"];
      const rows = findings.map(f => [
        `"${f.id}"`,
        `"${f.severity}"`,
        `"${f.category}"`,
        `"${(f.description || '').replace(/"/g, '""')}"`,
        `"${f.doc_a_name || ''}"`,
        `"${f.doc_a_page || ''}"`,
        `"${(f.value_a || '').replace(/"/g, '""')}"`,
        `"${f.doc_b_name || ''}"`,
        `"${(f.value_b || '').replace(/"/g, '""')}"`,
        `"${f.status}"`,
        `"${(f.decision_impact || '').replace(/"/g, '""')}"`
      ]);

      const csvContent = "data:text/csv;charset=utf-8," + [headers.join(","), ...rows.map(e => e.join(","))].join("\n");
      const encodedUri = encodeURI(csvContent);
      const link = document.createElement("a");
      link.setAttribute("href", encodedUri);
      link.setAttribute("download", `AdversIQ_Discrepancies_${new Date().toISOString().slice(0, 10)}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    });
}

// -------------------------------------------------------------
// 9. ACTIVE REGULATORY RULES (USER VIEW)
// -------------------------------------------------------------
async function loadRegulatoryRules() {
  const container = document.getElementById("regulatory-rules-container");
  if (!container) return;

  try {
    const res = await fetch(`${API_BASE}/regulatory/rules`);
    const rules = await res.json();

    container.innerHTML = rules.map(rule => {
      const authBadge = rule.authority.includes("FDA")
        ? `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-sky-100 text-sky-800">US FDA</span>`
        : (rule.authority.includes("CDSCO")
          ? `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-orange-100 text-orange-800">CDSCO India</span>`
          : `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-purple-100 text-purple-800">${escapeHtml(rule.authority)}</span>`);

      const typeBadge = rule.rule_type === "BOUNDARY"
        ? `<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-purple-50 text-purple-700 border border-purple-200">Bound: ${rule.parameter_target} ${rule.operator || '<='} ${rule.threshold_value !== null ? rule.threshold_value : `[${rule.min_value}-${rule.max_value}]`}</span>`
        : `<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-teal-50 text-teal-700 border border-teal-200">Completeness Check</span>`;

      return `
        <div class="bg-white p-4 rounded-lg border border-slate-200 shadow-sm space-y-2">
          <div class="flex items-center justify-between">
            ${authBadge}
            <span class="font-mono text-xs font-semibold text-slate-700">${escapeHtml(rule.regulation_code)}</span>
          </div>
          <div class="flex items-center justify-between">
            <h4 class="font-bold text-slate-900 text-xs">${escapeHtml(rule.title)}</h4>
            ${typeBadge}
          </div>
          <p class="text-xs text-slate-600">${escapeHtml(rule.requirement_text)}</p>
          <div class="pt-2 border-t border-slate-100 text-[11px] text-slate-500">
            <span class="font-semibold text-slate-700">Applies To:</span> ${escapeHtml(rule.document_type_applied)}
            ${rule.mandatory_fields && rule.mandatory_fields.length > 0 ? ` | <span class="font-semibold text-slate-700">Mandatory:</span> ${rule.mandatory_fields.join(", ")}` : ''}
          </div>
        </div>
      `;
    }).join("");

  } catch (err) {
    container.innerHTML = `<div class="col-span-2 text-rose-500 text-xs">Error loading rules: ${err.message}</div>`;
  }
}

// -------------------------------------------------------------
// 10. ALCOA+ AUDIT TRAIL
// -------------------------------------------------------------
async function loadAuditTrail() {
  const tbody = document.getElementById("audit-tbody");
  if (!tbody) return;

  try {
    const res = await fetch(`${API_BASE}/audit?limit=50`);
    const logs = await res.json();

    if (!logs || logs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="5" class="px-4 py-6 text-center text-slate-400">No audit events recorded yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = logs.map(l => {
      const dt = new Date(l.timestamp).toLocaleString();
      return `
        <tr class="hover:bg-slate-50 font-mono text-[11px]">
          <td class="px-4 py-2.5 text-slate-500">${dt}</td>
          <td class="px-4 py-2.5 text-slate-700 font-sans">${escapeHtml(l.user_email || 'system_deterministic')}</td>
          <td class="px-4 py-2.5 font-bold text-teal-800">${escapeHtml(l.action)}</td>
          <td class="px-4 py-2.5 text-slate-600">${escapeHtml(l.entity_name)} ${l.entity_id ? `(${escapeHtml(l.entity_id.substring(0, 8))}...)` : ''}</td>
          <td class="px-4 py-2.5 text-slate-800 font-sans">${escapeHtml(l.justification_reason || 'Automated execution')}</td>
        </tr>
      `;
    }).join("");

  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" class="px-4 py-6 text-center text-rose-500">Error loading audit logs: ${err.message}</td></tr>`;
  }
}

// -------------------------------------------------------------
// UTILITY HELPERS
// -------------------------------------------------------------
function openModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) modal.classList.remove("hidden");
}

function closeModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) modal.classList.add("hidden");
}

function getTypeBadge(docType) {
  switch (docType) {
    case "COA":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-semibold bg-blue-100 text-blue-800">CoA</span>`;
    case "HPLC_REPORT":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-100 text-emerald-800">HPLC Report</span>`;
    case "TLC_REPORT":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-100 text-amber-800">TLC Report</span>`;
    case "PRODUCT_SPEC":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-semibold bg-purple-100 text-purple-800">Product Spec</span>`;
    default:
      return `<span class="px-2 py-0.5 rounded text-[10px] font-semibold bg-slate-100 text-slate-700">${escapeHtml(docType || 'Document')}</span>`;
  }
}

function getChunkTypeBadge(chunkType) {
  switch (chunkType) {
    case "MONOGRAPH":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-100 text-indigo-800">Monograph</span>`;
    case "SYSTEM_SUITABILITY":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-100 text-emerald-800">Suitability</span>`;
    case "PROCEDURE":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-800">Procedure</span>`;
    default:
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-slate-100 text-slate-700">General</span>`;
  }
}

function getSeverityBadge(severity) {
  switch (severity) {
    case "CRITICAL":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-rose-100 text-rose-800 border border-rose-300">CRITICAL</span>`;
    case "MAJOR":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-300">MAJOR</span>`;
    case "MINOR":
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-yellow-100 text-yellow-800 border border-yellow-300">MINOR</span>`;
    default:
      return `<span class="px-2 py-0.5 rounded text-[10px] font-bold bg-slate-100 text-slate-700">INFO</span>`;
  }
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
