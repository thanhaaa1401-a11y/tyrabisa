/**
 * Tyra Performance Assistant - Single Page Application Client
 * Pure Real-time WebSockets + Instant Client-Side Reactivity
 */

const STATE = {
  districts: [],
  selectedDistricts: ["Quận 1"],
  allowGeneral: false,
  mandatoryAlways: false,
  excludedGroupIndices: new Set(),
  matchedGroups: [],
  allGroups: [],
  templates: [],
  templateSource: "saved", // 'saved' | 'new'
  isMultiTemplate: false, // Chế độ Lộ Trình / Đa Mẫu theo Quận (Đăng xong quận này qua quận khác)
  districtTemplateMap: {}, // Map: { "Quận 1": "Trần Đình Xu quận 1", "Quận 3": "Trần Quang Diệu quận 3" }
  queueStages: [
    { district: "Quận 1", template_name: "", max_groups: 5 },
    { district: "Quận 3", template_name: "", max_groups: 5 }
  ],
  routeMode: "round_robin", // 'round_robin' (xen kẽ Q1 -> Q3 -> Q10) | 'sequential' (tuần tự hết Q1 -> hết Q3)
  templatePhotoCounts: {}, // Cache số lượng ảnh từng mẫu
  activeMultiPhotoTemplate: "", // Mẫu đang mở album ảnh trong chế độ Đa Mẫu
  spinMode: "ai", // 'ai' | 'fast'
  timeMode: "now", // 'now' | 'schedule'
  scheduleTimes: ["09:00", "11:45", "15:00", "19:30"],
  scheduleRepeat: true,
  kpiFilter: "all", // 'all' | 'approved' | 'pending' | 'failed'
  kpiSelectedDate: null, // null | '20/11/2026'
  kpiSelectedSlot: null, // null | 'morning' | 'afternoon'...
  kpiSelectedDistrict: null, // null | 'Quận 1'
  kpiViewMode: "tree", // 'tree' | 'table'
  campaignSettings: {
    district_target_groups: {
      "Quận 1": 11,
      "Quận 3": 10,
      "Quận 10": 10,
      "Bình Thạnh": 10,
      "Phú Nhuận": 10,
      "Tân Bình": 10
    },
    delay_min: 60,
    delay_max: 90,
    enable_anti_fingerprint: true
  },
  uploadedImages: [], // array of { filename, data_base64, dataUrl }
  pipelineSteps: [
    { id: 1, name: "🏢 Chuẩn bị Tyra", desc: "Nạp bài & ảnh vào bộ nhớ" },
    { id: 2, name: "🌐 Mở Nhóm FB", desc: "Mở tab nhóm Facebook" },
    { id: 3, name: "📷 Đính Kèm Ảnh", desc: "Tải & biến thiên ảnh chống AI" },
    { id: 4, name: "✍️ Dán Bài Viết", desc: "Dán nội dung spin vào khung" },
    { id: 5, name: "🚀 Đăng & Chờ Load", desc: "Bấm đăng và chờ nạp bài" },
    { id: 6, name: "📊 Báo Bài KPI", desc: "Lưu vết bài viết vào Tyrahome" },
    { id: 7, name: "😴 Nghỉ An Toàn", desc: "Giãn cách chống Facebook quét spam" }
  ],
  tracker: {
    is_running: false,
    status_text: "Sẵn sàng",
    location: "Sẵn sàng",
    current_step_id: 0,
    action_detail: "Bấm nút bắt đầu để chạy chiến dịch",
    posted_count: 0,
    total_target: 30,
    current_group: "",
    countdown: 0,
    need_fb_login: false,
    logs: [],
    results: []
  }
};

let ws = null;

// Safe Fetch helper that handles non-JSON / HTML errors gracefully (especially in Safari)
async function safeFetchJson(url, options = {}) {
  const res = await fetch(url, options);
  const text = await res.text();
  if (!res.ok) {
    let errMsg = "";
    try {
      const parsed = JSON.parse(text);
      errMsg = parsed.message || parsed.detail || "";
      if (typeof errMsg !== "string") errMsg = JSON.stringify(errMsg);
    } catch (_) { }
    throw new Error(errMsg || `Lỗi máy chủ (${res.status}): ${text.slice(0, 120)}`);
  }
  if (!text || !text.trim()) {
    return { status: "ok" };
  }
  try {
    return JSON.parse(text);
  } catch (err) {
    throw new Error(`Dữ liệu máy chủ không đúng định dạng JSON: ${text.slice(0, 100)}`);
  }
}

// Initialize on DOM loaded
document.addEventListener("DOMContentLoaded", () => {
  setupTabs();
  setupWebSocket();
  loadConfig();
  loadCampaignSettings();
  loadGroups();
  loadTemplates();
  setupPhotoDropzone();
  setupTemplatePhotoDropzone();
  setupEventListeners();
  renderStepper();
  loadAccounts();
  loadMatrixConfig();
  updateSpinButtonsState();

  const savedDistricts = localStorage.getItem("tyra_selected_districts");
  if (savedDistricts) {
    try {
      const parsed = JSON.parse(savedDistricts);
      if (Array.isArray(parsed) && parsed.length > 0) {
        STATE.selectedDistricts = parsed;
      }
    } catch (e) { }
  }

  const savedRouteMode = localStorage.getItem("tyra_route_mode");
  if (savedRouteMode) {
    setRouteMode(savedRouteMode);
  }

  const savedScheduleTimes = localStorage.getItem("tyra_schedule_times");
  if (savedScheduleTimes) {
    try {
      STATE.scheduleTimes = JSON.parse(savedScheduleTimes);
    } catch (e) { }
  }
  const savedScheduleRepeat = localStorage.getItem("tyra_schedule_repeat");
  if (savedScheduleRepeat !== null) {
    STATE.scheduleRepeat = (savedScheduleRepeat === "1");
  }
  renderScheduleSlots();
  setInterval(renderScheduleSlots, 30000);
  // Tự động làm mới trạng thái tài khoản liên tục mỗi 15 giây
  setInterval(loadAccounts, 15000);
});

// --- TABS SWITCHER ---
const SETTINGS_SUBTABS = new Set(["tab-groups", "tab-kpi"]);

function updateGroupCountBadges(count) {
  const txt = String(count ?? 0);
  ["totalGroupsBadge", "subNavGroupsBadge", "settingsGroupsBadge"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  });
}

function activateTab(tabId) {
  if (!tabId) return;
  const targetPane = document.getElementById(tabId);
  if (!targetPane) return;

  const isSettingsSub = SETTINGS_SUBTABS.has(tabId);
  const bottomActiveTab = isSettingsSub ? "tab-settings" : tabId;

  document.querySelectorAll(".tab-btn").forEach(b => {
    b.classList.toggle("active", b.getAttribute("data-tab") === bottomActiveTab);
  });
  document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));
  targetPane.classList.add("active");

  const subNav = document.getElementById("settingsSubNav");
  if (subNav) {
    subNav.style.display = isSettingsSub ? "flex" : "none";
  }
  document.querySelectorAll(".settings-sub-btn").forEach(sb => {
    sb.classList.toggle("active", sb.getAttribute("data-subtab") === tabId);
  });

  window.scrollTo({ top: 0, behavior: "instant" in window ? "instant" : "auto" });

  // Lazy-load nội dung các tab để tăng tốc tải trang tuyệt đối
  if (tabId === "tab-albums") {
    renderAllAlbumsTab();
  } else if (tabId === "tab-matrix") {
    loadMatrixConfig();
  } else if (tabId === "tab-accounts") {
    loadAccounts();
  } else if (tabId === "tab-logs") {
    renderLogMissionStatus(STATE.tracker);
    renderTerminalLogs();
  }
}
window.activateTab = activateTab;

function setupTabs() {
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      activateTab(btn.getAttribute("data-tab"));
    });
  });
}

// --- WEBSOCKET CONNECTION ---
function setupWebSocket() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${protocol}//${window.location.host}/ws`;

  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    console.log("WebSocket connected to Tyra Assistant");
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      if (msg.type === "init") {
        if (msg.data.districts) STATE.districts = msg.data.districts;
        if (msg.data.pipeline_steps) STATE.pipelineSteps = msg.data.pipeline_steps;
        if (msg.data.tracker) {
          STATE.tracker = msg.data.tracker;
          applyTrackerUpdate();
        }
        renderDistrictChips();
        recalcMatchingGroups();
      } else if (msg.type === "tracker_update") {
        STATE.tracker = msg.data;
        applyTrackerUpdate();
      }
    } catch (e) {
      console.error("WS Parse Error", e);
    }
  };

  ws.onclose = () => {
    console.log("WebSocket disconnected. Reconnecting in 2s...");
    setTimeout(setupWebSocket, 2000);
  };
}

// --- APPLY REALTIME TRACKER UPDATE ---
function applyTrackerUpdate() {
  const t = STATE.tracker;

  // Header status badge
  const badge = document.getElementById("botStatusBadge");
  if (t.is_running) {
    if (t.current_step_id === 7 && t.countdown > 0) {
      badge.className = "badge badge-status paused";
      badge.textContent = `😴 Đang nghỉ (${t.countdown}s)`;
    } else {
      badge.className = "badge badge-status active";
      badge.textContent = `⚡ Đang chạy: Bước ${t.current_step_id}/7`;
    }
  } else {
    badge.className = "badge badge-status";
    badge.textContent = "⚪ Sẵn sàng";
  }

  // Location & Action
  const liveLocEl = document.getElementById("liveLocation");
  if (liveLocEl) liveLocEl.textContent = t.location || "Sẵn sàng";
  const liveActEl = document.getElementById("liveAction");
  if (liveActEl) liveActEl.textContent = t.action_detail || "Chưa có thao tác";

  // Stepper updates
  renderStepper();

  // Progress Bar
  let total = t.total_target;
  if (!t.is_running && (!total || total === 15)) {
    total = (typeof getDynamicConfiguredTarget === "function") ? getDynamicConfiguredTarget() : 30;
  }
  total = Math.max(total || 30, 1);
  const posted = t.posted_count || 0;
  const pct = Math.min(Math.round((posted / total) * 100), 100);
  const txtProgressEl = document.getElementById("txtProgressPct");
  if (txtProgressEl) txtProgressEl.textContent = `${pct}% (${posted}/${total} nhóm)`;
  const progressFillEl = document.getElementById("progressFill");
  if (progressFillEl) progressFillEl.style.width = `${pct}%`;

  // Metrics
  const metricPostedEl = document.getElementById("metricPosted");
  if (metricPostedEl) metricPostedEl.textContent = `${posted} / ${total}`;
  const metricGroupEl = document.getElementById("metricGroup");
  if (metricGroupEl) metricGroupEl.textContent = t.current_group || "Chưa có";
  const metricCountdownEl = document.getElementById("metricCountdown");
  if (metricCountdownEl) {
    metricCountdownEl.textContent = t.countdown > 0 ? `${t.countdown}s` : (t.is_running ? "Đang xử lý" : "Sẵn sàng");
  }

  // Check if Facebook login is needed
  if (t.need_fb_login) {
    showToast("⚠️ Facebook chưa đăng nhập! Hãy bấm nút 'Đăng nhập Facebook' ở góc trên để đăng nhập 1 lần.", "error");
  }

  // Update Sub-Accounts sync join buttons state
  const btnStartSync = document.getElementById("btnStartSyncJoin");
  const btnStopSync = document.getElementById("btnStopSyncJoin");
  if (btnStartSync && btnStopSync) {
    if (t.is_running && t.location === "Đồng bộ nhóm phụ") {
      btnStartSync.style.display = "none";
      btnStopSync.style.display = "inline-flex";
    } else if (!t.is_running && btnStopSync.style.display !== "none") {
      btnStartSync.style.display = "inline-flex";
      btnStartSync.disabled = false;
      btnStopSync.style.display = "none";
    }
  }

  // Live Spun Content update (Hiển thị ngay bài viết vừa spin ra màn hình)
  const spunBox = document.getElementById("spunContentBox");
  const spunText = document.getElementById("spunContentText");
  if (spunBox && spunText) {
    if (t.last_spun_content && t.last_spun_content.trim().length > 10) {
      if (spunText.textContent !== t.last_spun_content) {
        spunText.textContent = t.last_spun_content;
      }
      spunBox.style.display = "block";
    }
  }

  // Live KPI table preview
  renderResultsTable();

  // Terminal log & Mission Status
  renderTerminalLogs();
  renderLogMissionStatus(t);
}

// --- RENDER 7-STEP PIPELINE STEPPER (MÀU SẮC ĐỒNG BỘ THEO QUẬN ĐANG ĐĂNG) ---
function renderStepper() {
  const container = document.getElementById("stepperStepsList");
  if (!container) return;
  const currentStep = STATE.tracker.current_step_id || 0;
  const isRunning = STATE.tracker.is_running;
  const stepDurations = STATE.tracker.step_durations || {};
  const failedStep = STATE.tracker.failed_at_step;

  // Lấy màu đặc trưng của Quận đang đăng
  const currentDist = STATE.tracker.current_district || (STATE.selectedDistricts && STATE.selectedDistricts[0]) || "";
  const theme = (typeof getDistrictCardTheme === "function") ? getDistrictCardTheme(currentDist) : {
    borderTop: "#2563eb",
    border: "rgba(37,99,235,0.35)",
    bgGradient: "linear-gradient(180deg, #eff6ff 0%, #ffffff 90px)",
    badgeBg: "#dbeafe",
    badgeColor: "#1d4ed8",
    badgeBorder: "#bfdbfe"
  };

  container.innerHTML = STATE.pipelineSteps.map(s => {
    let statusClass = "";
    let statusBadge = "Chờ";
    let durationPill = "";
    let cardStyle = "";
    let iconStyle = "";
    let nameStyle = "";
    let badgeStyle = "";

    const recordedDuration = stepDurations[s.id] || stepDurations[String(s.id)];

    if (failedStep && s.id === failedStep) {
      statusClass = "failed";
      statusBadge = "Lỗi";
      if (recordedDuration !== undefined && recordedDuration !== null) {
        durationPill = `<span class="step-duration-pill failed" style="background:var(--danger-bg); color:var(--danger-text); border-color:var(--danger-border);">${recordedDuration}s</span>`;
      }
    } else if (failedStep && s.id > failedStep && s.id < 7) {
      statusClass = "skipped";
      statusBadge = "Bỏ qua";
    } else if (s.id < currentStep && (!failedStep || s.id < failedStep)) {
      statusClass = "done";
      statusBadge = "Xong";
      if (recordedDuration !== undefined && recordedDuration !== null) {
        durationPill = `<span class="step-duration-pill done">${recordedDuration}s</span>`;
      }
    } else if (s.id === currentStep && isRunning) {
      statusClass = "active";
      if (s.id === 7 && STATE.tracker.countdown > 0) {
        statusBadge = `${STATE.tracker.countdown}s`;
        durationPill = `<span class="step-duration-pill active" style="background:${theme.badgeBg}; color:${theme.badgeColor}; border-color:${theme.badgeBorder};">Giãn cách</span>`;
      } else {
        statusBadge = "Đang chạy";
        durationPill = `<span class="step-duration-pill active" id="liveStepDurationTicker" style="background:${theme.badgeBg}; color:${theme.badgeColor}; border-color:${theme.badgeBorder}; font-weight:700;">0.0s</span>`;
      }
      // ÁP DỤNG MÀU CỦA QUẬN ĐANG ĐĂNG!
      cardStyle = `border: 2px solid ${theme.borderTop} !important; background: ${theme.bgGradient} !important; box-shadow: 0 4px 14px ${theme.border} !important;`;
      iconStyle = `background: ${theme.borderTop} !important; color: #ffffff !important; font-weight: 800;`;
      nameStyle = `color: ${theme.badgeColor} !important; font-weight: 800;`;
      badgeStyle = `background: ${theme.badgeBg} !important; color: ${theme.badgeColor} !important; border: 1px solid ${theme.badgeBorder} !important; font-weight: 700;`;
    }

    const iconContent = (failedStep && s.id === failedStep) ? "✗" : (s.id < currentStep && (!failedStep || s.id < failedStep)) ? "✓" : s.id;

    return `
      <div class="step-card ${statusClass}" style="${cardStyle}">
        <div class="step-icon" style="${iconStyle}">${iconContent}</div>
        <div class="step-info">
          <div class="step-name" style="${nameStyle}">${s.name}</div>
          <div class="step-desc">${s.desc}</div>
        </div>
        <div style="display: flex; align-items: center; gap: 6px;">
          ${durationPill}
          <div class="step-badge" style="${badgeStyle}">${statusBadge}</div>
        </div>
      </div>
    `;
  }).join("");
}

// Bộ đếm thời gian thực cho bước đang chạy
setInterval(() => {
  const ticker = document.getElementById("liveStepDurationTicker");
  if (!ticker) return;
  const t = STATE.tracker;
  if (!t.is_running || t.current_step_id <= 0 || t.current_step_id >= 7) return;
  const startT = t.current_step_start_time || 0;
  if (startT > 0) {
    const elapsed = Math.max(0.1, (Date.now() / 1000) - startT).toFixed(1);
    ticker.textContent = `${elapsed}s`;
  }
}, 100);

// --- HIERARCHICAL DRILLDOWN & TREE HELPERS (NGÀY -> KHUNG GIỜ -> QUẬN) ---
function extractItemDate(r) {
  if (r["Thời gian"]) {
    const parts = r["Thời gian"].trim().split(" ");
    if (parts.length > 1) return parts[1];
  }
  if (r.created_at) {
    const parts = r.created_at.trim().split(" ");
    if (parts.length > 1) return parts[1];
  }
  if (r.posted_at_ts && r.posted_at_ts > 0) {
    const d = new Date(r.posted_at_ts * 1000);
    const day = String(d.getDate()).padStart(2, '0');
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const year = d.getFullYear();
    return `${day}/${month}/${year}`;
  }
  return "20/11/2026";
}

function extractItemSlot(r) {
  const slotId = r.slot_id || "";
  let sessionTs = null;

  // 1. Trích xuất timestamp session đợt chạy ở cuối slot_id (ví dụ: matrix_morning_1795189172)
  const match = slotId.match(/_(\d{10})$/);
  if (match) {
    sessionTs = parseInt(match[1], 10);
  } else if (r.posted_at_ts) {
    sessionTs = Math.floor(r.posted_at_ts);
  }

  // 2. Xác định giờ bắt đầu đợt chạy
  let timeStr = "";
  let hour = -1;
  if (sessionTs) {
    const d = new Date(sessionTs * 1000);
    hour = d.getHours();
    const min = String(d.getMinutes()).padStart(2, '0');
    timeStr = `${String(hour).padStart(2, '0')}:${min}`;
  } else {
    const tStr = r["Thời gian"] || r.created_at || "";
    const m = tStr.match(/(\d{1,2}):(\d{2})/);
    if (m) {
      hour = parseInt(m[1], 10);
      timeStr = `${String(hour).padStart(2, '0')}:${m[2]}`;
    }
  }

  // 3. Icon theo buổi thực tế
  let periodIcon = "⏰";
  if (hour >= 5 && hour < 12) periodIcon = "🌅";
  else if (hour >= 12 && hour < 14) periodIcon = "☀️";
  else if (hour >= 14 && hour < 18) periodIcon = "🌇";
  else if (hour >= 18 && hour <= 23) periodIcon = "🌙";
  else if (hour >= 0 && hour < 5) periodIcon = "🌌";

  // 4. Lấy tên cấu hình slot chuẩn (Sáng, Trưa, Chiều, Tối...)
  let slotBaseName = "";
  if (typeof MATRIX_STATE !== "undefined" && MATRIX_STATE.slots) {
    const found = MATRIX_STATE.slots.find(s => slotId.startsWith(`matrix_${s.id}`) || slotId.includes(s.id));
    if (found) {
      slotBaseName = found.name || found.label || "";
    }
  }
  if (!slotBaseName) {
    if (slotId.includes("morning")) slotBaseName = "Khung Sáng";
    else if (slotId.includes("noon")) slotBaseName = "Khung Trưa";
    else if (slotId.includes("afternoon")) slotBaseName = "Khung Chiều";
    else if (slotId.includes("evening") || slotId.includes("night")) slotBaseName = "Khung Tối";
    else slotBaseName = "Khung Giờ";
  }
  slotBaseName = slotBaseName.replace(/\(\d{1,2}:\d{2}\)/g, "").trim();

  // 5. Gom tất cả bài viết của cùng 1 phiên bấm chạy vào chung 1 đợt
  const batchKey = slotId || (timeStr ? `batch_${timeStr.replace(':', 'h')}` : 'batch_other');
  const batchName = timeStr
    ? `${periodIcon} Đợt ${timeStr} · ${slotBaseName}`
    : `${periodIcon} ${slotBaseName}`;

  return {
    id: batchKey,
    name: batchName,
    time: timeStr,
    sessionTs: sessionTs || (r.posted_at_ts || 0)
  };
}

function extractItemDistrict(r) {
  return r["Khu vực"] || r.district || "Quận khác";
}

function buildKpiHierarchyTree(results) {
  const filtered = results.filter(r => {
    const postType = _classifyKpiPostType(r);
    if (STATE.kpiFilter === "approved") return postType === "approved";
    if (STATE.kpiFilter === "pending") return postType === "pending";
    if (STATE.kpiFilter === "failed") return postType === "failed";
    return true;
  });

  const tree = {};

  filtered.forEach(r => {
    const dateStr = extractItemDate(r);
    const slotInfo = extractItemSlot(r);
    const district = extractItemDistrict(r);

    if (!tree[dateStr]) {
      tree[dateStr] = {
        date: dateStr,
        slots: {},
        totalCount: 0,
        approvedCount: 0,
        posts: []
      };
    }

    const slotKey = slotInfo.id;
    if (!tree[dateStr].slots[slotKey]) {
      tree[dateStr].slots[slotKey] = {
        key: slotKey,
        name: slotInfo.name,
        sessionTs: slotInfo.sessionTs,
        districts: {},
        totalCount: 0,
        approvedCount: 0,
        posts: []
      };
    }

    if (!tree[dateStr].slots[slotKey].districts[district]) {
      tree[dateStr].slots[slotKey].districts[district] = {
        name: district,
        posts: [],
        totalCount: 0,
        approvedCount: 0
      };
    }

    const isApproved = (r.post_type === "approved" || (r["Trạng thái"] && !r["Trạng thái"].includes("Chờ") && !r["Trạng thái"].includes("Lỗi") && !r["Trạng thái"].includes("Không")));

    tree[dateStr].totalCount++;
    if (isApproved) tree[dateStr].approvedCount++;
    tree[dateStr].posts.push(r);

    tree[dateStr].slots[slotKey].totalCount++;
    if (isApproved) tree[dateStr].slots[slotKey].approvedCount++;
    tree[dateStr].slots[slotKey].posts.push(r);

    tree[dateStr].slots[slotKey].districts[district].totalCount++;
    if (isApproved) tree[dateStr].slots[slotKey].districts[district].approvedCount++;
    tree[dateStr].slots[slotKey].districts[district].posts.push(r);
  });

  return tree;
}

function renderKpiHierarchyFilters(tree, allResultsCount) {
  const dateContainer = document.getElementById("kpiDatePillsContainer");
  const slotContainer = document.getElementById("kpiSlotPillsContainer");
  const slotWrapper = document.getElementById("kpiSlotPillsWrapper");
  const distContainer = document.getElementById("kpiDistrictPillsContainer");
  const distWrapper = document.getElementById("kpiDistrictPillsWrapper");

  const dateLabel = document.getElementById("kpiSelectedDateLabel");
  const slotLabel = document.getElementById("kpiSelectedSlotLabel");
  const distLabel = document.getElementById("kpiSelectedDistrictLabel");

  if (!dateContainer) return;

  const sortedDates = Object.keys(tree).sort((a, b) => {
    const parseKey = dStr => {
      const parts = dStr.split("/");
      return parts.length === 3 ? parseInt(parts[2] + parts[1].padStart(2, '0') + parts[0].padStart(2, '0'), 10) : 0;
    };
    return parseKey(b) - parseKey(a);
  });

  // Tầng 1: Nút Ngày
  let dateHtml = `
    <button type="button" class="kpi-tier-btn ${!STATE.kpiSelectedDate ? 'active' : ''}" onclick="setKpiSelectedDate(null)">
      Tất cả ngày (${allResultsCount})
    </button>
  `;
  sortedDates.forEach(d => {
    const node = tree[d];
    const isAct = STATE.kpiSelectedDate === d;
    dateHtml += `
      <button type="button" class="kpi-tier-btn ${isAct ? 'active' : ''}" onclick="setKpiSelectedDate('${escapeHtml(d)}')">
        📅 ${escapeHtml(d)} <span class="badge" style="padding: 1px 6px; font-size: 11px; margin-left: 2px;">${node.totalCount}</span>
      </button>
    `;
  });
  dateContainer.innerHTML = dateHtml;
  if (dateLabel) {
    dateLabel.textContent = STATE.kpiSelectedDate ? `[${STATE.kpiSelectedDate}]` : "[Tất cả]";
  }

  // Tầng 2: Nút Khung Giờ (Nếu có chọn Ngày)
  if (STATE.kpiSelectedDate && tree[STATE.kpiSelectedDate]) {
    slotWrapper.style.display = "block";
    const dateNode = tree[STATE.kpiSelectedDate];
    const slots = dateNode.slots;

    let slotHtml = `
      <button type="button" class="kpi-tier-btn slot-tier ${!STATE.kpiSelectedSlot ? 'active' : ''}" onclick="setKpiSelectedSlot(null)">
        Tất cả đợt chạy (${dateNode.totalCount})
      </button>
    `;
    const sortedSlotKeys = Object.keys(slots).sort((a, b) => {
      const tsA = slots[a].sessionTs || (slots[a].posts[0]?.posted_at_ts || 0);
      const tsB = slots[b].sessionTs || (slots[b].posts[0]?.posted_at_ts || 0);
      return tsB - tsA;
    });

    sortedSlotKeys.forEach(sKey => {
      const s = slots[sKey];
      const isAct = STATE.kpiSelectedSlot === sKey;
      slotHtml += `
        <button type="button" class="kpi-tier-btn slot-tier ${isAct ? 'active' : ''}" onclick="setKpiSelectedSlot('${escapeHtml(sKey)}')">
          ${escapeHtml(s.name)} <span class="badge" style="padding: 1px 6px; font-size: 11px; margin-left: 2px;">${s.totalCount}</span>
        </button>
      `;
    });
    slotContainer.innerHTML = slotHtml;
    if (slotLabel) {
      const activeSlotObj = slots[STATE.kpiSelectedSlot];
      slotLabel.textContent = activeSlotObj ? `[${activeSlotObj.name}]` : "[Tất cả]";
    }
  } else {
    slotWrapper.style.display = "none";
    if (slotLabel) slotLabel.textContent = "";
  }

  // Tầng 3: Nút Quận (Nếu có chọn Khung Giờ)
  if (STATE.kpiSelectedDate && STATE.kpiSelectedSlot && tree[STATE.kpiSelectedDate]?.slots[STATE.kpiSelectedSlot]) {
    distWrapper.style.display = "block";
    const slotNode = tree[STATE.kpiSelectedDate].slots[STATE.kpiSelectedSlot];
    const dists = slotNode.districts;

    let distHtml = `
      <button type="button" class="kpi-tier-btn district-tier ${!STATE.kpiSelectedDistrict ? 'active' : ''}" onclick="setKpiSelectedDistrict(null)">
        Tất cả quận (${slotNode.totalCount})
      </button>
    `;
    Object.keys(dists).forEach(dName => {
      const d = dists[dName];
      const isAct = STATE.kpiSelectedDistrict === dName;
      distHtml += `
        <button type="button" class="kpi-tier-btn district-tier ${isAct ? 'active' : ''}" onclick="setKpiSelectedDistrict('${escapeHtml(dName)}')">
          🏢 ${escapeHtml(dName)} <span class="badge" style="padding: 1px 6px; font-size: 11px; margin-left: 2px;">${d.totalCount}</span>
        </button>
      `;
    });
    distContainer.innerHTML = distHtml;
    if (distLabel) {
      distLabel.textContent = STATE.kpiSelectedDistrict ? `[${STATE.kpiSelectedDistrict}]` : "[Tất cả]";
    }
  } else {
    distWrapper.style.display = "none";
    if (distLabel) distLabel.textContent = "";
  }
}

function renderKpiTreeView(tree) {
  const container = document.getElementById("kpiTreeViewContainer");
  if (!container) return;

  const sortedDates = Object.keys(tree).sort((a, b) => {
    const parseKey = dStr => {
      const parts = dStr.split("/");
      return parts.length === 3 ? parseInt(parts[2] + parts[1].padStart(2, '0') + parts[0].padStart(2, '0'), 10) : 0;
    };
    return parseKey(b) - parseKey(a);
  });

  if (sortedDates.length === 0) {
    container.innerHTML = `<div style="text-align: center; color: var(--text-dim); padding: 30px; background: #ffffff; border-radius: 10px; border: 1px dashed #cbd5e1;">Chưa có dữ liệu bài đăng nào phù hợp</div>`;
    return;
  }

  let html = "";

  sortedDates.forEach((dStr, dIdx) => {
    const dateNode = tree[dStr];
    const dateId = `tree_date_${dIdx}`;
    const isDateOpen = Boolean(STATE.kpiSelectedDate && STATE.kpiSelectedDate === dStr);

    let slotsHtml = "";
    const slots = dateNode.slots;

    const sortedSlotKeys = Object.keys(slots).sort((a, b) => {
      const tsA = slots[a].sessionTs || (slots[a].posts[0]?.posted_at_ts || 0);
      const tsB = slots[b].sessionTs || (slots[b].posts[0]?.posted_at_ts || 0);
      return tsB - tsA;
    });

    sortedSlotKeys.forEach((sKey, sIdx) => {
      const slotNode = slots[sKey];
      const slotId = `tree_slot_${dIdx}_${sIdx}`;
      const isSlotOpen = Boolean(STATE.kpiSelectedSlot && STATE.kpiSelectedSlot === sKey);

      let distsHtml = "";
      const dists = slotNode.districts;

      Object.keys(dists).forEach((distName, distIdx) => {
        const distNode = dists[distName];
        const distId = `tree_dist_${dIdx}_${sIdx}_${distIdx}`;
        const isDistOpen = Boolean(STATE.kpiSelectedDistrict && STATE.kpiSelectedDistrict === distName);

        const postsRows = distNode.posts.map((r, pIdx) => {
          const postType = _classifyKpiPostType(r);
          const url = r.url || r["Liên kết bài viết"] || "";
          const hasUrl = url && url.startsWith("http");
          const nickId = (r.nick_id || "nick1").toLowerCase();
          const nickLabel = nickId.toUpperCase();
          const nickColor = (typeof getNickColorPalette === "function") ? getNickColorPalette(nickId) : "#2563eb";

          let statusBadge = "";
          if (postType === "approved") {
            statusBadge = `<span class="badge badge-success" style="font-size: 11px;">Đã duyệt</span>`;
          } else if (postType === "pending") {
            statusBadge = `<span class="badge badge-warning" style="font-size: 11px;">Chờ duyệt</span>`;
          } else {
            const rawReason = r["Trạng thái"] || "Thất bại";
            const cleanReason = rawReason.replace(/^[⚠️❌\s]+/, '');
            const shortReason = cleanReason.length > 30 ? cleanReason.substring(0, 28) + '...' : cleanReason;
            statusBadge = `<span class="badge badge-danger" style="font-size: 11px;" title="${escapeHtml(rawReason)}">❌ ${escapeHtml(shortReason || "Thất bại")}</span>`;
          }

          let linkCell = `<span style="color: #ef4444; font-size: 11.5px; font-weight: 500;">${escapeHtml(r["Trạng thái"] || "-")}</span>`;
          if (hasUrl) {
            const shortUrl = url.length > 45 ? url.substring(0, 42) + "..." : url;
            const isPendingLink = url.includes("pending_content") || url.includes("my_posted_content");
            linkCell = `
              <div style="display: flex; flex-direction: column; gap: 3px;">
                <div style="display: flex; align-items: center; gap: 6px;">
                  <button type="button" class="btn btn-secondary btn-sm copy-btn" onclick="copyPostLink('${escapeHtml(url)}', this)" style="padding: 2px 7px; font-size: 11px;" title="Copy link bài này">Copy</button>
                  <a href="${escapeHtml(url)}" target="_blank" class="btn btn-secondary btn-sm" style="padding: 2px 7px; font-size: 11px;" title="Mở link">Mở</a>
                  <a href="${escapeHtml(url)}" target="_blank" style="font-size: 11.5px; color: #64748b; font-family: monospace; text-decoration: none;">${escapeHtml(shortUrl)}</a>
                </div>
                ${isPendingLink ? `
                  <div style="font-size: 10.5px; color: #b45309; background: #fffbeb; border: 1px solid #fde68a; border-radius: 4px; padding: 2px 6px; display: inline-flex; align-items: center; gap: 4px; margin-top: 2px;">
                    ⚠️ Bài chờ duyệt của <strong>${nickLabel}</strong> (Cần đăng nhập đúng ${nickLabel} trên trình duyệt mới xem được)
                  </div>
                ` : ''}
              </div>
            `;
          }

          const timeDisplay = r["Thời gian"] ? r["Thời gian"].split(" ")[0] : "";
          const tpl = r["Mẫu bài viết"] || r.template_name || "";

          return `
            <tr style="border-bottom: 1px solid #f1f5f9;">
              <td style="color: #64748b; font-size: 11px; padding: 6px 10px; width: 30px;">${pIdx + 1}</td>
              <td style="color: #0f172a; font-size: 11.5px; font-weight: 500; padding: 6px 10px; width: 70px; font-family: monospace;">${escapeHtml(timeDisplay)}</td>
              <td style="color: #1e293b; font-size: 12px; font-weight: 600; padding: 6px 10px;">
                <div style="display: flex; align-items: center; gap: 6px;">
                  <span class="badge" style="background: ${nickColor}18; color: ${nickColor}; border: 1px solid ${nickColor}50; font-size: 10.5px; font-weight: 700; padding: 1px 5px; border-radius: 4px;">
                    ${nickLabel}
                  </span>
                  <span>${escapeHtml(r["Tên nhóm"] || "")}</span>
                </div>
                ${tpl ? `<div style="font-size: 11px; color: #94a3b8; font-weight: normal; margin-top: 2px; margin-left: 2px;">🏠 ${escapeHtml(tpl)}</div>` : ''}
              </td>
              <td style="padding: 6px 10px; width: 90px;">${statusBadge}</td>
              <td style="padding: 6px 10px;">${linkCell}</td>
            </tr>
          `;
        }).join("");

        const distApprovedPosts = distNode.posts.filter(p => p.url && p.url.startsWith("http"));
        const distApprovedCount = distNode.approvedCount;
        const distJsonUrls = encodeURIComponent(JSON.stringify(distApprovedPosts.map(p => p.url)));

        distsHtml += `
          <div class="kpi-district-node" id="node_${distId}">
            <div class="kpi-district-header" onclick="toggleKpiTreeNode('${distId}')">
              <div style="display: flex; align-items: center;">
                <span class="kpi-chevron ${isDistOpen ? 'open' : ''}" id="chev_${distId}">▶</span>
                <span style="font-size: 13.5px; font-weight: 700; color: #047857;">🏢 ${escapeHtml(distName)}</span>
                <span class="badge" style="margin-left: 8px; background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; font-size: 11px; font-weight: 600;">
                  ${distNode.totalCount} bài (${distApprovedCount} đã duyệt)
                </span>
              </div>
              <div style="display: flex; gap: 6px; align-items: center;" onclick="event.stopPropagation()">
                ${distApprovedCount > 0 ? `
                  <button type="button" class="btn btn-secondary btn-sm" onclick="copyBatchLinksFromEncoded('${distJsonUrls}', this)" style="font-size: 11px; padding: 2px 8px; font-weight: 600; color: #047857; border-color: #a7f3d0; background: #ecfdf5;">
                    📋 Copy ${distApprovedCount} link
                  </button>
                ` : ''}
              </div>
            </div>
            <div class="kpi-district-body ${isDistOpen ? 'open' : ''}" id="body_${distId}">
              <table style="width: 100%; border-collapse: collapse; background: #ffffff; border-radius: 6px; overflow: hidden; border: 1px solid #f1f5f9;">
                <thead>
                  <tr style="background: #f8fafc; border-bottom: 1px solid #e2e8f0; font-size: 11px; color: #64748b; text-align: left;">
                    <th style="padding: 6px 10px;">#</th>
                    <th style="padding: 6px 10px;">Giờ</th>
                    <th style="padding: 6px 10px;">Nhóm Facebook & Mẫu</th>
                    <th style="padding: 6px 10px;">Trạng thái</th>
                    <th style="padding: 6px 10px;">Link bài viết & Thao tác</th>
                  </tr>
                </thead>
                <tbody>
                  ${postsRows}
                </tbody>
              </table>
            </div>
          </div>
        `;
      });

      const slotApprovedCount = slotNode.approvedCount;
      const slotApprovedPosts = slotNode.posts.filter(p => p.url && p.url.startsWith("http"));
      const slotJsonUrls = encodeURIComponent(JSON.stringify(slotApprovedPosts.map(p => p.url)));

      slotsHtml += `
        <div class="kpi-slot-node" id="node_${slotId}">
          <div class="kpi-slot-header" onclick="toggleKpiTreeNode('${slotId}')">
            <div style="display: flex; align-items: center;">
              <span class="kpi-chevron ${isSlotOpen ? 'open' : ''}" id="chev_${slotId}">▶</span>
              <span style="font-size: 14px; font-weight: 700; color: #b45309;">${escapeHtml(slotNode.name)}</span>
              <span class="badge" style="margin-left: 10px; background: #fffbeb; color: #92400e; border: 1px solid #fde68a; font-size: 11.5px; font-weight: 600;">
                ${slotNode.totalCount} bài (${slotApprovedCount} đã duyệt)
              </span>
            </div>
            <div style="display: flex; gap: 6px; align-items: center;" onclick="event.stopPropagation()">
              ${slotApprovedCount > 0 ? `
                <button type="button" class="btn btn-secondary btn-sm" onclick="copyBatchLinksFromEncoded('${slotJsonUrls}', this)" style="font-size: 11px; padding: 3px 8px; font-weight: 600; color: #b45309; border-color: #fde68a; background: #fffbeb;">
                  📋 Copy ${slotApprovedCount} link đợt này
                </button>
              ` : ''}
            </div>
          </div>
          <div class="kpi-slot-body ${isSlotOpen ? 'open' : ''}" id="body_${slotId}">
            ${distsHtml}
          </div>
        </div>
      `;
    });

    const dateApprovedCount = dateNode.approvedCount;
    const dateApprovedPosts = dateNode.posts.filter(p => p.url && p.url.startsWith("http"));
    const dateJsonUrls = encodeURIComponent(JSON.stringify(dateApprovedPosts.map(p => p.url)));

    html += `
      <div class="kpi-tree-node" id="node_${dateId}">
        <div class="kpi-tree-header" onclick="toggleKpiTreeNode('${dateId}')">
          <div style="display: flex; align-items: center;">
            <span class="kpi-chevron ${isDateOpen ? 'open' : ''}" id="chev_${dateId}" style="font-size: 13px;">▶</span>
            <span style="font-size: 15px; font-weight: 700; color: #1e293b;">📅 Ngày ${escapeHtml(dStr)}</span>
            <span class="badge" style="margin-left: 12px; background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; font-size: 12px; font-weight: 700;">
              ${dateNode.totalCount} bài đăng
            </span>
            <span class="badge" style="margin-left: 6px; background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; font-size: 12px; font-weight: 600;">
              ✅ ${dateApprovedCount} đã duyệt
            </span>
          </div>
          <div style="display: flex; gap: 8px; align-items: center;" onclick="event.stopPropagation()">
            ${dateApprovedCount > 0 ? `
              <button type="button" class="btn btn-secondary btn-sm" onclick="copyBatchLinksFromEncoded('${dateJsonUrls}', this)" style="font-size: 11.5px; padding: 4px 10px; font-weight: 600; color: #1d4ed8; border-color: #bfdbfe; background: #eff6ff;">
                📋 Copy ${dateApprovedCount} link ngày này
              </button>
            ` : ''}
          </div>
        </div>
        <div class="kpi-tree-body ${isDateOpen ? 'open' : ''}" id="body_${dateId}">
          ${slotsHtml}
        </div>
      </div>
    `;
  });

  container.innerHTML = html;
}

function toggleKpiTreeNode(nodeId) {
  const body = document.getElementById(`body_${nodeId}`);
  const chev = document.getElementById(`chev_${nodeId}`);
  if (body) {
    body.classList.toggle("open");
  }
  if (chev) {
    chev.classList.toggle("open");
  }
}

function toggleAllKpiTree(expand) {
  document.querySelectorAll(".kpi-tree-body, .kpi-slot-body, .kpi-district-body").forEach(el => {
    if (expand) el.classList.add("open");
    else el.classList.remove("open");
  });
  document.querySelectorAll(".kpi-chevron").forEach(el => {
    if (expand) el.classList.add("open");
    else el.classList.remove("open");
  });
}

function setKpiViewMode(mode) {
  STATE.kpiViewMode = "tree";
  const treeContainer = document.getElementById("kpiTreeViewContainer");
  if (treeContainer) treeContainer.style.display = "block";
}

function setKpiSelectedDate(dateStr) {
  if (STATE.kpiSelectedDate === dateStr) {
    STATE.kpiSelectedDate = null;
  } else {
    STATE.kpiSelectedDate = dateStr;
  }
  STATE.kpiSelectedSlot = null;
  STATE.kpiSelectedDistrict = null;
  renderResultsTable();
}

function setKpiSelectedSlot(slotKey) {
  if (STATE.kpiSelectedSlot === slotKey) {
    STATE.kpiSelectedSlot = null;
  } else {
    STATE.kpiSelectedSlot = slotKey;
  }
  STATE.kpiSelectedDistrict = null;
  renderResultsTable();
}

function setKpiSelectedDistrict(distName) {
  if (STATE.kpiSelectedDistrict === distName) {
    STATE.kpiSelectedDistrict = null;
  } else {
    STATE.kpiSelectedDistrict = distName;
  }
  renderResultsTable();
}

function resetKpiHierarchyFilters() {
  STATE.kpiSelectedDate = null;
  STATE.kpiSelectedSlot = null;
  STATE.kpiSelectedDistrict = null;
  renderResultsTable();
}

function copyBatchLinksFromEncoded(encodedJson, btnEl) {
  try {
    const urls = JSON.parse(decodeURIComponent(encodedJson));
    if (!urls || urls.length === 0) {
      showToast("Không có link nào để sao chép", "warning");
      return;
    }
    const cleanUrls = urls.filter(u => u && u.startsWith("http")).map(u => u.trim());
    navigator.clipboard.writeText(cleanUrls.join("\n")).then(() => {
      showToast(`Đã copy ${cleanUrls.length} liên kết vào bộ nhớ tạm!`, "success");
      if (btnEl) {
        const orig = btnEl.innerHTML;
        btnEl.innerHTML = "✅ Đã copy!";
        setTimeout(() => { btnEl.innerHTML = orig; }, 1500);
      }
    }).catch(() => {
      showToast("Không thể sao chép tự động", "error");
    });
  } catch (err) {
    showToast("Lỗi sao chép link", "error");
  }
}

// --- RENDER RESULTS TABLE & KPI STATS ---
function renderResultsTable() {
  const results = STATE.tracker.results || [];
  const resultsCountEl = document.getElementById("resultsCount");
  if (resultsCountEl) resultsCountEl.textContent = results.length;

  const miniBody = document.getElementById("resultsTableBody");
  const fullBody = document.getElementById("kpiFullTableBody");

  // Tính toán số liệu thống kê KPI
  let approvedCount = 0;
  let pendingCount = 0;
  let failedCount = 0;

  results.forEach(r => {
    const postType = _classifyKpiPostType(r);
    if (postType === "approved") approvedCount++;
    else if (postType === "pending") pendingCount++;
    else if (postType === "failed") failedCount++;
  });

  const totalCount = results.length;
  const ratePct = totalCount > 0 ? Math.round((approvedCount / totalCount) * 100) : 0;

  // Cập nhật các thẻ tóm tắt ở Tab 4
  const statTotal = document.getElementById("kpiStatTotal");
  const statApproved = document.getElementById("kpiStatApproved");
  const statPending = document.getElementById("kpiStatPending");
  const statRate = document.getElementById("kpiStatRate");

  if (statTotal) statTotal.textContent = totalCount;
  if (statApproved) statApproved.textContent = approvedCount;
  if (statPending) statPending.textContent = pendingCount;
  if (statRate) statRate.textContent = `${ratePct}%`;

  const statAvgDuration = document.getElementById("kpiStatAvgDuration");
  if (statAvgDuration) {
    statAvgDuration.textContent = STATE.tracker.avg_group_duration ? `${STATE.tracker.avg_group_duration}s` : "0s";
  }

  // Cập nhật số lượng trên các nút lọc
  const fAll = document.getElementById("countFilterAll");
  const fApp = document.getElementById("countFilterApproved");
  const fPen = document.getElementById("countFilterPending");
  const fFail = document.getElementById("countFilterFailed");

  if (fAll) fAll.textContent = totalCount;
  if (fApp) fApp.textContent = approvedCount;
  if (fPen) fPen.textContent = pendingCount;
  if (fFail) fFail.textContent = failedCount;
  const histToggleCount = document.getElementById("kpiHistoryToggleCount");
  if (histToggleCount) histToggleCount.textContent = `${totalCount} bài`;

  const recheckBadgeMain = document.getElementById("kpiRecheckPendingBadge");
  const recheckBadgeHist = document.getElementById("kpiRecheckHistoryBadge");
  if (recheckBadgeMain) recheckBadgeMain.textContent = pendingCount;
  if (recheckBadgeHist) recheckBadgeHist.textContent = pendingCount;
  ["btnRecheckPendingKpi", "btnRecheckPendingHistory"].forEach(btnId => {
    const el = document.getElementById(btnId);
    if (el) el.classList.toggle("has-pending", pendingCount > 0);
  });

  // 1. RENDER BẢNG MINI Ở TAB 1 (BẢNG ĐIỀU KHIỂN)
  if (miniBody) {
    if (totalCount === 0) {
      miniBody.innerHTML = `<tr><td colspan="4" style="text-align: center; color: var(--text-dim); padding: 16px;">Chưa có bài đăng nào trong phiên này</td></tr>`;
    } else {
      const sortedMini = [...results].sort((a, b) => (b.posted_at_ts || 0) - (a.posted_at_ts || 0));
      miniBody.innerHTML = sortedMini.slice(0, 15).map(r => {
        const postType = r.post_type || (
          (r["Trạng thái"] && r["Trạng thái"].includes("Chờ")) ? "pending" :
            (r["Trạng thái"] && (r["Trạng thái"].includes("Lỗi") || r["Trạng thái"].includes("Không"))) ? "failed" :
              "approved"
        );
        const url = r.url || r["Liên kết bài viết"] || "";
        const hasUrl = url && url.startsWith("http");

        let statusBadge = "";
        const isNewlyApproved = (r["Trạng thái"] && (r["Trạng thái"].includes("Admin vừa duyệt") || r["Trạng thái"].includes("Cập nhật mới")));
        if (isNewlyApproved) {
          statusBadge = `<span class="badge badge-success" title="Admin vừa duyệt">Đã duyệt (mới)</span>`;
        } else if (postType === "approved") {
          statusBadge = `<span class="badge badge-success">Đã duyệt</span>`;
        } else if (postType === "pending") {
          statusBadge = `<span class="badge badge-warning" title="Bài viết đang chờ Admin nhóm phê duyệt">Chờ duyệt</span>`;
        } else {
          const rawReason = r["Trạng thái"] || "Thất bại";
          const shortReason = rawReason.replace(/^[⚠️❌\s]+/, '').substring(0, 26);
          statusBadge = `<span class="badge badge-danger" title="${escapeHtml(rawReason)}">${escapeHtml(shortReason)}</span>`;
        }

        let actionHtml = `<span style="color: var(--text-dim);">-</span>`;
        if (postType === "pending") {
          actionHtml = `
            <div class="table-link-cell" style="display: flex; align-items: center; gap: 6px;">
              <span class="badge badge-warning" title="Chờ Admin nhóm duyệt bài">
                Chờ duyệt
              </span>
              ${hasUrl ? `<a href="${escapeHtml(url)}" target="_blank" class="btn btn-secondary btn-sm" style="font-size: 11px; padding: 2px 6px;" title="Xem bài viết trong mục chờ duyệt">Mở</a>` : ''}
            </div>
          `;
        } else if (hasUrl) {
          actionHtml = `
            <div class="table-link-cell" style="display: flex; align-items: center; gap: 4px;">
              <button class="btn btn-secondary btn-sm copy-btn" onclick="copyPostLink('${escapeHtml(url)}', this)" title="Sao chép link này">Copy</button>
              <a href="${escapeHtml(url)}" target="_blank" class="btn btn-secondary btn-sm" title="Mở link">Mở</a>
            </div>
          `;
        }

        const durStr = r.duration_str || (r.duration_sec ? `${r.duration_sec}s` : "");
        const durBadge = durStr ? `<div style="font-family: var(--font-mono); color: var(--text-dim); font-size: 10px; margin-top: 2px;">${escapeHtml(durStr)}</div>` : "";

        return `
          <tr>
            <td style="color: var(--text-muted); font-size: 11px; vertical-align: top; font-family: var(--font-mono);">
              ${escapeHtml(r["Thời gian"] || "")}
              ${durBadge}
            </td>
            <td>
              <strong style="color: var(--text-main); font-weight: 500;">${escapeHtml(r["Tên nhóm"] || "")}</strong>
              ${(r["Khu vực"] || r["Mẫu bài viết"]) ? `
                <div style="font-size: 11px; color: var(--text-muted); margin-top: 2px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                  ${r["Khu vực"] ? `<span class="badge" style="padding: 1px 5px; font-size: 10px;">${escapeHtml(r["Khu vực"])}</span>` : ''}
                  ${r["Mẫu bài viết"] ? `<span style="color: var(--text-dim); font-size: 11px;">${escapeHtml(r["Mẫu bài viết"].split('(')[0].replace(/^📍\s*ĐỊA CHỈ:\s*/i, '').trim())}</span>` : ''}
                </div>
              ` : ''}
            </td>
            <td>${statusBadge}</td>
            <td>${actionHtml}</td>
          </tr>
        `;
      }).join("");

    }
  }

  // 2. XÂY DỰNG VÀ RENDER CÂY PHÂN CẤP (NGÀY -> KHUNG GIỜ -> QUẬN)
  const kpiTree = buildKpiHierarchyTree(results);
  renderKpiHierarchyFilters(kpiTree, results.length);
  renderKpiTreeView(kpiTree);
  setKpiViewMode(STATE.kpiViewMode);

  // 3. RENDER BẢNG FULL Ở TAB 4 (BÁO CÁO KPI CÓ BỘ LỌC)
  if (fullBody) {
    if (totalCount === 0) {
      fullBody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: var(--text-dim); padding: 24px;">Chưa có bài viết nào được đăng trong phiên làm việc này</td></tr>`;
    } else {
      const filtered = results.filter(r => {
        const postType = _classifyKpiPostType(r);
        if (STATE.kpiFilter === "approved" && postType !== "approved") return false;
        if (STATE.kpiFilter === "pending" && postType !== "pending") return false;
        if (STATE.kpiFilter === "failed" && postType !== "failed") return false;

        // Bộ lọc phân cấp: Ngày -> Khung giờ -> Quận
        if (STATE.kpiSelectedDate && extractItemDate(r) !== STATE.kpiSelectedDate) return false;
        if (STATE.kpiSelectedSlot && extractItemSlot(r).id !== STATE.kpiSelectedSlot) return false;
        if (STATE.kpiSelectedDistrict && extractItemDistrict(r) !== STATE.kpiSelectedDistrict) return false;

        return true;
      });

      if (filtered.length === 0) {
        fullBody.innerHTML = `<tr><td colspan="7" style="text-align: center; color: var(--text-dim); padding: 20px;">Không có bài đăng nào phù hợp với bộ lọc Ngày / Khung giờ / Quận hiện tại</td></tr>`;
      } else {
        const sortedFiltered = [...filtered].sort((a, b) => (b.posted_at_ts || 0) - (a.posted_at_ts || 0));
        fullBody.innerHTML = sortedFiltered.map((r, idx) => {
          const postType = r.post_type || (
            (r["Trạng thái"] && r["Trạng thái"].includes("Chờ")) ? "pending" :
              (r["Trạng thái"] && (r["Trạng thái"].includes("Lỗi") || r["Trạng thái"].includes("Không"))) ? "failed" :
                "approved"
          );
          const url = r.url || r["Liên kết bài viết"] || "";
          const hasUrl = url && url.startsWith("http");

          let statusBadge = "";
          let linkLabel = "";
          const isNewlyApproved = (r["Trạng thái"] && (r["Trạng thái"].includes("Admin vừa duyệt") || r["Trạng thái"].includes("Cập nhật mới")));
          if (isNewlyApproved) {
            statusBadge = `<span class="badge badge-success" title="Admin vừa duyệt">Đã duyệt (mới)</span>`;
            linkLabel = "Bài viết công khai";
          } else if (postType === "approved") {
            statusBadge = `<span class="badge badge-success">Đã duyệt</span>`;
            linkLabel = "Bài viết công khai";
          } else if (postType === "pending") {
            statusBadge = `<span class="badge badge-warning">Chờ duyệt</span>`;
            linkLabel = "Mục chờ duyệt";
          } else {
            const rawReason = r["Trạng thái"] || "Đăng thất bại";
            const shortReason = rawReason.replace(/^[⚠️❌\s]+/, '').substring(0, 30);
            statusBadge = `<span class="badge badge-danger" title="${escapeHtml(rawReason)}">${escapeHtml(shortReason)}</span>`;
            linkLabel = "Không có link";
          }

          let linkDisplay = `<span style="color: var(--text-dim);">-</span>`;
          let actionsHtml = `<span style="color: var(--text-dim);">-</span>`;

          if (hasUrl) {
            if (postType === "pending") {
              linkDisplay = `
            <div>
              <div style="font-size: 11px; margin-bottom: 2px;">
                <span class="badge badge-warning">Chờ duyệt</span>
              </div>
              <a href="${escapeHtml(url)}" target="_blank" style="color: var(--text-dim); font-size: 11px; text-decoration: underline;" title="${escapeHtml(url)}">
                (Xem trong mục chờ)
              </a>
            </div>
          `;
              actionsHtml = `
            <div style="display: flex; gap: 6px; justify-content: center;">
              <span style="color: var(--text-dim); font-size: 11px;">Chờ duyệt</span>
            </div>
          `;
            } else {
              const shortUrl = url.length > 55 ? url.substring(0, 52) + "..." : url;
              linkDisplay = `
            <div>
              <div style="font-size: 11px; color: var(--text-muted); margin-bottom: 2px;">
                ${linkLabel}:
              </div>
              <a href="${escapeHtml(url)}" target="_blank" style="color: var(--text-muted); font-size: 12px; font-family: var(--font-mono); text-decoration: none; word-break: break-all;" title="${escapeHtml(url)}">
                ${escapeHtml(shortUrl)}
              </a>
            </div>
          `;
              actionsHtml = `
            <div style="display: flex; gap: 6px; justify-content: center;">
              <button class="btn btn-secondary btn-sm copy-btn" onclick="copyPostLink('${escapeHtml(url)}', this)" title="Sao chép link này">
                Copy
              </button>
              <a href="${escapeHtml(url)}" target="_blank" class="btn btn-secondary btn-sm" title="Mở bài viết">
                Mở
              </a>
            </div>
          `;
            }
          }

          const durStr = r.duration_str || (r.duration_sec ? `${r.duration_sec}s` : "-");
          return `
        <tr>
          <td style="color: var(--text-dim); font-size: 11px;">${idx + 1}</td>
          <td style="color: var(--text-muted); font-size: 12px;">${escapeHtml(r["Thời gian"] || "")}</td>
          <td><span class="badge" style="background:rgba(56,189,248,0.12); color:#38bdf8; border:1px solid rgba(56,189,248,0.25); font-family:monospace; font-size:11px; font-weight:700;">⏱️ ${escapeHtml(durStr)}</span></td>
          <td>
            <strong style="color: #f1f5f9;">${escapeHtml(r["Tên nhóm"] || "")}</strong>
            ${(r["Khu vực"] || r["Mẫu bài viết"]) ? `
              <div style="font-size: 11px; color: #94a3b8; margin-top: 3px; display: flex; align-items: center; gap: 4px; flex-wrap: wrap;">
                ${r["Khu vực"] ? `<span style="background: rgba(56, 189, 248, 0.15); color: #38bdf8; padding: 1px 6px; border-radius: 4px; font-weight: 600;">📍 ${escapeHtml(r["Khu vực"])}</span>` : ''}
                ${r["Mẫu bài viết"] ? `<span style="color: #cbd5e1;">🏠 ${escapeHtml(r["Mẫu bài viết"].split('(')[0].replace(/^📍\s*ĐỊA CHỈ:\s*/i, '').trim())}</span>` : ''}
              </div>
            ` : ''}
          </td>
          <td>${statusBadge}</td>
          <td>${linkDisplay}</td>
          <td style="text-align: center;">${actionsHtml}</td>
        </tr>
      `;
        }).join("");
      }
    }
  }

  // 3. CẬP NHẬT BOX "BÁO BÀI HÀNG LOẠT" (CHỈ LẤY CÁC BÀI ĐÃ DUYỆT CÔNG KHAI)
  renderKpiProgressCharts(results);
  const approvedUrls = results
    .filter(r => {
      const postType = r.post_type || (
        (r["Trạng thái"] && r["Trạng thái"].includes("Chờ")) ? "pending" :
          (r["Trạng thái"] && (r["Trạng thái"].includes("Lỗi") || r["Trạng thái"].includes("Không"))) ? "failed" :
            "approved"
      );
      const url = r.url || r["Liên kết bài viết"] || "";
      return postType === "approved" && url && url.startsWith("http") && !url.includes("my_pending_content");
    })
    .map(r => (r.url || r["Liên kết bài viết"]).trim());

  const batchText = approvedUrls.join("\n");

  const countBatch1 = document.getElementById("txtBatchApprovedCount");
  if (countBatch1) countBatch1.textContent = approvedUrls.length;
  const previewBatch1 = document.getElementById("txtBatchUrlsPreview");
  if (previewBatch1) {
    previewBatch1.value = batchText;
    if (approvedUrls.length > 0) {
      previewBatch1.placeholder = `${approvedUrls.length} link sẵn sàng báo bài hàng loạt...`;
    }
  }

  const countBatchTab3 = document.getElementById("txtBatchApprovedCountTab3");
  if (countBatchTab3) countBatchTab3.textContent = approvedUrls.length;
  const previewBatchTab3 = document.getElementById("txtBatchUrlsPreviewTab3");
  if (previewBatchTab3) {
    previewBatchTab3.value = batchText;
    if (approvedUrls.length > 0) {
      previewBatchTab3.placeholder = `${approvedUrls.length} link sẵn sàng báo bài hàng loạt...`;
    }
  }
}

// --- KPI PROGRESS CHARTS (PER NICK & TOTAL) ---
let KPI_CHART_RANGE = "today";

function toggleKpiHistorySection() {
  const sec = document.getElementById("kpiHistoryCollapseSection");
  const btn = document.getElementById("btnToggleKpiHistory");
  const lbl = document.getElementById("kpiHistoryToggleLabel");
  if (!sec || !btn) return;
  const willShow = sec.style.display === "none" || !sec.style.display;
  sec.style.display = willShow ? "block" : "none";
  btn.classList.toggle("open", willShow);
  if (lbl) lbl.textContent = willShow ? "Thu gọn" : "Xem chi tiết";
  if (willShow && !STATE.kpiSelectedDate) {
    toggleAllKpiTree(false);
  }
}
window.toggleKpiHistorySection = toggleKpiHistorySection;

function setKpiChartRange(range) {
  KPI_CHART_RANGE = range || "today";
  document.querySelectorAll(".kpi-chart-range-btn").forEach(btn => {
    btn.classList.toggle("active", btn.getAttribute("data-range") === KPI_CHART_RANGE);
  });
  renderKpiProgressCharts((STATE && STATE.tracker && STATE.tracker.results) || []);
}
window.setKpiChartRange = setKpiChartRange;

function _classifyKpiPostType(r) {
  const raw = String(r.post_type || "").toLowerCase();
  if (raw === "approved") return "approved";
  if (raw === "pending" || raw.includes("pend")) return "pending";
  if (raw) return "failed";
  const st = r["Trạng thái"] || "";
  if (st.includes("Chờ")) return "pending";
  if (st.includes("Lỗi") || st.includes("Không") || st.includes("Thất bại") || st.includes("Xóa")) return "failed";
  return "approved";
}

function _parseItemDateObj(r) {
  const ds = (typeof extractItemDate === "function") ? extractItemDate(r) : "";
  const m = String(ds).match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  if (m) {
    return new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]));
  }
  if (r.posted_at_ts && r.posted_at_ts > 0) {
    return new Date(r.posted_at_ts * 1000);
  }
  return null;
}

function renderKpiProgressCharts(allResults) {
  const overviewBox = document.getElementById("kpiOverviewChartBox");
  const perNickBox = document.getElementById("kpiPerNickChartBox");
  if (!overviewBox || !perNickBox) return;

  const list = Array.isArray(allResults) ? allResults : [];
  const now = new Date();
  const curYear = now.getFullYear();
  const curMonth = now.getMonth();
  const todayStart = new Date(curYear, curMonth, now.getDate()).getTime();
  const sevenDaysAgo = todayStart - 6 * 86400000;

  const filtered = list.filter(r => {
    const d = _parseItemDateObj(r);
    if (!d) return false;
    // Chỉ thống kê dữ liệu thuộc tháng hiện tại
    if (d.getFullYear() !== curYear || d.getMonth() !== curMonth) return false;
    const dayStart = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    if (KPI_CHART_RANGE === "today") return dayStart === todayStart;
    if (KPI_CHART_RANGE === "7d") return dayStart >= sevenDaysAgo;
    return true;
  });

  let totalApp = 0, totalPen = 0, totalFail = 0;
  const byNick = {};
  const byDay = {};

  (typeof ACCOUNTS_STATE !== "undefined" && Array.isArray(ACCOUNTS_STATE) ? ACCOUNTS_STATE : []).forEach(acc => {
    const id = String(acc.id || "").toLowerCase();
    if (!id) return;
    byNick[id] = {
      id,
      label: acc.user_name || acc.name || id.toUpperCase(),
      shortTag: id.toUpperCase(),
      approved: 0,
      pending: 0,
      failed: 0,
      total: 0
    };
  });

  filtered.forEach(r => {
    const t = _classifyKpiPostType(r);
    if (t === "approved") totalApp++;
    else if (t === "pending") totalPen++;
    else totalFail++;

    const nid = String(r.nick_id || "nick1").toLowerCase();
    if (!byNick[nid]) {
      byNick[nid] = {
        id: nid,
        label: nid.toUpperCase(),
        shortTag: nid.toUpperCase(),
        approved: 0,
        pending: 0,
        failed: 0,
        total: 0
      };
    }
    byNick[nid][t] = (byNick[nid][t] || 0) + 1;
    byNick[nid].total++;

    const dStr = (typeof extractItemDate === "function") ? extractItemDate(r) : "";
    if (dStr) {
      if (!byDay[dStr]) {
        const dObj = _parseItemDateObj(r);
        byDay[dStr] = {
          dateStr: dStr,
          shortLabel: dStr.slice(0, 5),
          ts: dObj ? dObj.getTime() : 0,
          approved: 0,
          pending: 0,
          failed: 0,
          total: 0
        };
      }
      byDay[dStr][t]++;
      byDay[dStr].total++;
    }
  });

  const totalAll = filtered.length;
  const totalRate = totalAll > 0 ? Math.round((totalApp / totalAll) * 100) : 0;

  // --- PANEL 1: DONUT TỔNG + BIỂU ĐỒ CỘT THEO NGÀY (PALETTE BENTO EDITORIAL) ---
  const COLOR_APPROVED = "#99c22f";
  const COLOR_PENDING = "#d49a3a";
  const COLOR_FAILED = "#c8372d";

  const radius = 58;
  const circ = 2 * Math.PI * radius;
  const segApp = totalAll > 0 ? (totalApp / totalAll) * circ : 0;
  const segPen = totalAll > 0 ? (totalPen / totalAll) * circ : 0;
  const segFail = totalAll > 0 ? (totalFail / totalAll) * circ : 0;

  const dailyList = Object.values(byDay).sort((a, b) => a.ts - b.ts).slice(-10);
  const maxDayTotal = Math.max(1, ...dailyList.map(d => d.total));

  const dailyBarsHtml = dailyList.length > 0
    ? dailyList.map(d => {
      const hTotal = Math.max(Math.round((d.total / maxDayTotal) * 114), d.total > 0 ? 12 : 0);
      const hApp = d.total > 0 ? Math.round((d.approved / d.total) * hTotal) : 0;
      const hPen = d.total > 0 ? Math.round((d.pending / d.total) * hTotal) : 0;
      const hFail = Math.max(0, hTotal - hApp - hPen);
      return `
        <div class="kpi-day-col" title="${escapeHtml(d.dateStr)}: ${d.total} bài (${d.approved} duyệt, ${d.pending} chờ, ${d.failed} lỗi)">
          <div class="kpi-day-val">${d.total}</div>
          <div class="kpi-day-stack" style="height: 118px;">
            <div class="kpi-day-bar" style="height: ${hTotal}px;">
              ${hFail > 0 ? `<div style="height: ${hFail}px; background: ${COLOR_FAILED};"></div>` : ""}
              ${hPen > 0 ? `<div style="height: ${hPen}px; background: ${COLOR_PENDING};"></div>` : ""}
              ${hApp > 0 ? `<div style="height: ${hApp}px; background: ${COLOR_APPROVED};"></div>` : ""}
            </div>
          </div>
          <div class="kpi-day-label">${escapeHtml(d.shortLabel)}</div>
        </div>
      `;
    }).join("")
    : `<div style="font-size: 13px; color: #94a3b8; padding: 34px 0; text-align: center; width: 100%;">Chưa có dữ liệu trong khoảng thời gian này</div>`;

  const rangeTitle = KPI_CHART_RANGE === "today"
    ? `Tổng hôm nay (${String(now.getDate()).padStart(2, "0")}/${String(curMonth + 1).padStart(2, "0")})`
    : (KPI_CHART_RANGE === "7d" ? "Tổng 7 ngày gần đây" : `Tổng tháng ${curMonth + 1}/${curYear}`);

  overviewBox.innerHTML = `
    <div class="kpi-chart-card-head">
      <span class="kpi-chart-card-title">${rangeTitle}</span>
      <span class="kpi-chart-rate-pill">${totalRate}% đã duyệt</span>
    </div>
    <div class="kpi-donut-layout">
      <svg class="kpi-donut-svg" viewBox="0 0 160 160" width="160" height="160" aria-label="Biểu đồ tròn tổng bài đăng">
        <circle cx="80" cy="80" r="${radius}" fill="none" stroke="#eae6de" stroke-width="18"></circle>
        ${totalAll > 0 ? `
          <circle cx="80" cy="80" r="${radius}" fill="none" stroke="${COLOR_APPROVED}" stroke-width="18"
            stroke-dasharray="${segApp.toFixed(2)} ${circ.toFixed(2)}"
            stroke-dashoffset="0" transform="rotate(-90 80 80)"></circle>
          ${segPen > 0 ? `<circle cx="80" cy="80" r="${radius}" fill="none" stroke="${COLOR_PENDING}" stroke-width="18"
            stroke-dasharray="${segPen.toFixed(2)} ${circ.toFixed(2)}"
            stroke-dashoffset="${(-segApp).toFixed(2)}" transform="rotate(-90 80 80)"></circle>` : ""}
          ${segFail > 0 ? `<circle cx="80" cy="80" r="${radius}" fill="none" stroke="${COLOR_FAILED}" stroke-width="18"
            stroke-dasharray="${segFail.toFixed(2)} ${circ.toFixed(2)}"
            stroke-dashoffset="${(-(segApp + segPen)).toFixed(2)}" transform="rotate(-90 80 80)"></circle>` : ""}
        ` : ""}
        <text x="80" y="76" text-anchor="middle" fill="#171717" font-size="30" font-weight="700">${totalAll}</text>
        <text x="80" y="96" text-anchor="middle" fill="#6f6a61" font-size="12" font-weight="500">tổng bài</text>
      </svg>
      <div class="kpi-donut-legend">
        <div class="kpi-legend-row">
          <span class="kpi-dot" style="background: ${COLOR_APPROVED};"></span>
          <span class="kpi-legend-name">Đã duyệt</span>
          <strong class="kpi-legend-val">${totalApp}</strong>
        </div>
        <div class="kpi-legend-row">
          <span class="kpi-dot" style="background: ${COLOR_PENDING};"></span>
          <span class="kpi-legend-name">Chờ duyệt</span>
          <strong class="kpi-legend-val">${totalPen}</strong>
        </div>
        <div class="kpi-legend-row">
          <span class="kpi-dot" style="background: ${COLOR_FAILED};"></span>
          <span class="kpi-legend-name">Thất bại</span>
          <strong class="kpi-legend-val">${totalFail}</strong>
        </div>
      </div>
    </div>
    <div class="kpi-daily-section">
      <div class="kpi-daily-heading">Các ngày trong tháng ${curMonth + 1}/${curYear}</div>
      <div class="kpi-daily-bars">${dailyBarsHtml}</div>
    </div>
  `;

  // --- PANEL 2: TIẾN ĐỘ TỪNG NICK ---
  const nickList = Object.values(byNick).sort((a, b) => {
    const na = parseInt(a.id.replace(/\D+/g, ""), 10) || 999;
    const nb = parseInt(b.id.replace(/\D+/g, ""), 10) || 999;
    return na - nb;
  });
  const maxNickTotal = Math.max(1, ...nickList.map(n => n.total));

  const nickRowsHtml = nickList.length > 0
    ? nickList.map(n => {
      const rate = n.total > 0 ? Math.round((n.approved / n.total) * 100) : 0;
      const share = totalAll > 0 ? Math.round((n.total / totalAll) * 100) : 0;
      const trackPct = Math.round((n.total / maxNickTotal) * 100);
      const appPct = n.total > 0 ? (n.approved / n.total) * trackPct : 0;
      const penPct = n.total > 0 ? (n.pending / n.total) * trackPct : 0;
      const failPct = n.total > 0 ? (n.failed / n.total) * trackPct : 0;
      return `
        <div class="kpi-nick-bar-row">
          <div class="kpi-nick-row-top">
            <div class="kpi-nick-identity">
              <span class="kpi-nick-pill">${escapeHtml(n.shortTag)}</span>
              <span class="kpi-nick-label" title="${escapeHtml(n.label)}">${escapeHtml(n.label)}</span>
            </div>
            <div class="kpi-nick-numbers">
              <strong>${n.approved}/${n.total} bài</strong>
              <span class="kpi-nick-rate">${n.total > 0 ? `${rate}% duyệt · ${share}% tổng` : "Chưa có bài"}</span>
            </div>
          </div>
          <div class="kpi-nick-track" title="${escapeHtml(n.label)}: ${n.approved} đã duyệt, ${n.pending} chờ duyệt, ${n.failed} thất bại">
            ${n.total > 0 ? `
              <div class="kpi-nick-seg" style="width: ${appPct.toFixed(1)}%; background: ${COLOR_APPROVED};"></div>
              <div class="kpi-nick-seg" style="width: ${penPct.toFixed(1)}%; background: ${COLOR_PENDING};"></div>
              <div class="kpi-nick-seg" style="width: ${failPct.toFixed(1)}%; background: ${COLOR_FAILED};"></div>
            ` : ""}
          </div>
          <div class="kpi-nick-subcounts">
            <span><i class="kpi-mini-dot" style="background: ${COLOR_APPROVED};"></i>Đã duyệt ${n.approved}</span>
            <span><i class="kpi-mini-dot" style="background: ${COLOR_PENDING};"></i>Chờ ${n.pending}</span>
            <span><i class="kpi-mini-dot" style="background: ${COLOR_FAILED};"></i>Lỗi ${n.failed}</span>
          </div>
        </div>
      `;
    }).join("")
    : `<div style="font-size: 12px; color: #94a3b8; padding: 18px 0; text-align: center;">Chưa có dữ liệu tài khoản</div>`;

  perNickBox.innerHTML = `
    <div class="kpi-chart-card-head">
      <span class="kpi-chart-card-title">Tiến độ theo từng nick</span>
      <span class="kpi-chart-total-nicks">${nickList.length} tài khoản</span>
    </div>
    <div class="kpi-nick-bars-list">${nickRowsHtml}</div>
  `;
}

// --- LOG MONITORING & TERMINAL SYSTEM ---
let CURRENT_LOG_FILTER = 'all';
let LOG_AUTO_SCROLL = true;

function setLogFilter(filterType) {
  CURRENT_LOG_FILTER = filterType;
  const buttons = {
    all: document.getElementById("btnLogFilterAll"),
    success: document.getElementById("btnLogFilterSuccess"),
    warn: document.getElementById("btnLogFilterWarn"),
    error: document.getElementById("btnLogFilterError")
  };
  Object.keys(buttons).forEach(key => {
    const btn = buttons[key];
    if (!btn) return;
    btn.classList.toggle("active", key === filterType);
  });
  renderTerminalLogs();
}
window.setLogFilter = setLogFilter;

function toggleLogAutoScroll() {
  LOG_AUTO_SCROLL = !LOG_AUTO_SCROLL;
  const txt = document.getElementById("txtAutoScroll");
  const btn = document.getElementById("btnToggleAutoScroll");
  if (txt) {
    txt.textContent = LOG_AUTO_SCROLL ? "Tự cuộn: Bật" : "Tự cuộn: Tắt";
  }
  if (btn) {
    btn.classList.toggle("active", LOG_AUTO_SCROLL);
  }
}
window.toggleLogAutoScroll = toggleLogAutoScroll;

function renderLogMissionStatus(t) {
  if (!t) t = STATE.tracker || {};

  // Status Dot & Text
  const statusDot = document.getElementById("logLiveStatusDot");
  const statusText = document.getElementById("logLiveStatusText");
  if (statusDot && statusText) {
    if (t.is_running) {
      statusDot.style.background = "#99c22f";
      statusDot.style.boxShadow = "0 0 8px rgba(153, 194, 47, 0.7)";
      statusText.textContent = t.status_text || `Đang chạy (${t.current_step_id || 1}/7)`;
      statusText.style.color = "#171717";
    } else {
      statusDot.style.background = "#94a3b8";
      statusDot.style.boxShadow = "none";
      statusText.textContent = "Sẵn sàng";
      statusText.style.color = "#52504a";
    }
  }

  // Active Nick Hero Identity & Avatar
  const nickBadge = document.getElementById("logLiveNickBadge");
  const nickText = document.getElementById("logLiveNickText");
  const heroAvatar = document.getElementById("bentoActiveNickAvatar");
  let activeNickId = "";
  const combinedStr = `${t.location || ""} ${t.action_detail || ""} ${t.status_text || ""}`;
  if (/Nick 1|\[N1\]|Chính/i.test(combinedStr)) activeNickId = "nick1";
  else if (/Nick 2|\[N2\]|Vệ tinh 1/i.test(combinedStr)) activeNickId = "nick2";
  else if (/Nick 3|\[N3\]|Vệ tinh 2/i.test(combinedStr)) activeNickId = "nick3";

  const matchedAcc = activeNickId && Array.isArray(ACCOUNTS_STATE)
    ? ACCOUNTS_STATE.find(a => a.id === activeNickId)
    : (Array.isArray(ACCOUNTS_STATE) ? ACCOUNTS_STATE[0] : null);

  if (nickBadge && nickText) {
    if (matchedAcc && activeNickId) {
      const displayName = matchedAcc.user_name ? `${matchedAcc.id.toUpperCase()} · ${matchedAcc.user_name}` : (matchedAcc.name || activeNickId.toUpperCase());
      nickText.textContent = displayName;
    } else if (t.is_running) {
      nickText.textContent = "3 Nick Luân Phiên";
    } else {
      nickText.textContent = matchedAcc && matchedAcc.user_name ? `Sẵn sàng · ${matchedAcc.user_name}` : "Chờ khởi động";
    }
  }
  if (heroAvatar) {
    if (matchedAcc && matchedAcc.avatar_url) {
      heroAvatar.innerHTML = `<img src="${escapeHtml(matchedAcc.avatar_url)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:inherit;display:block;" onerror="this.parentElement.textContent='FB'">`;
    } else {
      const seed = (matchedAcc && (matchedAcc.user_name || matchedAcc.name)) || "FB";
      const ini = seed.split(/\s+/).filter(Boolean).slice(-2).map(w => w[0].toUpperCase()).join("") || "FB";
      heroAvatar.textContent = ini;
    }
  }

  // District & Group Name
  const districtBadge = document.getElementById("logLiveDistrictBadge");
  const groupName = document.getElementById("logLiveGroupName");
  if (districtBadge) {
    districtBadge.textContent = t.current_district || "Chờ chiến dịch";
  }
  if (groupName) {
    groupName.textContent = t.current_group || "Chưa có nhóm đang xử lý";
  }

  // Progress Ratio, Rings, Stats & Ruler Bar
  const progressRatio = document.getElementById("logLiveProgressRatio");
  const progressBar = document.getElementById("logLiveProgressBar");
  const tasksPctEl = document.getElementById("bentoTasksPct");
  const ringOuter = document.getElementById("bentoRingOuter");
  const ringInner = document.getElementById("bentoRingInner");
  const ringPctText = document.getElementById("bentoRingPctText");
  const ringSubText = document.getElementById("bentoRingSubText");
  const statPostedEl = document.getElementById("bentoStatPosted");
  const statPostedBarEl = document.getElementById("bentoStatPostedBar");
  const statAvgEl = document.getElementById("bentoStatAvgSec");

  let total = t.total_target;
  if (!t.is_running && (!total || total === 15)) {
    total = (typeof getDynamicConfiguredTarget === "function") ? getDynamicConfiguredTarget() : 30;
  }
  total = Math.max(total || 30, 1);
  const posted = t.posted_count || 0;
  const pct = Math.min(Math.round((posted / total) * 100), 100);
  const stepPct = t.is_running ? Math.min(Math.round(((t.current_step_id || 1) / 7) * 100), 100) : pct;

  if (progressRatio) progressRatio.textContent = `${posted} / ${total} bài`;
  if (progressBar) progressBar.style.width = `${pct}%`;
  if (tasksPctEl) tasksPctEl.textContent = `${pct}%`;
  if (ringPctText) ringPctText.textContent = `${pct}%`;
  if (ringSubText) ringSubText.textContent = `${posted} / ${total} bài`;
  if (ringOuter) {
    const cOuter = 339.29;
    ringOuter.style.strokeDashoffset = String((cOuter - (pct / 100) * cOuter).toFixed(2));
  }
  if (ringInner) {
    const cInner = 245.04;
    ringInner.style.strokeDashoffset = String((cInner - (stepPct / 100) * cInner).toFixed(2));
  }
  if (statPostedEl) statPostedEl.textContent = `${posted} / ${total}`;
  if (statPostedBarEl) statPostedBarEl.style.width = `${pct}%`;
  if (statAvgEl) statAvgEl.textContent = t.avg_group_duration ? `${t.avg_group_duration}s` : "0s";

  // Countdown & Safe Delay
  const countdownEl = document.getElementById("logLiveCountdown");
  if (countdownEl) {
    if (t.countdown > 0) {
      countdownEl.textContent = `${t.countdown}s`;
      countdownEl.style.color = "#b45309";
    } else if (t.is_running) {
      countdownEl.textContent = "Đang xử lý";
      countdownEl.style.color = "#171717";
    } else {
      countdownEl.textContent = "Sẵn sàng";
      countdownEl.style.color = "#171717";
    }
  }

  // Checklist Stepper (7 Steps)
  renderLogStepper(t);

  // Stop Buttons Live State
  const btnLiveStop = document.getElementById("btnLiveStopCampaign");
  const btnTerminalStop = document.getElementById("btnTerminalStopBot");
  const btnHeaderStop = document.getElementById("btnHeaderStopBot");

  if (t.is_running) {
    if (btnLiveStop) {
      btnLiveStop.disabled = false;
      btnLiveStop.classList.add("is-running");
      btnLiveStop.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg> <span>Dừng Bot</span>`;
    }
    if (btnTerminalStop) {
      btnTerminalStop.disabled = false;
      btnTerminalStop.style.opacity = "1";
      btnTerminalStop.style.cursor = "pointer";
    }
    if (btnHeaderStop) {
      btnHeaderStop.style.display = "inline-flex";
    }
  } else {
    if (btnLiveStop) {
      btnLiveStop.disabled = true;
      btnLiveStop.classList.remove("is-running");
      btnLiveStop.innerHTML = `<span>●</span> <span>Đang chờ lệnh</span>`;
    }
    if (btnTerminalStop) {
      btnTerminalStop.disabled = true;
      btnTerminalStop.style.opacity = "0.45";
      btnTerminalStop.style.cursor = "not-allowed";
    }
    if (btnHeaderStop) {
      btnHeaderStop.style.display = "none";
    }
  }
}
window.renderLogMissionStatus = renderLogMissionStatus;

function renderLogStepper(t) {
  const container = document.getElementById("logLiveStepper");
  if (!container) return;
  const currentStep = t.current_step_id || 0;
  const isRunning = t.is_running;
  const stepDurations = t.step_durations || {};
  const failedStep = t.failed_at_step;

  const steps = STATE.pipelineSteps || [
    { id: 1, name: "Chuẩn bị", desc: "Nạp bài & ảnh" },
    { id: 2, name: "Mở Nhóm", desc: "Mở link nhóm FB" },
    { id: 3, name: "Dán Bài", desc: "Dán text đã spin" },
    { id: 4, name: "Nạp Ảnh", desc: "Đính kèm ảnh phòng" },
    { id: 5, name: "Đăng Bài", desc: "Đăng & chờ load link" },
    { id: 6, name: "Báo KPI", desc: "Báo link về Tyra" },
    { id: 7, name: "Nghỉ An Toàn", desc: "Giãn cách chống spam" }
  ];

  container.innerHTML = steps.map(s => {
    const duration = stepDurations[s.id] || stepDurations[String(s.id)];
    const cleanName = String(s.name || "").replace(/^\d+\.\s*/, "");
    let stateClass = "is-wait";
    let metaText = s.desc;
    let checkHtml = `<span class="bento-check-circle is-open"></span>`;

    if (failedStep && s.id === failedStep) {
      stateClass = "is-error";
      metaText = duration ? `Lỗi · ${duration}s` : "Gặp lỗi";
      checkHtml = `<span class="bento-check-circle is-fail">✕</span>`;
    } else if (failedStep && s.id > failedStep && s.id < 7) {
      stateClass = "is-skip";
      metaText = "Bỏ qua";
      checkHtml = `<span class="bento-check-circle is-open"></span>`;
    } else if (s.id < currentStep && (!failedStep || s.id < failedStep)) {
      stateClass = "is-done";
      metaText = duration ? `Xong · ${duration}s` : "Hoàn thành";
      checkHtml = `<span class="bento-check-circle is-checked">✓</span>`;
    } else if (s.id === currentStep && isRunning) {
      stateClass = "is-active";
      metaText = (s.id === 7 && t.countdown > 0) ? `Nghỉ ${t.countdown}s` : "Đang thực hiện";
      checkHtml = `<span class="bento-check-circle is-running">●</span>`;
    }

    return `
      <div class="bento-task-row ${stateClass}">
        <span class="bento-task-icon">${s.id}</span>
        <div class="bento-task-info">
          <div class="bento-task-name">${escapeHtml(cleanName)}</div>
          <div class="bento-task-meta">${escapeHtml(metaText)}</div>
        </div>
        ${checkHtml}
      </div>
    `;
  }).join("");
}

// --- RENDER LIVE OPERATIONS ACTIVITY FEED ---
function renderTerminalLogs() {
  const terminal = document.getElementById("terminalBody");
  if (!terminal) return;
  const rawLogs = STATE.tracker.logs || [];

  // Update total log count badge
  const counterBadge = document.getElementById("logCounterBadge");
  if (counterBadge) {
    counterBadge.textContent = `${rawLogs.length} sự kiện`;
  }

  // Filter based on Search Input
  const searchInput = document.getElementById("inputSearchTerminalLog");
  const searchVal = (searchInput?.value || "").toLowerCase().trim();

  const filteredLogs = rawLogs.filter(line => {
    if (!line) return false;
    const lower = line.toLowerCase();

    // 1. Filter by category pill
    if (CURRENT_LOG_FILTER === "success") {
      const isSuccess = /✅|🎉|thành công|hoàn tất|đã gửi bài|báo link/i.test(line);
      if (!isSuccess) return false;
    } else if (CURRENT_LOG_FILTER === "warn") {
      const isWarn = /⚠️|nghỉ an toàn|chờ|checkpoint|đang thử lại/i.test(line);
      if (!isWarn) return false;
    } else if (CURRENT_LOG_FILTER === "error") {
      const isError = /❌|lỗi|thất bại|chưa đăng nhập|timeout|exception|bị chặn/i.test(line);
      if (!isError) return false;
    }

    // 2. Filter by search text
    if (searchVal && !lower.includes(searchVal)) {
      return false;
    }

    return true;
  });

  if (filteredLogs.length === 0) {
    if (rawLogs.length === 0) {
      terminal.innerHTML = `
        <div class="activity-empty-state">
          <div class="activity-empty-title">Trung tâm theo dõi đã sẵn sàng</div>
          <div class="activity-empty-sub">
            Khi chiến dịch bắt đầu, toàn bộ tiến trình mở nhóm, đính kèm ảnh, đăng bài và báo KPI của từng nick sẽ hiển thị theo dòng thời gian tại đây.
          </div>
        </div>
      `;
    } else {
      terminal.innerHTML = `
        <div class="activity-empty-state">
          <div class="activity-empty-title">Không có sự kiện khớp bộ lọc</div>
          <div class="activity-empty-sub">Thử chuyển về "Tất cả" hoặc xóa từ khóa tìm kiếm.</div>
        </div>
      `;
    }
    return;
  }

  terminal.innerHTML = filteredLogs.map(l => {
    let lineType = "info";
    const isSuccess = /✅|🎉|thành công|hoàn tất|báo link/i.test(l);
    const isWarn = /⚠️|nghỉ an toàn|chờ|checkpoint/i.test(l);
    const isError = /❌|lỗi|thất bại|chưa đăng nhập|timeout|exception|bị chặn/i.test(l);

    if (isError) lineType = "error";
    else if (isWarn) lineType = "warn";
    else if (isSuccess) lineType = "success";

    const tsMatch = l.match(/^\[(\d{2}:\d{2}:\d{2})\]\s*(.*)$/);
    const timeText = tsMatch ? tsMatch[1] : "";
    const msgRaw = tsMatch ? tsMatch[2] : l;
    let formattedMsg = escapeHtml(msgRaw);

    formattedMsg = formattedMsg.replace(/(\[N1\]|\[Nick 1\]|NICK1)/gi, '<span class="activity-nick-chip chip-n1">$1</span>');
    formattedMsg = formattedMsg.replace(/(\[N2\]|\[Nick 2\]|NICK2)/gi, '<span class="activity-nick-chip chip-n2">$1</span>');
    formattedMsg = formattedMsg.replace(/(\[N3\]|\[Nick 3\]|NICK3)/gi, '<span class="activity-nick-chip chip-n3">$1</span>');

    return `
      <div class="activity-event-row event-${lineType}">
        <span class="activity-event-dot" aria-hidden="true"></span>
        ${timeText ? `<span class="activity-event-time">${escapeHtml(timeText)}</span>` : ""}
        <div class="activity-event-text">${formattedMsg}</div>
      </div>
    `;
  }).join("");

  if (LOG_AUTO_SCROLL) {
    terminal.scrollTop = terminal.scrollHeight;
  }
}
window.renderTerminalLogs = renderTerminalLogs;

// --- LOAD DATA FROM REST API ---
async function loadConfig() {
  try {
    const res = await fetch("/api/config");
    const data = await res.json();
    const cfgEmail = document.getElementById("cfgEmail");
    const cfgPassword = document.getElementById("cfgPassword");
    const cfgFbAccount = document.getElementById("cfgFbAccount");
    const cfgFbPassword = document.getElementById("cfgFbPassword");
    const cfgTelegramToken = document.getElementById("cfgTelegramToken");
    const cfgTelegramChatId = document.getElementById("cfgTelegramChatId");
    const cfgTelegramEnabled = document.getElementById("cfgTelegramEnabled");
    const modalFbAccount = document.getElementById("modalFbAccount");
    const modalFbPassword = document.getElementById("modalFbPassword");

    if (cfgEmail) cfgEmail.value = data.tyra_email || "";
    if (cfgPassword) cfgPassword.value = data.tyra_password || "";
    if (cfgFbAccount) cfgFbAccount.value = data.fb_account || "";
    if (cfgFbPassword) cfgFbPassword.value = data.fb_password || "";
    if (cfgTelegramToken) cfgTelegramToken.value = data.telegram_bot_token || "";
    if (cfgTelegramChatId) cfgTelegramChatId.value = data.telegram_chat_id || "";
    if (cfgTelegramEnabled) cfgTelegramEnabled.checked = data.telegram_enabled !== false;
    if (modalFbAccount) modalFbAccount.value = data.fb_account || "";
    if (modalFbPassword) modalFbPassword.value = data.fb_password || "";

    try {
      const agRes = await fetch("/api/agent/settings");
      if (agRes.ok) {
        const agData = await agRes.json();
        const s = agData.settings || {};
        const elEnabled = document.getElementById("cfgAgentEnabled");
        const elWarmup = document.getElementById("cfgAgentWarmup");
        const elBrowse = document.getElementById("cfgAgentPrePostBrowse");
        const elMouse = document.getElementById("cfgAgentHumanMouseTyping");
        const elProv = document.getElementById("cfgAgentLlmProvider");
        const elKey = document.getElementById("cfgAgentLlmApiKey");
        if (elEnabled) elEnabled.checked = s.enabled !== false;
        if (elWarmup) elWarmup.checked = s.warmup_enabled !== false;
        if (elBrowse) elBrowse.checked = s.pre_post_browse !== false;
        if (elMouse) elMouse.checked = (s.human_mouse !== false) && (s.human_typing !== false);
        if (elProv) elProv.value = s.llm_provider || "offline";
        if (elKey) elKey.value = s.llm_api_key || "";
      }
    } catch (_) { }
  } catch (e) {
    console.error("Failed to load config", e);
  }
}

async function loadGroups() {
  try {
    const res = await fetch("/api/groups");
    const data = await res.json();
    STATE.allGroups = data.groups || [];
    updateGroupCountBadges(STATE.allGroups.length);
    if (data.districts && data.districts.length > 0) {
      STATE.districts = data.districts;
    }
    renderDistrictChips();
    recalcMatchingGroups();
    if (typeof renderGroupCategoryPills === "function") renderGroupCategoryPills();
    renderGroupsTable();
    selectTop10Groups(false);
  } catch (e) {
    console.error("Failed to load groups", e);
  }
}

async function loadTemplates(forceReload = false) {
  const select = document.getElementById("selectSavedTemplate");
  const endpoint = forceReload ? "/api/templates/reload" : "/api/templates/all-with-photos";
  try {
    const res = await fetch(endpoint, { method: forceReload ? "POST" : "GET" });
    const data = await res.json();
    STATE.templates = data.templates || [];

    // Lưu cache số lượng ảnh từng mẫu
    STATE.templates.forEach(t => {
      const name = typeof t === "string" ? t : (t.name || "");
      const count = typeof t === "object" ? (t.photos_count || (t.photos ? t.photos.length : 0)) : 0;
      STATE.templatePhotoCounts[name] = count;
    });

    if (STATE.templates.length === 0) {
      if (select) select.innerHTML = `<option value="ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1">ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1</option>`;
    } else {
      if (select) {
        select.innerHTML = STATE.templates.map(t => {
          const name = typeof t === "string" ? t : (t.name || "Mẫu bài viết");
          const info = (typeof t === "object" && t.info) ? ` (${t.info})` : "";
          return `<option value="${escapeHtml(name)}">${escapeHtml(name + info)}</option>`;
        }).join("");

      }
    }

    // Tự động nạp bộ ảnh của mẫu đang chọn
    if (select && select.value) {
      loadTemplatePhotos(select.value);
    }

    // Đồng bộ sang bảng ghép mẫu đa quận
    renderMultiTemplateMapping();
    renderMatrixSlots();
  } catch (e) {
    if (select) select.innerHTML = `<option value="ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1">ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1</option>`;
    loadTemplatePhotos("ĐỊA CHỈ: HOÀNG SA, P. TÂN ĐỊNH, QUẬN 1");
  }
}

// --- QUẢN LÝ BỘ ẢNH RIÊNG TỪNG MẪU TYRAHOME ---
async function loadTemplatePhotos(templateName) {
  if (!templateName) return;
  const grid = document.getElementById("templateThumbsGrid");
  const badge = document.getElementById("templatePhotoBadge");
  const txtName = document.getElementById("txtAlbumTemplateName");
  const txtStatus = document.getElementById("txtPhotoSavedStatus");

  if (txtName) txtName.textContent = `[${templateName}]`;

  try {
    const res = await fetch(`/api/template/photos?name=${encodeURIComponent(templateName)}`);
    const data = await res.json();
    const photos = data.photos || [];

    STATE.templatePhotoCounts[templateName] = photos.length;
    renderMultiTemplateMapping();

    if (badge) {
      if (photos.length > 0) {
        badge.className = "badge";
        badge.style.background = "#064e3b";
        badge.style.color = "#6ee7b7";
        badge.textContent = `✅ Đã lưu ${photos.length} ảnh`;
      } else {
        badge.className = "badge";
        badge.style.background = "#334155";
        badge.style.color = "#94a3b8";
        badge.textContent = `⚪ Chưa có ảnh`;
      }
    }

    if (txtStatus) {
      if (photos.length > 0) {
        txtStatus.innerHTML = `🟢 Trạng thái: <strong style="color:#6ee7b7;">Đã lưu cố định ${photos.length} ảnh trên máy Mac</strong> (Tự động nạp khi đăng)`;
      } else {
        txtStatus.innerHTML = `⚪ Trạng thái: <span style="color:#94a3b8;">Chưa có ảnh (Kéo thả ảnh vào khung trên để lưu cố định)</span>`;
      }
    }

    if (!grid) return;
    if (photos.length === 0) {
      grid.innerHTML = `<div style="font-size: 12px; color: var(--text-dim); padding: 8px 0;">Chưa có ảnh nào cho mẫu này. Kéo thả hoặc bấm vào khung trên để lưu ảnh căn phòng!</div>`;
    } else {
      grid.innerHTML = photos.map((p, idx) => `
        <div class="thumb-item" title="${escapeHtml(p.filename)} (Ảnh #${idx + 1})">
          <img src="${p.url}" alt="${escapeHtml(p.filename)}">
          <span style="position:absolute; bottom:2px; left:2px; background:rgba(0,0,0,0.7); color:#fff; font-size:10px; padding:1px 4px; border-radius:3px;">#${idx + 1}</span>
          <button onclick="deleteTemplatePhoto('${escapeHtml(templateName)}', '${escapeHtml(p.filename)}')" style="position:absolute; top:2px; right:2px; background:rgba(239,68,68,0.85); color:#fff; border:none; border-radius:50%; width:18px; height:18px; cursor:pointer; font-size:11px; display:flex; align-items:center; justify-content:center;" title="Xóa ảnh này">×</button>
        </div>
      `).join("");
    }
  } catch (e) {
    console.error("Failed to load template photos", e);
  }
}

async function deleteTemplatePhoto(templateName, filename) {
  try {
    const res = await fetch("/api/template/photos/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ template_name: templateName, filename: filename })
    });
    const data = await res.json();
    showToast(`Đã xóa ảnh '${filename}'!`, "success");
    loadTemplatePhotos(templateName);
    renderAllAlbumsTab();
  } catch (e) {
    showToast("Lỗi khi xóa ảnh", "error");
  }
}

// --- THƯ VIỆN KHO ẢNH CỦA TẤT CẢ CÁC MẪU (TAB 2.5) ---
let MODAL_NEW_TPL_IMAGES = [];
let isProcessingModalPhotos = false;

function toggleAddNewTemplateModal(forceOpen = null) {
  const modal = document.getElementById("boxAddNewTemplateModal");
  if (!modal) return;
  const isCurrentlyOpen = modal.classList.contains("open") || modal.style.display === "flex";
  const shouldOpen = forceOpen !== null ? forceOpen : !isCurrentlyOpen;

  if (shouldOpen) {
    modal.classList.add("open");
    modal.style.display = "flex";
    setupModalTemplatePhotoDropzone();
    setTimeout(() => {
      document.getElementById("modalNewTplTitle")?.focus();
    }, 120);
  } else {
    modal.classList.remove("open");
    modal.style.display = "none";
  }
}

// Bấm Escape để đóng modal tạo mẫu hoặc modal thêm nick
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const modalTpl = document.getElementById("boxAddNewTemplateModal");
    if (modalTpl && (modalTpl.classList.contains("open") || modalTpl.style.display === "flex")) {
      toggleAddNewTemplateModal(false);
    }
    const modalAcc = document.getElementById("modalAddNewAccount");
    if (modalAcc && (modalAcc.classList.contains("open") || modalAcc.style.display === "flex")) {
      closeAddNewAccountModal();
    }
  }
});

function detectDistrictFromString(str) {
  if (!str) return null;
  const s = str.toLowerCase();
  if (/q\.?10\b|quận\s*10|quan\s*10/.test(s)) return "Quận 10";
  if (/q\.?1\b|quận\s*1\b|quan\s*1\b/.test(s)) return "Quận 1";
  if (/q\.?3\b|quận\s*3\b|quan\s*3\b/.test(s)) return "Quận 3";
  if (/bình thạnh|binh thanh/.test(s)) return "Bình Thạnh";
  if (/phú nhuận|phu nhuan/.test(s)) return "Phú Nhuận";
  if (/tân bình|tan binh/.test(s)) return "Tân Bình";
  if (/q\.?4\b|quận\s*4\b|quan\s*4\b/.test(s)) return "Quận 4";
  if (/q\.?7\b|quận\s*7\b|quan\s*7\b/.test(s)) return "Quận 7";
  if (/thủ đức|thu duc/.test(s)) return "Thủ Đức";
  if (/gò vấp|go vap/.test(s)) return "Gò Vấp";
  return null;
}

function setupModalTemplatePhotoDropzone() {
  const dropzone = document.getElementById("modalTplPhotoDropzone");
  const fileInput = document.getElementById("modalTplPhotoInput");
  const titleEl = document.getElementById("modalNewTplTitle");
  const contentEl = document.getElementById("modalNewTplContent");
  const districtEl = document.getElementById("modalNewTplDistrict");

  if (titleEl && !titleEl.dataset.autoDist) {
    titleEl.dataset.autoDist = "true";
    const autoUpdateDist = () => {
      const found = detectDistrictFromString(`${titleEl?.value || ""} ${contentEl?.value || ""}`);
      if (found && districtEl) districtEl.value = found;
    };
    titleEl.addEventListener("input", autoUpdateDist);
    contentEl?.addEventListener("input", autoUpdateDist);
  }

  // Setup drag & drop cho 3 ô upload trong modal Thêm Mới
  [1, 2, 3].forEach(tNum => {
    const tierName = `tier${tNum}`;
    const grid = document.getElementById(`modalTplThumbsGrid${tNum}`);
    const box = grid ? grid.parentElement : null;
    if (box && !box.dataset.dropInit) {
      box.dataset.dropInit = "true";
      box.addEventListener("dragover", (e) => {
        e.preventDefault();
        box.style.borderColor = tNum === 1 ? "#d97706" : (tNum === 2 ? "#2563eb" : "#7c3aed");
        box.style.background = tNum === 1 ? "#fef3c7" : (tNum === 2 ? "#eff6ff" : "#f5f3ff");
      });
      box.addEventListener("dragleave", () => {
        box.style.borderColor = tNum === 1 ? "#f59e0b" : (tNum === 2 ? "#3b82f6" : "#8b5cf6");
        box.style.background = "#fff";
      });
      box.addEventListener("drop", (e) => {
        e.preventDefault();
        box.style.borderColor = tNum === 1 ? "#f59e0b" : (tNum === 2 ? "#3b82f6" : "#8b5cf6");
        box.style.background = "#fff";
        if (e.dataTransfer && e.dataTransfer.files) {
          handleModalPhotoFiles(e.dataTransfer.files, tierName);
        }
      });
    }
  });

  if (!dropzone || !fileInput || dropzone.dataset.initialized) return;

  dropzone.dataset.initialized = "true";

  // Bấm vào dropzone (ngoại trừ nút con) sẽ mở file picker
  dropzone.addEventListener("click", (e) => {
    if (!e.target.closest("button") && e.target !== fileInput) {
      fileInput.click();
    }
  });

  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "#10b981";
  });
  dropzone.addEventListener("dragleave", () => {
    dropzone.style.borderColor = "var(--border-color)";
  });
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "var(--border-color)";
    if (e.dataTransfer && e.dataTransfer.files) {
      handleModalPhotoFiles(e.dataTransfer.files);
    }
  });

  // Gán 1 handler duy nhất trên file input, tránh bắn 2 lần change
  fileInput.onchange = () => {
    if (fileInput.files && fileInput.files.length > 0) {
      handleModalPhotoFiles(fileInput.files);
    }
  };
}

async function handleModalPhotoFiles(files, tier = 'tier2') {
  if (isProcessingModalPhotos) {
    console.warn("Đang nạp ảnh, bỏ qua trigger trùng lặp.");
    return;
  }
  isProcessingModalPhotos = true;

  const rawList = Array.from(files || []);
  if (rawList.length === 0) {
    isProcessingModalPhotos = false;
    return;
  }

  // Loại bỏ các ảnh trùng tên đã có trong modal
  const existingNames = new Set(MODAL_NEW_TPL_IMAGES.map(img => img.filename));
  const uniqueFiles = rawList.filter(f => !existingNames.has(f.name));

  const remainingSlots = Math.max(0, 15 - MODAL_NEW_TPL_IMAGES.length);
  const fileList = uniqueFiles.slice(0, remainingSlots);

  if (fileList.length === 0) {
    if (uniqueFiles.length === 0 && rawList.length > 0) {
      showToast("Các ảnh này đã được chọn trong mẫu!", "info");
    } else if (remainingSlots === 0) {
      showToast("Mẫu đã đạt giới hạn tối đa 15 ảnh!", "warning");
    }
    isProcessingModalPhotos = false;
    return;
  }

  const statusEl = document.getElementById("modalTplPhotoStatus");
  if (statusEl) {
    statusEl.style.display = "block";
    statusEl.textContent = `⏳ Đang nạp ${fileList.length} ảnh vào bộ nhớ...`;
  }

  const btnSubmit = document.querySelector("#boxAddNewTemplateModal .btn-primary");
  if (btnSubmit) {
    btnSubmit.disabled = true;
    btnSubmit.innerHTML = `⏳ Đang nạp ${fileList.length} ảnh...`;
  }

  try {
    for (const file of fileList) {
      try {
        const b64 = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = (e) => resolve(e.target.result);
          reader.onerror = reject;
          reader.readAsDataURL(file);
        });
        if (MODAL_NEW_TPL_IMAGES.length < 15) {
          MODAL_NEW_TPL_IMAGES.push({
            filename: file.name,
            data_base64: b64,
            tier: tier
          });
          renderModalThumbs();
        }
      } catch (e) {
        console.error("Lỗi đọc ảnh:", e);
      }
    }
  } finally {
    if (btnSubmit) {
      btnSubmit.disabled = false;
      btnSubmit.innerHTML = "💾 Lưu Mẫu Bài Viết";
    }
    isProcessingModalPhotos = false;
  }

  renderModalThumbs();
}

function changeModalPhotoTier(idx, newTier) {
  if (MODAL_NEW_TPL_IMAGES[idx]) {
    MODAL_NEW_TPL_IMAGES[idx].tier = newTier;
    renderModalThumbs();
  }
}

function renderModalThumbs() {
  const g1 = document.getElementById("modalTplThumbsGrid1");
  const g2 = document.getElementById("modalTplThumbsGrid2");
  const g3 = document.getElementById("modalTplThumbsGrid3");
  const c1 = document.getElementById("modalTplCountTier1");
  const c2 = document.getElementById("modalTplCountTier2");
  const c3 = document.getElementById("modalTplCountTier3");
  const statusEl = document.getElementById("modalTplPhotoStatus");

  const tier1Items = [];
  const tier2Items = [];
  const tier3Items = [];

  MODAL_NEW_TPL_IMAGES.forEach((img, idx) => {
    const t = img.tier || "tier2";
    if (t === "tier1") tier1Items.push({ img, idx });
    else if (t === "tier3") tier3Items.push({ img, idx });
    else tier2Items.push({ img, idx });
  });

  if (c1) c1.textContent = tier1Items.length;
  if (c2) c2.textContent = tier2Items.length;
  if (c3) c3.textContent = tier3Items.length;

  const renderGridItems = (items) => {
    if (items.length === 0) {
      return `<div style="grid-column: 1/-1; color: #94a3b8; font-size: 11px; text-align: center; padding: 12px 0;">Chưa có ảnh</div>`;
    }
    return items.map(({ img, idx }) => `
      <div class="thumb-item" style="position: relative; width: 60px; height: 60px; border-radius: 6px; overflow: hidden; border: 1px solid #cbd5e1; display: inline-block;">
        <img src="${img.data_base64}" alt="${escapeHtml(img.filename)}" style="width: 100%; height: 100%; object-fit: cover;">
        <button type="button" onclick="removeModalPhoto(${idx})" title="Xóa ảnh" style="position: absolute; top: 1px; right: 1px; background: rgba(239, 68, 68, 0.9); color: #fff; border: none; border-radius: 50%; width: 16px; height: 16px; font-size: 10px; cursor: pointer; display: flex; align-items: center; justify-content: center; z-index: 2;">×</button>
        <div style="position: absolute; bottom: 0; left: 0; right: 0; background: rgba(0,0,0,0.65); display: flex; justify-content: space-around; padding: 1px 0;">
          <button type="button" onclick="changeModalPhotoTier(${idx}, 'tier1')" title="Chuyển sang Ô 1 (Bìa đẹp)" style="background: none; border: none; color: ${img.tier === 'tier1' ? '#f59e0b' : '#fff'}; font-size: 9px; cursor: pointer; padding: 0;">⭐</button>
          <button type="button" onclick="changeModalPhotoTier(${idx}, 'tier2')" title="Chuyển sang Ô 2 (Chi tiết)" style="background: none; border: none; color: ${img.tier === 'tier2' ? '#3b82f6' : '#fff'}; font-size: 9px; cursor: pointer; padding: 0;">📸</button>
          <button type="button" onclick="changeModalPhotoTier(${idx}, 'tier3')" title="Chuyển sang Ô 3 (WC/Phụ)" style="background: none; border: none; color: ${img.tier === 'tier3' ? '#a855f7' : '#fff'}; font-size: 9px; cursor: pointer; padding: 0;">🚿</button>
        </div>
      </div>
    `).join("");
  };

  if (g1) g1.innerHTML = renderGridItems(tier1Items);
  if (g2) g2.innerHTML = renderGridItems(tier2Items);
  if (g3) g3.innerHTML = renderGridItems(tier3Items);

  if (statusEl) {
    if (MODAL_NEW_TPL_IMAGES.length > 0) {
      statusEl.style.display = "block";
      statusEl.textContent = `✅ Đã chọn ${MODAL_NEW_TPL_IMAGES.length} ảnh (⭐ ${tier1Items.length} Bìa + 📸 ${tier2Items.length} Chi tiết + 🚿 ${tier3Items.length} WC). Bấm "Lưu Mẫu" để hoàn tất!`;
    } else {
      statusEl.style.display = "none";
    }
  }
}

function removeModalPhoto(idx) {
  MODAL_NEW_TPL_IMAGES.splice(idx, 1);
  renderModalThumbs();
}

let MODAL_NEW_TPL_SPIN_VARIANTS = [];
let MODAL_NEW_TPL_ACTIVE_SPIN_IDX = 0;

async function triggerModalNewTplSpin() {
  const content = (document.getElementById("modalNewTplContent")?.value || "").trim();
  const title = (document.getElementById("modalNewTplTitle")?.value || "").trim();
  const district = (document.getElementById("modalNewTplDistrict")?.value || "").trim();

  if (!content || content.length < 10) {
    showToast("Vui lòng nhập nội dung bài viết trước khi spin (ít nhất 10 ký tự)!", "warning");
    document.getElementById("modalNewTplContent")?.focus();
    return;
  }

  const btn = document.getElementById("btnModalNewTplSpin");
  const origText = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:10px;height:10px;display:inline-block;"></span> Đang spin...`;
  }
  showToast("✨ Đang dùng AI phân tích & tạo 10 biến thể spin độc lập...", "info");

  try {
    const res = await fetch("/api/ai/spin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        content: content,
        template_name: title,
        district: district,
        mode: "ai",
        count: 10
      })
    });
    const data = await res.json();
    if (data.status === "ok" && data.variants && data.variants.length > 0) {
      MODAL_NEW_TPL_SPIN_VARIANTS = data.variants.map(v => v.text || v);
      MODAL_NEW_TPL_ACTIVE_SPIN_IDX = 0;
      renderModalNewTplSpinUI();
      showToast(`🎉 Đã sinh ${data.variants.length} biến thể spin AI thành công!`, "success");
    } else {
      showToast(data.message || "Lỗi tạo spin", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origText;
    }
  }
}

function renderModalNewTplSpinUI() {
  const box = document.getElementById("modalNewTplSpinBox");
  const countEl = document.getElementById("modalNewTplSpinCount");
  const tabs = document.getElementById("modalNewTplSpinTabs");
  const preview = document.getElementById("modalNewTplSpinPreview");
  if (!box || !tabs || !preview) return;

  if (MODAL_NEW_TPL_SPIN_VARIANTS.length === 0) {
    box.style.display = "none";
    if (countEl) countEl.textContent = "0";
    return;
  }

  box.style.display = "block";
  if (countEl) countEl.textContent = MODAL_NEW_TPL_SPIN_VARIANTS.length;

  tabs.innerHTML = MODAL_NEW_TPL_SPIN_VARIANTS.map((v, idx) => {
    const isActive = idx === MODAL_NEW_TPL_ACTIVE_SPIN_IDX;
    return `<button type="button" class="spin-variant-pill ${isActive ? 'active' : ''}" onclick="selectModalNewTplSpinIdx(${idx})">Biến thể ${idx + 1}</button>`;
  }).join("");

  preview.textContent = MODAL_NEW_TPL_SPIN_VARIANTS[MODAL_NEW_TPL_ACTIVE_SPIN_IDX] || "";
}

function selectModalNewTplSpinIdx(idx) {
  MODAL_NEW_TPL_ACTIVE_SPIN_IDX = idx;
  renderModalNewTplSpinUI();
}

function autoExtractTitleFromContent(content, district) {
  if (!content) return `Căn hộ ${district || 'mới'}`;
  const lines = content.split("\n").map(l => l.trim()).filter(Boolean);
  for (const line of lines) {
    const clean = line.replace(/^[📍🏠🌿🔥✨▪️▫️\s*-]+/, '').trim();
    if (clean.length >= 5 && clean.length <= 60 && !clean.includes("http")) {
      return clean;
    }
  }
  return `Mẫu căn hộ ${district} (${new Date().toLocaleDateString('vi-VN')})`;
}

async function submitModalNewTemplate() {
  let title = (document.getElementById("modalNewTplTitle")?.value || "").trim();
  let district = (document.getElementById("modalNewTplDistrict")?.value || "").trim();
  const content = (document.getElementById("modalNewTplContent")?.value || "").trim();

  const detectedDist = detectDistrictFromString(`${title} ${content}`);
  if (detectedDist && (!district || district === "Quận 1" || district === "Chưa phân loại")) {
    district = detectedDist;
  }
  if (!district) district = "Quận 1";

  if (!content) {
    showToast("Vui lòng nhập nội dung bài viết mô tả phòng!", "warning");
    document.getElementById("modalNewTplContent")?.focus();
    return;
  }

  if (!title) {
    title = autoExtractTitleFromContent(content, district);
    const titleInput = document.getElementById("modalNewTplTitle");
    if (titleInput) titleInput.value = title;
  }

  const btnSubmit = document.querySelector("#boxAddNewTemplateModal .btn-primary");
  if (btnSubmit) {
    btnSubmit.disabled = true;
    btnSubmit.innerHTML = "⏳ Đang lưu mẫu & nạp ảnh...";
  }

  showToast(`Đang lưu mẫu '${title}' kèm ${MODAL_NEW_TPL_IMAGES.length} ảnh...`, "info");

  try {
    const payload = {
      name: title,
      district: district,
      content: content,
      spin_variants: MODAL_NEW_TPL_SPIN_VARIANTS,
      images: MODAL_NEW_TPL_IMAGES
    };

    const res = await fetch("/api/templates/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    if (data.status === "ok") {
      showToast(data.message, "success");
      document.getElementById("modalNewTplTitle").value = "";
      document.getElementById("modalNewTplContent").value = "";
      MODAL_NEW_TPL_IMAGES = [];
      MODAL_NEW_TPL_SPIN_VARIANTS = [];
      renderModalThumbs();
      renderModalNewTplSpinUI();
      const statusEl = document.getElementById("modalTplPhotoStatus");
      if (statusEl) statusEl.style.display = "none";
      toggleAddNewTemplateModal(false);

      await loadTemplates();
      await renderAllAlbumsTab();
    } else {
      showToast(data.message || "Lỗi khi lưu mẫu", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (btnSubmit) {
      btnSubmit.disabled = false;
      btnSubmit.innerHTML = "💾 Lưu Mẫu Bài Viết";
    }
  }
}

// ==========================================================
// AI SPIN PREVIEW & VARIANT MANAGEMENT
// ==========================================================
function updateSpinButtonsState() {
  const content = (document.getElementById("inputNewContent")?.value || "").trim();
  const btnAi = document.getElementById("btnTriggerAiSpin");
  const btnFast = document.getElementById("btnTriggerFastSpin");
  const hintEl = document.getElementById("txtSpinHint");

  const hasContent = content.length >= 5;

  if (btnAi) {
    btnAi.disabled = !hasContent;
    btnAi.style.opacity = hasContent ? "1" : "0.5";
    btnAi.style.cursor = hasContent ? "pointer" : "not-allowed";
    btnAi.title = hasContent ? "Bấm để AI sinh các biến thể spin ra màn hình" : "Vui lòng nhập nội dung bài viết gốc để kích hoạt tính năng Spin";
  }

  if (btnFast) {
    btnFast.disabled = !hasContent;
    btnFast.style.opacity = hasContent ? "1" : "0.5";
    btnFast.style.cursor = hasContent ? "pointer" : "not-allowed";
    btnFast.title = hasContent ? "Bấm để spin nhanh câu từ" : "Vui lòng nhập nội dung bài viết gốc để kích hoạt tính năng Spin";
  }

  if (hintEl) {
    if (!hasContent) {
      hintEl.innerHTML = `<span style="color: #64748b;">💡 Hãy nhập nội dung bài viết gốc ở trên để mở khóa tính năng Spin bằng AI.</span>`;
    } else {
      hintEl.innerHTML = `<span style="color: #059669; font-weight: 500;">✅ Đã nhận nội dung! Bấm nút bên trên để AI tạo các biến thể spin ra màn hình cho bạn xem trước.</span>`;
    }
  }
}

async function triggerAiSpinPreview(mode = 'ai') {
  const content = (document.getElementById("inputNewContent")?.value || "").trim();
  const title = (document.getElementById("inputNewTitle")?.value || "").trim();
  const district = (document.getElementById("selectNewTemplateDistrict")?.value || "").trim();
  const countSelect = document.getElementById("selectSpinCount");
  const spinCount = countSelect ? parseInt(countSelect.value, 10) : 10;

  if (!content || content.length < 5) {
    updateSpinButtonsState();
    showToast("⚠️ Vui lòng nhập nội dung bài viết gốc trước khi bấm Spin!", "warning");
    const el = document.getElementById("inputNewContent");
    if (el) {
      el.focus();
      el.style.borderColor = "#f59e0b";
      setTimeout(() => { el.style.borderColor = ""; }, 2500);
    }
    return;
  }

  const btnAi = document.getElementById("btnTriggerAiSpin");
  const btnFast = document.getElementById("btnTriggerFastSpin");
  const origAiText = btnAi ? btnAi.innerHTML : "";
  const origFastText = btnFast ? btnFast.innerHTML : "";

  if (mode === "ai" && btnAi) {
    btnAi.disabled = true;
    btnAi.innerHTML = `<svg class="animate-spin" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="4.93" y1="4.93" x2="7.76" y2="7.76"/><line x1="16.24" y1="16.24" x2="19.07" y2="19.07"/><line x1="2" y1="12" x2="6" y2="12"/><line x1="18" y1="12" x2="22" y2="12"/><line x1="4.93" y1="19.07" x2="7.76" y2="16.24"/><line x1="16.24" y1="7.76" x2="19.07" y2="4.93"/></svg> Đang dùng AI phân tích & sinh ${spinCount} biến thể...`;
  } else if (mode === "fast" && btnFast) {
    btnFast.disabled = true;
    btnFast.innerHTML = `<svg class="animate-spin" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="4.93" y1="4.93" x2="7.76" y2="7.76"/><line x1="16.24" y1="16.24" x2="19.07" y2="19.07"/><line x1="2" y1="12" x2="6" y2="12"/><line x1="18" y1="12" x2="22" y2="12"/><line x1="4.93" y1="19.07" x2="7.76" y2="16.24"/><line x1="16.24" y1="7.76" x2="19.07" y2="4.93"/></svg> Đang spin nhanh ${spinCount} biến thể...`;
  }

  showToast(`✨ Đang dùng AI phân tích câu từ, tạo ${spinCount} biến thể spin tự nhiên...`, "info");

  try {
    const res = await fetch("/api/ai/spin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        content: content,
        template_name: title,
        district: district,
        mode: mode,
        count: spinCount
      })
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.message || `HTTP ${res.status}`);
    }
    const data = await res.json();
    if (data.status === "ok" && data.variants && data.variants.length > 0) {
      STATE.currentSpinVariants = data.variants;
      STATE.activeSpinVariantIdx = 0;
      renderSpinVariantsUI();
      showToast(`🎉 Đã sinh thành công ${data.variants.length} biến thể spin! Mời bạn duyệt kết quả bên dưới trước khi bấm lưu.`, "success");

      // Scroll smoothly to results container
      const container = document.getElementById("spinResultsContainer");
      if (container) {
        container.style.display = "block";
        container.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }

      // Update save button text
      const saveBtn = document.getElementById("btnSaveTemplateMain");
      if (saveBtn) {
        saveBtn.innerHTML = `💾 Lưu mẫu & bộ ảnh vào hệ thống (Kèm ${data.variants.length} biến thể spin AI)`;
      }
    } else {
      showToast(data.message || "Không thể tạo biến thể spin", "error");
    }
  } catch (err) {
    showToast(`Lỗi spin nội dung: ${err.message || err}`, "error");
  } finally {
    if (btnAi) {
      btnAi.disabled = false;
      btnAi.innerHTML = origAiText;
    }
    if (btnFast) {
      btnFast.disabled = false;
      btnFast.innerHTML = origFastText;
    }
  }
}

function renderSpinVariantsUI() {
  const container = document.getElementById("spinResultsContainer");
  const nav = document.getElementById("spinTabsNav");
  const area = document.getElementById("spinPreviewArea");
  const metrics = document.getElementById("spinMetricsInfo");
  if (!container || !nav || !area) return;

  const variants = STATE.currentSpinVariants || [];
  if (variants.length === 0) {
    container.style.display = "none";
    return;
  }

  container.style.display = "block";
  const activeIdx = STATE.activeSpinVariantIdx || 0;
  const current = variants[activeIdx] || variants[0];

  const titleEl = document.getElementById("spinResultsTitle");
  if (titleEl) {
    titleEl.innerHTML = `
      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #2563eb;"><path d="m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"/></svg>
      Kết quả Spin bằng AI (${variants.length} Biến Thể Độc Lập)
    `;
  }
  const subEl = document.getElementById("spinResultsSub");
  if (subEl) {
    subEl.textContent = `Đã đổi mới cấu trúc và icon cho ${variants.length} biến thể. Bấm từng tab để xem trước:`;
  }

  // Render tab pills
  nav.innerHTML = variants.map((v, idx) => {
    const isActive = idx === activeIdx;
    return `
      <button type="button" class="spin-variant-pill ${isActive ? 'active' : ''}" onclick="selectSpinVariant(${idx})">
        ${escapeHtml(v.title || `Biến thể ${idx + 1}`)}
      </button>
    `;
  }).join("");

  // Render current variant text
  area.textContent = current.text || "";

  // Render metrics
  if (metrics) {
    metrics.innerHTML = `
      <span>📊 <strong>Số từ:</strong> ${current.word_count || 0} từ</span>
      <span>🔤 <strong>Ký tự:</strong> ${current.char_count || 0}</span>
      <span style="color: #059669; font-weight: 600;">🛡️ <strong>Độ khác biệt:</strong> ${current.uniqueness || '92%'} (Chống spam)</span>
      <span style="background: #e0f2fe; color: #0369a1; padding: 1px 6px; border-radius: 4px; font-weight: 600; font-size: 11px;">${escapeHtml(current.tag || '')}</span>
    `;
  }
}

function selectSpinVariant(idx) {
  STATE.activeSpinVariantIdx = idx;
  renderSpinVariantsUI();
}

function copyCurrentSpinVariant() {
  const variants = STATE.currentSpinVariants || [];
  const idx = STATE.activeSpinVariantIdx || 0;
  const current = variants[idx];
  if (!current || !current.text) {
    showToast("Chưa có nội dung biến thể để sao chép", "warning");
    return;
  }
  navigator.clipboard.writeText(current.text).then(() => {
    showToast(`📋 Đã sao chép ${current.title || 'biến thể'} vào clipboard!`, "success");
  }).catch(() => {
    showToast("Không thể sao chép tự động", "error");
  });
}

function applyCurrentSpinVariantToInput() {
  const variants = STATE.currentSpinVariants || [];
  const idx = STATE.activeSpinVariantIdx || 0;
  const current = variants[idx];
  if (!current || !current.text) return;

  const input = document.getElementById("inputNewContent");
  if (input) {
    input.value = current.text;
    input.focus();
    showToast(`✏️ Đã áp dụng ${current.title || 'biến thể'} vào ô bài viết gốc!`, "info");
  }
}

async function saveCustomTemplateFromStudio() {
  const title = (document.getElementById("inputNewTitle")?.value || "").trim();
  const district = (document.getElementById("selectNewTemplateDistrict")?.value || "Quận 1").trim();
  const content = (document.getElementById("inputNewContent")?.value || "").trim();

  if (!title) {
    showToast("Vui lòng nhập tên mẫu bài viết!", "warning");
    document.getElementById("inputNewTitle")?.focus();
    return;
  }
  if (!content) {
    showToast("Vui lòng nhập nội dung bài viết!", "warning");
    document.getElementById("inputNewContent")?.focus();
    return;
  }

  showToast(`Đang lưu mẫu '${title}' kèm ${STATE.uploadedImages.length} ảnh...`, "info");

  try {
    const spinVariants = (STATE.currentSpinVariants && STATE.currentSpinVariants.length > 0)
      ? STATE.currentSpinVariants.map(v => v.text)
      : [];

    const payload = {
      name: title,
      district: district,
      content: content,
      spin_variants: spinVariants,
      images: STATE.uploadedImages.map(img => ({
        filename: img.filename,
        data_base64: img.data_base64
      }))
    };

    const res = await fetch("/api/templates/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    if (data.status === "ok") {
      showToast(data.message, "success");
      if (document.getElementById("inputNewTitle")) document.getElementById("inputNewTitle").value = "";
      if (document.getElementById("inputNewContent")) document.getElementById("inputNewContent").value = "";
      updateSpinButtonsState();
      STATE.uploadedImages = [];
      STATE.currentSpinVariants = [];
      STATE.activeSpinVariantIdx = 0;
      renderThumbs();

      const spinContainer = document.getElementById("spinResultsContainer");
      if (spinContainer) spinContainer.style.display = "none";
      const saveBtn = document.getElementById("btnSaveTemplateMain");
      if (saveBtn) saveBtn.innerHTML = "💾 Lưu mẫu & bộ ảnh vào hệ thống";

      await loadTemplates();
      setTemplateSource("saved");

      const select = document.getElementById("selectSavedTemplate");
      if (select) {
        select.value = title;
        loadTemplatePhotos(title);
      }
    } else {
      showToast(data.message || "Lỗi khi lưu mẫu", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

async function deleteTemplateConfirm(templateName) {
  if (!confirm(`Bạn có chắc chắn muốn xóa mẫu '${templateName}' và toàn bộ ảnh của mẫu này không?`)) {
    return;
  }

  try {
    const res = await fetch("/api/templates/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: templateName, delete_images: true })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message, "success");
      await loadTemplates();
      renderAllAlbumsTab();
    } else {
      showToast(data.message || "Lỗi khi xóa", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

// --- BẢNG MÀU ĐẶC TRƯNG TỪNG QUẬN (ĐỒNG BỘ & DỄ PHÂN BIỆT) ---
function getDistrictCardTheme(district) {
  const d = (district || "").toLowerCase().trim();

  // 1. Kiểm tra Quận 10 TRƯỚC để không bị nhầm với Quận 1
  if (d.includes("quận 10") || d.includes("q10") || d.includes("q.10")) {
    return {
      borderTop: "#a855f7", // Tím hoa cà sang trọng (Purple)
      border: "rgba(168, 85, 247, 0.35)",
      bgGradient: "linear-gradient(180deg, #faf5ff 0%, #ffffff 90px)",
      badgeBg: "#f3e8ff",
      badgeColor: "#7e22ce",
      badgeBorder: "#e9d5ff",
      iconColor: "#9333ea"
    };
  }
  // 2. Kiểm tra Quận 1 (loại trừ 10, 11, 12)
  if ((d.includes("quận 1") || d.includes("q1") || d.includes("q.1")) && !d.includes("10") && !d.includes("11") && !d.includes("12")) {
    return {
      borderTop: "#f59e0b", // Cam hổ phách ấm (Amber)
      border: "rgba(245, 158, 11, 0.35)",
      bgGradient: "linear-gradient(180deg, #fffbeb 0%, #ffffff 90px)",
      badgeBg: "#fef3c7",
      badgeColor: "#b45309",
      badgeBorder: "#fde68a",
      iconColor: "#d97706"
    };
  }
  if (d.includes("quận 3") || d.includes("q3") || d.includes("q.3")) {
    return {
      borderTop: "#3b82f6", // Xanh dương tươi mát (Blue)
      border: "rgba(59, 130, 246, 0.35)",
      bgGradient: "linear-gradient(180deg, #eff6ff 0%, #ffffff 90px)",
      badgeBg: "#dbeafe",
      badgeColor: "#1d4ed8",
      badgeBorder: "#bfdbfe",
      iconColor: "#2563eb"
    };
  }
  if (d.includes("bình thạnh")) {
    return {
      borderTop: "#0d9488", // Xanh mòng két (Teal)
      border: "rgba(13, 148, 136, 0.35)",
      bgGradient: "linear-gradient(180deg, #f0fdfa 0%, #ffffff 90px)",
      badgeBg: "#ccfbf1",
      badgeColor: "#0f766e",
      badgeBorder: "#99f6e4",
      iconColor: "#0d9488"
    };
  }
  if (d.includes("phú nhuận")) {
    return {
      borderTop: "#f43f5e", // Hồng san hô thanh lịch (Rose)
      border: "rgba(244, 63, 94, 0.35)",
      bgGradient: "linear-gradient(180deg, #fff1f2 0%, #ffffff 90px)",
      badgeBg: "#ffe4e6",
      badgeColor: "#be123c",
      badgeBorder: "#fecdd3",
      iconColor: "#e11d48"
    };
  }
  if (d.includes("tân bình")) {
    return {
      borderTop: "#06b6d4", // Xanh ngọc lam (Cyan)
      border: "rgba(6, 182, 212, 0.35)",
      bgGradient: "linear-gradient(180deg, #ecfeff 0%, #ffffff 90px)",
      badgeBg: "#cffafe",
      badgeColor: "#0e7490",
      badgeBorder: "#a5f3fc",
      iconColor: "#0891b2"
    };
  }
  if (d.includes("quận 4") || d.includes("q4") || d.includes("q.4")) {
    return {
      borderTop: "#6366f1", // Chàm thanh lịch (Indigo)
      border: "rgba(99, 102, 241, 0.35)",
      bgGradient: "linear-gradient(180deg, #eef2ff 0%, #ffffff 90px)",
      badgeBg: "#e0e7ff",
      badgeColor: "#4338ca",
      badgeBorder: "#c7d2fe",
      iconColor: "#4f46e5"
    };
  }
  if (d.includes("quận 7") || d.includes("q7") || d.includes("q.7")) {
    return {
      borderTop: "#10b981", // Lục bảo (Emerald)
      border: "rgba(16, 185, 129, 0.35)",
      bgGradient: "linear-gradient(180deg, #ecfdf5 0%, #ffffff 90px)",
      badgeBg: "#d1fae5",
      badgeColor: "#047857",
      badgeBorder: "#a7f3d0",
      iconColor: "#059669"
    };
  }
  if (d.includes("gò vấp")) {
    return {
      borderTop: "#ea580c", // Cam đất
      border: "rgba(234, 88, 12, 0.35)",
      bgGradient: "linear-gradient(180deg, #fff7ed 0%, #ffffff 90px)",
      badgeBg: "#ffedd5",
      badgeColor: "#c2410c",
      badgeBorder: "#fed7aa",
      iconColor: "#ea580c"
    };
  }
  if (d.includes("thủ đức")) {
    return {
      borderTop: "#84cc16", // Lục cốm
      border: "rgba(132, 204, 22, 0.35)",
      bgGradient: "linear-gradient(180deg, #f7fee7 0%, #ffffff 90px)",
      badgeBg: "#ecfccb",
      badgeColor: "#4d7c0f",
      badgeBorder: "#d9f99d",
      iconColor: "#65a30d"
    };
  }

  // Mặc định: Xám đá phiến thanh lịch
  return {
    borderTop: "#64748b",
    border: "#e2e8f0",
    bgGradient: "linear-gradient(180deg, #f8fafc 0%, #ffffff 90px)",
    badgeBg: "#f1f5f9",
    badgeColor: "#334155",
    badgeBorder: "#cbd5e1",
    iconColor: "#64748b"
  };
}

async function renderAllAlbumsTab() {
  const container = document.getElementById("albumsCardsGrid");
  if (!container) return;

  try {
    const res = await fetch("/api/templates/all-with-photos");
    const data = await res.json();
    const templates = data.templates || [];

    const templateGhostCardHtml = `
      <div class="template-ghost-card" onclick="toggleAddNewTemplateModal(true)" role="button" tabindex="0" title="Bấm để thêm mẫu bài viết & kho ảnh mới">
        <div class="ghost-card-inner">
          <div class="ghost-icon-circle">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
              <line x1="12" y1="5" x2="12" y2="19"></line>
              <line x1="5" y1="12" x2="19" y2="12"></line>
            </svg>
          </div>
          <div class="ghost-text-primary">+ Thêm Mẫu Mới</div>
          <div class="ghost-text-sub">Tạo mẫu bài viết, Spin AI & nạp ảnh theo Quận</div>
        </div>
      </div>
    `;

    if (templates.length === 0) {
      container.innerHTML = templateGhostCardHtml + `<div style="color: var(--text-muted); padding: 20px; font-size: 13px; display: flex; align-items: center;">Chưa có mẫu nào khác. Hãy bấm ô '+ Thêm Mẫu Mới' ở trên để tạo mẫu kèm ảnh.</div>`;
      return;
    }

    const templatesHtml = templates.map(t => {
      const theme = getDistrictCardTheme(t.district);
      const hasPhotos = t.photos_count > 0;
      const statusBadge = hasPhotos
        ? `<span style="background: #eef6df; color: #365314; border: 1px solid #cde2a8; font-weight: 700; font-size: 11px; padding: 2px 8px; border-radius: 9999px;">✅ Đã lưu ${t.photos_count} ảnh</span>`
        : `<span style="background: #eae6de; color: #5c574f; border: 1px solid #d6cfc2; font-weight: 600; font-size: 11px; padding: 2px 8px; border-radius: 9999px;">⚪ Chưa có ảnh</span>`;

      const photosPreview = hasPhotos
        ? t.photos.slice(0, 4).map((p, idx) => {
          const badgeIcon = p.tier === "tier1" ? "⭐" : (p.tier === "tier3" ? "🚿" : "");
          return `
            <div class="thumb-item" style="cursor: pointer; position: relative;" onclick="openEditTemplateModal('${escapeHtml(t.name)}')" title="Ảnh #${idx + 1}: ${escapeHtml(p.filename)} (${p.tier_label || ''})">
              <img src="${p.url}" alt="${escapeHtml(p.filename)}">
              ${badgeIcon ? `<span style="position: absolute; bottom: 1px; left: 1px; font-size: 9px; line-height: 1; background: rgba(0,0,0,0.6); border-radius: 3px; padding: 1px 2px;">${badgeIcon}</span>` : ''}
            </div>
          `;
        }).join("") + (t.photos_count > 4 ? `<div onclick="openEditTemplateModal('${escapeHtml(t.name)}')" class="thumb-more-badge" title="Bấm để xem thêm ảnh">+${t.photos_count - 4}</div>` : "")
        : `<div class="thumb-empty-notice" style="font-size:11.5px; color:var(--text-muted); padding: 4px 0;">Chưa có ảnh cố định</div>`;

      const spinCount = (t.spin_variants || []).length;

      return `
        <div class="card album-item-card" style="margin-bottom:0; display:flex; flex-direction:column; justify-content:space-between; background: ${theme.bgGradient}; border: 1px solid ${theme.border}; border-top: 4px solid ${theme.borderTop}; border-radius: 20px; box-shadow: 0 2px 10px rgba(23,23,23,0.04); padding: 16px; transition: transform 140ms ease, box-shadow 140ms ease;">
          <div>
            <!-- Header: Title & District -->
            <div class="album-card-header" style="display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:8px; gap: 8px;">
              <div class="album-card-title-wrap" style="font-weight:700; color:#171717; font-size:14px; flex:1; display:flex; align-items:center; gap:6px;">
                <span class="album-card-dot" style="display:inline-block; width:9px; height:9px; border-radius:50%; background:${theme.borderTop}; flex-shrink:0;"></span>
                <span class="album-card-title" style="cursor: pointer;" onclick="openEditTemplateModal('${escapeHtml(t.name)}')" title="Bấm để xem và sửa mẫu">${escapeHtml(t.name)}</span>
              </div>
              <span class="badge album-card-district" style="background: ${theme.badgeBg}; color: ${theme.badgeColor}; border: 1px solid ${theme.badgeBorder}; font-weight: 700; font-size: 11.5px; padding: 2px 10px; border-radius: 9999px; letter-spacing: 0.2px;">
                📍 ${escapeHtml(t.district || 'Chưa phân loại')}
              </span>
            </div>

            <!-- Sub info & Photo badge -->
            <div class="album-card-sub" style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
              <span class="album-card-info-text" style="font-size:11.5px; color:#64748b;">${escapeHtml(t.info || 'Mẫu bài viết')}</span>
              <div class="album-card-badge-wrap">${statusBadge}</div>
            </div>

            <!-- Content preview (Clickable to Edit) -->
            <div class="album-card-preview" onclick="openEditTemplateModal('${escapeHtml(t.name)}')" title="Bấm vào để xem đầy đủ và sửa bài viết này" style="background: rgba(255, 255, 255, 0.9); border: 1px solid #e2dcd1; border-radius: 12px; padding: 10px 12px; margin-bottom: 12px; cursor: pointer; transition: all 120ms ease; backdrop-filter: blur(4px);">
              <div class="album-card-preview-header" style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                <span style="font-size: 11px; font-weight: 600; color: #6f6a61; display: flex; align-items: center; gap: 4px;">
                  <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>
                  <span class="preview-label-full">Nội dung mẫu (Bấm xem & sửa):</span>
                  <span class="preview-label-short">Nội dung mẫu:</span>
                </span>
                ${spinCount > 0 ? `<span class="album-spin-badge" style="font-size: 10.5px; color: #171717; background: #f4ebd0; border: 1px solid #e5d2a0; padding: 1px 7px; border-radius: 999px; font-weight: 700;"><span class="spin-text-full">✨ ${spinCount} biến thể spin</span><span class="spin-text-short">✨ ${spinCount} spin</span></span>` : ''}
              </div>
              <div class="album-card-preview-text" style="font-size: 12px; color: #334155; line-height: 1.5; max-height: 48px; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;">
                ${escapeHtml(t.content ? t.content.replace(/\n+/g, ' ') : 'Chưa có nội dung mô tả')}
              </div>
            </div>

            <!-- Photos preview grid -->
            <div class="album-card-photos-sec">
              <div class="album-card-photos-title" style="font-size:11px; font-weight:700; color:#475569; text-transform:uppercase; margin-bottom:6px;">
                Bộ ảnh cố định (${t.photos_count} ảnh):
              </div>
              <div class="thumbs-grid album-card-thumbs" style="margin-top:0; margin-bottom:12px;">
                ${photosPreview}
              </div>
            </div>
          </div>

          <!-- Footer Actions: Xem & Sửa Mẫu, Chọn Đăng, Xóa -->
          <div class="album-card-footer" style="display: flex; gap: 6px; border-top: 1px solid #f1f5f9; padding-top: 12px; margin-top: 8px; flex-wrap: wrap;">
            <button class="btn btn-secondary btn-sm album-card-btn-edit" style="flex: 1; padding: 6px 10px; font-size: 12px; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 5px;" onclick="openEditTemplateModal('${escapeHtml(t.name)}')">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.828 2.828 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/></svg>
              <span class="btn-text-full">Xem & Sửa mẫu</span><span class="btn-text-short">Sửa</span>
            </button>
            <button class="btn btn-primary btn-sm album-card-btn-post" style="padding: 6px 12px; font-size: 12px; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; gap: 5px;" onclick="selectTemplateAndGoStudio('${escapeHtml(t.name)}')">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 3 20 12 6 21 6 3"/></svg>
              <span class="btn-text-full">Chọn đăng</span><span class="btn-text-short">Đăng</span>
            </button>
            <button class="btn btn-secondary btn-sm album-card-btn-del" style="padding: 6px 8px; font-size: 12px; color: #ef4444; border-color: #fee2e2; background: #fef2f2;" onclick="deleteTemplateConfirm('${escapeHtml(t.name)}')" title="Xóa mẫu này">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
            </button>
          </div>
        </div>
      `;
    }).join("");

    container.innerHTML = templateGhostCardHtml + templatesHtml;
  } catch (e) {
    container.innerHTML = `<div style="color: #ef4444; padding: 20px;">Lỗi tải danh sách kho ảnh: ${e.message}</div>`;
  }
}

function selectTemplateAndGoStudio(templateName) {
  STATE.activeSelectedTemplate = templateName;
  const select = document.getElementById("selectSavedTemplate");
  if (select) {
    select.value = templateName;
    if (typeof loadTemplatePhotos === "function") loadTemplatePhotos(templateName);
  }
  const txtActive = document.getElementById("txtActiveTemplateName");
  if (txtActive) {
    txtActive.textContent = templateName;
  }
  // Chuyển sang Tab Bảng điều khiển
  const controlTabBtn = document.querySelector(`.tab-btn[data-tab="tab-studio"]`) || document.querySelector(`.tab-btn[data-tab="tab-control"]`);
  if (controlTabBtn) controlTabBtn.click();
  showToast(`✅ Đã chọn mẫu '${templateName}' để đăng bài!`, "success");
}

function promptUploadForTemplate(templateName) {
  selectTemplateAndGoStudio(templateName);
  const fileInput = document.getElementById("templatePhotoInput");
  if (fileInput) fileInput.click();
}

// ==========================================================
// VIEW & EDIT TEMPLATE MODAL LOGIC
// ==========================================================
let EDIT_TEMPLATE_STATE = {
  templateName: "",
  spinVariants: [],
  activeSpinIdx: 0,
  photos: []
};

function setupEditModalPhotoDragDrop() {
  [1, 2, 3].forEach(tNum => {
    const tierName = `tier${tNum}`;
    const grid = document.getElementById(`editTplPhotosGrid${tNum}`);
    const box = grid ? grid.parentElement : null;
    if (box && !box.dataset.dropInit) {
      box.dataset.dropInit = "true";
      box.addEventListener("dragover", (e) => {
        e.preventDefault();
        box.style.borderColor = tNum === 1 ? "#d97706" : (tNum === 2 ? "#2563eb" : "#7c3aed");
        box.style.background = tNum === 1 ? "#fef3c7" : (tNum === 2 ? "#eff6ff" : "#f5f3ff");
      });
      box.addEventListener("dragleave", () => {
        box.style.borderColor = tNum === 1 ? "#f59e0b" : (tNum === 2 ? "#3b82f6" : "#8b5cf6");
        box.style.background = "#fff";
      });
      box.addEventListener("drop", (e) => {
        e.preventDefault();
        box.style.borderColor = tNum === 1 ? "#f59e0b" : (tNum === 2 ? "#3b82f6" : "#8b5cf6");
        box.style.background = "#fff";
        if (e.dataTransfer && e.dataTransfer.files) {
          handleEditModalPhotoUpload({ files: e.dataTransfer.files }, tierName);
        }
      });
    }
  });
}

async function openEditTemplateModal(templateName) {
  const modal = document.getElementById("modalEditTemplate");
  if (!modal) return;

  EDIT_TEMPLATE_STATE.templateName = templateName;
  EDIT_TEMPLATE_STATE.spinVariants = [];
  EDIT_TEMPLATE_STATE.activeSpinIdx = 0;
  EDIT_TEMPLATE_STATE.photos = [];

  const headerEl = document.getElementById("txtEditModalHeader");
  if (headerEl) headerEl.textContent = `Xem & Sửa: ${templateName}`;
  document.getElementById("editTplOldName").value = templateName;
  document.getElementById("editTplName").value = templateName;
  document.getElementById("editTplContent").value = "Đang tải nội dung...";

  openModal("modalEditTemplate");
  setupEditModalPhotoDragDrop();

  try {
    const res = await fetch("/api/templates/all-with-photos");
    const data = await res.json();
    const t = (data.templates || []).find(item => item.name === templateName);

    if (t) {
      document.getElementById("editTplName").value = t.name || "";
      document.getElementById("editTplDistrict").value = t.district || "Quận 1";
      document.getElementById("editTplContent").value = t.content || "";

      EDIT_TEMPLATE_STATE.spinVariants = t.spin_variants || [];
      renderEditModalSpinUI();
    }

    loadEditModalPhotos(templateName);
  } catch (err) {
    showToast(`Lỗi nạp dữ liệu mẫu: ${err.message || err}`, "error");
  }
}

function renderEditModalSpinUI() {
  const box = document.getElementById("editTplSpinBox");
  const tabs = document.getElementById("editTplSpinTabs");
  const preview = document.getElementById("editTplSpinPreview");
  const title = document.getElementById("editTplSpinTitle");
  const countEl = document.getElementById("editTplSpinCount");
  if (!box || !tabs || !preview) return;

  const variants = EDIT_TEMPLATE_STATE.spinVariants || [];
  if (variants.length === 0) {
    box.style.display = "none";
    if (countEl) countEl.textContent = "0";
    return;
  }

  box.style.display = "block";
  if (title) title.textContent = `Các biến thể Spin AI (${variants.length} biến thể):`;
  if (countEl) countEl.textContent = variants.length;

  const activeIdx = EDIT_TEMPLATE_STATE.activeSpinIdx || 0;
  const currentItem = variants[activeIdx];
  const currentText = typeof currentItem === "string" ? currentItem : (currentItem ? currentItem.text || "" : "");

  tabs.innerHTML = variants.map((v, idx) => {
    const isActive = idx === activeIdx;
    const label = typeof v === "object" && v.title ? v.title : `Biến thể ${idx + 1}`;
    return `
      <button type="button" class="spin-variant-pill ${isActive ? 'active' : ''}" onclick="selectEditModalSpinIdx(${idx})">
        ${escapeHtml(label)}
      </button>
    `;
  }).join("");

  preview.textContent = currentText;
}

function selectEditModalSpinIdx(idx) {
  EDIT_TEMPLATE_STATE.activeSpinIdx = idx;
  renderEditModalSpinUI();
}

async function triggerEditModalAiSpin() {
  const content = (document.getElementById("editTplContent")?.value || "").trim();
  const title = (document.getElementById("editTplName")?.value || "").trim();
  const district = (document.getElementById("editTplDistrict")?.value || "").trim();

  if (!content || content.length < 10) {
    showToast("Vui lòng nhập nội dung bài viết trước khi spin!", "warning");
    return;
  }

  const btn = document.getElementById("btnEditModalAiSpin");
  const origBtn = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<svg class="animate-spin" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="4.93" y1="4.93" x2="7.76" y2="7.76"/><line x1="16.24" y1="16.24" x2="19.07" y2="19.07"/><line x1="2" y1="12" x2="6" y2="12"/><line x1="18" y1="12" x2="22" y2="12"/><line x1="4.93" y1="19.07" x2="7.76" y2="16.24"/><line x1="16.24" y1="7.76" x2="19.07" y2="4.93"/></svg> Đang spin...`;
  }

  showToast("✨ Đang dùng AI tạo 10 biến thể spin mới cho mẫu này...", "info");

  try {
    const res = await fetch("/api/ai/spin", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        content: content,
        template_name: title,
        district: district,
        mode: "ai",
        count: 10
      })
    });
    const data = await res.json();
    if (data.status === "ok" && data.variants) {
      EDIT_TEMPLATE_STATE.spinVariants = data.variants.map(v => v.text || v);
      EDIT_TEMPLATE_STATE.activeSpinIdx = 0;
      renderEditModalSpinUI();
      showToast(`🎉 Đã sinh ${data.variants.length} biến thể spin mới! Bấm 'Lưu thay đổi mẫu' để cập nhật.`, "success");
    } else {
      showToast(data.message || "Lỗi spin bài viết", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origBtn;
    }
  }
}

async function loadEditModalPhotos(templateName) {
  const g1 = document.getElementById("editTplPhotosGrid1");
  const g2 = document.getElementById("editTplPhotosGrid2");
  const g3 = document.getElementById("editTplPhotosGrid3");
  const c1 = document.getElementById("editTplCountTier1");
  const c2 = document.getElementById("editTplCountTier2");
  const c3 = document.getElementById("editTplCountTier3");
  const countTotalEl = document.getElementById("editTplPhotoCount") || document.getElementById("editTplPhotosCount");

  const setGridsLoading = () => {
    const loadingHtml = `<div style="grid-column: 1/-1; color: var(--text-dim); font-size: 11px; padding: 12px; text-align: center;">Đang tải...</div>`;
    if (g1) g1.innerHTML = loadingHtml;
    if (g2) g2.innerHTML = loadingHtml;
    if (g3) g3.innerHTML = loadingHtml;
  };
  setGridsLoading();

  try {
    const res = await fetch(`/api/template/photos?name=${encodeURIComponent(templateName)}`);
    const data = await res.json();
    const photos = data.photos || [];
    EDIT_TEMPLATE_STATE.photos = photos;

    if (countTotalEl) countTotalEl.textContent = photos.length;

    const t1 = (data.tiered && data.tiered.tier1) ? data.tiered.tier1 : photos.filter(p => p.tier === "tier1");
    const t2 = (data.tiered && data.tiered.tier2) ? data.tiered.tier2 : photos.filter(p => p.tier === "tier2" || !p.tier);
    const t3 = (data.tiered && data.tiered.tier3) ? data.tiered.tier3 : photos.filter(p => p.tier === "tier3");

    if (c1) c1.textContent = t1.length;
    if (c2) c2.textContent = t2.length;
    if (c3) c3.textContent = t3.length;

    const renderTierGrid = (items, targetGrid, currentTier) => {
      if (!targetGrid) return;
      if (items.length === 0) {
        targetGrid.innerHTML = `<div style="grid-column: 1/-1; color: #94a3b8; font-size: 11px; text-align: center; padding: 12px 0;">Chưa có ảnh trong ô này</div>`;
        return;
      }
      targetGrid.innerHTML = items.map((p, idx) => `
        <div class="thumb-item" style="position: relative; width: 62px; height: 62px; border-radius: 6px; overflow: hidden; border: 1px solid #cbd5e1;" title="Ảnh #${idx + 1}: ${escapeHtml(p.filename)}">
          <img src="${p.url}" alt="${escapeHtml(p.filename)}" style="width: 100%; height: 100%; object-fit: cover;">
          <button type="button" onclick="deletePhotoFromEditModal('${escapeHtml(templateName)}', '${escapeHtml(p.filename)}')" title="Xóa ảnh này" style="position: absolute; top: 1px; right: 1px; width: 16px; height: 16px; border-radius: 50%; background: rgba(239, 68, 68, 0.9); color: #fff; border: none; font-size: 10px; cursor: pointer; display: flex; align-items: center; justify-content: center; z-index: 2;">✕</button>
          <div style="position: absolute; bottom: 0; left: 0; right: 0; background: rgba(0,0,0,0.7); display: flex; justify-content: space-around; padding: 1px 0;">
            <button type="button" onclick="movePhotoTierInEditModal('${escapeHtml(templateName)}', '${escapeHtml(p.filename)}', 'tier1')" title="Đổi sang Ô 1 (Bìa đẹp)" style="background: none; border: none; color: ${p.tier === 'tier1' ? '#f59e0b' : '#94a3b8'}; font-size: 9px; cursor: pointer; padding: 0;">⭐</button>
            <button type="button" onclick="movePhotoTierInEditModal('${escapeHtml(templateName)}', '${escapeHtml(p.filename)}', 'tier2')" title="Đổi sang Ô 2 (Chi tiết)" style="background: none; border: none; color: ${p.tier === 'tier2' ? '#3b82f6' : '#94a3b8'}; font-size: 9px; cursor: pointer; padding: 0;">📸</button>
            <button type="button" onclick="movePhotoTierInEditModal('${escapeHtml(templateName)}', '${escapeHtml(p.filename)}', 'tier3')" title="Đổi sang Ô 3 (WC/Phụ)" style="background: none; border: none; color: ${p.tier === 'tier3' ? '#a855f7' : '#94a3b8'}; font-size: 9px; cursor: pointer; padding: 0;">🚿</button>
          </div>
        </div>
      `).join("");
    };

    renderTierGrid(t1, g1, "tier1");
    renderTierGrid(t2, g2, "tier2");
    renderTierGrid(t3, g3, "tier3");
  } catch (err) {
    const errHtml = `<div style="color: #ef4444; font-size: 11px; padding: 8px;">Lỗi: ${err.message || err}</div>`;
    if (g1) g1.innerHTML = errHtml;
    if (g2) g2.innerHTML = errHtml;
    if (g3) g3.innerHTML = errHtml;
  }
}

async function movePhotoTierInEditModal(templateName, filename, targetTier) {
  try {
    const res = await fetch("/api/template/photos/move-tier", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        template_name: templateName,
        filename: filename,
        target_tier: targetTier
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message || "Đã chuyển ô ảnh thành công!", "success");
      loadEditModalPhotos(templateName);
      renderAllAlbumsTab();
    } else {
      showToast(data.message || "Lỗi chuyển ô ảnh", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

async function deletePhotoFromEditModal(templateName, filename) {
  if (!confirm(`Bạn có chắc muốn xóa ảnh '${filename}' khỏi mẫu này?`)) return;

  try {
    const res = await fetch("/api/template/photos/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        template_name: templateName,
        filename: filename
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast("Đã xóa ảnh thành công!", "success");
      loadEditModalPhotos(templateName);
      renderAllAlbumsTab();
    } else {
      showToast(data.message || "Lỗi xóa ảnh", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

async function handleEditModalPhotoUpload(inputOrEvent, tier = 'tier2') {
  const input = (inputOrEvent && inputOrEvent.target) ? inputOrEvent.target : (inputOrEvent || document.getElementById("editTplPhotoInput"));
  const files = Array.from(input?.files || []);
  if (files.length === 0) return;

  const templateName = document.getElementById("editTplOldName").value;
  if (!templateName) return;

  const tierNames = { tier1: "Ô 1 (Bìa đẹp)", tier2: "Ô 2 (Chi tiết)", tier3: "Ô 3 (WC/Phụ)" };
  const tierLabel = tierNames[tier] || tier;
  showToast(`Đang tải lên ${files.length} ảnh vào ${tierLabel} cho mẫu '${templateName}'...`, "info");

  const imagesPayload = [];
  for (const f of files) {
    try {
      const b64 = await readFileAsBase64(f);
      imagesPayload.push({
        filename: f.name,
        data_base64: b64,
        tier: tier
      });
    } catch (e) {
      console.error("Lỗi đọc file:", e);
    }
  }

  try {
    const res = await fetch("/api/template/photos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        template_name: templateName,
        images: imagesPayload,
        tier: tier
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(`Đã thêm thành công ${imagesPayload.length} ảnh vào ${tierLabel}!`, "success");
      loadEditModalPhotos(templateName);
      renderAllAlbumsTab();
    } else {
      showToast(data.message || "Lỗi nạp ảnh", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (input) input.value = "";
  }
}

async function submitSaveEditTemplate() {
  const oldName = document.getElementById("editTplOldName").value;
  const newName = (document.getElementById("editTplName")?.value || "").trim();
  const district = (document.getElementById("editTplDistrict")?.value || "Quận 1").trim();
  const content = (document.getElementById("editTplContent")?.value || "").trim();

  if (!newName) {
    showToast("Vui lòng nhập tên mẫu bài viết!", "warning");
    document.getElementById("editTplName")?.focus();
    return;
  }
  if (!content) {
    showToast("Vui lòng nhập nội dung bài viết!", "warning");
    document.getElementById("editTplContent")?.focus();
    return;
  }

  showToast(`Đang lưu thay đổi cho mẫu '${newName}'...`, "info");

  try {
    const res = await fetch("/api/templates/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        old_name: oldName,
        new_name: newName,
        district: district,
        content: content,
        spin_variants: EDIT_TEMPLATE_STATE.spinVariants
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message || "Đã cập nhật mẫu thành công!", "success");
      closeModal("modalEditTemplate");
      await loadTemplates();
      renderAllAlbumsTab();
    } else {
      showToast(data.message || "Lỗi cập nhật mẫu", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

function setupTemplatePhotoDropzone() {
  const dropzone = document.getElementById("templatePhotoDropzone");
  const fileInput = document.getElementById("templatePhotoInput");
  const select = document.getElementById("selectSavedTemplate");

  if (!dropzone || !fileInput) return;

  dropzone.addEventListener("click", () => fileInput.click());

  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "var(--primary)";
  });

  dropzone.addEventListener("dragleave", () => {
    dropzone.style.borderColor = "var(--border-color)";
  });

  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "var(--border-color)";
    if (e.dataTransfer.files) handleTemplatePhotoUpload(e.dataTransfer.files);
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files) handleTemplatePhotoUpload(fileInput.files);
  });

  if (select) {
    select.addEventListener("change", () => {
      loadTemplatePhotos(select.value);
    });
  }
}

async function handleTemplatePhotoUpload(files) {
  const select = document.getElementById("selectSavedTemplate");
  const currentTemplate = select ? select.value : "";
  if (!currentTemplate) {
    showToast("Vui lòng chọn một mẫu bài viết trước khi thêm ảnh!", "error");
    return;
  }

  showToast(`Đang tải lên ${files.length} ảnh cho mẫu '${currentTemplate}'...`, "success");

  const imagesPayload = [];
  const readPromises = Array.from(files).slice(0, 10).map(file => {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = (e) => {
        imagesPayload.push({
          filename: file.name,
          data_base64: e.target.result
        });
        resolve();
      };
      reader.readAsDataURL(file);
    });
  });

  await Promise.all(readPromises);

  try {
    const res = await fetch("/api/template/photos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        template_name: currentTemplate,
        images: imagesPayload
      })
    });
    const data = await res.json();
    showToast(`🎉 Đã lưu ${data.count} ảnh cho mẫu '${currentTemplate}'!`, "success");
    loadTemplatePhotos(currentTemplate);
    renderAllAlbumsTab();
  } catch (e) {
    showToast("Lỗi khi lưu ảnh: " + e.message, "error");
  }
}

// --- DISTRICT CHIPS & DYNAMIC SLIDER CALCULATION ---
function renderDistrictChips() {
  const container = document.getElementById("districtChips");
  if (!container) return;

  // Pre-calculate count of groups per district
  const counts = {};
  STATE.allGroups.forEach(g => {
    (g.districts || []).forEach(d => {
      counts[d] = (counts[d] || 0) + 1;
    });
  });

  const priorityDistricts = [
    "Quận 1", "Quận 3", "Bình Thạnh", "Phú Nhuận", "Quận 4", "Quận 7", "Quận 10",
    "Tân Bình", "Gò Vấp", "TP. Thủ Đức (Q2, Q9, TĐ)", "Quận 5", "Quận 8"
  ];

  container.innerHTML = priorityDistricts.map(d => {
    const isSelected = STATE.selectedDistricts.includes(d);
    const count = counts[d] || 0;
    return `
      <div class="chip ${isSelected ? "selected" : ""}" onclick="toggleDistrict('${d}')">
        <span>${d}</span>
        <span class="chip-count">${count}</span>
      </div>
    `;
  }).join("");
}

function toggleDistrict(district) {
  if (STATE.selectedDistricts.includes(district)) {
    STATE.selectedDistricts = STATE.selectedDistricts.filter(d => d !== district);
    if (STATE.queueStages) {
      STATE.queueStages = STATE.queueStages.filter(s => s.district !== district);
    }
  } else {
    STATE.selectedDistricts.push(district);
    if (STATE.isMultiTemplate) {
      if (!STATE.queueStages) STATE.queueStages = [];
      if (!STATE.queueStages.some(s => s.district === district)) {
        STATE.queueStages.push({
          district: district,
          template_name: findBestTemplateForDistrict(district),
          max_groups: 5
        });
      }
    }
  }

  try {
    localStorage.setItem("tyra_selected_districts", JSON.stringify(STATE.selectedDistricts));
  } catch (e) { }

  renderDistrictChips();
  if (typeof updateCurrentDistrictConfigDisplay === "function") {
    updateCurrentDistrictConfigDisplay();
  }
  if (STATE.isMultiTemplate) {
    renderQueueStages(false);
  }
  recalcMatchingGroups();
  selectTop10Groups(false);
  renderGroupsTable();
}

function recalcMatchingGroups() {
  const matched = [];
  const strict = [];
  const general = [];
  const team = [];

  STATE.allGroups.forEach(g => {
    const isMan = g.is_mandatory || false;
    const dists = g.districts || [];
    const isNonRental = (g.is_rental === false) || dists.includes("Không phải nhóm cho thuê phòng");
    let suitable = false;
    let reason = "";

    if (isNonRental && !isMan) {
      suitable = false;
      reason = "Không phải nhóm cho thuê phòng";
    } else if (isMan && STATE.mandatoryAlways) {
      suitable = true;
      reason = "Nhóm bắt buộc của Team (KPI)";
      team.push(g);
    } else if (dists.includes("Nhóm chung TP.HCM") && STATE.allowGeneral) {
      suitable = true;
      reason = "Nhóm chung toàn TP.HCM";
      general.push(g);
    } else {
      const matchDist = STATE.selectedDistricts.find(d => dists.includes(d));
      if (matchDist) {
        suitable = true;
        reason = `Khớp khu vực: ${matchDist}`;
        strict.push(g);
      }
    }

    if (suitable) {
      matched.push({ group: g, reason });
    }
  });

  // Sắp xếp các nhóm phù hợp theo số lượng thành viên Facebook giảm dần (Đông nhất lên đầu)
  matched.sort((a, b) => (b.group.members_count || 0) - (a.group.members_count || 0));

  STATE.matchedGroups = matched;
  const total = matched.length;
  const distStr = STATE.selectedDistricts.length > 0 ? STATE.selectedDistricts.join(", ") : "Chưa chọn quận";

  // Lọc số nhóm đang được tích chọn (không bị loại trừ)
  const activeMatched = matched.filter(m => !STATE.excludedGroupIndices.has(m.group.index));
  const activeCount = activeMatched.length;

  // Render checklist nhóm tương tác trực tiếp
  const checklistContainer = document.getElementById("districtGroupsChecklist");
  const txtSelectedCount = document.getElementById("txtGroupSelectedCount");
  const selectionBox = document.getElementById("districtGroupsSelectionBox");

  if (txtSelectedCount) {
    txtSelectedCount.textContent = `(Đã chọn ${activeCount}/${total} nhóm)`;
  }

  if (checklistContainer) {
    if (total === 0) {
      checklistContainer.innerHTML = `<div style="color: var(--text-dim); padding: 8px 0; font-size: 12px;">Chưa chọn quận hoặc không có nhóm nào phù hợp. Vui lòng bấm chọn quận ở trên.</div>`;
    } else {
      checklistContainer.innerHTML = matched.map((m, idx) => {
        const isChecked = !STATE.excludedGroupIndices.has(m.group.index);

        const tplTag = (STATE.isMultiTemplate && STATE.districtTemplateMap)
          ? (() => {
            const gDists = m.group.districts || [];
            let matchedD = STATE.selectedDistricts.find(d => gDists.includes(d));
            if (!matchedD && STATE.selectedDistricts.length > 0) matchedD = STATE.selectedDistricts[0];
            const tplName = matchedD ? STATE.districtTemplateMap[matchedD] : null;
            if (!tplName) return "";
            const shortName = tplName.split('(')[0].replace(/^📍\s*ĐỊA CHỈ:\s*/i, '').trim();
            return `<span style="font-size: 10px; color: #1d4ed8; background: #eff6ff; border: 1px solid #bfdbfe; padding: 1px 6px; border-radius: 4px;" title="Mẫu gán cho quận ${matchedD}">${escapeHtml(shortName)}</span>`;
          })()
          : "";

        const rank = m.group.rank;
        const rankTag = (rank && rank <= 10)
          ? `<span class="badge" style="background: #fffbeb; color: #92400e; border: 1px solid #fde68a; font-size: 10px; font-weight: 600;">TOP ${rank}</span>`
          : '';
        const memberTag = (m.group.members_text && m.group.members_text !== "Chưa rõ")
          ? `<span class="badge" style="background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; font-weight: 600; font-size: 10px;">${m.group.members_text}</span>`
          : '';
        const linkTag = m.group.url
          ? `<a href="${m.group.url}" target="_blank" onclick="event.stopPropagation()" style="color: #2563eb; text-decoration: none; font-size: 11px;" title="Mở nhóm Facebook">↗</a>`
          : '';

        return `
          <label style="display: flex; align-items: flex-start; gap: 8px; width: 100%; max-width: 100%; min-width: 0; box-sizing: border-box; background: ${isChecked ? '#ffffff' : '#f1f5f9'}; border: 1px solid ${isChecked ? '#bfdbfe' : '#e2e8f0'}; padding: 8px 10px; border-radius: 8px; cursor: pointer; transition: border-color 0.15s ease;">
            <input type="checkbox" value="${m.group.index}" ${isChecked ? "checked" : ""} onchange="onGroupToggleCheck(this)" style="width: 16px; height: 16px; flex-shrink: 0; margin-top: 2px; accent-color: #2563eb; cursor: pointer;">
            <div style="flex: 1; min-width: 0; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 4px 8px; font-size: 12px; font-weight: 600; color: ${isChecked ? '#0f172a' : '#64748b'};">
              <span style="display: flex; align-items: center; flex-wrap: wrap; gap: 4px 6px; min-width: 0; word-break: break-word;">
                <span>${idx + 1}. ${escapeHtml(m.group.name)}</span>
                ${rankTag}
                ${memberTag}
                ${linkTag}
              </span>
              <div style="display: flex; align-items: center; flex-wrap: wrap; gap: 4px; max-width: 100%;">
                <span style="font-size: 10.5px; color: #475569; background: #f1f5f9; border: 1px solid #e2e8f0; padding: 1px 6px; border-radius: 4px; font-weight: 500; white-space: normal;">${escapeHtml(m.reason)}</span>
                ${tplTag}
              </div>
            </div>
          </label>
        `;
      }).join("");

    }
  }

  // Update Badge and Summary
  const matchHeading = document.getElementById("matchHeading");
  const matchSubDetails = document.getElementById("matchSubDetails");

  if (total > 0) {
    matchHeading.innerHTML = `🎯 Tìm thấy <strong>${total} nhóm khả dụng</strong> cho: <strong>${distStr}</strong>`;
    const details = [];
    if (strict.length > 0) details.push(`📍 Đúng ${distStr}: <strong>${strict.length}</strong> nhóm`);
    if (general.length > 0) details.push(`🌐 Chung TP.HCM: <strong>${general.length}</strong> nhóm`);
    if (team.length > 0) details.push(`⭐ Team: <strong>${team.length}</strong> nhóm`);
    matchSubDetails.innerHTML = details.join(" · ") + ` · <strong style="color: #38bdf8;">Đã chọn đăng: ${activeCount} nhóm</strong>`;
  } else {
    matchHeading.innerHTML = `⚠️ <strong>Không có nhóm nào phù hợp!</strong> Vui lòng chọn quận ở mục 2.`;
    matchSubDetails.innerHTML = `Gợi ý: Chọn ít nhất 1 quận hoặc bật 'Kèm nhóm chung TP.HCM'`;
  }

  // Update Target Count Badge & Inputs (Bỏ thanh trượt giới hạn)
  const rangeEl = document.getElementById("rangeMaxGroups");
  const badgeActiveSelected = document.getElementById("txtActiveGroupSelectedBadge");
  const btnStart = document.getElementById("btnStartCampaign");

  if (rangeEl) {
    rangeEl.value = activeCount.toString();
  }
  if (badgeActiveSelected) {
    badgeActiveSelected.textContent = `✓ Sẽ đăng: ${activeCount} nhóm`;
  }
  if (btnStart) {
    btnStart.disabled = activeCount <= 0;
  }

  const targetCount = getCurrentDistrictTargetCount();
  const btnTop = document.getElementById("btnSelectTop10Groups");
  if (btnTop) {
    btnTop.innerHTML = `⭐ Chọn Top ${targetCount} Đông TV Nhất`;
  }
  const inputTarget = document.getElementById("inputTargetGroupsDistrict");
  if (inputTarget && document.activeElement !== inputTarget) {
    inputTarget.value = targetCount;
  }
  const txtDistConfig = document.getElementById("txtCurrentDistrictConfig");
  if (txtDistConfig) {
    txtDistConfig.textContent = getCurrentActiveDistrict();
  }
  renderDistrictTargetChips();

  // Update preview accordion list
  document.getElementById("previewCountBadge").textContent = activeCount;
  const previewList = document.getElementById("previewGroupsList");
  if (activeCount > 0) {
    previewList.innerHTML = activeMatched.map((m, idx) => `
      <div style="padding: 4px 0; border-bottom: 1px solid rgba(255,255,255,0.05); display: flex; justify-content: space-between; align-items: center;">
        <div>
          <strong>${idx + 1}.</strong> ${escapeHtml(m.group.name)}
          ${m.group.rank && m.group.rank <= 10 ? `<span class="badge" style="background: rgba(251, 191, 36, 0.2); color: #fbbf24; font-size: 10px; margin-left: 4px;">TOP ${m.group.rank}</span>` : ''}
          <span style="color: #64748b; font-size: 11px;"> ↳ ${m.reason}</span>
        </div>
        <span style="color: #f87171; font-weight: 700; font-size: 11px;">${m.group.members_text || ''}</span>
      </div>
    `).join("");
  } else {
    previewList.innerHTML = `<div style="color: var(--text-dim); padding: 6px 0;">Không có nhóm nào được chọn</div>`;
  }

  // Update filter summary text in groups tab
  const filterSummary = document.getElementById("filterSummaryText");
  if (filterSummary) {
    filterSummary.innerHTML = `Tổng: ${STATE.allGroups.length} nhóm | <span style="color: #4ade80;">Sẽ đăng: ${activeCount}</span> | <span style="color: #f87171;">Bỏ qua: ${STATE.allGroups.length - activeCount}</span>`;
  }
}

function onGroupToggleCheck(inputEl) {
  const index = parseInt(inputEl.value);
  if (inputEl.checked) {
    STATE.excludedGroupIndices.delete(index);
  } else {
    STATE.excludedGroupIndices.add(index);
  }
  recalcMatchingGroups();
}

function toggleSelectAllMatchedGroups(selectAll) {
  if (selectAll) {
    STATE.excludedGroupIndices.clear();
  } else {
    (STATE.matchedGroups || []).forEach(m => {
      STATE.excludedGroupIndices.add(m.group.index);
    });
  }
  recalcMatchingGroups();
}

// --- TỰ ĐỘNG CHỌN TOP NHÓM THEO CẤU HÌNH CỦA QUẬN (MẶC ĐỊNH 11 CHO Q1) ---
function selectTopGroupsForDistrict(customCount = null, showToastFeedback = true) {
  const targetCount = customCount !== null ? customCount : getCurrentDistrictTargetCount();
  if (!STATE.matchedGroups || STATE.matchedGroups.length === 0) {
    if (showToastFeedback) {
      showToast("Chưa có nhóm nào phù hợp. Vui lòng bấm chọn quận ở Bước 1!", "warning");
    }
    return;
  }

  // Sắp xếp các nhóm phù hợp theo số lượng thành viên giảm dần
  const sorted = [...STATE.matchedGroups].sort((a, b) => (b.group.members_count || 0) - (a.group.members_count || 0));
  const topGroups = sorted.slice(0, targetCount);
  const topIndices = new Set(topGroups.map(m => m.group.index));

  // Tích chọn Top N và bỏ chọn tất cả nhóm còn lại
  STATE.excludedGroupIndices.clear();
  sorted.forEach(m => {
    if (!topIndices.has(m.group.index)) {
      STATE.excludedGroupIndices.add(m.group.index);
    }
  });

  recalcMatchingGroups();

  if (showToastFeedback) {
    const totalMembers = topGroups.reduce((acc, cur) => acc + (cur.group.members_count || 0), 0);
    const formattedTotal = totalMembers >= 1000000
      ? `${(totalMembers / 1000000).toFixed(1)}M`
      : `${Math.round(totalMembers / 1000)}K`;
    showToast(`⭐ Đã tự động chọn Top ${topGroups.length} nhóm đông nhất (~${formattedTotal} TV) cho ${getCurrentActiveDistrict()}!`, "success");
  }
}
window.selectTopGroupsForDistrict = selectTopGroupsForDistrict;
window.selectTop10Groups = selectTopGroupsForDistrict;

function copySelectedGroupLinks() {
  if (!STATE.matchedGroups || STATE.matchedGroups.length === 0) {
    showToast("Không có nhóm nào để sao chép!", "warning");
    return;
  }
  const activeMatched = STATE.matchedGroups.filter(m => !STATE.excludedGroupIndices.has(m.group.index));
  const urls = activeMatched.map(m => m.group.url).filter(Boolean);
  if (urls.length === 0) {
    showToast("Các nhóm đã chọn không có link URL!", "warning");
    return;
  }
  navigator.clipboard.writeText(urls.join("\n")).then(() => {
    showToast(`📋 Đã sao chép link của ${urls.length} nhóm vào bộ nhớ tạm!`, "success");
  }).catch(() => {
    prompt("Danh sách link nhóm:", urls.join("\n"));
  });
}

function copyFilteredGroupUrls() {
  const searchQuery = (document.getElementById("inputSearchGroup")?.value || "").toLowerCase().trim();
  const onlyTop10 = document.getElementById("chkOnlyTop10")?.checked || false;

  let sortedGroups = [...(STATE.allGroups || [])].sort((a, b) => (b.members_count || 0) - (a.members_count || 0));
  if (onlyTop10) {
    sortedGroups = sortedGroups.slice(0, 10);
  }

  const filtered = sortedGroups.filter(g => {
    if (!searchQuery) return true;
    return g.name.toLowerCase().includes(searchQuery) || (g.districts || []).join(" ").toLowerCase().includes(searchQuery);
  });

  const urls = filtered.map(g => g.url).filter(Boolean);
  if (urls.length === 0) {
    showToast("Không có link nhóm nào đang hiển thị!", "warning");
    return;
  }

  navigator.clipboard.writeText(urls.join("\n")).then(() => {
    showToast(`📋 Đã sao chép ${urls.length} link nhóm đang lọc vào bộ nhớ tạm!`, "success");
  }).catch(() => {
    prompt("Danh sách link nhóm:", urls.join("\n"));
  });
}

// --- QUÉT LẠI SỐ THÀNH VIÊN TỪ FACEBOOK ---
async function scanAllGroupMembers() {
  const btn = document.getElementById("btnScanGroupMembers");
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:12px;height:12px;display:inline-block;margin-right:6px;"></span> Đang quét Facebook...`;
  }
  showToast("🚀 Đang khởi động trình duyệt quét thành viên từ Facebook (4 luồng song song)...", "info");
  try {
    const res = await fetch("/api/groups/scan_members", { method: "POST" });
    const data = await res.json();
    if (data.status === "ok") {
      STATE.allGroups = data.groups;
      renderGroupsTable();
      recalcMatchingGroups();
      selectTop10Groups(false);
      showToast(`✅ Đã cập nhật xong thành viên cho ${data.total} nhóm! Top 10 nhóm đông nhất đã được xếp lên đầu.`, "success");
    } else {
      showToast("Lỗi khi quét thành viên: " + (data.message || "Không xác định"), "error");
    }
  } catch (e) {
    showToast("Lỗi kết nối khi quét thành viên: " + e.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `🔥 Quét lại thành viên Facebook`;
    }
  }
}

function toggleAddGroupsBox() {
  const box = document.getElementById("boxAddGroupsToTyra");
  if (!box) return;
  box.style.display = box.style.display === "none" ? "block" : "none";
}

const ALL_DISTRICT_OPTIONS = [
  "Quận 1",
  "Quận 3",
  "Quận 10",
  "Bình Thạnh",
  "Phú Nhuận",
  "Quận 4",
  "Quận 7",
  "Tân Bình",
  "Gò Vấp",
  "TP. Thủ Đức (Q2, Q9, TĐ)",
  "Quận 5",
  "Quận 6",
  "Quận 8",
  "Quận 11",
  "Quận 12",
  "Tân Phú",
  "Bình Tân",
  "Nhà Bè",
  "Nhóm chung TP.HCM",
  "Chưa phân loại (Khác)",
  "Không phải nhóm cho thuê phòng"
];

function openSmartAddGroupModal() {
  const modal = document.getElementById("modalSmartAddGroup");
  if (!modal) return;
  modal.classList.add("open");
  modal.style.display = "flex";
  const ta = document.getElementById("taSmartGroupUrls");
  if (ta) ta.value = "";
  const statusBox = document.getElementById("boxSmartAddGroupStatus");
  if (statusBox) {
    statusBox.style.display = "none";
    statusBox.innerHTML = "";
  }
}

function closeSmartAddGroupModal() {
  const modal = document.getElementById("modalSmartAddGroup");
  if (!modal) return;
  modal.classList.remove("open");
  modal.style.display = "none";
}

async function submitSmartAddGroups() {
  const ta = document.getElementById("taSmartGroupUrls");
  const btn = document.getElementById("btnSubmitSmartAddGroups");
  const statusBox = document.getElementById("boxSmartAddGroupStatus");
  if (!ta) return;

  const rawText = ta.value.trim();
  if (!rawText) {
    showToast("Vui lòng dán ít nhất 1 link nhóm Facebook!", "warning");
    return;
  }

  const lines = rawText.split("\n")
    .map(l => l.trim())
    .filter(l => l.length > 5 && l.includes("facebook.com/groups/"));

  if (lines.length === 0) {
    showToast("Không tìm thấy link nhóm Facebook hợp lệ (cần chứa facebook.com/groups/)", "warning");
    return;
  }

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="animate-spin" style="display:inline-block; margin-right:6px;">🔄</span> Đang xử lý ${lines.length} nhóm...`;
  }

  if (statusBox) {
    statusBox.style.display = "block";
    statusBox.innerHTML = `
      <div style="color: #38bdf8; font-weight: 700; margin-bottom: 6px;">
        🚀 Đang kết nối bot để quét tên, số thành viên, phân Quận và xếp hạng Top 10 cho ${lines.length} nhóm...
      </div>
      <div style="color: #94a3b8; font-size: 11.5px;">Quá trình này sẽ mở từng nhóm, đối chiếu thành viên với Top 10 của quận và tự động cho tất cả Nick tham gia nếu nhóm đạt Top 10. Vui lòng chờ...</div>
    `;
  }

  showToast(`🚀 Đang phân tích ${lines.length} nhóm Facebook & tự động tối ưu Top 10...`, "info");

  try {
    const res = await fetch("/api/groups/smart_add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ group_urls: lines })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    if (data.status === "ok") {
      STATE.allGroups = data.groups || [];
      renderGroupsTable();
      recalcMatchingGroups();

      let logHtml = `<div style="color: #34d399; font-weight: 800; margin-bottom: 8px; font-size: 13px;">🎉 HOÀN TẤT XỬ LÝ (${(data.results || []).length} nhóm)</div>`;
      (data.results || []).forEach((r, idx) => {
        if (r.is_added) {
          logHtml += `
            <div style="margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px dashed rgba(255,255,255,0.1);">
              <span style="color: #38bdf8; font-weight: 700;">#${idx + 1}. ${escapeHtml(r.name)}</span>
              <span style="color: #fbbf24; font-weight: 700;"> (${escapeHtml(r.members_text)})</span>
              <span style="background: rgba(34, 197, 94, 0.2); color: #4ade80; padding: 1px 6px; border-radius: 4px; font-size: 11px; margin-left: 6px;">Vào Top 10 ${escapeHtml(r.district)}</span>
              <div style="color: #94a3b8; font-size: 11px; margin-top: 2px;">• ${escapeHtml(r.reason)}</div>
              ${r.joined_accounts && r.joined_accounts.length > 0 ? `<div style="color: #60a5fa; font-size: 11px;">• Các Nick đã tham gia: ${r.joined_accounts.map(escapeHtml).join(", ")}</div>` : ''}
            </div>
          `;
        } else {
          logHtml += `
            <div style="margin-bottom: 8px; padding-bottom: 8px; border-bottom: 1px dashed rgba(255,255,255,0.1);">
              <span style="color: #cbd5e1; font-weight: 600;">#${idx + 1}. ${escapeHtml(r.name)}</span>
              <span style="color: #94a3b8;"> (${escapeHtml(r.members_text)})</span>
              <span style="background: rgba(239, 68, 68, 0.2); color: #f87171; padding: 1px 6px; border-radius: 4px; font-size: 11px; margin-left: 6px;">Không vào Top 10</span>
              <div style="color: #f87171; font-size: 11px; margin-top: 2px;">• ${escapeHtml(r.reason)}</div>
            </div>
          `;
        }
      });

      if (statusBox) statusBox.innerHTML = logHtml;

      const addedCount = (data.results || []).filter(r => r.is_added).length;
      showToast(`🎉 Đã xử lý xong! Có ${addedCount}/${lines.length} nhóm đã vào Top 10 và tất cả các Nick đã tham gia thành công.`, "success");
    } else {
      if (statusBox) {
        statusBox.innerHTML = `<div style="color: #f87171; font-weight: 700;">❌ Lỗi: ${escapeHtml(data.message || 'Không xác định')}</div>`;
      }
      showToast("Lỗi khi thêm nhóm: " + (data.message || "Không xác định"), "error");
    }
  } catch (e) {
    if (statusBox) {
      statusBox.innerHTML = `<div style="color: #f87171; font-weight: 700;">❌ Lỗi kết nối: ${escapeHtml(e.message)}</div>`;
    }
    showToast("Lỗi kết nối khi xử lý nhóm: " + e.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `🚀 Bắt Đầu Xử Lý & Nạp Nhóm`;
    }
  }
}

async function submitAddGroupsToTyra() {
  const ta = document.getElementById("taNewGroupUrls");
  const btn = document.getElementById("btnSubmitAddGroups");
  if (!ta) return;
  const rawText = ta.value.trim();
  if (!rawText) {
    showToast("Vui lòng dán ít nhất 1 link nhóm Facebook!", "warning");
    return;
  }
  const lines = rawText.split("\n").map(l => l.trim()).filter(l => l.length > 5 && l.includes("facebook.com"));
  if (lines.length === 0) {
    showToast("Không tìm thấy link nhóm Facebook hợp lệ (cần chứa facebook.com/groups/)", "warning");
    return;
  }

  const autoClassify = document.getElementById("chkAutoClassifyDistrict")?.checked ?? true;
  const autoJoin = document.getElementById("chkAutoJoinGroup")?.checked ?? true;
  const autoCountMembers = document.getElementById("chkAutoCountMembers")?.checked ?? true;
  const syncTyra = document.getElementById("chkSyncToTyrahome")?.checked ?? true;
  const forceDistrict = document.getElementById("selectForceDistrict")?.value || "";

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:12px;height:12px;display:inline-block;margin-right:6px;"></span> Đang xử lý ${lines.length} nhóm...`;
  }
  showToast(`🚀 Đang tự động kiểm tra, phân Quận & tham gia cho ${lines.length} nhóm Facebook...`, "info");

  // Tự chuyển sang tab Logs để người dùng xem tiến độ chi tiết từng nhóm
  const logsTabBtn = document.querySelector(`.tab-btn[data-tab="tab-logs"]`);
  if (logsTabBtn) logsTabBtn.click();

  try {
    const res = await fetch("/api/groups/add_and_process", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        group_urls: lines,
        auto_classify: autoClassify,
        auto_join: autoJoin,
        auto_count_members: autoCountMembers,
        sync_tyrahome: syncTyra,
        force_district: forceDistrict
      })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.status === "ok") {
      STATE.allGroups = data.groups;
      renderGroupsTable();
      recalcMatchingGroups();
      renderQueueStages();
      ta.value = "";
      toggleAddGroupsBox();
      showToast(`🎉 Đã xử lý & nạp xong ${data.added_count || lines.length} nhóm! Tổng hiện tại: ${data.total} nhóm.`, "success");

      // Chuyển lại tab nhóm để người dùng thấy kết quả
      updateGroupCountBadges(data.total || STATE.allGroups.length);
      activateTab("tab-groups");
    } else {
      showToast("Lỗi khi thêm nhóm: " + (data.message || "Không xác định"), "error");
    }
  } catch (e) {
    showToast("Lỗi kết nối khi xử lý nhóm: " + e.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `🚀 Bắt Đầu Xử Lý & Nạp Nhóm`;
    }
  }
}

async function updateGroupDistrict(groupUrl, newDistrict) {
  try {
    const res = await fetch("/api/groups/update_district", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: groupUrl, district: newDistrict })
    });
    const data = await res.json();
    if (data.status === "ok") {
      STATE.allGroups = data.groups;
      renderGroupCategoryPills();
      renderGroupsTable();
      recalcMatchingGroups();
      renderQueueStages();
      showToast(`✅ Đã đổi khu vực sang: ${newDistrict}`, "success");
    }
  } catch (e) {
    showToast("Lỗi cập nhật quận: " + e.message, "error");
  }
}

async function joinSingleGroup(groupUrl, btnEl) {
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = `<span class="spinner" style="width:10px;height:10px;display:inline-block;"></span>`;
  }
  showToast("🤝 Đang mở Facebook để bấm tham gia nhóm...", "info");
  try {
    const res = await fetch("/api/groups/join_single", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: groupUrl })
    });
    const data = await res.json();
    if (data.status === "ok") {
      STATE.allGroups = data.groups;
      renderGroupsTable();
      showToast(`Trạng thái tham gia: ${data.join_status}`, "success");
    } else {
      showToast(data.message || "Không thể tham gia nhóm", "error");
    }
  } catch (e) {
    showToast("Lỗi: " + e.message, "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
    }
  }
}

// --- RENDER ALL GROUPS TABLE & MASTER NICK1 SCAN ---
let GROUPS_CATEGORY_FILTER = "all";

function _isNonRentalGroup(g) {
  const dists = g?.districts || [];
  return g?.is_rental === false || dists.includes("Không phải nhóm cho thuê phòng");
}

function setGroupCategoryFilter(cat) {
  GROUPS_CATEGORY_FILTER = cat || "all";
  renderGroupCategoryPills();
  renderGroupsTable();
}
window.setGroupCategoryFilter = setGroupCategoryFilter;

function renderGroupCategoryPills() {
  const container = document.getElementById("groupsCategoryPills");
  if (!container) return;

  const groups = STATE.allGroups || [];
  let rentalCount = 0;
  let nonRentalCount = 0;
  const distCounts = {};

  groups.forEach(g => {
    if (_isNonRentalGroup(g)) {
      nonRentalCount++;
    } else {
      rentalCount++;
      const gDists = (g.districts && g.districts.length > 0) ? g.districts : ["Chưa phân loại (Khác)"];
      gDists.forEach(d => {
        distCounts[d] = (distCounts[d] || 0) + 1;
      });
    }
  });

  const sortedDistricts = Object.keys(distCounts).sort((a, b) => distCounts[b] - distCounts[a]);

  const pills = [
    `<button type="button" class="groups-cat-pill ${GROUPS_CATEGORY_FILTER === 'all' ? 'active' : ''}" onclick="setGroupCategoryFilter('all')">Tất cả (${groups.length})</button>`,
    `<button type="button" class="groups-cat-pill ${GROUPS_CATEGORY_FILTER === 'rental' ? 'active' : ''}" onclick="setGroupCategoryFilter('rental')">Nhóm cho thuê phòng (${rentalCount})</button>`,
    ...sortedDistricts.map(d =>
      `<button type="button" class="groups-cat-pill ${GROUPS_CATEGORY_FILTER === d ? 'active' : ''}" onclick="setGroupCategoryFilter('${escapeHtml(d)}')">${escapeHtml(d)} (${distCounts[d]})</button>`
    ),
    `<button type="button" class="groups-cat-pill groups-cat-nonrental ${GROUPS_CATEGORY_FILTER === 'non_rental' ? 'active' : ''}" onclick="setGroupCategoryFilter('non_rental')">Không phải cho thuê phòng (${nonRentalCount})</button>`
  ];

  container.innerHTML = pills.join("");
}
window.renderGroupCategoryPills = renderGroupCategoryPills;

async function scanMasterNick1Groups(btnEl) {
  const btn = btnEl || document.getElementById("btnScanNick1MasterGroups");
  const origHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:13px;height:13px;display:inline-block;"></span><span>Đang quét Acc chính...</span>`;
  }
  showToast("🔍 Đang mở Facebook Acc chính (Nick 1) để quét & phân loại toàn bộ nhóm...", "info");
  try {
    const res = await fetch("/api/groups/scan-master", { method: "POST" });
    const data = await res.json();
    if (res.ok && data.status === "ok") {
      STATE.allGroups = data.groups || [];
      GROUPS_CATEGORY_FILTER = "all";
      updateGroupCountBadges(STATE.allGroups.length);
      renderGroupCategoryPills();
      recalcMatchingGroups();
      renderGroupsTable();
      showToast(data.message || `✅ Đã quét ${STATE.allGroups.length} nhóm từ Acc chính!`, "success");
    } else {
      showToast(data.message || "Không quét được nhóm từ Acc chính.", "error");
    }
  } catch (err) {
    showToast(`Lỗi quét nhóm Acc chính: ${err.message || err}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
    }
  }
}
window.scanMasterNick1Groups = scanMasterNick1Groups;

function renderGroupsTable() {
  const tbody = document.getElementById("allGroupsTableBody");
  if (!tbody) return;
  renderGroupCategoryPills();

  const searchQuery = (document.getElementById("inputSearchGroup")?.value || "").toLowerCase().trim();
  const onlyTop10 = document.getElementById("chkOnlyTop10")?.checked || false;

  let sortedGroups = [...(STATE.allGroups || [])].sort((a, b) => (b.members_count || 0) - (a.members_count || 0));

  if (onlyTop10) {
    sortedGroups = sortedGroups.slice(0, 10);
  }

  const rows = sortedGroups.filter(g => {
    const nonRental = _isNonRentalGroup(g);
    const dists = g.districts || [];
    if (GROUPS_CATEGORY_FILTER === "rental" && nonRental) return false;
    if (GROUPS_CATEGORY_FILTER === "non_rental" && !nonRental) return false;
    if (!["all", "rental", "non_rental"].includes(GROUPS_CATEGORY_FILTER)) {
      if (nonRental || !dists.includes(GROUPS_CATEGORY_FILTER)) return false;
    }
    if (!searchQuery) return true;
    return g.name.toLowerCase().includes(searchQuery) || dists.join(" ").toLowerCase().includes(searchQuery);
  }).map((g, idx) => {
    const isMan = g.is_mandatory || false;
    const dists = g.districts || [];
    const mainDist = dists.length > 0 ? dists[0] : "Chưa phân loại (Khác)";
    const isNonRental = _isNonRentalGroup(g);
    let suitable = false;
    let reason = "";

    if (isNonRental && !isMan) {
      suitable = false;
      reason = "Không phải nhóm cho thuê phòng";
    } else if (isMan && STATE.mandatoryAlways) {
      suitable = true;
      reason = "Nhóm bắt buộc của Team (KPI)";
    } else if (dists.includes("Nhóm chung TP.HCM") && STATE.allowGeneral) {
      suitable = true;
      reason = "Nhóm chung toàn TP.HCM";
    } else {
      const matchDist = STATE.selectedDistricts.find(d => dists.includes(d));
      if (matchDist) {
        suitable = true;
        reason = `Khớp khu vực: ${matchDist}`;
      } else {
        reason = `Không thuộc quận mục tiêu (${dists.join(", ") || "Khác"})`;
      }
    }

    const rank = g.rank || (idx + 1);
    const rankBadge = rank <= 3
      ? `<span class="badge" style="background: rgba(245, 158, 11, 0.25); color: #b45309; border: 1px solid rgba(245, 158, 11, 0.5); font-weight: 700;">#${rank}</span>`
      : rank <= 10
        ? `<span class="badge" style="background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; font-weight: 700;">#${rank}</span>`
        : `<span style="color: var(--text-dim); font-size: 12px;">#${rank}</span>`;

    const memberBadge = (g.members_text && g.members_text !== "Chưa rõ")
      ? `<span class="badge" style="background: #f1f5f9; color: #334155; border: 1px solid #e2e8f0; font-weight: 600;">${g.members_text}</span>`
      : `<span style="color: var(--text-dim); font-size: 11px;">Chưa rõ</span>`;

    const linkHtml = g.url
      ? `<a href="${g.url}" target="_blank" style="color: #2563eb; text-decoration: none; margin-left: 6px;" title="Mở nhóm Facebook">↗</a>`
      : '';

    // Trạng thái tham gia Facebook
    const joinStatus = g.join_status || "Đã là thành viên";
    let joinHtml = "";
    if (joinStatus === "Đã là thành viên") {
      joinHtml = `<span class="badge" style="background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; font-weight: 700; font-size: 11px;">Đã vào</span>`;
    } else if (joinStatus.includes("Chờ") || joinStatus.includes("yêu cầu")) {
      joinHtml = `<span class="badge" style="background: #fffbeb; color: #b45309; border: 1px solid #fde68a; font-weight: 700; font-size: 11px;">Chờ duyệt</span>`;
    } else {
      joinHtml = `<button class="btn" onclick="joinSingleGroup('${escapeHtml(g.url)}', this)" style="padding: 2px 8px; font-size: 11px; font-weight: 600; background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 4px; cursor: pointer;">Tham gia</button>`;
    }

    // Dropdown chọn Quận / Nhóm không phải cho thuê phòng
    const selectBg = isNonRental ? "#fff7ed" : "#ffffff";
    const selectColor = isNonRental ? "#c2410c" : "#0f172a";
    const selectBorder = isNonRental ? "#fdba74" : "#cbd5e1";
    const extraDistsHtml = (!isNonRental && dists.length > 1)
      ? `<div style="display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px;">${dists.slice(1).map(ed => `<span class="badge" style="background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; font-size: 10px; padding: 1px 6px;">+ ${escapeHtml(ed)}</span>`).join("")}</div>`
      : "";
    const districtSelectHtml = `
      <select class="form-control" onchange="updateGroupDistrict('${escapeHtml(g.url)}', this.value)" style="font-size: 11.5px; padding: 4px 7px; background: ${selectBg}; color: ${selectColor}; border: 1px solid ${selectBorder}; border-radius: 6px; cursor: pointer; max-width: 175px; font-weight: 600;">
        ${ALL_DISTRICT_OPTIONS.map(d => `<option value="${d}" ${mainDist === d ? 'selected' : ''}>${d}</option>`).join("")}
      </select>
      ${extraDistsHtml}
    `;

    const postStateBadge = isNonRental
      ? `<span class="badge" style="background:#fff7ed; color:#c2410c; border:1px solid #fdba74;">Ngoài cho thuê</span>`
      : (suitable
        ? `<span class="badge" style="background:#ecfdf5; color:#047857; border:1px solid #a7f3d0;">Sẽ đăng</span>`
        : `<span class="badge" style="background:#fef2f2; color:#b91c1c; border:1px solid #fecaca;">Bỏ qua</span>`);

    return `
      <tr>
        <td style="text-align: center;">${rankBadge}</td>
        <td><strong>${escapeHtml(g.name)}</strong>${linkHtml}</td>
        <td>${memberBadge}</td>
        <td>${districtSelectHtml}</td>
        <td>${joinHtml}</td>
        <td>${isMan ? `<span class="badge" style="background:#f5f3ff; color:#6d28d9; border:1px solid #ddd6fe;">Có</span>` : `<span style="color:var(--text-dim);">Không</span>`}</td>
        <td>${postStateBadge}</td>
        <td style="color: var(--text-muted); font-size: 12px;">${escapeHtml(reason)}</td>
      </tr>
    `;
  }).join("");

  tbody.innerHTML = rows || `<tr><td colspan="8" style="text-align: center; color: var(--text-dim); padding: 24px;">Không có nhóm nào thuộc mục này</td></tr>`;
}

// --- SWITCHERS & CONTROLS ---
function setTemplateSource(src) {
  STATE.templateSource = src;
  const btnSaved = document.getElementById("btnSrcSaved");
  const btnNew = document.getElementById("btnSrcNew");
  const boxSaved = document.getElementById("sourceSavedBox");
  const boxNew = document.getElementById("sourceNewBox");
  if (btnSaved) btnSaved.className = `switch-opt ${src === "saved" ? "active" : ""}`;
  if (btnNew) btnNew.className = `switch-opt ${src === "new" ? "active" : ""}`;
  if (boxSaved) boxSaved.style.display = src === "saved" ? "block" : "none";
  if (boxNew) boxNew.style.display = src === "new" ? "block" : "none";
  if (src === "new" && typeof updateSpinButtonsState === "function") {
    updateSpinButtonsState();
  }
}

function setSpinMode(mode) {
  STATE.spinMode = mode;
  const optAi = document.getElementById("spinAiOpt");
  const optFast = document.getElementById("spinFastOpt");
  if (optAi) optAi.className = `switch-opt ${mode === "ai" ? "active" : ""}`;
  if (optFast) optFast.className = `switch-opt ${mode === "fast" ? "active" : ""}`;

  const content = (document.getElementById("inputNewContent")?.value || "").trim();
  if (content.length >= 10) {
    triggerAiSpinPreview(mode);
  } else {
    if (mode === "ai") {
      showToast("✨ Đã chọn chế độ: Spin bằng AI (Văn phong tự nhiên, đổi mới từ ngữ cho từng nhóm)", "info");
    } else {
      showToast("⚡ Đã chọn chế độ: Spin nhanh (Tốc độ cao)", "info");
    }
  }
}

function setTimeMode(mode) {
  STATE.timeMode = mode;
  const optNow = document.getElementById("timeNowOpt");
  const optSched = document.getElementById("timeScheduleOpt");
  const box = document.getElementById("scheduleTimeBox");
  const btnStart = document.getElementById("btnStartCampaign");

  if (optNow) optNow.className = `switch-opt ${mode === "now" ? "active" : ""}`;
  if (optSched) optSched.className = `switch-opt ${mode === "schedule" ? "active" : ""}`;
  if (box) box.style.display = mode === "schedule" ? "block" : "none";

  if (btnStart) {
    if (mode === "schedule") {
      btnStart.innerHTML = `⏰ KÍCH HOẠT LỊCH HẸN (${(STATE.scheduleTimes || []).length} Khung Giờ)`;
    } else {
      btnStart.innerHTML = `🚀 BẮT ĐẦU CHIẾN DỊCH`;
    }
  }

  if (mode === "schedule") {
    renderScheduleSlots();
  }
}

// --- QUẢN LÝ NHIỀU KHUNG GIỜ HẸN ĐĂNG BÀI ---
function renderScheduleSlots() {
  const container = document.getElementById("scheduleSlotsContainer");
  const badge = document.getElementById("badgeScheduleCount");
  const preview = document.getElementById("txtNextRunPreview");
  const chkRepeat = document.getElementById("chkScheduleRepeat");
  const btnStart = document.getElementById("btnStartCampaign");

  if (!STATE.scheduleTimes) STATE.scheduleTimes = ["09:00", "11:45", "15:00", "19:30"];
  // Sắp xếp các khung giờ tăng dần
  STATE.scheduleTimes.sort((a, b) => a.localeCompare(b));

  if (badge) {
    badge.textContent = `${STATE.scheduleTimes.length} Khung Giờ`;
  }

  if (chkRepeat) {
    chkRepeat.checked = STATE.scheduleRepeat !== false;
  }

  if (btnStart && STATE.timeMode === "schedule") {
    btnStart.innerHTML = `⏰ KÍCH HOẠT LỊCH HẸN (${STATE.scheduleTimes.length} Khung Giờ)`;
  }

  if (container) {
    if (STATE.scheduleTimes.length === 0) {
      container.innerHTML = `<span style="font-size: 12px; color: #f87171; padding: 4px;">⚠️ Chưa có khung giờ nào! Vui lòng bấm chọn hoặc thêm giờ bên dưới.</span>`;
    } else {
      container.innerHTML = STATE.scheduleTimes.map(t => `
        <span class="badge" style="background: rgba(30, 58, 138, 0.7); border: 1px solid rgba(56, 189, 248, 0.4); color: #93c5fd; font-size: 12px; font-weight: 700; padding: 4px 8px; border-radius: 6px; display: inline-flex; align-items: center; gap: 6px;">
          ⏰ ${t}
          <button type="button" onclick="removeScheduleTime('${t}')" style="background: none; border: none; color: #f87171; font-weight: bold; cursor: pointer; padding: 0 2px; font-size: 14px; line-height: 1;" title="Xóa khung giờ này">×</button>
        </span>
      `).join("");
    }
  }

  // Tính toán khung giờ chạy tiếp theo
  if (preview) {
    if (STATE.scheduleTimes.length === 0) {
      preview.innerHTML = `⚠️ Hãy thêm ít nhất 1 khung giờ hẹn`;
      preview.style.color = "#f87171";
    } else {
      const now = new Date();
      const currentH = now.getHours();
      const currentM = now.getMinutes();
      const currentTotalMin = currentH * 60 + currentM;

      let nextTime = null;
      let isTomorrow = false;
      let minDiff = Infinity;

      for (const t of STATE.scheduleTimes) {
        const [th, tm] = t.split(":").map(Number);
        const slotTotalMin = th * 60 + tm;
        let diff = slotTotalMin - currentTotalMin;
        if (diff > 0 && diff < minDiff) {
          minDiff = diff;
          nextTime = t;
          isTomorrow = false;
        }
      }

      if (!nextTime) {
        // Tất cả khung giờ hôm nay đã qua, lấy khung sớm nhất ngày mai
        nextTime = STATE.scheduleTimes[0];
        isTomorrow = true;
        const [th, tm] = nextTime.split(":").map(Number);
        const slotTotalMin = th * 60 + tm;
        minDiff = (24 * 60 - currentTotalMin) + slotTotalMin;
      }

      const hoursLeft = Math.floor(minDiff / 60);
      const minsLeft = minDiff % 60;
      const timeLeftStr = hoursLeft > 0 ? `${hoursLeft} giờ ${minsLeft} phút` : `${minsLeft} phút`;
      const dayStr = isTomorrow ? "ngày mai" : "hôm nay";

      preview.innerHTML = `🕒 Khung giờ chạy tiếp theo gần nhất: <strong>${nextTime} (${dayStr})</strong> — còn khoảng <strong>${timeLeftStr}</strong> nữa.`;
      preview.style.color = "#34d399";
    }
  }

  try {
    localStorage.setItem("tyra_schedule_times", JSON.stringify(STATE.scheduleTimes));
  } catch (e) { }
}

function toggleSchedulePreset(timeStr) {
  if (!STATE.scheduleTimes) STATE.scheduleTimes = [];
  if (STATE.scheduleTimes.includes(timeStr)) {
    if (STATE.scheduleTimes.length > 1) {
      STATE.scheduleTimes = STATE.scheduleTimes.filter(t => t !== timeStr);
      showToast(`Đã bỏ khung giờ ${timeStr}`, "info");
    } else {
      showToast("Cần giữ lại ít nhất 1 khung giờ!", "error");
    }
  } else {
    STATE.scheduleTimes.push(timeStr);
    showToast(`Đã thêm khung giờ vàng: ${timeStr}`, "success");
  }
  renderScheduleSlots();
}

function addCustomScheduleTime() {
  const input = document.getElementById("inputCustomTime");
  if (!input || !input.value) return;
  const timeVal = input.value.trim();
  if (!timeVal.match(/^\d{1,2}:\d{2}$/)) {
    showToast("Vui lòng nhập định dạng giờ hợp lệ (VD: 12:00)", "error");
    return;
  }
  if (!STATE.scheduleTimes) STATE.scheduleTimes = [];
  if (STATE.scheduleTimes.includes(timeVal)) {
    showToast(`Khung giờ ${timeVal} đã có trong danh sách!`, "info");
    return;
  }
  STATE.scheduleTimes.push(timeVal);
  showToast(`Đã thêm khung giờ hẹn: ${timeVal}`, "success");
  renderScheduleSlots();
}

function removeScheduleTime(timeStr) {
  if (!STATE.scheduleTimes) return;
  if (STATE.scheduleTimes.length <= 1) {
    showToast("Cần giữ lại ít nhất 1 khung giờ hẹn!", "error");
    return;
  }
  STATE.scheduleTimes = STATE.scheduleTimes.filter(t => t !== timeStr);
  renderScheduleSlots();
  showToast(`Đã xóa khung giờ ${timeStr}`, "info");
}

function toggleScheduleRepeat(checked) {
  STATE.scheduleRepeat = checked;
  try {
    localStorage.setItem("tyra_schedule_repeat", checked ? "1" : "0");
  } catch (e) { }
}

// --- CHẾ ĐỘ LỘ TRÌNH THEO QUẬN (ĐĂNG XONG QUẬN NÀY QUA QUẬN KHÁC) ---
function setMultiTemplateMode(isMulti) {
  STATE.isMultiTemplate = isMulti;
  const btnSingle = document.getElementById("btnModeSingleTpl");
  const btnMulti = document.getElementById("btnModeMultiTpl");
  const badge = document.getElementById("txtTplModeBadge");
  const singleWrap = document.getElementById("singleTemplateWrapper");
  const multiWrap = document.getElementById("multiTemplateWrapper");

  if (btnSingle) {
    btnSingle.classList.toggle("active", !isMulti);
  }
  if (btnMulti) {
    btnMulti.classList.toggle("active", isMulti);
  }
  if (badge) {
    badge.textContent = isMulti ? "🌟 Lộ Trình Tuần Tự" : "📄 1 Mẫu Chung";
    badge.style.color = isMulti ? "#34d399" : "#38bdf8";
    badge.style.background = isMulti ? "rgba(52, 211, 153, 0.15)" : "rgba(56, 189, 248, 0.15)";
  }
  if (singleWrap) singleWrap.style.display = isMulti ? "none" : "block";
  if (multiWrap) multiWrap.style.display = isMulti ? "block" : "none";

  if (isMulti) {
    renderQueueStages();
  }
  recalcMatchingGroups();
}

// --- CHẾ ĐỘ PHÂN BỔ BÀI ĐĂNG (XEN KẼ VÒNG TRÒN vs TUẦN TỰ) ---
function setRouteMode(mode) {
  STATE.routeMode = mode;
  const btnRR = document.getElementById("btnRouteRoundRobin");
  const btnSeq = document.getElementById("btnRouteSequential");
  const badge = document.getElementById("txtRouteModeBadge");
  const desc = document.getElementById("txtRouteModeDesc");

  if (btnRR) btnRR.classList.toggle("active", mode === "round_robin");
  if (btnSeq) btnSeq.classList.toggle("active", mode === "sequential");

  if (badge) {
    if (mode === "round_robin") {
      badge.textContent = "🔄 Xen kẽ vòng tròn";
      badge.style.color = "#34d399";
      badge.style.background = "rgba(16, 185, 129, 0.2)";
    } else {
      badge.textContent = "➡️ Tuần tự từng quận";
      badge.style.color = "#38bdf8";
      badge.style.background = "rgba(56, 189, 248, 0.2)";
    }
  }

  if (desc) {
    if (mode === "round_robin") {
      desc.innerHTML = `💡 <strong>Xen kẽ vòng tròn:</strong> Bot đăng 1 bài Q1, rồi 1 bài Q3, rồi 1 bài Q10... Ảnh phòng và nội dung đổi liên tục sau mỗi bài, chống spam Facebook tối đa!`;
    } else {
      desc.innerHTML = `💡 <strong>Tuần tự từng quận:</strong> Bot đăng hết toàn bộ bài của Quận 1, sau đó mới đổi mẫu sang Quận 3, rồi Quận 10.`;
    }
  }

  try {
    localStorage.setItem("tyra_route_mode", mode);
  } catch (e) { }
}

const DISTRICT_MATCH_PATTERNS = {
  "Quận 1": [/quận 1/i, /\bq1\b/i, /quan 1/i, /tân định/i, /cống quỳnh/i, /trần đình xu/i, /đa kao/i, /bến thành/i, /bến nghé/i, /hoàng sa/i],
  "Quận 3": [/quận 3/i, /\bq3\b/i, /quan 3/i, /trần quang diệu/i, /lê văn sỹ/i],
  "Bình Thạnh": [/bình thạnh/i, /binh thanh/i, /hàng xanh/i, /bạch đằng/i],
  "Phú Nhuận": [/phú nhuận/i, /phu nhuan/i, /phan xích long/i],
  "Quận 4": [/quận 4/i, /\bq4\b/i, /quan 4/i],
  "Quận 7": [/quận 7/i, /\bq7\b/i, /quan 7/i, /phú mỹ hưng/i, /him lam/i],
  "Quận 10": [/quận 10/i, /\bq10\b/i, /quan 10/i],
  "Tân Bình": [/tân bình/i, /tan binh/i, /cộng hòa/i, /sân bay/i],
  "Gò Vấp": [/gò vấp/i, /go vap/i, /quang trung/i],
  "TP. Thủ Đức (Q2, Q9, TĐ)": [/thủ đức/i, /thu duc/i, /\bq2\b/i, /quận 2\b/i, /thảo điền/i, /\bq9\b/i, /quận 9/i]
};

function findBestTemplateForDistrict(district) {
  if (!STATE.templates || STATE.templates.length === 0) return "";
  const patterns = DISTRICT_MATCH_PATTERNS[district] || [new RegExp(district, "i")];

  for (const t of STATE.templates) {
    const name = typeof t === "string" ? t : (t.name || "");
    for (const pat of patterns) {
      if (pat.test(name)) {
        return name;
      }
    }
  }
  // Mặc định trả về mẫu đầu tiên
  const first = STATE.templates[0];
  return typeof first === "string" ? first : (first.name || "");
}

function renderMultiTemplateMapping() {
  if (STATE.isMultiTemplate) {
    renderQueueStages(false);
  }
}

function renderQueueStages(syncSelectedDistricts = true) {
  const container = document.getElementById("queueStagesContainer");
  const badge = document.getElementById("multiTemplateBadge");
  const totalStagesText = document.getElementById("queueTotalStagesText");
  const totalPostsText = document.getElementById("queueTotalPostsText");
  if (!container) return;

  const allKnownDistricts = (STATE.districts && STATE.districts.length > 0)
    ? STATE.districts
    : ["Quận 1", "Quận 3", "Bình Thạnh", "Phú Nhuận", "Quận 4", "Quận 7", "Quận 10", "Tân Bình", "Gò Vấp", "TP. Thủ Đức (Q2, Q9, TĐ)"];

  // Khôi phục hoặc khởi tạo queueStages nếu chưa có
  if (!STATE.queueStages || STATE.queueStages.length === 0) {
    try {
      const saved = localStorage.getItem("tyra_queue_stages");
      if (saved) STATE.queueStages = JSON.parse(saved);
    } catch (e) { }
  }

  if (!STATE.queueStages || STATE.queueStages.length === 0) {
    const initDists = (STATE.selectedDistricts && STATE.selectedDistricts.length > 0)
      ? STATE.selectedDistricts
      : ["Quận 1", "Quận 3"];
    STATE.queueStages = initDists.map(d => ({
      district: d,
      template_name: findBestTemplateForDistrict(d),
      max_groups: 5
    }));
  }

  // Đảm bảo từng stage có template_name
  STATE.queueStages.forEach(s => {
    if (!s.template_name) {
      s.template_name = findBestTemplateForDistrict(s.district);
    }
    if (!s.max_groups || s.max_groups < 1) {
      s.max_groups = 5;
    }
  });

  const totalStages = STATE.queueStages.length;
  const totalPosts = STATE.queueStages.reduce((sum, s) => sum + (parseInt(s.max_groups) || 0), 0);

  if (badge) {
    badge.textContent = `${totalStages} Chặng Lộ Trình`;
  }
  if (totalStagesText) {
    totalStagesText.textContent = `${totalStages} quận / chặng`;
  }
  if (totalPostsText) {
    totalPostsText.textContent = `${totalPosts} bài viết`;
  }

  // Lưu lại vào localStorage
  try {
    localStorage.setItem("tyra_queue_stages", JSON.stringify(STATE.queueStages));
  } catch (e) { }

  container.innerHTML = STATE.queueStages.map((stage, idx) => {
    const groupCount = (STATE.allGroups || []).filter(g => (g.districts || []).includes(stage.district)).length;
    const photoCount = STATE.templatePhotoCounts[stage.template_name] || 0;
    const photoBadge = photoCount > 0
      ? `<span class="badge" style="background:#064e3b; color:#6ee7b7; font-size:11px; font-weight:700;">✅ ${photoCount} ảnh</span>`
      : `<span class="badge" style="background:#451a03; color:#fde68a; font-size:11px; font-weight:700;">⚠️ 0 ảnh</span>`;

    const districtOptions = allKnownDistricts.map(d => {
      const isSel = d === stage.district ? "selected" : "";
      return `<option value="${escapeHtml(d)}" ${isSel}>${escapeHtml(d)}</option>`;
    }).join("");


    const templateOptions = STATE.templates.map(t => {
      const name = typeof t === "string" ? t : (t.name || "");
      const info = (typeof t === "object" && t.info) ? ` (${t.info})` : "";
      const isSel = name === stage.template_name ? "selected" : "";
      return `<option value="${escapeHtml(name)}" ${isSel}>${escapeHtml(name + info)}</option>`;
    }).join("");


    const isFirst = idx === 0;
    const isLast = idx === STATE.queueStages.length - 1;
    const isOnly = STATE.queueStages.length === 1;

    return `
      <div class="queue-stage-card" style="background: rgba(30, 41, 59, 0.7); border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 10px; padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; box-shadow: 0 2px 8px rgba(0,0,0,0.2);">
        <!-- Card Header: Title & Controls -->
        <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid rgba(255, 255, 255, 0.08); padding-bottom: 8px;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <span class="badge" style="background: #2563eb; color: #fff; font-weight: 800; font-size: 12px; padding: 3px 8px; border-radius: 6px;">
              🚩 CHẶNG ${idx + 1}
            </span>
            <span style="font-size: 13px; font-weight: 700; color: #e2e8f0;">
              Đăng ${escapeHtml(stage.district)}
            </span>
            <span style="font-size: 11px; color: var(--text-muted);">
              (${groupCount} nhóm có sẵn)
            </span>
          </div>
          <div style="display: flex; align-items: center; gap: 4px;">
            <button type="button" class="btn btn-secondary" onclick="moveQueueStage(${idx}, -1)" ${isFirst ? "disabled" : ""} style="padding: 2px 6px; font-size: 12px; opacity: ${isFirst ? 0.35 : 1};" title="Đẩy lên trước">⬆️</button>
            <button type="button" class="btn btn-secondary" onclick="moveQueueStage(${idx}, 1)" ${isLast ? "disabled" : ""} style="padding: 2px 6px; font-size: 12px; opacity: ${isLast ? 0.35 : 1};" title="Đẩy xuống sau">⬇️</button>
            <button type="button" class="btn btn-secondary" onclick="removeQueueStage(${idx})" ${isOnly ? "disabled" : ""} style="padding: 2px 6px; font-size: 12px; color: #f87171; opacity: ${isOnly ? 0.35 : 1}; margin-left: 4px;" title="Xóa chặng này">🗑️</button>
          </div>
        </div>

        <!-- Card Row 1: District & Target Post Count -->
        <div style="display: grid; grid-template-columns: 1fr 140px; gap: 10px; align-items: center;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <label style="font-size: 12px; color: #94a3b8; margin: 0; white-space: nowrap; font-weight: 600;">Khu vực:</label>
            <select class="form-control" style="font-size: 12px; padding: 6px 8px; font-weight: 600; color: #38bdf8;" onchange="onStageDistrictChange(${idx}, this.value)">
              ${districtOptions}
            </select>
          </div>
          <div style="display: flex; align-items: center; gap: 6px; justify-content: flex-end;">
            <label style="font-size: 12px; color: #94a3b8; margin: 0; white-space: nowrap;">Số bài:</label>
            <input type="number" min="1" max="50" value="${stage.max_groups}" onchange="onStageMaxChange(${idx}, this.value)" style="width: 52px; font-size: 12px; text-align: center; padding: 4px; background: rgba(15, 23, 42, 0.8); border: 1px solid rgba(56, 189, 248, 0.4); color: #fff; border-radius: 4px; font-weight: 700;">
            <button type="button" class="btn btn-secondary" onclick="setStageMaxToAll(${idx})" style="padding: 3px 6px; font-size: 10px; white-space: nowrap; color: #38bdf8;" title="Đặt đăng tất cả nhóm của quận này">Tất cả</button>
          </div>
        </div>

        <!-- Card Row 2: Template Selection & Photo Management -->
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
          <label style="font-size: 12px; color: #94a3b8; margin: 0; white-space: nowrap; font-weight: 600;">Mẫu bài:</label>
          <select class="form-control" style="font-size: 12px; padding: 5px 8px; flex: 1; min-width: 180px;" onchange="onStageTemplateChange(${idx}, this.value)">
            ${templateOptions}
          </select>
          <div style="display: flex; align-items: center; gap: 6px;">
            ${photoBadge}
            <button type="button" class="btn btn-secondary" onclick="openMultiPhotoBox('${escapeHtml(stage.template_name)}')" style="padding: 3px 8px; font-size: 11px; color: #38bdf8; white-space: nowrap;" title="Xem hoặc thêm ảnh căn phòng cho mẫu này">
              🖼️ Đổi ảnh
            </button>
          </div>
        </div>
      </div>
    `;
  }).join("");

  // Đồng bộ selectedDistricts và districtTemplateMap để các module khác khớp (chỉ khi đang ở chế độ Đa Mẫu)
  if (syncSelectedDistricts && STATE.isMultiTemplate) {
    STATE.selectedDistricts = Array.from(new Set(STATE.queueStages.map(s => s.district)));
    renderDistrictChips();
    recalcMatchingGroups();
    selectTop10Groups(false);
  }
  STATE.districtTemplateMap = {};
  if (STATE.queueStages) {
    STATE.queueStages.forEach(s => {
      if (s.template_name) STATE.districtTemplateMap[s.district] = s.template_name;
    });
  }
}

function addQueueStage() {
  const allKnownDistricts = (STATE.districts && STATE.districts.length > 0)
    ? STATE.districts
    : ["Quận 1", "Quận 3", "Bình Thạnh", "Phú Nhuận", "Quận 4", "Quận 7", "Quận 10", "Tân Bình", "Gò Vấp", "TP. Thủ Đức (Q2, Q9, TĐ)"];

  const currentDists = (STATE.queueStages || []).map(s => s.district);
  let nextDist = allKnownDistricts.find(d => !currentDists.includes(d));
  if (!nextDist) {
    nextDist = allKnownDistricts[0];
  }
  const bestTpl = findBestTemplateForDistrict(nextDist);
  if (!STATE.queueStages) STATE.queueStages = [];
  STATE.queueStages.push({
    district: nextDist,
    template_name: bestTpl,
    max_groups: 5
  });
  renderQueueStages();
  showToast(`Đã thêm chặng mới: ${nextDist}`, "success");
}

function removeQueueStage(idx) {
  if (!STATE.queueStages || STATE.queueStages.length <= 1) {
    showToast("Lộ trình cần ít nhất 1 chặng quận!", "error");
    return;
  }
  const removed = STATE.queueStages.splice(idx, 1);
  renderQueueStages();
  showToast(`Đã xóa chặng ${removed[0] ? removed[0].district : ""}`, "info");
}

function moveQueueStage(idx, direction) {
  if (!STATE.queueStages) return;
  const targetIdx = idx + direction;
  if (targetIdx < 0 || targetIdx >= STATE.queueStages.length) return;
  const temp = STATE.queueStages[idx];
  STATE.queueStages[idx] = STATE.queueStages[targetIdx];
  STATE.queueStages[targetIdx] = temp;
  renderQueueStages();
}

function onStageDistrictChange(idx, newDist) {
  if (!STATE.queueStages || !STATE.queueStages[idx]) return;
  STATE.queueStages[idx].district = newDist;
  STATE.queueStages[idx].template_name = findBestTemplateForDistrict(newDist);
  renderQueueStages();
}

function onStageTemplateChange(idx, newTpl) {
  if (!STATE.queueStages || !STATE.queueStages[idx]) return;
  STATE.queueStages[idx].template_name = newTpl;
  renderQueueStages();
}

function onStageMaxChange(idx, newMax) {
  if (!STATE.queueStages || !STATE.queueStages[idx]) return;
  STATE.queueStages[idx].max_groups = Math.max(1, parseInt(newMax) || 1);
  renderQueueStages();
}

function setStageMaxToAll(idx) {
  if (!STATE.queueStages || !STATE.queueStages[idx]) return;
  const dist = STATE.queueStages[idx].district;
  const count = (STATE.allGroups || []).filter(g => (g.districts || []).includes(dist)).length;
  if (count > 0) {
    STATE.queueStages[idx].max_groups = count;
    renderQueueStages();
    showToast(`Đã đặt Chặng ${idx + 1} (${dist}): ${count} nhóm (tất cả)`, "success");
  } else {
    showToast(`Quận ${dist} hiện chưa có nhóm nào trong danh sách`, "info");
  }
}

async function openMultiPhotoBox(templateName) {
  if (!templateName) return;
  STATE.activeMultiPhotoTemplate = templateName;
  const box = document.getElementById("multiActivePhotoBox");
  const txtName = document.getElementById("multiTxtAlbumName");
  const grid = document.getElementById("multiThumbsGrid");

  if (txtName) txtName.textContent = `[${templateName}]`;
  if (box) box.style.display = "block";

  try {
    const res = await fetch(`/api/template/photos?name=${encodeURIComponent(templateName)}`);
    const data = await res.json();
    const photos = data.photos || [];

    STATE.templatePhotoCounts[templateName] = photos.length;
    renderMultiTemplateMapping();

    if (!grid) return;
    if (photos.length === 0) {
      grid.innerHTML = `<div style="font-size: 12px; color: var(--text-dim); padding: 8px 0;">Chưa có ảnh nào cho mẫu này. Kéo thả hoặc bấm vào khung trên để tải ảnh lên máy Mac!</div>`;
    } else {
      grid.innerHTML = photos.map((p, idx) => `
        <div class="thumb-item" title="${escapeHtml(p.filename)} (Ảnh #${idx + 1})">
          <img src="${p.url}" alt="${escapeHtml(p.filename)}">
          <span style="position:absolute; bottom:2px; left:2px; background:rgba(0,0,0,0.7); color:#fff; font-size:10px; padding:1px 4px; border-radius:3px;">#${idx + 1}</span>
          <button onclick="deleteMultiTemplatePhoto('${escapeHtml(templateName)}', '${escapeHtml(p.filename)}')" style="position:absolute; top:2px; right:2px; background:rgba(239,68,68,0.85); color:#fff; border:none; border-radius:50%; width:18px; height:18px; cursor:pointer; font-size:11px; display:flex; align-items:center; justify-content:center;" title="Xóa ảnh này">×</button>
        </div>
      `).join("");
    }
  } catch (e) {
    console.error("Failed to load multi template photos", e);
  }
}

function closeMultiPhotoBox() {
  const box = document.getElementById("multiActivePhotoBox");
  if (box) box.style.display = "none";
}

async function deleteMultiTemplatePhoto(templateName, filename) {
  if (!confirm(`Xóa ảnh '${filename}' của mẫu này?`)) return;
  try {
    const res = await fetch("/api/template/photos/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ template_name: templateName, filename: filename })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast("Đã xóa ảnh!", "success");
      openMultiPhotoBox(templateName);
    }
  } catch (e) {
    showToast("Lỗi xóa ảnh: " + e.message, "error");
  }
}

async function handleMultiTemplateFiles(files) {
  if (!files || files.length === 0) return;
  const tplName = STATE.activeMultiPhotoTemplate;
  if (!tplName) {
    showToast("Chưa chọn mẫu nào để tải ảnh!", "error");
    return;
  }

  showToast(`Đang tải ${files.length} ảnh lên cho mẫu '${tplName}'...`, "info");
  const uploadedPayload = [];
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    if (!f.type.startsWith("image/")) continue;
    const b64 = await readFileAsBase64(f);
    uploadedPayload.push({
      filename: f.name,
      data_base64: b64
    });
  }

  if (uploadedPayload.length === 0) return;

  try {
    const res = await fetch("/api/template/photos/upload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        template_name: tplName,
        images: uploadedPayload
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(`Đã lưu ${data.total_photos} ảnh cố định cho mẫu '${tplName}'!`, "success");
      openMultiPhotoBox(tplName);
    }
  } catch (e) {
    showToast("Lỗi tải ảnh: " + e.message, "error");
  }
}

// --- PHOTO DROPZONE ---
function setupPhotoDropzone() {
  const dropzone = document.getElementById("imageDropzone");
  const fileInput = document.getElementById("fileImageInput");

  if (!dropzone || !fileInput) return;

  dropzone.addEventListener("click", () => fileInput.click());

  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "var(--primary)";
  });

  dropzone.addEventListener("dragleave", () => {
    dropzone.style.borderColor = "var(--border-color)";
  });

  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.style.borderColor = "var(--border-color)";
    if (e.dataTransfer.files) handleFiles(e.dataTransfer.files);
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files) handleFiles(fileInput.files);
  });
}

function handleFiles(files) {
  Array.from(files).slice(0, 10).forEach(file => {
    const reader = new FileReader();
    reader.onload = (e) => {
      STATE.uploadedImages.push({
        filename: file.name,
        data_base64: e.target.result,
        dataUrl: e.target.result
      });
      renderThumbnails();
    };
    reader.readAsDataURL(file);
  });
}

function renderThumbnails() {
  const grid = document.getElementById("thumbsGrid");
  if (!grid) return;
  grid.innerHTML = STATE.uploadedImages.map((img, idx) => `
    <div class="thumb-item">
      <img src="${img.dataUrl}" alt="${escapeHtml(img.filename)}">
      <button onclick="removeImage(${idx})" style="position:absolute; top:2px; right:2px; background:rgba(0,0,0,0.7); color:#fff; border:none; border-radius:50%; width:18px; height:18px; cursor:pointer; font-size:11px;">×</button>
    </div>
  `).join("");
}

function removeImage(idx) {
  STATE.uploadedImages.splice(idx, 1);
  renderThumbnails();
}

// --- EVENT LISTENERS ---
function setupEventListeners() {
  // Checkbox changes
  document.getElementById("chkAllowGeneral").addEventListener("change", (e) => {
    STATE.allowGeneral = e.target.checked;
    recalcMatchingGroups();
    renderGroupsTable();
  });

  document.getElementById("chkMandatoryAlways").addEventListener("change", (e) => {
    STATE.mandatoryAlways = e.target.checked;
    recalcMatchingGroups();
    renderGroupsTable();
  });

  // Buttons Select All / Deselect All district groups
  const btnSelAll = document.getElementById("btnSelectAllDistrictGroups");
  if (btnSelAll) {
    btnSelAll.addEventListener("click", () => toggleSelectAllMatchedGroups(true));
  }
  const btnDeselAll = document.getElementById("btnDeselectAllDistrictGroups");
  if (btnDeselAll) {
    btnDeselAll.addEventListener("click", () => toggleSelectAllMatchedGroups(false));
  }

  // Slider change
  const slider = document.getElementById("rangeMaxGroups");
  slider.addEventListener("input", (e) => {
    document.getElementById("txtSliderValue").textContent = `${e.target.value} nhóm`;
  });

  // Search in groups tab
  document.getElementById("inputSearchGroup").addEventListener("input", () => {
    renderGroupsTable();
  });

  // Select template dropdown change
  const selTemplate = document.getElementById("selectSavedTemplate");
  if (selTemplate) {
    selTemplate.addEventListener("change", (e) => {
      loadTemplatePhotos(e.target.value);
    });
  }

  // Reload templates button
  const btnReloadTpl = document.getElementById("btnReloadTemplates");
  if (btnReloadTpl) {
    btnReloadTpl.addEventListener("click", async () => {
      btnReloadTpl.disabled = true;
      btnReloadTpl.innerHTML = "⏳ Đang tải...";
      showToast("Đang kết nối Tyrahome tải danh sách mẫu mới nhất...", "success");
      try {
        await loadTemplates(true);
        await renderAllAlbumsTab();
        showToast(`✅ Đã đồng bộ thành công ${STATE.templates.length} mẫu từ Tyrahome!`, "success");
      } catch (e) {
        showToast("Lỗi khi tải mẫu: " + e.message, "error");
      } finally {
        btnReloadTpl.disabled = false;
        btnReloadTpl.innerHTML = "🔄 Tải mẫu";
      }
    });
  }

  // Reload albums button in tab 2.5
  const btnReloadAlbums = document.getElementById("btnReloadAlbums");
  if (btnReloadAlbums) {
    btnReloadAlbums.addEventListener("click", () => {
      showToast("Đang tải lại danh sách kho ảnh...", "success");
      renderAllAlbumsTab();
    });
  }

  // Clear template photos button
  const btnClearPhotos = document.getElementById("btnClearTemplatePhotos");
  if (btnClearPhotos) {
    btnClearPhotos.addEventListener("click", async () => {
      const select = document.getElementById("selectSavedTemplate");
      const currentTemplate = select ? select.value : "";
      if (!currentTemplate) return;

      if (!confirm(`Bạn có chắc chắn muốn xóa toàn bộ ảnh đã lưu của mẫu:\n"${currentTemplate}" để tải bộ ảnh mới?`)) {
        return;
      }

      try {
        const res = await fetch("/api/template/photos/clear", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ template_name: currentTemplate })
        });
        showToast(`Đã xóa sạch bộ ảnh của mẫu '${currentTemplate}'!`, "success");
        loadTemplatePhotos(currentTemplate);
        renderAllAlbumsTab();
      } catch (e) {
        showToast("Lỗi khi xóa ảnh", "error");
      }
    });
  }

  // Scan groups button
  document.getElementById("btnScanGroups")?.addEventListener("click", async () => {
    showToast("Đang quét trực tiếp danh sách nhóm trên Tyrahome và đồng bộ Top 10 thành viên...", "info");
    try {
      const res = await fetch("/api/groups/scan", { method: "POST" });
      const data = await res.json();
      if (data.status === "ok") {
        STATE.allGroups = data.groups;
        renderGroupsTable();
        recalcMatchingGroups();
        selectTop10Groups(false);
        showToast(`✅ Đã đồng bộ ${data.total} nhóm và tự động chọn 10 nhóm đông thành viên nhất!`, "success");
      }
    } catch (e) {
      showToast("Lỗi quét nhóm: " + e.message, "error");
    }
  });

  // Multi-template photo dropzone & events
  const multiDropzone = document.getElementById("multiPhotoDropzone");
  const multiInput = document.getElementById("multiPhotoInput");
  if (multiDropzone && multiInput) {
    multiDropzone.addEventListener("click", () => multiInput.click());
    multiInput.addEventListener("change", (e) => {
      if (e.target.files) handleMultiTemplateFiles(e.target.files);
    });
    multiDropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      multiDropzone.style.borderColor = "var(--primary)";
    });
    multiDropzone.addEventListener("dragleave", () => {
      multiDropzone.style.borderColor = "var(--border-color)";
    });
    multiDropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      multiDropzone.style.borderColor = "var(--border-color)";
      if (e.dataTransfer.files) handleMultiTemplateFiles(e.dataTransfer.files);
    });
  }

  const btnReloadMulti = document.getElementById("btnReloadMultiTemplates");
  if (btnReloadMulti) {
    btnReloadMulti.addEventListener("click", async () => {
      btnReloadMulti.disabled = true;
      btnReloadMulti.innerHTML = "⏳ Đang tải...";
      showToast("Đang đồng bộ lại danh sách mẫu từ Tyrahome...", "info");
      try {
        await loadTemplates(true);
        showToast("Đã đồng bộ lại mẫu thành công!", "success");
      } catch (e) {
        showToast("Lỗi tải mẫu: " + e.message, "error");
      } finally {
        btnReloadMulti.disabled = false;
        btnReloadMulti.innerHTML = "🔄 Tải lại mẫu";
      }
    });
  }

  // START CAMPAIGN BUTTON
  const btnStartEl = document.getElementById("btnStartCampaign");
  btnStartEl?.addEventListener("click", async () => {
    const isSaved = true;
    const selTemplateEl = document.getElementById("selectSavedTemplate");
    let selectedTemplate = (selTemplateEl ? selTemplateEl.value : "") || STATE.activeSelectedTemplate || "";
    const newTitle = (document.getElementById("inputNewTitle")?.value || "").trim();
    const newContent = (document.getElementById("inputNewContent")?.value || "").trim();

    // Nếu chưa có template được chỉ định, tự động gán theo quận được chọn hoặc mẫu đầu tiên
    if (!selectedTemplate) {
      const activeDist = (STATE.selectedDistricts && STATE.selectedDistricts.length > 0) ? STATE.selectedDistricts[0] : "";
      if (activeDist && STATE.templates && STATE.templates.length > 0) {
        const found = STATE.templates.find(t => {
          const tName = typeof t === "string" ? t : (t.name || "");
          const tDist = typeof t === "object" ? (t.district || "") : "";
          return (tDist && tDist.toLowerCase() === activeDist.toLowerCase()) || tName.toLowerCase().includes(activeDist.toLowerCase());
        });
        if (found) {
          selectedTemplate = typeof found === "string" ? found : (found.name || "");
        }
      }
      if (!selectedTemplate && STATE.templates && STATE.templates.length > 0) {
        const first = STATE.templates[0];
        selectedTemplate = typeof first === "string" ? first : (first.name || "");
      }
    }

    // Lấy danh sách nhóm cụ thể mà người dùng đã tích chọn theo index duy nhất
    let activeMatched = (STATE.matchedGroups || []).filter(m => !STATE.excludedGroupIndices.has(m.group.index));
    if (activeMatched.length === 0) {
      showToast("⚠️ Chưa có nhóm nào được chọn! Hãy chọn ít nhất 1 quận hoặc bật 'Kèm nhóm chung TP.HCM'.", "error");
      return;
    }

    // Kiểm tra tính hợp lệ khi chạy Đa Mẫu theo Quận
    if (isSaved && STATE.isMultiTemplate) {
      if (!STATE.selectedDistricts || STATE.selectedDistricts.length === 0) {
        showToast("Vui lòng chọn ít nhất 1 quận mục tiêu ở Bước 2!", "error");
        return;
      }
      for (const d of STATE.selectedDistricts) {
        if (!STATE.districtTemplateMap || !STATE.districtTemplateMap[d]) {
          showToast(`Chưa chọn mẫu bài viết cho khu vực: ${d}!`, "error");
          return;
        }
      }

      // Sắp xếp các nhóm cùng quận lại với nhau để tối ưu hóa quy trình đăng và đổi mẫu
      activeMatched.sort((a, b) => {
        const distA = STATE.selectedDistricts.find(d => (a.group.districts || []).includes(d)) || "zzz";
        const distB = STATE.selectedDistricts.find(d => (b.group.districts || []).includes(d)) || "zzz";
        return distA.localeCompare(distB);
      });
    }

    const origBtnHtml = btnStartEl.innerHTML;
    btnStartEl.disabled = true;
    btnStartEl.innerHTML = "⏳ ĐANG KÍCH HOẠT...";

    try {
      // Upload images if any
      let savedImagePaths = [];
      if (!isSaved && STATE.uploadedImages.length > 0) {
        try {
          const uploadRes = await fetch("/api/upload-images", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(STATE.uploadedImages)
          });
          const uploadData = await uploadRes.json();
          savedImagePaths = uploadData.saved_paths || [];
        } catch (e) {
          console.error("Image upload error", e);
        }
      }

      const selectedGroupNames = activeMatched.map(m => m.group.name);
      const selectedGroupIndices = activeMatched.map(m => m.group.index);

      const inputTargetEl = document.getElementById("inputTargetGroupsDistrict");
      let maxGroupsVal = inputTargetEl ? parseInt(inputTargetEl.value) : null;
      if (!maxGroupsVal || isNaN(maxGroupsVal)) {
        maxGroupsVal = selectedGroupIndices.length > 0 ? selectedGroupIndices.length : 30;
      }

      const payload = {
        use_saved_template: isSaved,
        selected_template_name: selectedTemplate,
        template_name: newTitle,
        content: newContent,
        image_paths: savedImagePaths,
        spin_mode: STATE.spinMode,
        target_districts: STATE.selectedDistricts,
        allow_general: STATE.allowGeneral,
        mandatory_always: STATE.mandatoryAlways,
        max_groups: maxGroupsVal || 1,
        delay_min: parseInt(document.getElementById("inputDelayMin").value) || 60,
        delay_max: parseInt(document.getElementById("inputDelayMax").value) || 90,
        headless: document.getElementById("cfgHeadless") ? document.getElementById("cfgHeadless").checked : false,
        schedule_time: (STATE.timeMode === "schedule" && STATE.scheduleTimes && STATE.scheduleTimes.length > 0) ? STATE.scheduleTimes[0] : null,
        schedule_times: STATE.timeMode === "schedule" ? STATE.scheduleTimes : null,
        schedule_repeat: STATE.scheduleRepeat !== false,
        selected_group_names: selectedGroupNames,
        selected_group_indices: selectedGroupIndices,
        is_multi_template: isSaved && STATE.isMultiTemplate,
        district_template_map: (isSaved && STATE.isMultiTemplate) ? STATE.districtTemplateMap : null,
        enable_anti_fingerprint: document.getElementById("chkAntiFingerprint") ? document.getElementById("chkAntiFingerprint").checked : true,
        account_id: STATE.selectedAccount || "nick1"
      };

      if (isSaved && STATE.isMultiTemplate) {
        if (!STATE.queueStages || STATE.queueStages.length === 0) {
          showToast("Vui lòng thêm ít nhất 1 quận vào lộ trình đăng bài!", "error");
          return;
        }

        const stagesPayload = STATE.queueStages.map(stage => {
          const stageGroups = STATE.allGroups.filter(g =>
            (g.districts || []).includes(stage.district) && !STATE.excludedGroupIndices.has(g.index)
          );
          return {
            district: stage.district,
            template_name: stage.template_name || findBestTemplateForDistrict(stage.district),
            max_groups: Math.max(1, parseInt(stage.max_groups) || 5),
            selected_group_indices: stageGroups.map(g => g.index),
            selected_group_names: stageGroups.map(g => g.name)
          };
        });

        payload.stages = stagesPayload;
        payload.route_mode = STATE.routeMode || "round_robin";
        payload.max_groups = stagesPayload.reduce((acc, cur) => acc + cur.max_groups, 0);
        payload.target_districts = STATE.queueStages.map(s => s.district);
        payload.selected_template_name = stagesPayload[0].template_name;
      }

      const res = await fetch("/api/campaign/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (!res.ok) {
        const errText = await res.text();
        throw new Error(errText || `Máy chủ phản hồi mã lỗi ${res.status}`);
      }
      const data = await res.json();
      if (data.status === "ok") {
        showToast("🎯 Đã kích hoạt chiến dịch thành công! Bot đang mở Tyrahome...", "success");
      } else {
        showToast(data.message || "Không thể bắt đầu", "error");
      }
    } catch (e) {
      showToast("Lỗi khi kích hoạt: " + e.message, "error");
    } finally {
      setTimeout(() => {
        btnStartEl.disabled = false;
        btnStartEl.innerHTML = origBtnHtml;
      }, 1000);
    }
  });

  // STOP CAMPAIGN BUTTON
  document.getElementById("btnStopCampaign")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/campaign/stop", { method: "POST" });
      const data = await res.json();
      showToast("🛑 Đã yêu cầu dừng chiến dịch!", "error");
    } catch (e) {
      showToast("Lỗi dừng chiến dịch", "error");
    }
  });

  // EXTENSION GUIDE MODAL
  const btnFb = document.getElementById("btnOpenFbModal");
  if (btnFb) {
    btnFb.addEventListener("click", () => {
      openExtensionGuideModal();
    });
  }

  const btnAutoFb = document.getElementById("btnSaveAndAutoLoginFb");
  if (btnAutoFb) {
    btnAutoFb.addEventListener("click", async () => {
      const fbAccount = (document.getElementById("modalFbAccount").value || "").trim();
      const fbPassword = (document.getElementById("modalFbPassword").value || "").trim();

      if (!fbAccount || !fbPassword) {
        showToast("Vui lòng nhập Email/SĐT và Mật khẩu Facebook!", "error");
        return;
      }

      btnAutoFb.disabled = true;
      btnAutoFb.innerHTML = "⏳ Đang kết nối FB...";
      showToast("Đang lưu tài khoản và tự động đăng nhập Facebook ngầm...", "success");

      try {
        const res = await fetch("/api/facebook/auto-login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fb_account: fbAccount, fb_password: fbPassword })
        });
        const data = await res.json();
        if (data.status === "ok") {
          closeModal("modalFbLogin");
          showToast(data.message, "success");
          loadConfig();
        } else {
          showToast(data.message || "Không thể đăng nhập Facebook!", "error");
        }
      } catch (e) {
        showToast("Lỗi: " + e.message, "error");
      } finally {
        btnAutoFb.disabled = false;
        btnAutoFb.innerHTML = "💾 Lưu & Đăng Nhập Ngầm Ngay";
      }
    });
  }

  const btnSyncSafari = document.getElementById("btnSyncSafari");
  if (btnSyncSafari) {
    btnSyncSafari.addEventListener("click", async () => {
      btnSyncSafari.disabled = true;
      btnSyncSafari.innerHTML = "⏳ Đang trích xuất và đồng bộ từ Safari...";
      showToast("Đang tự động đọc nick Facebook từ Safari của bạn...", "info");
      try {
        const res = await fetch("/api/facebook/sync-safari", { method: "POST" });
        const data = await res.json();
        if (res.ok) {
          showToast(data.message, "success");
          closeModal("modalFbLogin");
        } else {
          showToast(data.message || "Không thể đồng bộ từ Safari!", "error");
        }
      } catch (e) {
        showToast("Lỗi đồng bộ: " + e.message, "error");
      } finally {
        btnSyncSafari.disabled = false;
        btnSyncSafari.innerHTML = "⚡ Đồng Bộ Facebook Từ Safari Ngay Lập Tức";
      }
    });
  }

  const btnNativeChrome = document.getElementById("btnLaunchNativeChrome");
  if (btnNativeChrome) {
    btnNativeChrome.addEventListener("click", async () => {
      closeModal("modalFbLogin");
      showToast("Đang mở Google Chrome nguyên bản macOS (không có cờ bot)...", "success");
      try {
        const res = await fetch("/api/facebook/launch-native-chrome", { method: "POST" });
        const data = await res.json();
        showToast(data.message, "success");
      } catch (e) {
        showToast("Lỗi mở Chrome: " + e.message, "error");
      }
    });
  }

  const btnImportCookie = document.getElementById("btnImportFbCookie");
  if (btnImportCookie) {
    btnImportCookie.addEventListener("click", async () => {
      const cUser = document.getElementById("txtCookieCUser") ? document.getElementById("txtCookieCUser").value.trim() : "";
      const xs = document.getElementById("txtCookieXs") ? document.getElementById("txtCookieXs").value.trim() : "";
      const cookieStr = document.getElementById("txtFbCookie") ? document.getElementById("txtFbCookie").value.trim() : "";

      if (!cUser && !xs && !cookieStr) {
        showToast("Vui lòng nhập giá trị c_user & xs hoặc dán chuỗi cookie!", "error");
        return;
      }
      btnImportCookie.disabled = true;
      btnImportCookie.innerHTML = "⏳ Đang nạp và xác thực cookie Facebook...";
      try {
        const res = await fetch("/api/facebook/import-cookie", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            c_user: cUser,
            xs: xs,
            cookie_str: cookieStr
          })
        });
        const data = await res.json();
        if (res.ok) {
          showToast(data.message, "success");
          closeModal("modalFbLogin");
        } else {
          showToast(data.message || "Cookie không hợp lệ hoặc hết hạn!", "error");
        }
      } catch (e) {
        showToast("Lỗi nạp cookie: " + e.message, "error");
      } finally {
        btnImportCookie.disabled = false;
        btnImportCookie.innerHTML = "💾 Nạp Cookie Facebook & Kích Hoạt Ngay";
      }
    });
  }

  // SETTINGS MODAL
  const btnOpenSettings = document.getElementById("btnOpenSettings");
  if (btnOpenSettings) {
    btnOpenSettings.addEventListener("click", () => {
      openModal("modalSettings");
    });
  }

  document.getElementById("btnSaveConfig")?.addEventListener("click", async () => {
    const email = document.getElementById("cfgEmail").value;
    const password = document.getElementById("cfgPassword").value;
    const fbAccount = document.getElementById("cfgFbAccount").value;
    const fbPassword = document.getElementById("cfgFbPassword").value;
    const tgTokenEl = document.getElementById("cfgTelegramToken");
    const tgChatIdEl = document.getElementById("cfgTelegramChatId");
    const tgEnabledEl = document.getElementById("cfgTelegramEnabled");
    try {
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tyra_email: email,
          tyra_password: password,
          fb_account: fbAccount,
          fb_password: fbPassword,
          telegram_bot_token: tgTokenEl ? tgTokenEl.value : undefined,
          telegram_chat_id: tgChatIdEl ? tgChatIdEl.value : undefined,
          telegram_enabled: tgEnabledEl ? tgEnabledEl.checked : undefined
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.message || `HTTP ${res.status}`);

      const elEnabled = document.getElementById("cfgAgentEnabled");
      const elWarmup = document.getElementById("cfgAgentWarmup");
      const elBrowse = document.getElementById("cfgAgentPrePostBrowse");
      const elMouse = document.getElementById("cfgAgentHumanMouseTyping");
      const elProv = document.getElementById("cfgAgentLlmProvider");
      const elKey = document.getElementById("cfgAgentLlmApiKey");
      if (elEnabled) {
        const agRes = await fetch("/api/agent/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            enabled: elEnabled.checked,
            warmup_enabled: elWarmup ? elWarmup.checked : true,
            pre_post_browse: elBrowse ? elBrowse.checked : true,
            post_publish_linger: elBrowse ? elBrowse.checked : true,
            human_mouse: elMouse ? elMouse.checked : true,
            human_typing: elMouse ? elMouse.checked : true,
            schedule_jitter_max_sec: (elMouse && !elMouse.checked) ? 0 : 180,
            organic_rewriter: true,
            llm_provider: elProv ? elProv.value : "offline",
            llm_api_key: elKey ? elKey.value : ""
          })
        });
        if (!agRes.ok) throw new Error(`HTTP ${agRes.status}`);
      }

      closeModal("modalSettings");
      // Đồng bộ giá trị sang modal Facebook
      const mAcc = document.getElementById("modalFbAccount");
      const mPwd = document.getElementById("modalFbPassword");
      if (mAcc) mAcc.value = fbAccount;
      if (mPwd) mPwd.value = fbPassword;
      showToast("✅ Đã lưu cấu hình tài khoản, Telegram & AI Agent!", "success");
    } catch (e) {
      showToast("Lỗi lưu cấu hình: " + e.message, "error");
    }
  });

  window.testTelegramNotification = async function (btnEl) {
    const token = (document.getElementById("cfgTelegramToken")?.value || "").trim();
    const chatId = (document.getElementById("cfgTelegramChatId")?.value || "").trim();
    const orig = btnEl ? btnEl.innerHTML : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.innerHTML = "⏳ Đang gửi...";
    }
    try {
      const res = await fetch("/api/telegram/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bot_token: token, chat_id: chatId })
      });
      const data = await res.json();
      if (res.ok && data.status === "ok") {
        showToast("✅ " + (data.message || "Đã gửi tin nhắn thử tới Telegram!"), "success");
      } else {
        showToast("❌ " + (data.message || "Không gửi được tin nhắn Telegram."), "error");
      }
    } catch (e) {
      showToast("❌ Lỗi gửi thử Telegram: " + e.message, "error");
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = orig;
      }
    }
  };

  window.testAiAgentRewrite = async function (btnEl) {
    const prov = (document.getElementById("cfgAgentLlmProvider")?.value || "offline").trim();
    const apiKey = (document.getElementById("cfgAgentLlmApiKey")?.value || "").trim();
    const previewEl = document.getElementById("agentRewritePreview");
    const orig = btnEl ? btnEl.innerHTML : "";
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.innerHTML = "⏳ Đang viết...";
    }
    try {
      const res = await fetch("/api/agent/test-llm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ llm_provider: prov, llm_api_key: apiKey })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.message || `HTTP ${res.status}`);
      if (previewEl) {
        previewEl.style.display = "block";
        previewEl.textContent = `[Nguồn: ${data.source}]\n\n${data.rewritten || ""}`;
      }
      showToast(`✅ AI Agent (${data.source}) đã tạo thử bài viết tự nhiên!`, "success");
    } catch (e) {
      showToast("❌ Lỗi thử AI viết bài: " + e.message, "error");
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = orig;
      }
    }
  };

  // TERMINAL BUTTONS
  document.getElementById("btnClearLogs")?.addEventListener("click", async () => {
    await fetch("/api/logs/clear", { method: "POST" });
    renderTerminalLogs();
  });

  document.getElementById("btnCopyLogs")?.addEventListener("click", () => {
    const text = (STATE.tracker.logs || []).join("\n");
    navigator.clipboard.writeText(text);
    showToast("Đã sao chép toàn bộ nhật ký vào clipboard!", "success");
  });

  // COPY ALL LINKS BUTTONS
  const btnCopyMini = document.getElementById("btnCopyAllMiniLinks");
  if (btnCopyMini) {
    btnCopyMini.addEventListener("click", copyAllPostLinks);
  }

  const btnCopyFull = document.getElementById("btnCopyAllFullLinks");
  if (btnCopyFull) {
    btnCopyFull.addEventListener("click", copyAllPostLinks);
  }

  // BÁO BÀI HÀNG LOẠT (TYRAHOME) BUTTONS
  const btnBatchCopy1 = document.getElementById("btnCopyBatchApproved");
  if (btnBatchCopy1) btnBatchCopy1.addEventListener("click", copyBatchApprovedLinks);

  const btnBatchSubmit1 = document.getElementById("btnSubmitBatchToTyra");
  if (btnBatchSubmit1) btnBatchSubmit1.addEventListener("click", submitBatchToTyra);

  const btnBatchCopy2 = document.getElementById("btnCopyBatchApprovedTab3");
  if (btnBatchCopy2) btnBatchCopy2.addEventListener("click", copyBatchApprovedLinks);

  const btnBatchSubmit2 = document.getElementById("btnSubmitBatchToTyraTab3");
  if (btnBatchSubmit2) btnBatchSubmit2.addEventListener("click", submitBatchToTyra);

  // EXPORT CSV
  document.getElementById("btnExportCsv")?.addEventListener("click", () => {
    const results = STATE.tracker.results || [];
    if (results.length === 0) {
      showToast("Chưa có kết quả để xuất CSV!", "error");
      return;
    }
    let csv = "Thời gian,Tên nhóm,Phân loại kiểm duyệt,Trạng thái,Liên kết bài viết\n";
    results.forEach(r => {
      const postType = r.post_type || (
        (r["Trạng thái"] && r["Trạng thái"].includes("Chờ")) ? "Chờ Admin duyệt" :
          (r["Trạng thái"] && (r["Trạng thái"].includes("Lỗi") || r["Trạng thái"].includes("Không"))) ? "Thất bại" :
            "Đã duyệt tự động"
      );
      const url = r.url || r["Liên kết bài viết"] || "";
      csv += `"${r["Thời gian"]}","${(r["Tên nhóm"] || "").replace(/"/g, '""')}","${postType}","${r["Trạng thái"]}","${url}"\n`;
    });
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.setAttribute("href", url);
    link.setAttribute("download", `Bao_cao_KPI_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  });
}

// --- COPY LINK HELPERS ---
function copyPostLink(url, btnElement) {
  if (!url) return;
  navigator.clipboard.writeText(url).then(() => {
    showToast(`📋 Đã copy link: ${url.length > 40 ? url.substring(0, 37) + '...' : url}`, "success");
    if (btnElement) {
      const origText = btnElement.innerHTML;
      btnElement.innerHTML = "✓ Đã copy!";
      btnElement.style.color = "#4ade80";
      setTimeout(() => {
        btnElement.innerHTML = origText;
        btnElement.style.color = "";
      }, 2000);
    }
  }).catch(() => {
    // Fallback if clipboard API is restricted
    const ta = document.createElement("textarea");
    ta.value = url;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast(`📋 Đã copy link: ${url.length > 40 ? url.substring(0, 37) + '...' : url}`, "success");
    if (btnElement) {
      const origText = btnElement.innerHTML;
      btnElement.innerHTML = "✓ Đã copy!";
      btnElement.style.color = "#4ade80";
      setTimeout(() => {
        btnElement.innerHTML = origText;
        btnElement.style.color = "";
      }, 2000);
    }
  });
}

function copyAllPostLinks() {
  const results = STATE.tracker.results || [];
  if (results.length === 0) {
    showToast("⚠️ Chưa có bài đăng nào để sao chép!", "error");
    return;
  }

  const lines = results.map(r => {
    const name = r["Tên nhóm"] || "Nhóm FB";
    const postType = r.post_type || "";
    const url = r.url || r["Liên kết bài viết"] || "";
    if (postType === "pending" || !url || !url.startsWith("http")) {
      return `${name}: [⏳ Đang chờ duyệt]`;
    }
    return `${name}: ${url}`;
  });

  const allText = lines.join("\n");
  navigator.clipboard.writeText(allText).then(() => {
    showToast(`📋 Đã sao chép danh sách ${results.length} bài đăng vào clipboard!`, "success");
  }).catch(() => {
    const ta = document.createElement("textarea");
    ta.value = allText;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast(`📋 Đã sao chép danh sách ${results.length} bài đăng vào clipboard!`, "success");
  });
}

function getApprovedBatchUrls() {
  const results = STATE.tracker.results || [];
  return results
    .filter(r => {
      const postType = r.post_type || (
        (r["Trạng thái"] && r["Trạng thái"].includes("Chờ")) ? "pending" :
          (r["Trạng thái"] && (r["Trạng thái"].includes("Lỗi") || r["Trạng thái"].includes("Không"))) ? "failed" :
            "approved"
      );
      const url = r.url || r["Liên kết bài viết"] || "";
      return postType === "approved" && url && url.startsWith("http") && !url.includes("my_pending_content");
    })
    .map(r => (r.url || r["Liên kết bài viết"]).trim());
}

function copyBatchApprovedLinks() {
  const urls = getApprovedBatchUrls();
  if (urls.length === 0) {
    showToast("⚠️ Chưa có bài viết nào được duyệt công khai để copy báo bài!", "error");
    return;
  }
  const batchText = urls.join("\n");
  navigator.clipboard.writeText(batchText).then(() => {
    showToast(`📋 Đã copy ${urls.length} link bài viết chuẩn (mỗi dòng 1 link)! Sẵn sàng dán vào Tyrahome.`, "success");
  }).catch(() => {
    const ta = document.createElement("textarea");
    ta.value = batchText;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast(`📋 Đã copy ${urls.length} link bài viết chuẩn (mỗi dòng 1 link)! Sẵn sàng dán vào Tyrahome.`, "success");
  });
}

async function submitBatchToTyra() {
  const urls = getApprovedBatchUrls();
  if (urls.length === 0) {
    showToast("⚠️ Chưa có link bài viết công khai nào để báo bài hàng loạt!", "error");
    return;
  }

  showToast(`🚀 Đang tự động mở Tyrahome và nạp ${urls.length} bài viết vào mục Báo bài hàng loạt...`, "success");

  try {
    const res = await fetch("/api/campaign/submit-batch-kpi", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ urls: urls })
    });
    const data = await res.json();
    if (res.ok && data.status === "ok") {
      showToast(`🎉 ${data.message || `Đã báo bài hàng loạt thành công cho ${urls.length} bài!`}`, "success");
    } else {
      showToast(`❌ ${data.message || "Không thể báo bài trên Tyrahome"}`, "error");
    }
  } catch (err) {
    showToast(`❌ Lỗi kết nối khi báo bài hàng loạt: ${err}`, "error");
  }
}

async function recheckPendingPosts(btnEl) {
  const trackedBtns = ["btnRecheckPendingKpi", "btnRecheckPendingHistory"]
    .map(id => document.getElementById(id))
    .filter(Boolean);
  if (btnEl && !trackedBtns.includes(btnEl)) trackedBtns.push(btnEl);

  const originals = new Map();
  trackedBtns.forEach(b => {
    originals.set(b, b.innerHTML);
    b.disabled = true;
    b.innerHTML = `<svg class="animate-spin" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-6.219-8.56"></path></svg><span>Đang kiểm tra...</span>`;
  });

  const pendingByNick = {};
  (STATE.tracker.results || []).forEach(r => {
    if (_classifyKpiPostType(r) === "pending") {
      const nId = String(r.nick_id || "nick1").toUpperCase();
      pendingByNick[nId] = (pendingByNick[nId] || 0) + 1;
    }
  });
  const pendingNicksTxt = Object.entries(pendingByNick)
    .map(([k, v]) => `${k}: ${v} bài`)
    .join(", ");
  showToast(
    pendingNicksTxt
      ? `🔍 Đang vào đúng từng nick đã đăng (${pendingNicksTxt}) để kiểm tra...`
      : "🔍 Đang kiểm tra & cập nhật các bài chưa duyệt trên Facebook...",
    "info"
  );
  try {
    const res = await fetch("/api/campaign/recheck-pending", { method: "POST" });
    const data = await res.json();

    // Tải lại dữ liệu mới nhất từ server để biểu đồ KPI & danh sách tự động cập nhật ngay
    try {
      const tRes = await fetch("/api/tracker");
      if (tRes.ok) {
        const freshTracker = await tRes.json();
        STATE.tracker = freshTracker;
        renderResultsTable();
        if (typeof renderTerminalLogs === "function") renderTerminalLogs();
        if (typeof renderLogMissionStatus === "function") renderLogMissionStatus(freshTracker);
      }
    } catch (_) {
      // Ignore refresh failure if network hiccup
    }

    if (data.status === "ok") {
      if (data.newly_approved && data.newly_approved.length > 0) {
        showToast(data.message || `🎉 Đã duyệt mới ${data.newly_approved.length} bài viết và cập nhật KPI!`, "success");
      } else if (data.rejected_or_expired_count > 0) {
        showToast(data.message || `ℹ️ Đã cập nhật trạng thái các bài chờ duyệt.`, "warning");
      } else {
        showToast(data.message || "Các bài viết vẫn đang chờ Admin duyệt.", "info");
      }
    } else if (data.status === "busy") {
      showToast(data.message || "Hệ thống đang kiểm tra bài chờ duyệt, vui lòng đợi...", "info");
    } else {
      showToast(data.message || "Không thể kiểm tra lại.", "error");
    }
  } catch (err) {
    showToast(`❌ Lỗi kết nối khi kiểm tra bài chờ duyệt: ${err}`, "error");
  } finally {
    trackedBtns.forEach(b => {
      b.disabled = false;
      if (originals.has(b)) b.innerHTML = originals.get(b);
    });
    renderResultsTable();
  }
}

function setKpiFilter(filter) {
  STATE.kpiFilter = filter;
  document.querySelectorAll(".kpi-filter-btn").forEach(btn => {
    btn.classList.remove("active");
  });
  const btnId = filter === "all" ? "btnFilterAll" :
    filter === "approved" ? "btnFilterApproved" :
      filter === "pending" ? "btnFilterPending" : "btnFilterFailed";
  const activeBtn = document.getElementById(btnId);
  if (activeBtn) activeBtn.classList.add("active");
  renderResultsTable();
}

// --- MODALS HELPER ---
function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("open");
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
}

// --- TOAST NOTIFICATIONS ---
function showToast(message, type = "success") {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
  container.prepend(toast);
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transition = "opacity 0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}

function escapeHtml(str) {
  if (!str) return "";
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// =========================================================================
// MULTI-ACCOUNT FACEBOOK PROFILES MANAGEMENT
// =========================================================================

let ACCOUNTS_STATE = [];
let ACCOUNTS_DUPLICATES = null;

async function loadAccounts() {
  try {
    const res = await fetch("/api/accounts");
    const data = await res.json();
    if (data.status === "ok") {
      ACCOUNTS_STATE = data.accounts || [];
      ACCOUNTS_DUPLICATES = data.duplicates || null;
      renderAccountsCards();
      renderKpiProgressCharts((STATE && STATE.tracker && STATE.tracker.results) || []);
      renderDuplicateAccountsBanner();
      loadNick1GroupsState();
      updateAccountTabsBadges();
      loadSessionKeeper();
      if (document.getElementById("matrixSlotsContainer") && MATRIX_STATE && MATRIX_STATE.slots) {
        renderMatrixSlots();
      }
    }
  } catch (err) {
    console.error("Lỗi tải danh sách tài khoản:", err);
  }
}

function updateAccountTabsBadges() {
  const accTabLabel = document.querySelector('.tab-btn[data-tab="tab-accounts"] .tab-label');
  if (accTabLabel) {
    accTabLabel.textContent = "Quản lý tài khoản";
  }
}

// ===== SESSION KEEPER - Trạng thái phiên đăng nhập bền vững =====
async function loadSessionKeeper() {
  const grid = document.getElementById("sessionKeeperGrid");
  if (!grid) return;
  try {
    const res = await fetch("/api/sessions/status");
    const data = await res.json();
    if (data.status !== "ok") return;

    const sessions = data.sessions || [];
    if (!sessions.length) {
      grid.innerHTML = `<div style="grid-column: 1/-1; font-size:13px; color:var(--text-muted);">Chưa có tài khoản nào.</div>`;
      return;
    }

    grid.innerHTML = sessions.map(s => {
      let color = "#94a3b8";
      let label = "Chưa có phiên";
      let icon = "⚪";

      if (s.is_blocked) {
        color = "#ef4444";
        label = "Đang bị khoá (chạm trần đăng nhập)";
        icon = "🔴";
      } else if (s.has_session && !s.is_stale) {
        color = "#10b981";
        label = "Phiên đang hoạt động";
        icon = "🟢";
      } else if (s.has_session && s.is_stale) {
        color = "#f59e0b";
        label = "Phiên cũ - cần xác minh lại";
        icon = "🟡";
      } else if (s.account_status === "NEEDS_CHECK") {
        color = "#ef4444";
        label = "Cần người kiểm tra (NEEDS_CHECK)";
        icon = "🔴";
      }

      const ageTxt = s.age_minutes != null ? `${Math.round(s.age_minutes)} phút trước` : "—";
      const attemptsTxt = s.login_attempts_24h != null
        ? `${s.login_attempts_24h}/${s.max_attempts_24h} lần đăng nhập/24h`
        : "—";

      return `
        <div style="border:1px solid rgba(255,255,255,0.08); border-radius:10px; padding:12px 14px; background:rgba(255,255,255,0.02);">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
            <span style="font-size:13.5px; font-weight:700; color:#e2e8f0;">${icon} ${s.name || (s.account_id || '').toUpperCase()}</span>
            <span style="font-size:11px; color:${color}; font-weight:700; text-align:right;">${label}</span>
          </div>
          <div style="font-size:11.5px; color:var(--text-muted); line-height:1.7;">
            <div>UID: <span style="color:#cbd5e1;">${s.c_user || "Chưa có"}</span></div>
            <div>Lưu lúc: <span style="color:#cbd5e1;">${s.saved_at || "—"} (${ageTxt})</span></div>
            <div>Cookie: <span style="color:#cbd5e1;">${s.cookie_count || 0} cookie</span></div>
            <div>${attemptsTxt}</div>
          </div>
          <div style="display:flex; gap:8px; margin-top:10px;">
            <button onclick="runWatchdogFor('${s.account_id}')"
              style="flex:1; font-size:11.5px; font-weight:700; padding:6px 8px; border-radius:7px; cursor:pointer; border:1px solid rgba(16,185,129,0.35); background:rgba(16,185,129,0.12); color:#6ee7b7;">
              🔧 Phục Hồi
            </button>
            <button onclick="resetSessionGuard('${s.account_id}')"
              style="flex:1; font-size:11.5px; font-weight:700; padding:6px 8px; border-radius:7px; cursor:pointer; border:1px solid rgba(255,255,255,0.12); background:rgba(255,255,255,0.05); color:#cbd5e1;">
              Reset Bộ Đếm
            </button>
            <button onclick="clearSessionCache('${s.account_id}')"
              style="flex:1; font-size:11.5px; font-weight:700; padding:6px 8px; border-radius:7px; cursor:pointer; border:1px solid rgba(239,68,68,0.3); background:rgba(239,68,68,0.1); color:#fca5a5;">
              Xoá Phiên
            </button>
          </div>
        </div>`;
    }).join("");

    loadBridgeStatus();
  } catch (err) {
    console.error("Lỗi tải trạng thái phiên:", err);
    grid.innerHTML = `<div style="grid-column:1/-1; font-size:13px; color:#fca5a5;">Không tải được trạng thái phiên.</div>`;
  }
}

// ===== COOKIE BRIDGE - Trạng thái đồng bộ cookie từ Mac sang VPS =====
async function loadBridgeStatus() {
  const box = document.getElementById("cookieBridgeBox");
  if (!box) return;
  try {
    const res = await fetch("/api/bridge/status");
    const data = await res.json();
    if (data.status !== "ok") return;

    const bridge = data.bridge || [];
    const pool = data.proxy_pool_size || 0;

    const rows = bridge.map(b => {
      const ok = b.has_session;
      const color = ok ? "#6ee7b7" : "#fca5a5";
      const icon = ok ? "🟢" : "⚪";
      return `
        <div style="display:flex; justify-content:space-between; align-items:center; padding:7px 0; border-bottom:1px solid rgba(255,255,255,0.05);">
          <span style="font-size:12px; color:#e2e8f0; font-weight:600;">${icon} ${String(b.account_id || '').toUpperCase()}</span>
          <span style="font-size:11px; color:${color}; font-weight:600;">
            ${ok ? `${b.cookie_count} cookie · ${b.age_text}` : "Chưa có cookie"}
          </span>
        </div>`;
    }).join("");

    box.innerHTML = `
      <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:8px;">
        <span style="font-size:12.5px; font-weight:700; color:#e2e8f0;">🌉 Cookie Bridge</span>
        <span style="font-size:10.5px; color:${pool > 0 ? "#6ee7b7" : "#94a3b8"}; font-weight:600;">
          ${pool > 0 ? `${pool} proxy dự phòng` : "0 proxy — dùng IP nhà"}
        </span>
      </div>
      ${rows || `<div style="font-size:11.5px; color:var(--text-muted);">Chưa có nick nào.</div>`}
      <div style="font-size:10.5px; color:var(--text-muted); margin-top:8px; line-height:1.6;">
        Cookie được export từ Mac (IP nhà) và đẩy sang VPS. Không bao giờ login trực tiếp từ VPS.
      </div>`;
  } catch (err) {
    box.innerHTML = `<div style="font-size:11.5px; color:#fca5a5;">Không tải được trạng thái Cookie Bridge.</div>`;
  }
}

async function runWatchdogFor(accountId) {
  try {
    showToast(`Đang phục hồi phiên ${String(accountId).toUpperCase()}...`, "info");
    const res = await fetch("/api/sessions/watchdog/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message || "Đã phục hồi phiên thành công", "success");
    } else {
      showToast(data.message || "Không phục hồi được phiên", "error");
    }
    loadSessionKeeper();
  } catch (err) {
    showToast("Lỗi: " + err.message, "error");
  }
}

async function resetSessionGuard(accountId) {
  try {
    const res = await fetch("/api/sessions/reset-guard", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message || "Đã reset bộ đếm đăng nhập", "success");
      loadSessionKeeper();
    }
  } catch (err) {
    showToast("Lỗi: " + err.message, "error");
  }
}

async function clearSessionCache(accountId) {
  if (!confirm(`Xoá cache phiên đăng nhập của ${String(accountId).toUpperCase()}?\nLần chạy tiếp theo bot sẽ đăng nhập lại từ đầu.`)) return;
  try {
    const res = await fetch("/api/sessions/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message || "Đã xoá cache phiên", "success");
      loadSessionKeeper();
    }
  } catch (err) {
    showToast("Lỗi: " + err.message, "error");
  }
}

function renderDuplicateAccountsBanner() {
  const banner = document.getElementById("accountsDuplicateAlertBanner");
  if (!banner) return;
  if (ACCOUNTS_DUPLICATES && ACCOUNTS_DUPLICATES.has_duplicates) {
    banner.style.display = "block";
    banner.innerHTML = `
      <div style="background: rgba(239, 68, 68, 0.15); border: 2px solid #ef4444; border-radius: 10px; padding: 14px 18px; color: #fee2e2;">
        <div style="font-weight: 800; font-size: 14px; color: #f87171; display: flex; align-items: center; gap: 8px;">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
          CẢNH BÁO: PHÁT HIỆN TRÙNG LẶP TÀI KHOẢN FACEBOOK GIỮA CÁC NICK!
        </div>
        <div style="font-size: 12.5px; margin-top: 6px; line-height: 1.5; color: #ffffff;">
          ${ACCOUNTS_DUPLICATES.duplicates.map(d => `• <strong>${escapeHtml(d)}</strong>`).join('<br>')}
        </div>
        <div style="font-size: 12px; color: #fca5a5; margin-top: 8px; font-weight: 600;">
          👉 ĐIỀU KIỆN BẮT BUỘC: 3 Nick phải là 3 tài khoản Facebook hoàn toàn khác nhau để chống spam và tránh bị khóa tài khoản! Hãy bấm <strong>[⚙️ Cài Auto-Login]</strong> để đổi sang tài khoản Facebook khác.
        </div>
      </div>
    `;
  } else {
    banner.style.display = "none";
    banner.innerHTML = "";
  }
}

function renderAccountsCards() {
  const container = document.getElementById("accountsCardsGrid");
  if (!container) return;

  const accountGhostCardHtml = `
    <div class="account-ghost-card" onclick="openAddNewAccountModal()" role="button" tabindex="0" title="Bấm để thêm nick Facebook mới">
      <div class="ghost-card-inner">
        <div class="ghost-icon-circle">
          <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <line x1="12" y1="5" x2="12" y2="19"></line>
            <line x1="5" y1="12" x2="19" y2="12"></line>
          </svg>
        </div>
        <div class="ghost-text-primary">+ Thêm Nick Mới</div>
        <div class="ghost-text-sub">Tạo Profile Chrome độc lập & nạp tài khoản riêng</div>
      </div>
    </div>
  `;

  const accountsHtml = ACCOUNTS_STATE.map((acc, idx) => {
    const isReady = acc.status === "ready" && acc.is_logged_in !== false;
    const is2FA = acc.status === "waiting_2fa";

    const accentTop = isReady ? "#99c22f" : (is2FA ? "#d49a3a" : "#c8372d");
    const statusBg = isReady ? "#171717" : (is2FA ? "#f4ebd0" : "#fdf2f0");
    const statusBorder = isReady ? "#171717" : (is2FA ? "#e5d2a0" : "#f5c6be");
    const statusColor = isReady ? "#ffffff" : (is2FA ? "#7c4409" : "#991b1b");
    const dotColor = isReady ? "#a3cc39" : (is2FA ? "#b46914" : "#c8372d");
    const nickBadgeBg = idx === 0 ? "#171717" : (idx === 1 ? "#eef6df" : "#f4ebd0");
    const nickBadgeBorder = idx === 0 ? "#171717" : (idx === 1 ? "#cde2a8" : "#e5d2a0");
    const nickBadgeColor = idx === 0 ? "#ffffff" : (idx === 1 ? "#365314" : "#7c4409");

    const rawStatusLabel = (acc.status_label || (isReady ? 'Sẵn sàng' : (is2FA ? 'Chờ mã 2FA' : 'Chưa đăng nhập')))
      .replace(/^[🟢🟠🔴🟡]\s*/, "");

    const fbName = (acc.user_name || "").trim();
    const avatarSeed = (fbName || acc.name || acc.id || "FB").trim();
    const initials = avatarSeed.split(/\s+/).filter(Boolean).slice(-2).map(w => w[0].toUpperCase()).join("") || "FB";
    const avatarHtml = acc.avatar_url
      ? `<div class="account-avatar-wrap" style="position: relative; width: 42px; height: 42px; border-radius: 50%; flex-shrink: 0; overflow: hidden; border: 2px solid ${accentTop}; background: #e2e8f0;">
           <img src="${escapeHtml(acc.avatar_url)}" alt="${escapeHtml(fbName || acc.name)}" style="width: 100%; height: 100%; object-fit: cover; display: block;" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
           <div style="display: none; width: 100%; height: 100%; align-items: center; justify-content: center; font-size: 13px; font-weight: 700; color: ${nickBadgeColor}; background: ${nickBadgeBg};">${escapeHtml(initials)}</div>
         </div>`
      : `<div class="account-avatar-wrap" style="width: 42px; height: 42px; border-radius: 50%; flex-shrink: 0; display: flex; align-items: center; justify-content: center; font-size: 13px; font-weight: 700; color: ${nickBadgeColor}; background: ${nickBadgeBg}; border: 2px solid ${nickBadgeBorder};">${escapeHtml(initials)}</div>`;

    const fbAccountDisplay = acc.c_user
      ? `<a href="https://facebook.com/${escapeHtml(acc.c_user)}" target="_blank" style="color: #171717; text-decoration: underline; text-decoration-color: #cfc7b8; font-weight: 700; white-space: nowrap;">UID: ${escapeHtml(acc.c_user)} ↗</a>`
      : `<span style="color: ${is2FA ? '#7c4409' : '#991b1b'}; font-weight: 700;">${escapeHtml(acc.fb_account || (is2FA ? 'Đang chờ mã 2FA' : (isReady ? 'Đã liên kết' : 'Chưa đăng nhập')))}</span>`;

    const cardSurfaceStyle = isReady
      ? `border: 1px solid #e2dcd1; border-top: 3px solid ${accentTop}; background: #ffffff;`
      : `border: 1px solid #e5d2a0; border-top: 4px solid #b46914; background: #f4ebd0;`;

    return `
      <div class="card account-item-card ${isReady ? 'account-card-ready' : 'account-card-unlogged'}" style="${cardSurfaceStyle} position: relative; border-radius: 20px; padding: 16px; box-shadow: 0 2px 10px rgba(23, 23, 23, 0.04); min-width: 0; overflow: hidden;">
        <div class="account-card-header" style="display: flex; flex-direction: column; align-items: stretch; gap: 8px; margin-bottom: 10px;">
          <div style="display: flex; align-items: center; gap: 10px; min-width: 0;">
            ${avatarHtml}
            <div style="min-width: 0; flex: 1;">
              <div class="account-card-title-group" style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                <span class="badge account-card-badge-id" style="background: ${nickBadgeBg}; color: ${nickBadgeColor}; border: 1px solid ${nickBadgeBorder}; font-weight: 700; font-size: 10.5px; flex-shrink: 0;">
                  ${escapeHtml(acc.id.toUpperCase())}
                </span>
                <span class="account-card-role-label" style="font-size: 12px; color: #5c574f; font-weight: 600;">${escapeHtml(acc.name)}</span>
              </div>
              <div class="account-card-name" style="font-size: 15px; color: #171717; font-weight: 700; line-height: 1.25; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(fbName || acc.name)}">
                ${escapeHtml(fbName || (acc.c_user ? `FB ${acc.c_user}` : acc.name))}
              </div>
              <div class="account-card-profile-dir" style="font-size: 10.5px; color: #8c857b; margin-top: 2px; font-family: monospace; word-break: break-all;">
                ${escapeHtml(acc.profile_dir || '')}
              </div>
            </div>
          </div>
          ${isReady ? `
            <span class="badge account-card-status-badge" style="background: ${statusBg}; color: ${statusColor}; border: 1px solid ${statusBorder}; font-size: 11px; font-weight: 600; align-self: flex-start; white-space: normal; text-align: left; line-height: 1.35;">
              <span style="display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: ${dotColor}; margin-right: 5px; flex-shrink: 0;"></span>${escapeHtml(rawStatusLabel)}
            </span>
          ` : (!acc.has_proxy ? `
            <button type="button" class="account-login-prompt-box account-login-needs-proxy" onclick="openAccountAutoLoginModal('${acc.id}')" title="Phải dán & lưu Proxy trước khi đăng nhập cho ${escapeHtml(acc.name)}">
              <span class="account-login-prompt-status">Chưa đăng nhập · Thiếu Proxy</span>
              <span class="account-login-prompt-cta">Bấm vào để dán Proxy trước →</span>
            </button>
          ` : `
            <button type="button" class="account-login-prompt-box" onclick="openLiveBrowserLoginModal('${acc.id}')" title="Bấm vào để đăng nhập tài khoản Facebook cho ${escapeHtml(acc.name)}">
              <span class="account-login-prompt-status">Chưa đăng nhập</span>
              <span class="account-login-prompt-cta">Bấm vào để đăng nhập →</span>
            </button>
          `)}
        </div>

        <div class="account-card-body" style="margin: 10px 0; padding: 10px; background: ${isReady ? '#f6f4ef' : '#ffffff'}; border: 1px solid ${isReady ? '#e2dcd1' : '#e5d2a0'}; border-radius: 12px; font-size: 12px;">
          <div class="account-card-detail-row" style="display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 5px;">
            <span style="color: #5c574f; font-weight: 500; white-space: nowrap;">Tài khoản FB</span>
            ${fbAccountDisplay}
          </div>
          <div class="account-card-persistent-row" style="display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap;">
            <span style="color: #5c574f; font-weight: 500; white-space: nowrap;">Proxy IP</span>
            ${acc.has_proxy
        ? (() => {
          const rawPrev = String(acc.proxy_preview || "");
          const hostPart = (rawPrev.includes("@") ? rawPrev.split("@").pop() : rawPrev.replace(/^https?:\/\//i, "")).split(":")[0];
          return `<span style="color: #365314; background: #eef6df; border: 1px solid #cde2a8; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; white-space: nowrap;" title="${escapeHtml(rawPrev)}">${escapeHtml(hostPart || "IP riêng")}</span>`;
        })()
        : `<span style="color: #7c4409; background: #f4ebd0; border: 1px solid #e5d2a0; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; white-space: nowrap;">IP VPS trực tiếp</span>`}
          </div>
        </div>

        <!-- Action Buttons -->
        <div class="account-card-actions" style="display: flex; flex-direction: column; gap: 6px; margin-top: 10px;">
          ${isReady ? `
            <button class="btn account-btn-main" onclick="openLiveBrowserLoginModal('${acc.id}')" style="width: 100%; font-size: 12.5px; font-weight: 700; padding: 8px 12px; background: #171717; color: #ffffff; border: 1px solid #171717; border-radius: 999px; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 6px;" title="Mở màn hình Chrome thật ngay trên điện thoại / web">
              <span class="btn-text-full">Mở Chrome Live (ĐT / Web)</span><span class="btn-text-short">Chrome Live</span>
            </button>
            <div class="account-btn-row-dual" style="display: flex; gap: 6px; flex-wrap: wrap;">
              <button class="btn btn-secondary" onclick="openAccountAutoLoginModal('${acc.id}')" style="flex: 1; font-size: 11px; padding: 6px 8px; color: #171717; background: #eae6de; border-color: #d6cfc2; font-weight: 600; cursor: pointer; white-space: nowrap;" title="Cài đặt Proxy riêng cho nick">
                <span class="btn-text-full">Proxy</span><span class="btn-text-short">Proxy</span>
              </button>
              <button class="btn btn-secondary account-btn-check" onclick="checkSingleAccountLive('${acc.id}', this)" style="flex: 1; font-size: 11px; padding: 6px 8px; white-space: nowrap;" title="Kiểm tra lại phiên">
                <span class="btn-text-full">Kiểm tra</span><span class="btn-text-short">Kiểm tra</span>
              </button>
            </div>
            ${acc.id !== 'nick1' ? `
              <button class="btn btn-secondary account-btn-join" onclick="openJoinGroupsModalForNick('${acc.id}')" style="width: 100%; font-size: 11.5px; padding: 6px 10px; color: #171717; border-color: #d6cfc2; background: #f6f4ef; font-weight: 600; cursor: pointer;" title="Tự động cho ${escapeHtml(acc.name)} tham gia các nhóm của Nick chính">
                Tham gia nhóm Nick 1
              </button>
            ` : ''}
          ` : `
            <div class="account-btn-row-dual" style="display: flex; gap: 6px; flex-wrap: wrap;">
              <button class="btn btn-secondary" onclick="openAccountAutoLoginModal('${acc.id}')" style="flex: 1; font-size: 11px; font-weight: 600; padding: 6px 8px; color: #171717; background: #ffffff; border-color: #d6cfc2; cursor: pointer; white-space: nowrap;" title="Cài đặt Proxy riêng cho nick">
                <span class="btn-text-full">Proxy</span><span class="btn-text-short">Proxy</span>
              </button>
              <button class="btn btn-secondary account-btn-check" onclick="checkSingleAccountLive('${acc.id}', this)" style="flex: 1; font-size: 11px; padding: 6px 8px; white-space: nowrap;" title="Kiểm tra lại phiên">
                <span class="btn-text-full">Kiểm tra</span><span class="btn-text-short">Kiểm tra</span>
              </button>
            </div>
          `}
          <button class="btn btn-secondary account-btn-posts" onclick="viewNickPostedPosts('${acc.id}', '${escapeHtml(acc.name)}')" style="width: 100%; font-size: 11px; padding: 6px 10px; color: #365314; background: #eef6df; border-color: #cde2a8; font-weight: 700; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 4px;" title="Xem các link bài viết mà nick này đã đăng">
            <span class="btn-text-full">Bài viết đã đăng ↗</span><span class="btn-text-short">Bài đã đăng ↗</span>
          </button>
          ${idx >= 3 ? `
            <div style="display: flex; justify-content: flex-end; margin-top: 2px;">
              <button type="button" class="btn btn-secondary btn-sm account-btn-del" onclick="deleteAccountConfirm('${acc.id}', '${escapeHtml(acc.name)}')" style="color: #ffffff; border-color: #b91c1c; background: #dc2626; font-size: 11px; padding: 4px 10px; width: 100%; display: flex; align-items: center; justify-content: center; gap: 5px;">
                Xóa tài khoản
              </button>
            </div>
          ` : ''}
        </div>
      </div>
    `;
  }).join("");

  container.innerHTML = accountGhostCardHtml + accountsHtml;
}

function openAddNewAccountModal() {
  const modal = document.getElementById("modalAddNewAccount");
  if (!modal) return;
  modal.classList.add("open");
  modal.style.display = "flex";
  const nextIdx = (ACCOUNTS_STATE || []).length + 1;
  const nameInput = document.getElementById("newAccName");
  if (nameInput) {
    nameInput.value = `Nick ${nextIdx} (Vệ tinh ${nextIdx - 1})`;
    setTimeout(() => nameInput.focus(), 120);
  }
}

function closeAddNewAccountModal() {
  const modal = document.getElementById("modalAddNewAccount");
  if (!modal) return;
  modal.classList.remove("open");
  modal.style.display = "none";
}

async function submitAddNewAccount() {
  const name = (document.getElementById("newAccName")?.value || "").trim();

  if (!name) {
    showToast("Vui lòng nhập tên hiển thị gợi nhớ cho nick mới!", "warning");
    document.getElementById("newAccName")?.focus();
    return;
  }

  showToast(`⏳ Đang khởi tạo hồ sơ trình duyệt riêng biệt cho ${name}...`, "info");

  try {
    const res = await fetch("/api/accounts/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: name
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message, "success");
      closeAddNewAccountModal();
      const nameInput = document.getElementById("newAccName");
      if (nameInput) nameInput.value = "";
      await loadAccounts();
    } else {
      showToast(data.message || "Lỗi khi tạo nick mới", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

async function deleteAccountConfirm(accountId, accountName) {
  if (!confirm(`Bạn có chắc chắn muốn xóa tài khoản '${accountName}' (${accountId.toUpperCase()}) không? Thao tác này sẽ xóa hồ sơ profile tương ứng.`)) {
    return;
  }
  showToast(`⏳ Đang xóa ${accountName}...`, "info");
  try {
    const res = await fetch("/api/accounts/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message, "success");
      await loadAccounts();
    } else {
      showToast(data.message || "Lỗi khi xóa", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

async function openImportCookieModalForNick(accountId, accountName) {
  const cookieStr = prompt(`🍪 NẠP COOKIE CHO ${accountName.toUpperCase()}:\n\nHướng dẫn:\n1. Mở Facebook của Nick này trên máy tính của bạn.\n2. Mở F12 -> Application (Ứng dụng) -> Cookies -> https://www.facebook.com\n3. Lấy 2 giá trị 'c_user' và 'xs' (hoặc dán nguyên chuỗi cookie dạng: c_user=...; xs=...):\n\nNhập c_user hoặc dán chuỗi cookie vào đây:`);
  if (!cookieStr) return;

  let cUser = "", xs = "";
  const trimmed = cookieStr.trim();
  if (trimmed.includes("c_user=") || trimmed.includes("xs=")) {
    // Chuỗi cookie nguyên vẹn
  } else if (/^\d{10,20}$/.test(trimmed)) {
    cUser = trimmed;
    xs = prompt(`Nhập tiếp giá trị 'xs' (token phiên) của tài khoản:`);
    if (!xs) return;
  }

  showToast(`⏳ Đang nạp cookie cho ${accountId.toUpperCase()} và xác thực với Facebook...`, "info");
  try {
    const res = await fetch("/api/accounts/import-cookie", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account_id: accountId,
        c_user: cUser,
        xs: xs,
        cookie_str: (!cUser ? trimmed : "")
      })
    });
    const data = await res.json();
    if (res.ok && data.status === "ok") {
      showToast(data.message, "success");
      await loadAccounts();
    } else {
      showToast(data.message || "Không thể nạp cookie!", "error");
    }
  } catch (err) {
    showToast("Lỗi nạp cookie: " + (err.message || err), "error");
  }
}

async function openAccountNativeChrome(accountId, targetUrl = "") {
  try {
    const payload = { account_id: accountId, target_url: targetUrl || "https://www.facebook.com" };

    // Ưu tiên gọi trực tiếp server trên máy Mac (http://127.0.0.1:8501) để bật ứng dụng Google Chrome với Profile riêng
    let opened = false;
    try {
      const resLocal = await fetch("http://127.0.0.1:8501/api/accounts/login-native", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const dataLocal = await resLocal.json();
      if (dataLocal.status === "ok") opened = true;
    } catch (e) {
      // Fallback gọi endpoint tương đối nếu đang chạy trực tiếp trên máy Mac
      try {
        const data = await safeFetchJson("/api/accounts/login-native", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        if (data.status === "ok") opened = true;
      } catch (e2) { }
    }

    if (opened) {
      showToast(`🚀 Đã mở cửa sổ Google Chrome độc lập cho ${accountId.toUpperCase()}! Mỗi nick chạy trên 1 Profile riêng biệt không đụng nhau.`, "success");
    } else {
      showToast(`⚠️ Không thể mở Chrome tự động. Vui lòng click đúp file [MO_CHROME_${accountId.toUpperCase()}.command] trong thư mục tyrabisa trên Mac nhé!`, "warning");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

function openFacebookForAccount(accId) {
  try {
    navigator.clipboard.writeText(accId);
  } catch (e) { }
  openAccountNativeChrome(accId, "https://www.facebook.com");
}

async function checkSingleAccountLive(accountId, btnEl) {
  let origText = "";
  if (btnEl) {
    origText = btnEl.innerHTML;
    btnEl.disabled = true;
    btnEl.innerHTML = "⏳ Đang kiểm tra...";
  }
  try {
    const data = await safeFetchJson("/api/accounts/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId })
    });
    if (data.status === "ok") {
      await loadAccounts();
      const res = (data.results || []).find(r => r.account_id === accountId);
      if (res && res.alive) {
        showToast(`🟢 ${accountId.toUpperCase()}: Phiên Facebook đang HOẠT ĐỘNG TỐT!`, "success");
      } else {
        showToast((res && res.reason) || `🔴 ${accountId.toUpperCase()}: Phiên đã HẾT HẠN! Vui lòng mở Đăng nhập ĐT / Chrome Live.`, "warning");
      }
    }
  } catch (err) {
    showToast(`Lỗi kiểm tra: ${err.message || err}`, "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origText;
    }
  }
}

async function checkAllAccountsLive() {
  showToast("🔍 Đang kiểm tra đăng nhập tất cả các tài khoản...", "info");
  try {
    const data = await safeFetchJson("/api/accounts/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    });
    if (data.status === "ok") {
      await loadAccounts();
      const alive = data.alive_count || 0;
      const total = data.total || 3;
      if (alive === total) {
        showToast(`🟢 Tất cả ${total}/${total} tài khoản đều đang hoạt động tốt!`, "success");
      } else if (alive > 0) {
        showToast(`⚠️ Có ${alive}/${total} tài khoản đang hoạt động. Các tài khoản còn lại đã hết hạn.`, "warning");
      } else {
        showToast(`🔴 Cả ${total} tài khoản đều đã hết hạn. Vui lòng mở Chrome Live đăng nhập lại.`, "warning");
      }
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

function togglePasswordVisibility(inputId, btn) {
  const el = document.getElementById(inputId);
  if (!el) return;
  if (el.type === "password") {
    el.type = "text";
    if (btn) btn.innerHTML = "🙈";
  } else {
    el.type = "password";
    if (btn) btn.innerHTML = "👁️";
  }
}

function openExtensionGuideModal(accountId) {
  openModal("modalExtensionSyncGuide");
}

function openAccountAutoLoginModal(accountId) {
  const acc = ACCOUNTS_STATE.find(a => a.id === accountId);
  if (!acc) return;

  const idInput = document.getElementById("autoLoginAccountId");
  const titleEl = document.getElementById("txtAutoLoginModalTitle");
  const accInput = document.getElementById("inputAutoLoginAccount");
  const pwdInput = document.getElementById("inputAutoLoginPassword");
  const faInput = document.getElementById("inputAutoLogin2FA");
  const proxyInput = document.getElementById("inputAutoLoginProxy");
  const chkEnabled = document.getElementById("chkAutoLoginEnabled");
  const badgePwd = document.getElementById("badgeHasPassword");
  const badge2FA = document.getElementById("badgeHas2FA");
  const badgeProxy = document.getElementById("badgeHasProxy");

  if (idInput) idInput.value = acc.id;
  if (titleEl) titleEl.textContent = `Cài Đặt Proxy · ${acc.name}`;
  if (accInput) accInput.value = acc.fb_account || "";
  if (pwdInput) pwdInput.value = "";
  if (faInput) faInput.value = acc.two_factor_secret_preview || "";
  if (proxyInput) proxyInput.value = acc.proxy_preview || "";
  if (chkEnabled) chkEnabled.checked = acc.auto_login_enabled !== false;
  if (badgePwd) badgePwd.style.display = acc.has_password ? "inline-block" : "none";
  if (badge2FA) badge2FA.style.display = acc.has_2fa ? "inline-block" : "none";
  if (badgeProxy) badgeProxy.style.display = acc.has_proxy ? "inline-block" : "none";

  openModal("modalAccountAutoLogin");
}

async function testAccountProxyFromModal(btnEl) {
  const accountId = document.getElementById("autoLoginAccountId")?.value;
  const proxyVal = document.getElementById("inputAutoLoginProxy")?.value?.trim() || "";
  const orig = btnEl ? btnEl.innerHTML : "";
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = "⏳ Đang thử...";
  }
  try {
    const data = await safeFetchJson("/api/accounts/proxy/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId, proxy: proxyVal })
    });
    showToast(data.message || "Proxy OK!", "success");
  } catch (err) {
    showToast(err.message || "Proxy lỗi!", "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = orig;
    }
  }
}
window.testAccountProxyFromModal = testAccountProxyFromModal;

async function saveAccountAutoLogin() {
  const accountId = document.getElementById("autoLoginAccountId")?.value;
  const fbAccount = document.getElementById("inputAutoLoginAccount")?.value?.trim();
  const fbPassword = document.getElementById("inputAutoLoginPassword")?.value?.trim();
  const twoFactorSecret = document.getElementById("inputAutoLogin2FA")?.value?.trim();
  const proxyVal = document.getElementById("inputAutoLoginProxy")?.value?.trim();
  const autoLoginEnabled = document.getElementById("chkAutoLoginEnabled")?.checked;

  if (!accountId) return;

  const btn = document.getElementById("btnSaveAutoLogin");
  let origText = "";
  if (btn) {
    origText = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = "⏳ Đang lưu...";
  }

  try {
    const payload = { account_id: accountId };
    if (fbAccount !== undefined) payload.fb_account = fbAccount;
    if (autoLoginEnabled !== undefined) payload.auto_login_enabled = autoLoginEnabled;
    if (fbPassword) payload.fb_password = fbPassword;
    if (twoFactorSecret && !twoFactorSecret.includes("***")) {
      payload.two_factor_secret = twoFactorSecret;
    }
    if (proxyVal !== undefined && !proxyVal.includes("***")) {
      payload.proxy = proxyVal;
    }

    const data = await safeFetchJson("/api/accounts/credentials", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (data.status === "ok") {
      const savedAcc = ACCOUNTS_STATE.find(a => a.id === accountId);
      const needsLoginAfterProxy = savedAcc && !(savedAcc.status === "ready" && savedAcc.is_logged_in !== false) && proxyVal && !proxyVal.includes("***");
      showToast(
        needsLoginAfterProxy
          ? "✅ Đã lưu Proxy! Bây giờ bạn có thể bấm vào ô 'Chưa đăng nhập' để đăng nhập."
          : (data.message || "Đã lưu cấu hình Proxy!"),
        "success"
      );
      closeModal("modalAccountAutoLogin");
      await loadAccounts();
    } else {
      showToast(data.message || "Lỗi lưu cấu hình", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origText;
    }
  }
}

let LIVE_LOGIN_POLL_TIMER = null;
let LIVE_LOGIN_CURRENT_ACCOUNT = "";
let LIVE_LOGIN_MOBILE_MODE = false;
let LIVE_LOGIN_AUTO_REFRESHED = false;

async function openLiveBrowserLoginModal(accountId, overrideMobile = null) {
  const isMobile = (overrideMobile !== null) ? Boolean(overrideMobile) : (window.innerWidth <= 768);
  LIVE_LOGIN_CURRENT_ACCOUNT = accountId;
  LIVE_LOGIN_MOBILE_MODE = isMobile;
  LIVE_LOGIN_AUTO_REFRESHED = false;

  const acc = ACCOUNTS_STATE.find(a => a.id === accountId);
  const isReady = Boolean(acc && acc.status === "ready" && acc.is_logged_in !== false);
  if (acc && !isReady && !acc.has_proxy) {
    showToast(`⚠️ ${acc.name} chưa gắn Proxy! Hãy dán & lưu Proxy trước mới đăng nhập được.`, "warning");
    openAccountAutoLoginModal(accountId);
    return;
  }
  const titleEl = document.getElementById("liveBrowserModalTitle");
  const statusEl = document.getElementById("liveBrowserStatusBadge");
  const proxyEl = document.getElementById("liveBrowserProxyBadge");
  const toggleBtn = document.getElementById("btnToggleLiveMode");
  const loadingEl = document.getElementById("liveBrowserLoadingOverlay");
  const loadingTxt = document.getElementById("liveBrowserLoadingText");
  const iframe = document.getElementById("liveBrowserIframe");

  if (titleEl) titleEl.textContent = `${isMobile ? '📱' : '🖥️'} Live: ${acc ? acc.name : accountId.toUpperCase()}`;
  if (toggleBtn) toggleBtn.textContent = isMobile ? "🖥️ Đổi sang PC" : "📱 Bản ĐT (m.fb)";
  if (statusEl) {
    statusEl.textContent = isMobile ? "⏳ Đang mở m.facebook..." : "⏳ Đang mở Chrome...";
    statusEl.style.background = "rgba(245, 158, 11, 0.2)";
    statusEl.style.color = "#fbbf24";
  }
  if (proxyEl) proxyEl.style.display = "none";
  if (loadingEl) loadingEl.style.display = "flex";
  if (loadingTxt) loadingTxt.textContent = `Đang mở ${isMobile ? 'm.facebook.com (giao diện ĐT)' : 'www.facebook.com (PC)'} cho ${accountId.toUpperCase()}...`;
  if (iframe) iframe.src = "about:blank";

  openModal("modalLiveBrowserLogin");

  try {
    const startReqPayload = JSON.stringify({
      account_id: accountId,
      mobile_mode: isMobile,
      target_url: isMobile ? "https://m.facebook.com/" : "https://www.facebook.com/"
    });
    let data = null;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        data = await safeFetchJson("/api/accounts/live-login/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: startReqPayload
        });
        break;
      } catch (reqErr) {
        const msg = String(reqErr?.message || reqErr || "");
        const isTransientNetErr = /load failed|failed to fetch|networkerror|aborted/i.test(msg);
        if (attempt === 0 && isTransientNetErr) {
          await new Promise(r => setTimeout(r, 500));
          continue;
        }
        throw reqErr;
      }
    }
    if (proxyEl) {
      proxyEl.style.display = "inline-block";
      proxyEl.textContent = data.has_proxy ? `🌐 Proxy: ${data.proxy_server}` : "⚠️ Chưa gắn Proxy";
    }
    if (iframe && data.novnc_url) {
      iframe.onload = () => {
        try {
          const doc = iframe.contentDocument || iframe.contentWindow?.document;
          const bar = doc?.getElementById("noVNC_status_bar");
          if (bar) bar.style.display = "none";
          const screen = doc?.getElementById("noVNC_screen");
          if (screen) screen.style.height = "100%";
        } catch (_) { }
      };
      iframe.src = data.novnc_url;
    }
    setTimeout(() => {
      if (loadingEl) loadingEl.style.display = "none";
    }, 1500);

    if (LIVE_LOGIN_POLL_TIMER) clearInterval(LIVE_LOGIN_POLL_TIMER);
    pollLiveBrowserStatus();
    LIVE_LOGIN_POLL_TIMER = setInterval(pollLiveBrowserStatus, 3000);
  } catch (err) {
    if (loadingTxt) {
      loadingTxt.innerHTML = `❌ ${escapeHtml(err.message || String(err))}<br><button type="button" class="btn btn-primary btn-sm" style="margin-top: 10px;" onclick="openLiveBrowserLoginModal('${escapeHtml(accountId)}', ${isMobile})">🔄 Thử mở lại</button>`;
    }
    showToast(`Không mở được Live Browser: ${err.message || err}`, "error");
  }
}
window.openLiveBrowserLoginModal = openLiveBrowserLoginModal;

function toggleLiveBrowserMobileMode() {
  if (!LIVE_LOGIN_CURRENT_ACCOUNT) return;
  openLiveBrowserLoginModal(LIVE_LOGIN_CURRENT_ACCOUNT, !LIVE_LOGIN_MOBILE_MODE);
}
window.toggleLiveBrowserMobileMode = toggleLiveBrowserMobileMode;

async function pollLiveBrowserStatus() {
  const statusEl = document.getElementById("liveBrowserStatusBadge");
  if (!statusEl) return;
  try {
    const data = await safeFetchJson("/api/accounts/live-login/status");
    if (!data.active) {
      statusEl.textContent = "⚪ Đã đóng";
      statusEl.style.background = "rgba(148, 163, 184, 0.2)";
      statusEl.style.color = "#cbd5e1";
      return;
    }
    if (data.logged_in && data.c_user) {
      statusEl.textContent = data.auto_saved
        ? `🟢 Đã đăng nhập & lưu phiên (UID: ${data.c_user})`
        : `🟢 Đã đăng nhập (UID: ${data.c_user}) — Bấm Lưu Phiên!`;
      statusEl.style.background = "rgba(16, 185, 129, 0.22)";
      statusEl.style.color = "#34d399";
      if (data.auto_saved && !LIVE_LOGIN_AUTO_REFRESHED) {
        LIVE_LOGIN_AUTO_REFRESHED = true;
        await loadAccounts();
      }
    } else if (data.c_user) {
      statusEl.textContent = `🟠 Đang xác minh bước 2 (UID: ${data.c_user})`;
      statusEl.style.background = "rgba(245, 158, 11, 0.2)";
      statusEl.style.color = "#fbbf24";
    } else {
      statusEl.textContent = "🔴 Chưa đăng nhập";
      statusEl.style.background = "rgba(239, 68, 68, 0.2)";
      statusEl.style.color = "#f87171";
    }
  } catch (_) { }
}

async function sendTextToLiveBrowser(pressEnter = false) {
  const inp = document.getElementById("liveRemoteTextInput");
  const textVal = inp ? inp.value : "";
  if (!textVal && !pressEnter) {
    showToast("Hãy nhập chữ / SĐT / mã OTP vào ô bên trái trước rồi bấm Gửi.", "info");
    if (inp) inp.focus();
    return;
  }
  try {
    const data = await safeFetchJson("/api/accounts/live-login/send-text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: textVal, press_enter: Boolean(pressEnter) })
    });
    if (data && data.status === "warning") {
      showToast(data.message || "Chưa chọn ô nhập liệu trên Facebook.", "warning");
      return;
    }
    if (inp && textVal) inp.value = "";
    showToast(pressEnter ? "✅ Đã gửi & nhấn Enter!" : "✅ Đã gõ vào trình duyệt Live!", "success");
  } catch (err) {
    showToast(err.message || "Lỗi gửi chữ", "error");
  }
}
window.sendTextToLiveBrowser = sendTextToLiveBrowser;

async function sendBackspaceToLiveBrowser() {
  try {
    await safeFetchJson("/api/accounts/live-login/send-text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: "", press_enter: false, backspace_count: 1 })
    });
  } catch (_) { }
}
window.sendBackspaceToLiveBrowser = sendBackspaceToLiveBrowser;

async function scrollLiveBrowser(direction = "down") {
  try {
    await safeFetchJson("/api/accounts/live-login/scroll", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ direction, amount: 460 })
    });
  } catch (err) {
    showToast(err.message || "Lỗi cuộn trang", "error");
  }
}
window.scrollLiveBrowser = scrollLiveBrowser;

async function autoFillLiveBrowserLogin(btnEl) {
  const orig = btnEl ? btnEl.innerHTML : "";
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = "⏳ Đang điền...";
  }
  try {
    const data = await safeFetchJson("/api/accounts/live-login/auto-fill", { method: "POST" });
    showToast(data.message || "Đã điền!", data.status === "warning" ? "warning" : "success");
  } catch (err) {
    showToast(err.message || "Lỗi điền tự động", "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = orig;
    }
  }
}
window.autoFillLiveBrowserLogin = autoFillLiveBrowserLogin;

async function saveAndCloseLiveBrowserLogin(btnEl) {
  const orig = btnEl ? btnEl.innerHTML : "";
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.innerHTML = "⏳ Đang lưu phiên...";
  }
  try {
    const data = await safeFetchJson("/api/accounts/live-login/save-and-close", { method: "POST" });
    if (data.status === "ok") {
      showToast(data.message || "Đã lưu phiên thành công!", "success");
      if (LIVE_LOGIN_POLL_TIMER) {
        clearInterval(LIVE_LOGIN_POLL_TIMER);
        LIVE_LOGIN_POLL_TIMER = null;
      }
      const iframe = document.getElementById("liveBrowserIframe");
      if (iframe) iframe.src = "about:blank";
      closeModal("modalLiveBrowserLogin");
      await loadAccounts();
    } else {
      showToast(data.message || "Chưa phát hiện phiên đăng nhập.", "warning");
    }
  } catch (err) {
    showToast(err.message || "Lỗi lưu phiên", "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = orig;
    }
  }
}
window.saveAndCloseLiveBrowserLogin = saveAndCloseLiveBrowserLogin;

async function closeLiveBrowserLoginModal() {
  if (LIVE_LOGIN_POLL_TIMER) {
    clearInterval(LIVE_LOGIN_POLL_TIMER);
    LIVE_LOGIN_POLL_TIMER = null;
  }
  const iframe = document.getElementById("liveBrowserIframe");
  if (iframe) iframe.src = "about:blank";
  closeModal("modalLiveBrowserLogin");
  try {
    const resp = await fetch("/api/accounts/live-login/stop", { method: "POST" });
    if (resp.ok) {
      const data = await resp.json().catch(() => ({}));
      if (data && data.auto_saved && data.c_user) {
        showToast(data.message || `🎉 Đã tự lưu phiên (UID: ${data.c_user})!`, "success");
      }
    }
  } catch (_) { }
  try {
    await loadAccounts();
  } catch (_) { }
}
window.closeLiveBrowserLoginModal = closeLiveBrowserLoginModal;

async function testAccountAutoLogin() {
  const accountId = document.getElementById("autoLoginAccountId")?.value;
  if (!accountId) return;

  // First save if fields were changed
  await saveAccountAutoLogin();

  const btn = document.getElementById("btnTestAutoLogin");
  let origText = "";
  if (btn) {
    origText = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = "⏳ Đang tự đăng nhập ngầm...";
  }

  showToast(`🚀 Đang khởi động Playwright tự động đăng nhập cho ${accountId.toUpperCase()}... Vui lòng theo dõi Terminal!`, "info");

  try {
    const data = await safeFetchJson("/api/accounts/auto-login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId, headless: true })
    });

    if (data.status === "ok") {
      showToast(data.message || "🎉 Đăng nhập tự động thành công!", "success");
      await loadAccounts();
      closeModal("modalAccountAutoLogin");
    } else {
      showToast(data.message || "❌ Tự động đăng nhập chưa thành công", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origText;
    }
  }
}

async function testAccountAutoLoginDirect(accountId, btnEl) {
  let origText = "";
  if (btnEl) {
    origText = btnEl.innerHTML;
    btnEl.disabled = true;
    btnEl.innerHTML = "⏳ Đang đăng nhập...";
  }

  showToast(`🚀 Đang tự động đăng nhập ngầm cho ${accountId.toUpperCase()}... Theo dõi Terminal!`, "info");

  try {
    const data = await safeFetchJson("/api/accounts/auto-login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accountId, headless: true })
    });

    if (data.status === "ok") {
      showToast(data.message || "🎉 Đăng nhập tự động thành công!", "success");
      await loadAccounts();
      if (document.getElementById("modalMatrixPreflight")?.classList?.contains("active")) {
        const slotInput = document.getElementById("preflightSlotId");
        if (slotInput) await loadPreflightAuditData(slotInput.value);
      }
    } else {
      showToast(data.message || "Chưa thể tự động đăng nhập", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.innerHTML = origText;
    }
  }
}

async function promptSwapAccounts() {
  const choice = prompt("Chọn cặp tài khoản bạn muốn đổi chỗ cho nhau:\n1. Đổi chỗ Nick 1 (Chính) ⇄ Nick 2 (Vệ tinh 1)\n2. Đổi chỗ Nick 2 ⇄ Nick 3\n3. Đổi chỗ Nick 1 ⇄ Nick 3\n\nNhập 1, 2 hoặc 3 rồi bấm OK:", "1");
  if (!choice) return;
  let id1 = "nick1", id2 = "nick2";
  if (choice.trim() === "2") {
    id1 = "nick2"; id2 = "nick3";
  } else if (choice.trim() === "3") {
    id1 = "nick1"; id2 = "nick3";
  }
  await swapAccounts(id1, id2);
}

async function swapAccounts(id1, id2) {
  showToast(`⏳ Đang hoán đổi vị trí ${id1.toUpperCase()} ⇄ ${id2.toUpperCase()}...`, "info");
  try {
    const data = await safeFetchJson("/api/accounts/swap", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id1, id2 })
    });
    if (data.status === "ok") {
      ACCOUNTS_STATE = data.accounts || [];
      renderAccountsCards();
      renderKpiProgressCharts((STATE && STATE.tracker && STATE.tracker.results) || []);
      showToast(data.message || "Đã hoán đổi tài khoản thành công!", "success");
    } else {
      showToast(data.message || "Lỗi khi đổi chỗ", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}


// =========================================================================
// ENTERPRISE MARKETING MATRIX (4 GOLDEN SLOTS & 24/24 SCHEDULING)
// =========================================================================

let MATRIX_STATE = {
  is_active: false,
  auto_cron_enabled: false,
  slots: []
};

async function loadMatrixConfig() {
  try {
    // Luôn đảm bảo nạp danh sách mẫu mới nhất trước khi render ma trận
    if (!STATE.templates || STATE.templates.length === 0) {
      await loadTemplates();
    }
    const res = await fetch("/api/matrix");
    const data = await res.json();
    if (data.status === "ok") {
      MATRIX_STATE = data.config || {};
      updateMatrixStatusBar(data.next_slot);
      renderMatrixSlots();
    }
  } catch (err) {
    console.error("Lỗi tải ma trận:", err);
  }
}

function updateMatrixStatusBar(nextSlotInfo) {
  const badge = document.getElementById("matrixCronBadge");
  const btn = document.getElementById("btnToggleMatrixCron");
  const nextTxt = document.getElementById("matrixNextSlotText");

  const isCronOn = MATRIX_STATE.auto_cron_enabled;

  if (badge) {
    if (isCronOn) {
      badge.style.background = "#ecfdf5";
      badge.style.border = "1px solid #a7f3d0";
      badge.style.color = "#047857";
      badge.style.padding = "4px 10px";
      badge.style.borderRadius = "9999px";
      badge.style.fontWeight = "600";
      badge.style.fontSize = "12px";
      badge.style.display = "inline-flex";
      badge.style.alignItems = "center";
      badge.style.gap = "6px";
      badge.innerHTML = `<span style="width: 7px; height: 7px; border-radius: 50%; background: #10b981; display: inline-block;"></span> Tự động 24/24: Đang Bật`;
    } else {
      badge.style.background = "#f1f5f9";
      badge.style.border = "1px solid #cbd5e1";
      badge.style.color = "#475569";
      badge.style.padding = "4px 10px";
      badge.style.borderRadius = "9999px";
      badge.style.fontWeight = "600";
      badge.style.fontSize = "12px";
      badge.style.display = "inline-flex";
      badge.style.alignItems = "center";
      badge.style.gap = "6px";
      badge.innerHTML = `<span style="width: 7px; height: 7px; border-radius: 50%; background: #94a3b8; display: inline-block;"></span> Tự động 24/24: Đang Tắt`;
    }
  }

  if (btn) {
    if (isCronOn) {
      btn.innerHTML = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="margin-right: 4px;"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/></svg> Tắt tự động 24/24`;
      btn.className = "btn btn-danger btn-sm";
      btn.style.boxShadow = "none";
    } else {
      btn.innerHTML = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="margin-right: 4px;"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg> Bật tự động 24/24`;
      btn.className = "btn btn-primary btn-sm";
      btn.style.boxShadow = "none";
    }
  }

  if (nextTxt && nextSlotInfo) {
    nextTxt.innerHTML = `<span style="display: inline-flex; align-items: center; gap: 4px; color: #475569;"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg> Khung giờ vàng tiếp: <strong style="color: #0f172a;">${escapeHtml(nextSlotInfo.label || '')}</strong> · ${escapeHtml(nextSlotInfo.countdown_text || '')}</span>`;
  }
}

function getSlotMeta(slot) {
  if (slot.id === "morning") {
    return {
      iconSvg: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #f59e0b;"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>`,
      name: "Sáng",
      presets: ["08:00", "08:30", "09:00", "09:30", "10:00"]
    };
  }
  if (slot.id === "noon") {
    return {
      iconSvg: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #eab308;"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>`,
      name: "Trưa",
      presets: ["11:15", "11:30", "11:45", "12:00", "12:30"]
    };
  }
  if (slot.id === "afternoon") {
    return {
      iconSvg: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #f97316;"><path d="M12 10V2"/><path d="m4.93 10.93 1.41 1.41"/><path d="M2 18h2"/><path d="M20 18h2"/><path d="m19.07 10.93-1.41 1.41"/><path d="M22 22H2"/><path d="m16 6-4 4-4-4"/><path d="M16 18a4 4 0 0 0-8 0"/></svg>`,
      name: "Chiều",
      presets: ["14:30", "15:00", "15:30", "16:00", "16:30"]
    };
  }
  if (slot.id === "evening") {
    return {
      iconSvg: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #6366f1;"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>`,
      name: "Tối",
      presets: ["18:30", "19:00", "19:30", "20:00", "20:30"]
    };
  }

  // Khung tự chọn
  let name = slot.name || "Khung";
  if (slot.label) {
    const raw = slot.label.split("(")[0].trim();
    name = raw.replace(/^[\p{Extended_Pictographic}\p{Emoji}\s]+/u, "").trim() || name;
  }
  const iconSvg = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #f59e0b;"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`;
  return { iconSvg, name, presets: ["07:30", "10:30", "14:00", "17:30", "21:30"] };
}

function recalculateClientNextSlot() {
  const slots = MATRIX_STATE.slots || [];
  const now = new Date();
  const currentMin = now.getHours() * 60 + now.getMinutes();

  const parsed = [];
  for (const s of slots) {
    if (s.enabled === false) continue;
    const parts = (s.time || "09:00").split(":");
    const h = parseInt(parts[0], 10);
    const m = parseInt(parts[1], 10);
    if (!isNaN(h) && !isNaN(m)) {
      parsed.push({ min: h * 60 + m, slot: s });
    }
  }
  parsed.sort((a, b) => a.min - b.min);

  if (parsed.length === 0) {
    updateMatrixStatusBar({ label: "Chưa kích hoạt khung nào", countdown_text: "" });
    return;
  }

  for (const item of parsed) {
    if (item.min > currentMin) {
      const diff = item.min - currentMin;
      const hLeft = Math.floor(diff / 60);
      const mLeft = diff % 60;
      updateMatrixStatusBar({
        label: item.slot.label,
        countdown_text: `Sau ${hLeft}h ${mLeft}m (${item.slot.time})`
      });
      return;
    }
  }

  // Next day morning
  const first = parsed[0];
  const diff = (24 * 60 - currentMin) + first.min;
  const hLeft = Math.floor(diff / 60);
  const mLeft = diff % 60;
  updateMatrixStatusBar({
    label: first.slot.label,
    countdown_text: `Sáng mai lúc ${first.slot.time} (còn ${hLeft}h ${mLeft}m)`
  });
}

let matrixAutoSaveTimer = null;

function updateMatrixSlotTime(slotId, newTime, reRender = false) {
  if (!newTime) return;
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (!slot) return;

  slot.time = newTime;
  const meta = getSlotMeta(slot);
  slot.label = `${meta.icon} ${meta.name} (${newTime})`;

  recalculateClientNextSlot();

  const saveBtn = document.querySelector("button[onclick='saveMatrixSettings()']");
  if (saveBtn) {
    saveBtn.style.boxShadow = "0 0 12px #f59e0b";
    saveBtn.style.borderColor = "#f59e0b";
    saveBtn.innerHTML = "💾 Lưu Giờ Mới...";
  }

  if (matrixAutoSaveTimer) clearTimeout(matrixAutoSaveTimer);
  matrixAutoSaveTimer = setTimeout(() => {
    saveMatrixSettings(true);
  }, 1000);

  if (reRender) {
    renderMatrixSlots();
  }
}

function updateMatrixSlotName(slotId, newName) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (!slot) return;
  const cleanName = (newName || "").trim() || "Khung Giờ";
  slot.name = cleanName;
  const meta = getSlotMeta(slot);
  slot.label = `${meta.icon} ${cleanName} (${slot.time || '09:00'})`;
  recalculateClientNextSlot();
  if (matrixAutoSaveTimer) clearTimeout(matrixAutoSaveTimer);
  matrixAutoSaveTimer = setTimeout(() => {
    saveMatrixSettings(true);
  }, 1000);
}

function isTemplateInDistrict(template, targetDistrict) {
  if (!template || !targetDistrict) return false;

  const targetDist = String(targetDistrict).trim();
  const numMatch = targetDist.match(/\d+/);

  // 1. Kiểm tra thuộc tính district của template nếu có (ưu tiên chuẩn xác tuyệt đối)
  if (template.district && template.district !== "Chưa phân loại") {
    const tDist = String(template.district).trim();
    if (numMatch) {
      const tNum = (tDist.match(/\d+/) || [])[0];
      return tNum === numMatch[0];
    } else {
      const baseTarget = targetDist.toLowerCase().replace(/quận\s*/i, '').trim();
      return tDist.toLowerCase().includes(baseTarget);
    }
  }

  // 2. So khớp trên tên template (name)
  if (template.name) {
    const nameStr = template.name.toLowerCase();
    if (numMatch) {
      const targetNum = numMatch[0];
      const re = new RegExp(`(?:quận|quan|q[.\\s]*)\\s*0?${targetNum}(?!\\d)`, 'i');
      if (re.test(nameStr)) return true;
    } else {
      const baseTarget = targetDist.toLowerCase().replace(/quận\s*/i, '').trim();
      if (baseTarget && nameStr.includes(baseTarget)) return true;
    }
  }

  return false;
}

function getNickColorPalette(nickId) {
  const colorMap = {
    nick1: "#171717",
    nick2: "#4f772d",
    nick3: "#b46914",
    nick4: "#3d5a58",
    nick5: "#9a5b13",
    nick6: "#c8372d",
    nick7: "#6f6a61",
    nick8: "#4a5568"
  };
  const key = (nickId || "").toLowerCase();
  if (colorMap[key]) return colorMap[key];
  const colors = ["#171717", "#4f772d", "#b46914", "#3d5a58", "#9a5b13", "#c8372d", "#6f6a61", "#4a5568"];
  const num = parseInt(key.replace(/\D/g, ""), 10);
  if (!isNaN(num) && num > 0) return colors[(num - 1) % colors.length];
  return "#6f6a61";
}

function findDefaultTemplateForDistrict(dist) {
  const templates = STATE.templates || [];
  const matched = templates.filter(t => isTemplateInDistrict(t, dist));
  return matched.length > 0 ? matched[0].name : "";
}

function addNewMatrixSlot() {
  const currentSlots = MATRIX_STATE.slots || [];
  const count = currentSlots.length + 1;
  const newId = "slot_" + Date.now();
  const defaultTime = "21:30";

  const accounts = (ACCOUNTS_STATE && ACCOUNTS_STATE.length > 0) ? ACCOUNTS_STATE : [
    { id: "nick1", name: "Nick 1" },
    { id: "nick2", name: "Nick 2" },
    { id: "nick3", name: "Nick 3" }
  ];
  const defaultDistricts = ["Quận 1", "Quận 3", "Quận 10", "Bình Thạnh", "Phú Nhuận", "Tân Bình", "Quận 4", "Quận 7", "Thủ Đức", "Gò Vấp"];

  const rotations = accounts.map((acc, idx) => {
    const dist = defaultDistricts[idx % defaultDistricts.length];
    return {
      district: dist,
      nick_id: acc.id,
      template_name: findDefaultTemplateForDistrict(dist),
      max_groups: 10
    };
  });

  const newSlot = {
    id: newId,
    time: defaultTime,
    label: `⭐ Khung ${count} (${defaultTime})`,
    name: `Khung ${count}`,
    enabled: true,
    rotations: rotations,
    isNew: true
  };

  currentSlots.unshift(newSlot);
  MATRIX_STATE.slots = currentSlots;
  renderMatrixSlots();
  recalculateClientNextSlot();
  saveMatrixSettings(false);
  showToast(`✨ Đã thêm Khung mới ở góc trên bên phải!`, "success");

  setTimeout(() => {
    const cardEl = document.getElementById(`slotCard_${newId}`);
    if (cardEl) {
      cardEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, 100);

  setTimeout(() => {
    delete newSlot.isNew;
    const cardEl = document.getElementById(`slotCard_${newId}`);
    if (cardEl) {
      cardEl.classList.remove("slot-just-added");
      const badge = cardEl.querySelector(".new-slot-badge");
      if (badge) badge.remove();
    }
  }, 12000);
}

function deleteMatrixSlot(slotId) {
  if (!confirm("Bạn có chắc chắn muốn xoá khung giờ này khỏi Ma Trận?")) return;
  MATRIX_STATE.slots = (MATRIX_STATE.slots || []).filter(s => s.id !== slotId);
  renderMatrixSlots();
  recalculateClientNextSlot();
  saveMatrixSettings(false);
  showToast("🗑️ Đã xoá khung giờ khỏi Ma Trận.", "info");
}

async function resetMatrixToDefaults() {
  if (!confirm("Khôi phục lại 4 khung giờ vàng chuẩn (09:00, 11:45, 15:00, 19:30)?")) return;
  try {
    const res = await fetch("/api/matrix/reset", { method: "POST" });
    const data = await res.json();
    if (data.status === "ok") {
      MATRIX_STATE = data.config || {};
      updateMatrixStatusBar(data.next_slot);
      renderMatrixSlots();
      showToast("🎉 Đã khôi phục 4 khung giờ vàng mặc định!", "success");
    } else {
      showToast(data.message || "Lỗi khôi phục", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err}`, "error");
  }
}

function renderMatrixSlots() {
  const container = document.getElementById("matrixSlotsContainer");
  if (!container) return;

  const templates = STATE.templates || [];
  const availableAccounts = (ACCOUNTS_STATE && ACCOUNTS_STATE.length > 0) ? ACCOUNTS_STATE : [
    { id: "nick1", name: "Nick 1" },
    { id: "nick2", name: "Nick 2" },
    { id: "nick3", name: "Nick 3" }
  ];
  const totalNicksCount = availableAccounts.length;

  const KNOWN_DISTRICTS = ["Quận 1", "Quận 3", "Quận 10", "Bình Thạnh", "Phú Nhuận", "Tân Bình", "Quận 4", "Quận 7", "Thủ Đức", "Gò Vấp", "Quận 5", "Quận 8", "Quận 11", "Quận 12", "Bình Tân", "Tân Phú"];
  const tDistricts = Array.from(new Set(templates.map(t => t.district).filter(Boolean)));
  const allDistricts = Array.from(new Set([...KNOWN_DISTRICTS, ...tDistricts]));

  const slotsHtml = (MATRIX_STATE.slots || []).map((slot, sIdx) => {
    const isEnabled = slot.enabled !== false;
    const meta = getSlotMeta(slot);
    const currentTime = slot.time || "09:00";
    const currentRotations = slot.rotations || [];
    const currentRotCount = currentRotations.length;
    const canAddMoreDistrict = currentRotCount < totalNicksCount;

    // Helper render template dropdown options: ưu tiên mẫu chuẩn theo quận, đồng thời cho phép chọn mọi mẫu
    const renderTplOptions = (currentVal, targetDistrict) => {
      const matchTemplates = templates.filter(t => isTemplateInDistrict(t, targetDistrict));
      const otherTemplates = templates.filter(t => !isTemplateInDistrict(t, targetDistrict));
      let html = `<option value="">-- Chọn Mẫu Căn Hộ (${targetDistrict}) --</option>`;

      let hasSelected = false;
      if (matchTemplates.length > 0) {
        html += `<optgroup label="🏠 Mẫu chuẩn ${targetDistrict} (${matchTemplates.length} mẫu)">`;
        matchTemplates.forEach(t => {
          const selected = (t.name === currentVal) ? "selected" : "";
          if (selected) hasSelected = true;
          const photoCount = t.photo_count !== undefined ? t.photo_count : null;
          const photoBadge = photoCount === 0 ? " [⚠️ 0 ảnh - Chưa có ảnh!]" : (photoCount !== null ? ` [📷 ${photoCount} ảnh]` : "");
          html += `<option value="${escapeHtml(t.name)}" ${selected}>${escapeHtml(t.name)}${photoBadge}</option>`;
        });
        html += `</optgroup>`;
      }

      if (otherTemplates.length > 0) {
        html += `<optgroup label="📂 Mẫu các quận khác (${otherTemplates.length} mẫu)">`;
        otherTemplates.forEach(t => {
          const selected = (t.name === currentVal) ? "selected" : "";
          if (selected) hasSelected = true;
          const distLabel = t.district ? ` · ${t.district}` : '';
          const photoCount = t.photo_count !== undefined ? t.photo_count : null;
          const photoBadge = photoCount === 0 ? " [⚠️ 0 ảnh]" : (photoCount !== null ? ` [📷 ${photoCount} ảnh]` : "");
          html += `<option value="${escapeHtml(t.name)}" ${selected}>${escapeHtml(t.name)}${distLabel}${photoBadge}</option>`;
        });
        html += `</optgroup>`;
      }

      // Nếu giá trị hiện tại không thuộc bất kỳ mẫu nào
      if (currentVal && !hasSelected) {
        html += `<option value="${escapeHtml(currentVal)}" selected style="color: #ef4444; font-weight: 600;">⚠️ ${escapeHtml(currentVal)} (Không tìm thấy mẫu)</option>`;
      }

      return html;
    };

    const isNewClass = slot.isNew ? 'slot-just-added' : '';

    return `
      <div id="slotCard_${slot.id}" class="matrix-card ${isEnabled ? '' : 'disabled'} ${isNewClass}">
        <!-- Header: Slot Checkbox, Name, Custom Time Picker, Badge, Delete -->
        <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; margin-bottom: 10px; border-bottom: 1px solid #ede8df; padding-bottom: 10px; gap: 8px;">
          <div style="display: flex; align-items: center; gap: 6px; min-width: 0;">
            <input type="checkbox" id="chkSlot_${slot.id}" ${isEnabled ? 'checked' : ''} onchange="toggleSlotEnabled('${slot.id}', this.checked)" style="width: 16px; height: 16px; accent-color: #171717; cursor: pointer; flex-shrink: 0;" title="Bật/Tắt khung giờ này">
            <span style="display: inline-flex; align-items: center; flex-shrink: 0;">${meta.iconSvg}</span>
            <input type="text"
              value="${escapeHtml(meta.name)}"
              onchange="updateMatrixSlotName('${slot.id}', this.value)"
              title="Bấm để đổi tên khung giờ nếu muốn"
              style="font-size: 14px; font-weight: 700; color: #171717; background: transparent; border: none; border-bottom: 1px dashed #cfc7b8; width: 68px; min-width: 58px; padding: 1px 2px; outline: none; flex-shrink: 0;">

            <!-- Time Picker Box with Clock Icon -->
            <div style="display: inline-flex; align-items: center; gap: 4px; background: #f6f4ef; padding: 2px 8px; border-radius: 999px; border: 1px solid #d6cfc2; flex-shrink: 0;">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #6f6a61;"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
              <input type="time"
                id="timeInput_${slot.id}"
                value="${escapeHtml(currentTime)}"
                onchange="updateMatrixSlotTime('${slot.id}', this.value)"
                title="Bấm vào để tự chỉnh giờ chạy (Ví dụ: 08:30, 11:45, 19:30...)"
                style="width: 72px; padding: 0; font-weight: 700; font-size: 13px; background: transparent; color: #171717; border: none; outline: none; cursor: pointer; text-align: center;">
            </div>
          </div>

          <div style="display: flex; align-items: center; gap: 5px; flex-wrap: wrap; justify-content: flex-end; margin-left: auto;">
            ${slot.isNew ? `
              <span class="new-slot-badge" style="white-space: nowrap;">
                <span class="new-slot-badge-pulse"></span>
                ✨ MỚI
              </span>
            ` : ''}
            <span style="background: #eae6de; color: #171717; font-weight: 700; font-size: 10.5px; padding: 3px 8px; border-radius: 999px; border: 1px solid #d6cfc2; white-space: nowrap;">
              ${currentRotCount * 10} Bài / ${currentRotCount * 10} Nhóm
            </span>
            ${(MATRIX_STATE.slots || []).length > 1 ? `
              <button type="button" onclick="deleteMatrixSlot('${slot.id}')" title="Xoá khung giờ này" style="display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px; border-radius: 999px; background: #fdf2f0; border: 1px solid #f5c6be; color: #c8372d; cursor: pointer; padding: 0; transition: all 120ms ease; flex-shrink: 0;">
                <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>
              </button>
            ` : ''}
          </div>
        </div>

        <!-- Quick Time Presets Row -->
        <div style="display: flex; align-items: center; gap: 4px; margin-bottom: 12px; padding: 0 2px; flex-wrap: wrap;">
          <span style="font-size: 11px; font-weight: 600; color: #6f6a61; white-space: nowrap;">Gợi ý:</span>
          ${(meta.presets || []).map(p => {
      const isSelected = p === currentTime;
      return `
              <button type="button" onclick="updateMatrixSlotTime('${slot.id}', '${p}', true)"
                style="padding: 2px 8px; font-size: 11px; font-weight: ${isSelected ? '700' : '600'}; border-radius: 999px; cursor: pointer; transition: all 120ms ease; white-space: nowrap;
                background: ${isSelected ? '#171717' : '#f6f4ef'};
                color: ${isSelected ? '#ffffff' : '#5c574f'};
                border: 1px solid ${isSelected ? '#171717' : '#dcd5c8'};">
                ${p}
              </button>
            `;
    }).join("")}
        </div>

        <!-- Rotations Table (Mỗi Quận 1 Nick) -->
        <div style="display: flex; flex-direction: column; gap: 8px; margin-bottom: 10px;">
          ${currentRotations.map((rot, rIdx) => {
      const nickColor = getNickColorPalette(rot.nick_id);
      return `
              <div style="background: #f6f4ef; padding: 10px 12px; border-radius: 14px; border: 1px solid #e2dcd1; border-left: 3.5px solid ${nickColor};">
                <div class="matrix-rot-header" style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; gap: 8px;">
                  <div class="matrix-rot-selectors" style="display: flex; align-items: center; gap: 6px; flex: 1; min-width: 0;">
                    <!-- Chọn Nick -->
                    <select class="matrix-rot-nick" onchange="updateMatrixSlotNick('${slot.id}', ${rIdx}, this.value)"
                      title="Chọn Nick phụ trách quận này"
                      style="background: #ffffff; color: ${nickColor}; font-weight: 700; font-size: 11px; padding: 2px 6px; border-radius: 8px; border: 1px solid #d6cfc2; cursor: pointer; outline: none; max-width: 95px;">
                      ${availableAccounts.map(acc => {
        const isSel = acc.id === rot.nick_id ? "selected" : "";
        const nickLabel = acc.name || acc.id.toUpperCase();
        return `<option value="${escapeHtml(acc.id)}" ${isSel}>${escapeHtml(nickLabel)}</option>`;
      }).join("")}
                    </select>

                    <!-- Chọn Quận -->
                    <select class="matrix-rot-district" onchange="updateMatrixSlotDistrict('${slot.id}', ${rIdx}, this.value)"
                      title="Đổi quận (hệ thống sẽ tự động tìm và gợi ý mẫu phù hợp)"
                      style="font-size: 12.5px; font-weight: 700; color: #171717; background: #ffffff; border: 1px solid #d6cfc2; border-radius: 8px; padding: 2px 6px; cursor: pointer; outline: none; min-width: 105px; flex: 1; text-overflow: ellipsis;">
                      ${allDistricts.map(d => {
        const isSel = (d.toLowerCase() === (rot.district || "").toLowerCase()) ? "selected" : "";
        return `<option value="${escapeHtml(d)}" ${isSel}>${escapeHtml(d)}</option>`;
      }).join("")}
                      ${!allDistricts.some(d => d.toLowerCase() === (rot.district || "").toLowerCase()) && rot.district ? `<option value="${escapeHtml(rot.district)}" selected>${escapeHtml(rot.district)}</option>` : ''}
                    </select>
                  </div>

                  <div class="matrix-rot-actions" style="display: flex; align-items: center; gap: 5px; flex-shrink: 0;">
                    <span style="font-size: 10.5px; color: #4f772d; font-weight: 700; white-space: nowrap;">Top ${rot.max_groups || 10} nhóm</span>
                    ${currentRotCount > 1 ? `
                      <button type="button" onclick="removeDistrictFromSlot('${slot.id}', ${rIdx})"
                        title="Bỏ quận này khỏi khung giờ"
                        style="display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; border-radius: 999px; background: #fdf2f0; border: 1px solid #f5c6be; color: #c8372d; cursor: pointer; padding: 0; font-size: 11px; font-weight: 700; line-height: 1; transition: all 120ms ease;">
                        ✕
                      </button>
                    ` : ''}
                  </div>
                </div>

                <div>
                  <select class="form-control" style="font-size: 12px; font-weight: 600; color: #171717; background: #ffffff; border: 1px solid #d6cfc2; border-radius: 8px; padding: 6px 8px; width: 100%;" onchange="updateMatrixSlotTemplate('${slot.id}', ${rIdx}, this.value)">
                    ${renderTplOptions(rot.template_name, rot.district)}
                  </select>
                  ${(() => {
          const selTpl = templates.find(t => t.name === rot.template_name);
          if (selTpl && selTpl.photo_count === 0) {
            return `
                        <div style="margin-top: 5px; padding: 5px 8px; background: #fdf2f0; border: 1px solid #f5c6be; border-radius: 8px; color: #c8372d; font-size: 11px; font-weight: 600; display: flex; align-items: center; justify-content: space-between;">
                          <span>⚠️ Mẫu này <strong>chưa có ảnh</strong> (0 ảnh)!</span>
                          <span style="color: #6f6a61; font-size: 10.5px;">Bot sẽ tự nạp ảnh cùng quận</span>
                        </div>
                      `;
          }
          return '';
        })()}
                </div>

                <!-- Xem link bài viết đã đăng của Nick này -->
                <div style="margin-top: 6px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                  <span style="font-size: 11px; color: #6f6a61; white-space: nowrap;">
                    Đăng: <strong style="color: #171717;">Top ${rot.max_groups || 10} nhóm</strong>
                  </span>
                  <button type="button" onclick="viewNickPostedPosts('${rot.nick_id}', '${escapeHtml(rot.district)}', '${slot.id}')"
                    style="background: transparent; border: none; color: #171717; font-size: 11px; font-weight: 700; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; padding: 2px 4px; white-space: nowrap;" title="Xem các link bài viết đã đăng">
                    📋 Link đã đăng ↗
                  </button>
                </div>
              </div>
            `;
    }).join("")}

          <!-- Nút Thêm Quận trong từng ô (Kiểm tra điều kiện đủ Nick) -->
          ${canAddMoreDistrict ? `
            <button type="button" onclick="addDistrictToSlot('${slot.id}')"
              title="Bấm để thêm 1 Quận cho Nick tiếp theo trong khung giờ này"
              style="display: flex; align-items: center; justify-content: center; gap: 6px; width: 100%; padding: 7px 10px; background: #eef6df; border: 1px dashed #99c22f; border-radius: 12px; color: #365314; font-size: 11.5px; font-weight: 700; cursor: pointer; transition: all 120ms ease; margin-top: 2px;">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
              + Thêm Quận vào ô này (Còn ${totalNicksCount - currentRotCount} Nick trống)
            </button>
          ` : `
            <button type="button" onclick="showNeedMoreNickAlert('${slot.id}')"
              title="Đã phân bổ hết tất cả Nick (${currentRotCount}/${totalNicksCount}). Để thêm Quận mới bạn cần thêm Nick mới ở tab Quản Lý Nick FB."
              style="display: flex; align-items: center; justify-content: center; gap: 6px; width: 100%; padding: 7px 10px; background: #eae6de; border: 1px dashed #cfc7b8; border-radius: 12px; color: #6f6a61; font-size: 11px; font-weight: 600; cursor: pointer; transition: all 120ms ease; margin-top: 2px;">
              <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
              🔒 Đã đủ ${currentRotCount}/${totalNicksCount} Quận (Cần thêm Nick mới để thêm Quận)
            </button>
          `}
        </div>

        <!-- Slot History Quick Link & Last Run -->
        <div style="margin-bottom: 12px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
          ${slot.last_run_time ? `
            <span style="font-size: 11px; color: #365314; font-weight: 700; display: inline-flex; align-items: center; gap: 4px; background: #eef6df; border: 1px solid #cde2a8; padding: 2px 8px; border-radius: 999px;">
              ⚡ Vừa chạy: ${escapeHtml(slot.last_run_time.split(' ')[0] || slot.last_run_time)}
            </span>
          ` : `<span></span>`}
          <button type="button" onclick="viewSlotPostedPosts('${slot.id}', '${escapeHtml(meta.name)}')"
            style="background: #eae6de; border: 1px solid #d6cfc2; color: #171717; font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 999px; cursor: pointer; display: inline-flex; align-items: center; gap: 5px;">
            🔗 Xem tất cả link đã đăng khung này ↗
          </button>
        </div>

        <!-- Footer: Tech & Run Slot Button -->
        <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; border-top: 1px solid #ede8df; padding-top: 10px;">
          <small style="color: #6f6a61; font-size: 11.5px; font-weight: 600; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; min-width: 0; overflow: hidden; text-overflow: ellipsis;">
            <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="color: #6f6a61; flex-shrink: 0;"><path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 21h5v-5"/></svg>
            Cuốn chiếu: ${currentRotations.map((r, i) => {
      const raw = (r.nick_id || `nick${i + 1}`).toLowerCase();
      const num = raw.replace('nick', '');
      return 'N' + (num || (i + 1));
    }).join(' → ') || 'Chưa có quận'}
          </small>
          <button class="btn btn-primary btn-sm" onclick="openMatrixPreflightModal('${slot.id}')" style="display: inline-flex; align-items: center; gap: 5px; font-size: 12px; font-weight: 700; padding: 7px 14px; border-radius: 999px; white-space: nowrap; flex-shrink: 0;">
            <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="#a3cc39" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 3 20 12 6 21 6 3"/></svg>
            Chạy Ngay
          </button>
        </div>
      </div>
    `;
  });

  const ghostCardHtml = `
    <div class="matrix-ghost-card" onclick="addNewMatrixSlot()" role="button" tabindex="0" title="Bấm để thêm khung giờ chạy mới">
      <div class="ghost-card-inner">
        <div class="ghost-icon-circle">
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <line x1="12" y1="5" x2="12" y2="19"></line>
            <line x1="5" y1="12" x2="19" y2="12"></line>
          </svg>
        </div>
        <div class="ghost-text-primary">+ Thêm khung giờ mới</div>
        <div class="ghost-text-sub">Tự do cấu hình giờ & phân bổ ${totalNicksCount} nick</div>
      </div>
    </div>
  `;

  container.innerHTML = ghostCardHtml + slotsHtml.join("");
}

function addDistrictToSlot(slotId) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (!slot) return;
  if (!slot.rotations) slot.rotations = [];

  const availableAccounts = (ACCOUNTS_STATE && ACCOUNTS_STATE.length > 0) ? ACCOUNTS_STATE : [
    { id: "nick1", name: "Nick 1" },
    { id: "nick2", name: "Nick 2" },
    { id: "nick3", name: "Nick 3" }
  ];

  // Kiểm tra điều kiện đủ nick
  if (slot.rotations.length >= availableAccounts.length) {
    showNeedMoreNickAlert(slotId);
    return;
  }

  // Tìm nick chưa được dùng trong slot này
  const usedNickIds = slot.rotations.map(r => r.nick_id);
  const freeAcc = availableAccounts.find(a => !usedNickIds.includes(a.id)) || availableAccounts[0];

  // Tìm quận chưa được dùng trong slot này
  const KNOWN_DISTRICTS = ["Quận 1", "Quận 3", "Quận 10", "Bình Thạnh", "Phú Nhuận", "Tân Bình", "Quận 4", "Quận 7", "Thủ Đức", "Gò Vấp", "Quận 5", "Quận 8", "Quận 11", "Quận 12"];
  const usedDistricts = slot.rotations.map(r => (r.district || "").toLowerCase());
  const freeDistrict = KNOWN_DISTRICTS.find(d => !usedDistricts.includes(d.toLowerCase())) || "Bình Thạnh";

  // Tìm mẫu phù hợp với quận mới
  const defaultTpl = findDefaultTemplateForDistrict(freeDistrict);

  slot.rotations.push({
    district: freeDistrict,
    nick_id: freeAcc.id,
    template_name: defaultTpl,
    max_groups: 10
  });

  renderMatrixSlots();
  recalculateClientNextSlot();
  saveMatrixSettings(false);
  showToast(`🎉 Đã thêm ${freeDistrict} (${freeAcc.name || freeAcc.id.toUpperCase()}) vào khung giờ!`, "success");
}

function removeDistrictFromSlot(slotId, rotIdx) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (!slot || !slot.rotations || !slot.rotations[rotIdx]) return;

  if (slot.rotations.length <= 1) {
    showToast("⚠️ Khung giờ cần tối thiểu 1 Quận để chạy đăng bài.", "warning");
    return;
  }

  const removedDist = slot.rotations[rotIdx].district || "quận";
  if (!confirm(`Bạn có chắc chắn muốn bỏ "${removedDist}" khỏi khung giờ này?`)) return;

  slot.rotations.splice(rotIdx, 1);
  renderMatrixSlots();
  recalculateClientNextSlot();
  saveMatrixSettings(false);
  showToast(`🗑️ Đã bỏ ${removedDist} khỏi khung giờ.`, "info");
}

function updateMatrixSlotDistrict(slotId, rotIdx, newDistrict) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (slot && slot.rotations && slot.rotations[rotIdx]) {
    slot.rotations[rotIdx].district = newDistrict;
    // Tự động gán mẫu phù hợp cho quận mới
    const matchingTpl = findDefaultTemplateForDistrict(newDistrict);
    if (matchingTpl) {
      slot.rotations[rotIdx].template_name = matchingTpl;
    }
    renderMatrixSlots();
    saveMatrixSettings(true);
    showToast(`📍 Đã đổi sang ${newDistrict}. Hệ thống tự động chọn mẫu phù hợp!`, "info");
  }
}

function updateMatrixSlotNick(slotId, rotIdx, newNickId) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (slot && slot.rotations && slot.rotations[rotIdx]) {
    // Nếu có một rotation khác trong cùng slot đang dùng newNickId, tráo đổi nick để tránh trùng lặp
    const otherIdx = slot.rotations.findIndex((r, idx) => idx !== rotIdx && r.nick_id === newNickId);
    if (otherIdx !== -1) {
      const oldNick = slot.rotations[rotIdx].nick_id;
      slot.rotations[otherIdx].nick_id = oldNick;
    }
    slot.rotations[rotIdx].nick_id = newNickId;
    renderMatrixSlots();
    saveMatrixSettings(true);
    showToast(`👤 Đã phân công ${newNickId.toUpperCase()} phụ trách ${slot.rotations[rotIdx].district}!`, "info");
  }
}

function showNeedMoreNickAlert(slotId) {
  const availableAccounts = (ACCOUNTS_STATE && ACCOUNTS_STATE.length > 0) ? ACCOUNTS_STATE : [
    { id: "nick1", name: "Nick 1" },
    { id: "nick2", name: "Nick 2" },
    { id: "nick3", name: "Nick 3" }
  ];
  const count = availableAccounts.length;
  const msg = `⚡ ĐIỀU KIỆN THÊM QUẬN:\n\nĐể hệ thống vận hành cuốn chiếu chống Facebook quét spam, mỗi Quận trong một khung giờ phải do 1 Nick Facebook riêng biệt đảm nhiệm.\n\nHiện tại bạn đang có ${count} Nick và khung giờ này đã phân bổ hết cả ${count} Nick.\n\n👉 Bạn có muốn chuyển sang tab "Quản Lý Nick FB" để thêm Nick mới ngay bây giờ không?`;

  if (confirm(msg)) {
    const tabBtn = document.querySelector(`.tab-btn[data-tab="tab-accounts"]`);
    if (tabBtn) tabBtn.click();
    setTimeout(() => {
      openAddNewAccountModal();
    }, 250);
  }
}

function toggleSlotEnabled(slotId, enabled) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (slot) {
    slot.enabled = enabled;
    recalculateClientNextSlot();
    saveMatrixSettings(true);
  }
}

function updateMatrixSlotTemplate(slotId, rotIdx, templateName) {
  const slot = (MATRIX_STATE.slots || []).find(s => s.id === slotId);
  if (slot && slot.rotations && slot.rotations[rotIdx]) {
    slot.rotations[rotIdx].template_name = templateName;
    saveMatrixSettings(true);
  }
}

async function saveMatrixSettings(silent = false) {
  const autoSaveEl = document.getElementById("matrixAutoSaveStatus");
  if (autoSaveEl) {
    autoSaveEl.innerHTML = `<span style="display: inline-flex; align-items: center; gap: 5px; color: #2563eb;"><svg class="animate-spin" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.5"><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="4.93" y1="4.93" x2="7.76" y2="7.76"/><line x1="16.24" y1="16.24" x2="19.07" y2="19.07"/><line x1="2" y1="12" x2="6" y2="12"/><line x1="18" y1="12" x2="22" y2="12"/><line x1="4.93" y1="19.07" x2="7.76" y2="16.24"/><line x1="16.24" y1="7.76" x2="19.07" y2="4.93"/></svg> Đang lưu...</span>`;
  }
  try {
    const res = await fetch("/api/matrix", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config: MATRIX_STATE })
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.status === "ok") {
      if (data.next_slot) {
        updateMatrixStatusBar(data.next_slot);
      }
      if (autoSaveEl) {
        autoSaveEl.innerHTML = `<span style="display: inline-flex; align-items: center; gap: 5px; color: #059669;"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22c5.523 0 10-4.477 10-10S17.523 2 12 2 2 6.477 2 12s4.477 10 10 10z"/><path d="m9 12 2 2 4-4"/></svg> Đã tự động lưu</span>`;
      }
      if (!silent) {
        showToast("🎉 Đã lưu cấu hình Ma Trận thành công!", "success");
      }
    } else {
      if (autoSaveEl) {
        autoSaveEl.innerHTML = `<span style="display: inline-flex; align-items: center; gap: 5px; color: #dc2626;">Lỗi lưu</span>`;
      }
      showToast(data.message || "Lỗi lưu ma trận", "error");
    }
  } catch (err) {
    if (autoSaveEl) {
      autoSaveEl.innerHTML = `<span style="display: inline-flex; align-items: center; gap: 5px; color: #dc2626;">Lỗi lưu</span>`;
    }
    showToast(`Lỗi: ${err}`, "error");
  }
}

async function toggleMatrixAutoCron() {
  const nextVal = !MATRIX_STATE.auto_cron_enabled;
  try {
    const res = await fetch("/api/matrix/toggle-cron", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: nextVal })
    });
    const data = await res.json();
    if (data.status === "ok") {
      MATRIX_STATE.auto_cron_enabled = nextVal;
      updateMatrixStatusBar(data.next_slot);
      showToast(data.message || (nextVal ? "Đã bật tự động 24/24!" : "Đã tắt tự động."), nextVal ? "success" : "info");
    } else {
      showToast(data.message || "Không thể chuyển trạng thái 24/24.", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err}`, "error");
  }
}

// =========================================================================
// TYRAHOME GROUPS SYNC & SUB-ACCOUNTS PREFLIGHT AUDIT
// =========================================================================

async function syncGroupsFromTyra(isPreflight = false) {
  const btnHeader = document.getElementById("btnMatrixSyncTyra");
  const btnPre = document.getElementById("btnPreflightSyncTyra");
  if (btnHeader) btnHeader.disabled = true;
  if (btnPre) btnPre.disabled = true;

  showToast("🔄 Đang làm mới danh sách mẫu & đồng bộ nhóm...", "info");

  // Luôn nạp lại toàn bộ mẫu bài viết mới nhất ngay lập tức
  try {
    await loadTemplates(true);
    renderMatrixSlots();
  } catch (e) {
    console.warn("Lỗi nạp mẫu:", e);
  }

  try {
    const res = await fetch("/api/groups/sync-tyra", { method: "POST" });
    const data = await res.json();
    if (data.status === "ok") {
      STATE.allGroups = data.groups || [];
      renderGroupsTable();
      recalcMatchingGroups();
      updateGroupCountBadges(data.total || STATE.allGroups.length);
      showToast(data.message || `Đã đồng bộ ${data.total} nhóm từ Tyrahome!`, "success");

      // Nếu đang mở modal Preflight thì đối chiếu lại ngay
      if (isPreflight) {
        const slotId = document.getElementById("preflightSlotId")?.value;
        if (slotId) await loadPreflightAuditData(slotId);
      }
    } else {
      showToast(data.message || "Lỗi đồng bộ nhóm từ Tyrahome", "error");
    }
  } catch (err) {
    showToast(`Lỗi kết nối Tyrahome: ${err.message || err}`, "error");
  } finally {
    if (btnHeader) btnHeader.disabled = false;
    if (btnPre) btnPre.disabled = false;
  }
}

let PREFLIGHT_AUDIT_DATA = null;

async function openMatrixPreflightModal(slotId) {
  if (!slotId) {
    const slots = MATRIX_STATE.config?.slots || [];
    slotId = slots.length > 0 ? slots[0].id : "morning";
  }

  // Cập nhật ngay giờ cài đặt của khung này thành giờ hiện tại khi bấm 'Chạy Ngay'
  const now = new Date();
  const nowHours = String(now.getHours()).padStart(2, '0');
  const nowMins = String(now.getMinutes()).padStart(2, '0');
  const currentTimeStr = `${nowHours}:${nowMins}`;
  updateMatrixSlotTime(slotId, currentTimeStr, true);

  const slotInput = document.getElementById("preflightSlotId");
  if (slotInput) slotInput.value = slotId;

  openModal("modalMatrixPreflight");
  await loadPreflightAuditData(slotId);
}

async function loadPreflightAuditData(slotId) {
  const container = document.getElementById("preflightAccountsContainer");
  const summaryText = document.getElementById("preflightSummaryText");
  const autoJoinBox = document.getElementById("preflightAutoJoinCallout");
  const headerSub = document.getElementById("txtPreflightModalSub");

  if (summaryText) summaryText.innerHTML = `<span style="display:inline-flex; align-items:center; gap:6px;"><svg class="animate-spin" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg> Đang đối chiếu các nhóm mục tiêu được setup từ Tyrahome...</span>`;
  if (container) container.innerHTML = `<div style="text-align: center; padding: 25px; color: #64748b;">Đang đọc danh sách nhóm đã tham gia của 3 Nick...</div>`;
  if (autoJoinBox) autoJoinBox.style.display = "none";

  try {
    const res = await fetch(`/api/matrix/preflight-audit?slot_id=${encodeURIComponent(slotId)}`);
    const data = await res.json();
    PREFLIGHT_AUDIT_DATA = data;

    if (data.status !== "ok") {
      if (summaryText) summaryText.innerHTML = `<span style="color:#ef4444;">❌ ${escapeHtml(data.message || 'Lỗi kiểm tra nhóm')}</span>`;
      return;
    }

    if (headerSub) {
      headerSub.textContent = `Khung giờ: ${data.slot_label} · Kế hoạch: ${data.total_target} bài đăng cuốn chiếu luân phiên giữa 3 Nick`;
    }

    const btnStart = document.getElementById("btnPreflightStartNow");

    // Render Banner
    if (data.duplicates && data.duplicates.has_duplicates) {
      summaryText.innerHTML = `
        <div style="background: #fef2f2; border: 2px solid #ef4444; border-radius: 8px; padding: 10px 14px; color: #991b1b; text-align: left;">
          <div style="font-weight: 800; font-size: 13px; color: #dc2626; display: flex; align-items: center; gap: 6px;">
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
            ❌ KHÔNG THỂ BẮT ĐẦU: PHÁT HIỆN TRÙNG LẶP TÀI KHOẢN FACEBOOK!
          </div>
          <div style="font-size: 12px; margin-top: 5px; font-weight: 600; line-height: 1.4;">
            ${data.duplicates.duplicates.map(d => `• ${escapeHtml(d)}`).join('<br>')}
          </div>
          <div style="font-size: 11.5px; color: #b91c1c; margin-top: 6px;">
            👉 <strong>Điều kiện bắt buộc:</strong> 3 Nick phải là 3 tài khoản Facebook hoàn toàn khác nhau để chống spam & khóa tài khoản. Nút đăng bài đã bị khóa!
          </div>
        </div>
      `;
      if (btnStart) {
        btnStart.disabled = true;
        btnStart.style.opacity = "0.45";
        btnStart.style.cursor = "not-allowed";
        btnStart.title = "Bị khóa do trùng lặp tài khoản Facebook";
      }
      if (autoJoinBox) autoJoinBox.style.display = "none";
    } else {
      if (btnStart) {
        btnStart.disabled = false;
        btnStart.style.opacity = "1";
        btnStart.style.cursor = "pointer";
        btnStart.title = "";
      }
      if (data.not_logged_in_count > 0) {
        summaryText.innerHTML = `<span style="color: #dc2626; font-weight: 700; display: inline-flex; align-items: center; gap: 5px;">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
          CẢNH BÁO: Phát hiện ${data.not_logged_in_count} Nick chưa đăng nhập Facebook! Cần đăng nhập để Bot xin vào nhóm.
        </span>`;
        if (autoJoinBox) autoJoinBox.style.display = "block";
      } else if (data.all_ready) {
        summaryText.innerHTML = `<span style="color: #059669; font-weight: 700; display: inline-flex; align-items: center; gap: 5px;">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"/></svg>
          SẴN SÀNG: Tất cả ${data.accounts.length} Nick đã tham gia đủ 100% nhóm mục tiêu (${data.total_target} nhóm)
        </span>`;
        if (autoJoinBox) autoJoinBox.style.display = "none";
      } else {
        summaryText.innerHTML = `<span style="color: #d97706; font-weight: 700; display: inline-flex; align-items: center; gap: 5px;">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          CẢNH BÁO: Phát hiện ${data.total_missing} nhóm mà Nick phụ chưa tham gia hoặc chưa quét nhóm!
        </span>`;
        if (autoJoinBox) autoJoinBox.style.display = "block";
      }
    }

    // Render Cards for each account
    container.innerHTML = data.accounts.map((acc, aIdx) => {
      const isMissing = acc.missing_count > 0 || !acc.has_scanned || !acc.is_logged_in;
      const isUnlogged = !acc.is_logged_in;
      const cardBorder = isUnlogged ? (acc.has_auto_login ? '#bfdbfe' : '#fca5a5') : (isMissing ? (acc.has_scanned ? '#fecaca' : '#fed7aa') : '#e2e8f0');
      const cardBg = isUnlogged ? (acc.has_auto_login ? '#f8fafc' : '#fef2f2') : (isMissing ? (acc.has_scanned ? '#fff5f5' : '#fffaf0') : '#ffffff');

      const loginAlertHtml = isUnlogged ? (
        acc.has_auto_login ? `
        <div style="margin-top: 8px; padding: 8px 10px; background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; display: flex; justify-content: space-between; align-items: center; gap: 8px;">
          <div style="font-size: 11.5px; color: #1e40af;">
            <strong>⚡ Đã cài Auto-Login:</strong> Bot sẽ tự động điền tài khoản, mật khẩu & giải mã 2FA để đăng nhập ngầm khi bắt đầu chạy!
          </div>
          <button type="button" class="btn btn-sm" onclick="testAccountAutoLoginDirect('${acc.nick_id}', this)" style="background: #2563eb; color: #ffffff; border: none; font-size: 11px; padding: 4px 10px; font-weight: 600; border-radius: 6px; cursor: pointer; white-space: nowrap;">
            ⚡ Thử đăng nhập ngay
          </button>
        </div>
        ` : `
        <div style="margin-top: 8px; padding: 8px 10px; background: #ffffff; border: 1px solid #fca5a5; border-radius: 6px; display: flex; justify-content: space-between; align-items: center; gap: 8px;">
          <div style="font-size: 11.5px; color: #b91c1c;">
            <strong>⚠️ Nick này chưa đăng nhập Facebook:</strong> Cài Auto-Login để bot tự đăng nhập, hoặc mở Chrome đăng nhập 1 lần.
          </div>
          <div style="display: flex; gap: 6px;">
            <button type="button" class="btn btn-sm" onclick="openAccountAutoLoginModal('${acc.nick_id}')" style="background: #0284c7; color: #ffffff; border: none; font-size: 11px; padding: 4px 8px; font-weight: 600; border-radius: 6px; cursor: pointer;">
              ⚙️ Cài Auto-Login
            </button>
            <button type="button" class="btn btn-sm" onclick="openLoginForAccountFromPreflight('${acc.nick_id}')" style="background: #2563eb; color: #ffffff; border: none; font-size: 11px; padding: 4px 8px; font-weight: 600; border-radius: 6px; cursor: pointer; white-space: nowrap; display: inline-flex; align-items: center; gap: 4px;">
              <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/></svg>
              Mở Chrome
            </button>
          </div>
        </div>
        `
      ) : '';

      const missingHtml = (acc.missing_groups && acc.missing_groups.length > 0) ? `
        <div style="margin-top: 8px; padding-top: 8px; border-top: 1px dashed ${isMissing ? '#fca5a5' : '#e2e8f0'};">
          <div style="font-size: 11.5px; font-weight: 600; color: #b91c1c; margin-bottom: 4px; display: flex; justify-content: space-between;">
            <span>Các nhóm ${acc.nick_id.toUpperCase()} còn thiếu (${acc.missing_groups.length} nhóm):</span>
          </div>
          <div style="max-height: 110px; overflow-y: auto; display: flex; flex-direction: column; gap: 3px;">
            ${acc.missing_groups.map(g => `
              <div style="font-size: 11px; display: flex; justify-content: space-between; align-items: center; background: rgba(255,255,255,0.8); padding: 3px 6px; border-radius: 4px; border: 1px solid rgba(0,0,0,0.05);">
                <span style="font-weight: 500; color: #0f172a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 380px;">${escapeHtml(g.name)}</span>
                <span style="font-size: 10px; color: #64748b; white-space: nowrap; margin-left: 8px;">${escapeHtml(g.members_text || '')}</span>
              </div>
            `).join('')}
          </div>
        </div>
      ` : (!acc.has_scanned ? `
        <div style="margin-top: 6px; font-size: 11px; color: #b45309;">
          ⚠️ Chưa có dữ liệu nhóm đã tham gia của ${acc.nick_id.toUpperCase()}. Hãy đăng nhập và bấm "Cho Nick phụ tham gia các nhóm thiếu" để Bot tự động vào kiểm tra.
        </div>
      ` : '');

      return `
        <div style="background: ${cardBg}; border: 1px solid ${cardBorder}; border-radius: 8px; padding: 12px; box-shadow: 0 1px 2px rgba(0,0,0,0.03);">
          <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <span style="display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 6px; background: ${acc.status === 'ready' ? '#d1fae5' : (acc.status === 'not_logged_in' ? '#fee2e2' : (acc.has_scanned ? '#fee2e2' : '#fef3c7'))}; color: ${acc.status_color}; font-size: 11px; font-weight: 700;">
                N${aIdx + 1}
              </span>
              <div>
                <strong style="font-size: 13px; color: #0f172a;">${escapeHtml(acc.nick_name)}</strong>
                <span style="font-size: 11.5px; color: #64748b; margin-left: 4px;">· Phụ trách: <span style="font-weight: 600; color: #2563eb;">${escapeHtml(acc.district)}</span></span>
              </div>
            </div>
            <div style="display: flex; align-items: center; gap: 6px;">
              ${isUnlogged ? `
                <button type="button" class="btn btn-sm" onclick="openLoginForAccountFromPreflight('${acc.nick_id}')" style="background: #2563eb; color: #ffffff; border: none; font-size: 11px; padding: 2px 8px; font-weight: 600; border-radius: 6px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px;">
                  <svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/></svg>
                  Đăng nhập FB
                </button>
              ` : ''}
              <span style="font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 12px; background: ${acc.status === 'ready' ? '#dcfce7' : '#fee2e2'}; color: ${acc.status_color}; border: 1px solid ${acc.status_color}40;">
                ${acc.status === 'ready' ? '✅ ' : '⚠️ '}${escapeHtml(acc.status_text)}
              </span>
            </div>
          </div>
          ${loginAlertHtml}
          ${missingHtml}
        </div>
      `;
    }).join('');

  } catch (err) {
    if (summaryText) summaryText.innerHTML = `<span style="color:#ef4444;">❌ Lỗi kết nối: ${err.message || err}</span>`;
  }
}

async function openLoginForAccountFromPreflight(accId) {
  showToast(`🔑 Đang mở Google Chrome cho ${accId.toUpperCase()}...`, "info");
  try {
    const res = await fetch("/api/accounts/login-native", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_id: accId, target_url: "https://www.facebook.com" })
    });
    const data = await res.json();
    if (data.status === "ok") {
      alert(`Đã mở Google Chrome cho ${accId.toUpperCase()}.\n\n👉 Bạn hãy đăng nhập Facebook trên cửa sổ Chrome vừa mở.\n👉 Sau khi đăng nhập thành công, quay lại đây bấm nút [🔄 Kiểm tra lại] nhé!`);
      const slotId = document.getElementById("preflightSlotId")?.value || "morning";
      setTimeout(() => renderPreflightAudit(slotId), 2500);
    } else {
      showToast(data.message || "Không thể mở Chrome", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

function refreshPreflightAudit() {
  const slotId = document.getElementById("preflightSlotId")?.value || "morning";
  renderPreflightAudit(slotId);
}

async function triggerAutoJoinMissingForSlot() {
  const slotId = document.getElementById("preflightSlotId")?.value;
  if (!slotId) return;

  // Kiểm tra trước nếu có nick phụ nào chưa đăng nhập
  const unlogged = (PREFLIGHT_AUDIT_DATA?.accounts || []).filter(
    a => ["nick2", "nick3"].includes(a.nick_id) && !a.is_logged_in && (a.missing_count > 0 || !a.has_scanned)
  );
  if (unlogged.length > 0) {
    const names = unlogged.map(u => u.nick_name).join(", ");
    const doOpen = confirm(`⚠️ Không thể tự động tham gia nhóm!\n\n${names} chưa đăng nhập Facebook trên máy.\n\nBạn có muốn mở Chrome để đăng nhập ${unlogged[0].nick_name} ngay bây giờ không?`);
    if (doOpen) {
      openLoginForAccountFromPreflight(unlogged[0].nick_id);
    }
    return;
  }

  const btn = document.getElementById("btnPreflightAutoJoinMissing");
  if (btn) btn.disabled = true;

  showToast("🚀 Đang khởi động tiến trình tự động cho Nick phụ tham gia các nhóm còn thiếu...", "info");

  try {
    const res = await fetch("/api/matrix/auto-join-missing", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slot_id: slotId,
        target_accounts: ["nick2", "nick3"],
        delay_min: 5,
        delay_max: 12,
        headless: document.getElementById("chkMatrixHeaded") ? (!document.getElementById("chkMatrixHeaded").checked) : false
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message, "success");
      closeModal("modalMatrixPreflight");
      const logsTabBtn = document.querySelector(`.tab-btn[data-tab="tab-logs"]`);
      if (logsTabBtn) logsTabBtn.click();
    } else if (data.status === "not_logged_in") {
      alert(data.message);
      if (btn) btn.disabled = false;
      if (data.not_logged_in && data.not_logged_in.length > 0) {
        openLoginForAccountFromPreflight(data.not_logged_in[0]);
      }
    } else {
      showToast(data.message || "Không thể thực hiện", "error");
      if (btn) btn.disabled = false;
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
    if (btn) btn.disabled = false;
  }
}

function startMatrixSlotConfirmed() {
  const slotId = document.getElementById("preflightSlotId")?.value;
  if (!slotId) return;
  if (PREFLIGHT_AUDIT_DATA?.duplicates?.has_duplicates) {
    alert("❌ KHÔNG THỂ BẮT ĐẦU CHIẾN DỊCH:\n\n" + PREFLIGHT_AUDIT_DATA.duplicates.message + "\n\n👉 Điều kiện bắt buộc: 3 Nick phải là 3 tài khoản Facebook hoàn toàn khác nhau để tránh spam & bảo vệ tài khoản không bị checkpoint.");
    return;
  }
  closeModal("modalMatrixPreflight");
  startMatrixSlot(slotId);
}

async function startMatrixSlot(slotId) {
  const now = new Date();
  const nowHours = String(now.getHours()).padStart(2, '0');
  const nowMins = String(now.getMinutes()).padStart(2, '0');
  const nowSecs = String(now.getSeconds()).padStart(2, '0');
  const currentTimeStr = `${nowHours}:${nowMins}`;
  const nowFullStr = `${currentTimeStr}:${nowSecs} ${String(now.getDate()).padStart(2, '0')}/${String(now.getMonth() + 1).padStart(2, '0')}/${now.getFullYear()}`;

  if (MATRIX_STATE && MATRIX_STATE.slots) {
    const slotObj = MATRIX_STATE.slots.find(s => s.id === slotId);
    if (slotObj) {
      slotObj.time = currentTimeStr;
      slotObj.last_run_time = nowFullStr;
      renderMatrixSlots();
    }
  }

  showToast(`🚀 Đang khởi động Ma Trận lúc ${currentTimeStr}...`, "info");
  const isHeaded = document.getElementById("chkMatrixHeaded") ? document.getElementById("chkMatrixHeaded").checked : true;
  try {
    const res = await fetch("/api/matrix/start-slot", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slot_id: slotId, headless: !isHeaded })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message, "success");
      const logsTabBtn = document.querySelector(`.tab-btn[data-tab="tab-logs"]`);
      if (logsTabBtn) logsTabBtn.click();
    } else {
      showToast(data.message || "Lỗi khi bắt đầu khung giờ", "error");
    }
  } catch (err) {
    showToast(`Lỗi kết nối: ${err}`, "error");
  }
}

// =========================================================================
// SUB-ACCOUNTS AUTO-JOIN GROUPS FROM MAIN ACCOUNT
// =========================================================================

let NICK1_JOINED_GROUPS_STATE = { total_groups: 0, groups: [] };

async function loadNick1GroupsState() {
  try {
    const res = await fetch("/api/accounts/nick1-groups");
    const data = await res.json();
    if (data.status === "ok") {
      NICK1_JOINED_GROUPS_STATE = data;
      renderNick1GroupsBadge();
    }
  } catch (err) {
    console.error("Lỗi tải danh sách nhóm Nick 1:", err);
  }
}

function renderNick1GroupsBadge() {
  const badge = document.getElementById("nick1GroupsCountBadge");
  const textarea = document.getElementById("txtNick1GroupsList");
  if (!badge) return;

  const count = NICK1_JOINED_GROUPS_STATE.total_groups || 0;
  if (count > 0) {
    badge.innerHTML = `<span style="color: #34d399; font-weight: 700;">✅ Đã có ${count} nhóm</span> mà Nick chính đã tham gia trên Facebook (Cập nhật: <span style="color: #94a3b8;">${escapeHtml(NICK1_JOINED_GROUPS_STATE.updated_at || 'Mới')}</span>)`;
  } else {
    badge.innerHTML = `<span style="color: #f59e0b; font-weight: 600;">⚠️ Chưa có danh sách nhóm của Nick chính.</span> Hãy bấm <strong>"🔍 Quét Tự Động"</strong> hoặc <strong>"📋 Dán Nhanh"</strong> bên cạnh.`;
  }

  if (textarea && (!textarea.value || !textarea.value.trim())) {
    const urls = (NICK1_JOINED_GROUPS_STATE.groups || []).map(g => g.url).filter(Boolean);
    if (urls.length > 0) {
      textarea.value = urls.join("\n");
    }
  }
}

function togglePasteNick1GroupsBox(forceOpen = null) {
  const box = document.getElementById("boxPasteNick1Groups");
  if (!box) return;
  const shouldOpen = forceOpen !== null ? forceOpen : box.style.display === "none";
  box.style.display = shouldOpen ? "block" : "none";
}

async function scanNick1GroupsFromFacebook() {
  showToast("🔍 Đang mở trình duyệt Google Chrome để quét nhóm Nick chính...", "info");
  try {
    const res = await fetch("/api/accounts/nick1-groups/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_scrolls: 25, headless: true })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(data.message, "success");

      // Bật theo dõi tiến độ quét nhóm tự động
      const scanPoll = setInterval(async () => {
        try {
          const tRes = await fetch("/api/tracker");
          const tData = await tRes.json();
          await loadNick1GroupsState();

          if (!tData.is_running) {
            clearInterval(scanPoll);
            await loadNick1GroupsState();
            const total = NICK1_JOINED_GROUPS_STATE.total_groups || 0;
            if (total > 0) {
              showToast(`🎉 Quét hoàn tất! Đã lưu ${total} nhóm của Nick chính.`, "success");
            } else {
              showToast("⚠️ Chưa tìm thấy nhóm nào. Vui lòng kiểm tra Nick 1 đã đăng nhập Facebook chưa!", "warning");
            }
          }
        } catch (e) {
          // Bỏ qua lỗi kết nối polling tạm thời
        }
      }, 2500);

      // Chuyển nhẹ sang tab nhật ký sau 1.5s để người dùng xem trực tiếp
      setTimeout(() => {
        const logsTabBtn = document.querySelector(`.tab-btn[data-tab="tab-logs"]`);
        if (logsTabBtn) logsTabBtn.click();
      }, 1500);
    } else {
      showToast(data.message || "Lỗi khi bắt đầu quét nhóm", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

async function saveNick1GroupsList() {
  const textarea = document.getElementById("txtNick1GroupsList");
  if (!textarea) return;
  const rawText = textarea.value.trim();
  if (!rawText) {
    showToast("Vui lòng dán ít nhất 1 link nhóm Facebook!", "warning");
    return;
  }

  try {
    const res = await fetch("/api/accounts/nick1-groups/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_text: rawText })
    });
    const data = await res.json();
    if (data.status === "ok") {
      NICK1_JOINED_GROUPS_STATE = data;
      renderNick1GroupsBadge();
      showToast(data.message || `Đã lưu thành công ${data.total_groups} nhóm!`, "success");
      togglePasteNick1GroupsBox(false);
    } else {
      showToast(data.message || "Lỗi khi lưu", "error");
    }
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

function toggleSubAccountsJoinBox(forceOpen = null) {
  const box = document.getElementById("boxSubAccountsJoinGroups");
  if (!box) return;
  const shouldOpen = forceOpen !== null ? forceOpen : box.style.display === "none";
  box.style.display = shouldOpen ? "block" : "none";
  if (shouldOpen) {
    loadNick1GroupsState();
    box.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

function switchToTabAccountsAndOpenJoinBox() {
  const tabBtn = document.querySelector(`.tab-btn[data-tab="tab-accounts"]`);
  if (tabBtn) tabBtn.click();
  setTimeout(() => {
    toggleSubAccountsJoinBox(true);
  }, 100);
}

function openJoinGroupsModalForNick(accountId) {
  const tabBtn = document.querySelector(`.tab-btn[data-tab="tab-accounts"]`);
  if (tabBtn) tabBtn.click();
  setTimeout(() => {
    toggleSubAccountsJoinBox(true);
    const cbNick2 = document.getElementById("syncJoinNick2");
    const cbNick3 = document.getElementById("syncJoinNick3");
    if (accountId === "nick2") {
      if (cbNick2) cbNick2.checked = true;
      if (cbNick3) cbNick3.checked = false;
    } else if (accountId === "nick3") {
      if (cbNick2) cbNick2.checked = false;
      if (cbNick3) cbNick3.checked = true;
    }
  }, 100);
}

async function startAutoJoinGroupsCampaign() {
  const targetAccounts = [];
  if (document.getElementById("syncJoinNick2")?.checked) targetAccounts.push("nick2");
  if (document.getElementById("syncJoinNick3")?.checked) targetAccounts.push("nick3");

  if (targetAccounts.length === 0) {
    showToast("Vui lòng chọn ít nhất 1 nick phụ (Nick 2 hoặc Nick 3) để thực hiện!", "warning");
    return;
  }

  const maxGroups = parseInt(document.getElementById("syncJoinMaxGroups")?.value, 10) || 8;
  const delayMin = Math.max(parseInt(document.getElementById("syncJoinDelayMin")?.value, 10) || 25, 15);
  const delayMax = Math.max(parseInt(document.getElementById("syncJoinDelayMax")?.value, 10) || 55, delayMin + 10);
  const headless = document.getElementById("syncJoinHeadless")?.checked !== false;

  const btnStart = document.getElementById("btnStartSyncJoin");
  const btnStop = document.getElementById("btnStopSyncJoin");
  const statusText = document.getElementById("syncJoinStatusText");

  if (btnStart) btnStart.disabled = true;
  if (statusText) statusText.innerHTML = "⏳ Đang khởi động tiến trình...";

  try {
    const payload = {
      target_accounts: targetAccounts,
      source: "nick1_groups",
      max_groups: maxGroups,
      delay_min: delayMin,
      delay_max: delayMax,
      headless: headless
    };

    const res = await fetch("/api/accounts/sync-groups/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    if (data.status === "ok") {
      showToast(data.message, "success");
      if (btnStart) btnStart.style.display = "none";
      if (btnStop) btnStop.style.display = "inline-flex";
      if (statusText) statusText.innerHTML = `<span style="color: #34d399; font-weight: 700;">🟢 Đang chạy cho ${targetAccounts.map(a => a.toUpperCase()).join(", ")} (${data.total_groups} nhóm của Nick chính)</span>`;

      setTimeout(() => {
        const logsTabBtn = document.querySelector(`.tab-btn[data-tab="tab-logs"]`);
        if (logsTabBtn) logsTabBtn.click();
      }, 1000);
    } else {
      showToast(data.message || "Lỗi khi bắt đầu", "error");
      if (btnStart) btnStart.disabled = false;
      if (statusText) statusText.innerHTML = `<span style="color: #f87171;">❌ ${escapeHtml(data.message || 'Lỗi')}</span>`;
    }
  } catch (err) {
    showToast(`Lỗi kết nối: ${err.message || err}`, "error");
    if (btnStart) btnStart.disabled = false;
  }
}

async function stopAutoJoinGroupsCampaign() {
  const btnStart = document.getElementById("btnStartSyncJoin");
  const btnStop = document.getElementById("btnStopSyncJoin");
  const statusText = document.getElementById("syncJoinStatusText");

  try {
    const res = await fetch("/api/campaign/stop", { method: "POST" });
    const data = await res.json();
    showToast(data.message || "Đã gửi lệnh dừng!", "info");
    if (btnStart) {
      btnStart.style.display = "inline-flex";
      btnStart.disabled = false;
    }
    if (btnStop) btnStop.style.display = "none";
    if (statusText) statusText.innerHTML = '<span style="color: #f59e0b;">🛑 Đã dừng tiến trình.</span>';
  } catch (err) {
    showToast(`Lỗi: ${err.message || err}`, "error");
  }
}

// --- CÁC HÀM XEM TRƯỚC & SAO CHÉP NỘI DUNG SPIN AI ---
function copySpunContent() {
  const el = document.getElementById("spunContentText");
  if (!el || !el.textContent.trim()) {
    showToast("Chưa có nội dung spin để sao chép!", "warning");
    return;
  }
  navigator.clipboard.writeText(el.textContent.trim()).then(() => {
    showToast("📋 Đã sao chép nội dung bài viết vừa spin vào bộ nhớ tạm!", "success");
  }).catch(() => {
    showToast("Không thể sao chép tự động.", "error");
  });
}

function previewSelectedTemplateText() {
  const modal = document.getElementById("modalPreviewContent");
  const titleEl = document.getElementById("txtPreviewModalTitle");
  const bodyEl = document.getElementById("txtPreviewModalBody");
  if (!modal || !bodyEl) return;

  const isNew = document.getElementById("sourceNewBox") && document.getElementById("sourceNewBox").style.display !== "none";
  let content = "";
  let title = "";

  if (isNew) {
    title = (document.getElementById("inputNewTitle") ? document.getElementById("inputNewTitle").value.trim() : "") || "Mẫu tự tạo";
    content = document.getElementById("inputNewContent") ? document.getElementById("inputNewContent").value.trim() : "";
  } else {
    const sel = document.getElementById("selectSavedTemplate");
    title = (sel ? sel.value : "") || "Mẫu trên Tyrahome";
    const found = (STATE.templates || []).find(t => {
      const tName = typeof t === "string" ? t : (t.name || "");
      return tName === title;
    });
    if (found && typeof found === "object") {
      content = found.content || found.full_text || "";
    }
  }

  if (titleEl) titleEl.textContent = `Xem trước mẫu: ${title}`;
  if (!content) {
    bodyEl.textContent = "Mẫu này chưa có nội dung văn bản gốc hoặc chưa tải được từ hệ thống.\n\nKhi chạy đăng bài, Bot sẽ kích hoạt mẫu trực tiếp trên Tyrahome để trích xuất văn bản đã spin.";
  } else {
    bodyEl.textContent = content;
  }

  modal.classList.add("open");
}

function copyPreviewModalText() {
  const bodyEl = document.getElementById("txtPreviewModalBody");
  if (!bodyEl || !bodyEl.textContent.trim()) return;
  navigator.clipboard.writeText(bodyEl.textContent.trim()).then(() => {
    showToast("📋 Đã sao chép nội dung bài viết!", "success");
  });
}

// =========================================================================
// XEM CHI TIẾT LINK BÀI VIẾT ĐÃ ĐĂNG THEO TỪNG NICK / KHUNG GIỜ
// =========================================================================

let CURRENT_FILTERED_POST_URLS = [];

async function viewNickPostedPosts(nickId, label, slotId = null) {
  let subText = `Tài khoản: ${nickId.toUpperCase()} (${label || ''})`;
  if (slotId) subText += ` · Khung giờ: ${slotId}`;
  await showPostedLinksModal({ nick_id: nickId, slot_id: slotId }, `📋 Link Bài Viết Đã Đăng: ${nickId.toUpperCase()}`, subText);
}

async function viewSlotPostedPosts(slotId, slotName) {
  await showPostedLinksModal({ slot_id: slotId }, `📋 Link Bài Đã Đăng: Khung Giờ ${slotName}`, `Toàn bộ link bài viết đăng trong khung giờ ${slotName}`);
}

async function showPostedLinksModal(filterParams, titleText, subText) {
  const titleEl = document.getElementById("txtPostedLinksModalTitle");
  const subEl = document.getElementById("txtPostedLinksModalSub");
  const countBadge = document.getElementById("badgePostedLinksCount");
  const container = document.getElementById("postedLinksListContainer");

  if (titleEl) titleEl.textContent = titleText || "Danh Sách Link Bài Viết Đã Đăng";
  if (subEl) subEl.textContent = subText || "Bấm trực tiếp vào từng link để mở xem bài viết trên Facebook";
  if (container) container.innerHTML = `<div style="text-align: center; padding: 30px; color: #94a3b8;">⏳ Đang tải danh sách bài viết đã đăng...</div>`;

  openModal("modalViewPostedLinks");

  try {
    let url = "/api/posts/history";
    const qParts = [];
    if (filterParams.nick_id) qParts.push(`nick_id=${encodeURIComponent(filterParams.nick_id)}`);
    if (filterParams.slot_id) qParts.push(`slot_id=${encodeURIComponent(filterParams.slot_id)}`);
    if (qParts.length > 0) url += "?" + qParts.join("&");

    const data = await safeFetchJson(url);
    const posts = data.posts || [];
    CURRENT_FILTERED_POST_URLS = posts.map(p => p.url).filter(Boolean);

    if (countBadge) countBadge.textContent = `${posts.length} bài viết`;

    if (posts.length === 0) {
      if (container) {
        container.innerHTML = `
          <div style="text-align: center; padding: 40px 20px; color: #94a3b8;">
            <div style="font-size: 32px; margin-bottom: 10px;">📭</div>
            <strong style="font-size: 14px; color: #cbd5e1;">Chưa có bài viết nào được đăng trong danh mục này</strong>
            <p style="font-size: 12px; margin-top: 6px; color: #64748b;">
              Khi bạn bấm chạy hoặc đến khung giờ hẹn, các bài viết đăng thành công sẽ tự động hiển thị tại đây kèm link trực tiếp.
            </p>
          </div>
        `;
      }
      return;
    }

    renderPostedLinksList(posts);
  } catch (err) {
    if (container) {
      container.innerHTML = `<div style="color: #ef4444; padding: 20px; text-align: center;">Lỗi tải dữ liệu: ${escapeHtml(err.message || err)}</div>`;
    }
  }
}

function renderPostedLinksList(posts) {
  const container = document.getElementById("postedLinksListContainer");
  if (!container) return;

  container.innerHTML = posts.map((post, idx) => {
    const isApproved = post.post_type === "approved" || (post.status && post.status.includes("Đã duyệt"));
    const statusBg = isApproved ? "rgba(16, 185, 129, 0.15)" : "rgba(245, 158, 11, 0.15)";
    const statusColor = isApproved ? "#34d399" : "#fbbf24";
    const statusIcon = isApproved ? "✅" : "⏳";
    const statusLabel = isApproved ? "Đã duyệt công khai" : "Đang chờ Admin duyệt";

    const nickId = (post.nick_id || "nick1").toUpperCase();
    const nickBadgeBg = nickId === "NICK1" ? "rgba(245, 158, 11, 0.15)" : nickId === "NICK2" ? "rgba(2, 132, 199, 0.15)" : "rgba(124, 58, 237, 0.15)";
    const nickBadgeColor = nickId === "NICK1" ? "#f59e0b" : nickId === "NICK2" ? "#38bdf8" : "#a855f7";

    const postUrl = post.url || "";

    const isPendingLink = !isApproved || postUrl.includes("my_pending_content") || postUrl.includes("pending_content");

    return `
      <div style="background: rgba(15, 23, 42, 0.7); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 8px;">
        <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; flex-wrap: wrap;">
          <div style="display: flex; align-items: center; gap: 8px;">
            <span style="font-size: 13px; font-weight: 800; color: #cbd5e1;">#${idx + 1}</span>
            <span class="badge" style="background: ${nickBadgeBg}; color: ${nickBadgeColor}; font-weight: 800; font-size: 11px;">
              ${escapeHtml(nickId)}
            </span>
            <strong style="font-size: 14px; color: #ffffff;">${escapeHtml(post.group_name || 'Nhóm Facebook')}</strong>
          </div>
          <span class="badge" style="background: ${statusBg}; color: ${statusColor}; font-size: 11px; font-weight: 700;">
            ${statusIcon} ${statusLabel}
          </span>
        </div>

        <div style="display: flex; gap: 14px; flex-wrap: wrap; font-size: 12px; color: var(--text-muted);">
          ${post.district ? `<span>📍 Khu vực: <strong style="color: #cbd5e1;">${escapeHtml(post.district)}</strong></span>` : ''}
          ${post.template_name ? `<span>🏢 Mẫu: <strong style="color: #cbd5e1;">${escapeHtml(post.template_name)}</strong></span>` : ''}
          ${post.created_at ? `<span>⏰ Thời gian: <span style="color: #94a3b8;">${escapeHtml(post.created_at)}</span></span>` : ''}
        </div>

        ${isPendingLink ? `
          <div style="background: rgba(245, 158, 11, 0.1); border: 1px solid rgba(245, 158, 11, 0.35); border-radius: 6px; padding: 7px 11px; font-size: 11.5px; color: #fcd34d; line-height: 1.4;">
            ⚠️ <strong>Lý do có thể không thấy bài khi bấm vào:</strong> Bài viết này được đăng bởi <strong>${escapeHtml(nickId)}</strong> và đang nằm trong hàng đợi chờ Admin nhóm duyệt. Facebook quy định <em>mục chờ duyệt là riêng tư</em>, chỉ trình duyệt đang đăng nhập đúng tài khoản <strong>${escapeHtml(nickId)}</strong> mới nhìn thấy bài. Trình duyệt Safari của bạn hiện đang đăng nhập <strong>Nick 1</strong> nên Facebook sẽ không hiển thị bài của ${escapeHtml(nickId)}.<br>
            ✨ <em>Ngay khi Admin duyệt, bot sẽ tự động cập nhật đường link công khai (ai cũng bấm vào xem được)!</em>
          </div>
        ` : ''}

        <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: 4px; padding-top: 8px; border-top: 1px solid rgba(255, 255, 255, 0.06); flex-wrap: wrap;">
          <div style="font-family: monospace; font-size: 11px; color: #64748b; max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
            ${escapeHtml(postUrl)}
          </div>
          <div style="display: flex; gap: 6px;">
            <button type="button" class="btn btn-secondary btn-sm" onclick="copySinglePostUrl('${escapeHtml(postUrl)}')" style="font-size: 11px; padding: 4px 10px;">
              📋 Copy link
            </button>
            <a href="${escapeHtml(postUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm" style="background: ${isPendingLink ? '#d97706' : '#2563eb'}; color: #ffffff; text-decoration: none; font-size: 11.5px; font-weight: 700; padding: 5px 12px; border-radius: 6px; display: inline-flex; align-items: center; gap: 4px;">
              ${isPendingLink ? `🔗 Mở hàng đợi chờ duyệt (${escapeHtml(nickId)}) ↗` : `🔗 Bấm Vào Xem Bài Viết ↗`}
            </a>
          </div>
        </div>
      </div>
    `;
  }).join("");
}

function copyAllFilteredPostedLinks() {
  if (!CURRENT_FILTERED_POST_URLS || CURRENT_FILTERED_POST_URLS.length === 0) {
    showToast("Không có link nào để sao chép!", "warning");
    return;
  }
  const text = CURRENT_FILTERED_POST_URLS.join("\n");
  navigator.clipboard.writeText(text).then(() => {
    showToast(`🎉 Đã sao chép ${CURRENT_FILTERED_POST_URLS.length} link bài viết vào clipboard!`, "success");
  }).catch(() => {
    showToast("Không thể sao chép tự động", "error");
  });
}

function copySinglePostUrl(url) {
  if (!url) return;
  navigator.clipboard.writeText(url).then(() => {
    showToast("Đã copy link bài viết!", "success");
  });
}






// ==========================================================
// CẤU HÌNH SỐ LƯỢNG NHÓM & THỜI GIAN NGHỈ TỪNG QUẬN
// ==========================================================
async function loadCampaignSettings() {
  try {
    const res = await fetch("/api/settings/campaign");
    const data = await res.json();
    if (data.status === "ok") {
      STATE.campaignSettings = data;
      const minEl = document.getElementById("inputDelayMin");
      const maxEl = document.getElementById("inputDelayMax");
      const antiEl = document.getElementById("chkAntiFingerprint");
      if (minEl && data.delay_min) minEl.value = data.delay_min;
      if (maxEl && data.delay_max) maxEl.value = data.delay_max;
      if (antiEl && data.enable_anti_fingerprint !== undefined) antiEl.checked = data.enable_anti_fingerprint;

      updateCurrentDistrictConfigDisplay();
      renderDistrictTargetChips();
    }
  } catch (e) {
    console.error("Lỗi tải campaign settings:", e);
  }
}
window.loadCampaignSettings = loadCampaignSettings;

function getCurrentActiveDistrict() {
  if (STATE.selectedDistricts && STATE.selectedDistricts.length > 0) {
    return STATE.selectedDistricts[0];
  }
  return "Quận 1";
}

function getCurrentDistrictTargetCount() {
  const dist = getCurrentActiveDistrict();
  const map = STATE.campaignSettings?.district_target_groups || {};
  return parseInt(map[dist]) || (dist === "Quận 1" ? 11 : 10);
}

function getDynamicConfiguredTarget() {
  // 1. Nếu có Ma Trận 4 khung giờ: lấy tổng số bài của khung giờ đang bật hoặc khung giờ đầu tiên
  if (STATE.matrixConfig && STATE.matrixConfig.slots) {
    const activeSlot = STATE.matrixConfig.slots.find(s => s.enabled) || STATE.matrixConfig.slots[0];
    if (activeSlot && activeSlot.rotations && activeSlot.rotations.length > 0) {
      const sum = activeSlot.rotations.reduce((acc, r) => acc + (parseInt(r.max_groups) || 10), 0);
      if (sum > 0) return sum;
    }
  }
  // 2. Nếu người dùng cấu hình ở ô inputTargetGroupsDistrict
  const inputEl = document.getElementById("inputTargetGroupsDistrict");
  if (inputEl && parseInt(inputEl.value) > 0) {
    return parseInt(inputEl.value);
  }
  // 3. Nếu có trong campaignSettings
  const map = STATE.campaignSettings?.district_target_groups || {};
  const currentDist = getCurrentActiveDistrict();
  if (map[currentDist]) {
    return parseInt(map[currentDist]) || 30;
  }
  return 30;
}
window.getDynamicConfiguredTarget = getDynamicConfiguredTarget;

function updateCurrentDistrictConfigDisplay() {
  const dist = getCurrentActiveDistrict();
  const txtDist = document.getElementById("txtCurrentDistrictConfig");
  if (txtDist) txtDist.textContent = dist;

  const count = getCurrentDistrictTargetCount();
  const inputEl = document.getElementById("inputTargetGroupsDistrict");
  if (inputEl) inputEl.value = count;

  const rangeEl = document.getElementById("rangeMaxGroups");
  if (rangeEl) rangeEl.value = count;

  const badgeEl = document.getElementById("txtActiveGroupSelectedBadge");
  if (badgeEl) badgeEl.textContent = `✓ Sẽ đăng: ${count} nhóm`;

  const btnTop = document.getElementById("btnSelectTop10Groups");
  if (btnTop) btnTop.innerHTML = `⭐ Chọn Top ${count} Đông TV Nhất`;
}
window.updateCurrentDistrictConfigDisplay = updateCurrentDistrictConfigDisplay;

function onTargetGroupsChanged(val) {
  let count = parseInt(val);
  if (isNaN(count) || count < 1) count = 1;
  const dist = getCurrentActiveDistrict();
  if (!STATE.campaignSettings) STATE.campaignSettings = { district_target_groups: {} };
  if (!STATE.campaignSettings.district_target_groups) STATE.campaignSettings.district_target_groups = {};

  STATE.campaignSettings.district_target_groups[dist] = count;

  const rangeEl = document.getElementById("rangeMaxGroups");
  if (rangeEl) rangeEl.value = count;

  // Tự động tích chọn đúng số nhóm này
  selectTopGroupsForDistrict(count, false);
  renderDistrictTargetChips();

  if (!STATE.tracker.is_running) {
    STATE.tracker.total_target = count;
    renderTracker(STATE.tracker);
    renderLogMissionStatus(STATE.tracker);
  }
}
window.onTargetGroupsChanged = onTargetGroupsChanged;

function adjustTargetGroups(delta) {
  const inputEl = document.getElementById("inputTargetGroupsDistrict");
  let cur = parseInt(inputEl ? inputEl.value : 10) || 10;
  cur = Math.max(1, cur + delta);
  if (inputEl) inputEl.value = cur;
  onTargetGroupsChanged(cur);
}
window.adjustTargetGroups = adjustTargetGroups;

function renderDistrictTargetChips() {
  const container = document.getElementById("districtTargetChipsList");
  if (!container) return;
  const map = STATE.campaignSettings?.district_target_groups || {};
  const currentDist = getCurrentActiveDistrict();

  const districts = ["Quận 1", "Quận 3", "Quận 10", "Bình Thạnh", "Phú Nhuận", "Tân Bình", "Quận 4", "Quận 7"];
  container.innerHTML = districts.map(d => {
    const count = map[d] !== undefined ? map[d] : (d === "Quận 1" ? 11 : 10);
    const isActive = d === currentDist;
    return `
      <span onclick="selectDistrictForConfig('${d}')" style="cursor: pointer; font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px; border: 1px solid ${isActive ? '#171717' : '#d6cfc2'}; background: ${isActive ? '#171717' : '#eae6de'}; color: ${isActive ? '#ffffff' : '#5c574f'}; transition: all 120ms ease;" title="Bấm để cấu hình quận ${d}">
        ${d}: ${count} nhóm
      </span>
    `;
  }).join("");
}
window.renderDistrictTargetChips = renderDistrictTargetChips;

function selectDistrictForConfig(dist) {
  STATE.selectedDistricts = [dist];
  renderDistrictChips();
  updateCurrentDistrictConfigDisplay();
  recalcMatchingGroups();
  selectTopGroupsForDistrict(getCurrentDistrictTargetCount(), true);
}
window.selectDistrictForConfig = selectDistrictForConfig;

async function saveCampaignConfig() {
  const btn = document.getElementById("btnSaveCampaignConfig");
  const origHtml = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = "⏳ ĐANG LƯU CẤU HÌNH...";
  }

  const currentDist = getCurrentActiveDistrict();
  const inputEl = document.getElementById("inputTargetGroupsDistrict");
  const count = parseInt(inputEl ? inputEl.value : 10) || 10;

  if (!STATE.campaignSettings) STATE.campaignSettings = { district_target_groups: {} };
  if (!STATE.campaignSettings.district_target_groups) STATE.campaignSettings.district_target_groups = {};
  STATE.campaignSettings.district_target_groups[currentDist] = count;

  const delayMin = parseInt(document.getElementById("inputDelayMin")?.value) || 60;
  const delayMax = parseInt(document.getElementById("inputDelayMax")?.value) || 90;
  const antiFingerprint = document.getElementById("chkAntiFingerprint") ? document.getElementById("chkAntiFingerprint").checked : true;

  const payload = {
    district_target_groups: STATE.campaignSettings.district_target_groups,
    delay_min: delayMin,
    delay_max: delayMax,
    enable_anti_fingerprint: antiFingerprint
  };

  try {
    const res = await fetch("/api/settings/campaign", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (data.status === "ok") {
      showToast(`✅ Đã lưu cấu hình: [${currentDist}] ${count} nhóm, nghỉ an toàn ${delayMin}-${delayMax}s thành công!`, "success");
      renderDistrictTargetChips();
      if (!STATE.tracker.is_running) {
        STATE.tracker.total_target = count;
        renderTracker(STATE.tracker);
        renderLogMissionStatus(STATE.tracker);
      }
      // Đồng bộ nếu tab ma trận đang mở
      if (typeof loadMatrixConfig === "function") {
        loadMatrixConfig();
      }
    } else {
      showToast("Lỗi lưu cấu hình: " + (data.message || ""), "error");
    }
  } catch (err) {
    showToast("Lỗi kết nối máy chủ: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
    }
  }
}
window.saveCampaignConfig = saveCampaignConfig;


async function stopCampaignAction() {
  const btnLive = document.getElementById("btnLiveStopCampaign");
  const btnHeader = document.getElementById("btnHeaderStopBot");
  const btnTerminal = document.getElementById("btnTerminalStopBot");

  if (btnLive) {
    btnLive.innerHTML = "⏳ Đang dừng bot...";
    btnLive.disabled = true;
  }
  if (btnHeader) {
    btnHeader.innerHTML = "⏳ Đang dừng...";
    btnHeader.disabled = true;
  }
  if (btnTerminal) {
    btnTerminal.innerHTML = "⏳ Đang dừng...";
    btnTerminal.disabled = true;
  }

  try {
    const res = await fetch("/api/campaign/stop", { method: "POST" });
    const data = await res.json();
    showToast("🛑 Đã gửi lệnh tạm dừng! Bot đang dừng an toàn...", "info");
    if (typeof loadMatrixConfig === "function") {
      loadMatrixConfig();
    }
  } catch (e) {
    showToast("Lỗi gửi lệnh dừng bot: " + e.message, "error");
  }
}
window.stopCampaignAction = stopCampaignAction;
