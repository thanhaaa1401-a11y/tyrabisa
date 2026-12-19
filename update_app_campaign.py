with open('static/app.js', 'r', encoding='utf-8') as f:
    js = f.read()

# 1. Add campaignSettings to STATE in app.js
old_state_def = """  templatePhotoCounts: {}, // Map { template_name: photo_count }
  uploadedImages: [], // array of { filename, data_base64, dataUrl }"""

new_state_def = """  templatePhotoCounts: {}, // Map { template_name: photo_count }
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
  uploadedImages: [], // array of { filename, data_base64, dataUrl }"""

if old_state_def in js:
    js = js.replace(old_state_def, new_state_def, 1)
    print("Added campaignSettings to STATE")
else:
    print("Warning: old_state_def not found")

# 2. Add functions for campaign settings management
campaign_functions = """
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
      <span onclick="selectDistrictForConfig('${d}')" style="cursor: pointer; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 5px; border: 1px solid ${isActive ? '#2563eb' : '#cbd5e1'}; background: ${isActive ? '#2563eb' : '#f1f5f9'}; color: ${isActive ? '#ffffff' : '#334155'}; transition: all 120ms ease;" title="Bấm để cấu hình quận ${d}">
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
"""

# 3. Replace selectTop10Groups with dynamic selectTopGroupsForDistrict
old_select_top_10 = """// --- TỰ ĐỘNG CHỌN TOP 10 NHÓM ĐÔNG THÀNH VIÊN NHẤT ---
function selectTop10Groups(showToastFeedback = true) {
  if (!STATE.matchedGroups || STATE.matchedGroups.length === 0) {
    if (showToastFeedback) {
      showToast("Chưa có nhóm nào phù hợp. Vui lòng bấm chọn quận ở Bước 2!", "warning");
    }
    return;
  }

  // Sắp xếp các nhóm phù hợp theo số lượng thành viên giảm dần
  const sorted = [...STATE.matchedGroups].sort((a, b) => (b.group.members_count || 0) - (a.group.members_count || 0));
  const top10 = sorted.slice(0, 10);
  const top10Indices = new Set(top10.map(m => m.group.index));

  // Tích chọn Top 10 và bỏ chọn tất cả nhóm còn lại
  STATE.excludedGroupIndices.clear();
  sorted.forEach(m => {
    if (!top10Indices.has(m.group.index)) {
      STATE.excludedGroupIndices.add(m.group.index);
    }
  });

  recalcMatchingGroups();

  if (showToastFeedback) {
    const totalMembers = top10.reduce((acc, cur) => acc + (cur.group.members_count || 0), 0);
    const formattedTotal = totalMembers >= 1000000 
      ? (totalMembers / 1000000).toFixed(1) + "M" 
      : (totalMembers / 1000).toFixed(0) + "k";
    showToast(`⭐ Đã tự động chọn 10 nhóm đông thành viên nhất (${formattedTotal} TV) để ưu tiên đăng!`, "success");
  }
}"""

new_select_top_groups = """// --- TỰ ĐỘNG CHỌN TOP NHÓM THEO CẤU HÌNH CỦA QUẬN (MẶC ĐỊNH 11 CHO Q1) ---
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
      ? (totalMembers / 1000000).toFixed(1) + "M" 
      : (totalMembers / 1000).toFixed(0) + "k";
    showToast(`⭐ Đã tự động chọn Top ${topGroups.length} nhóm đông nhất (${formattedTotal} TV) cho ${getCurrentActiveDistrict()}!`, "success");
  }
}
window.selectTopGroupsForDistrict = selectTopGroupsForDistrict;
window.selectTop10Groups = selectTopGroupsForDistrict;"""

if old_select_top_10 in js:
    js = js.replace(old_select_top_10, new_select_top_groups, 1)
    print("Replaced selectTop10Groups with dynamic selectTopGroupsForDistrict")
else:
    print("Warning: old_select_top_10 not found")

# 4. Update recalcMatchingGroups to remove slider clamping and sync active badge
old_slider_calc = """  // Update Slider strictly to active selected count
  const slider = document.getElementById("rangeMaxGroups");
  const sliderVal = document.getElementById("txtSliderValue");
  const sliderHelp = document.getElementById("sliderHelpText");
  const btnStart = document.getElementById("btnStartCampaign");

  if (activeCount > 0) {
    slider.min = "1";
    slider.max = activeCount.toString();
    slider.value = activeCount.toString();
    sliderVal.textContent = `${slider.value} nhóm`;
    sliderHelp.textContent = `Tự động chọn ${activeCount} nhóm bạn đã tích chọn ở trên (ưu tiên nhóm đông TV nhất). Kéo giảm nếu chỉ muốn đăng thử vài nhóm.`;
    slider.disabled = false;
    btnStart.disabled = false;
  } else {
    slider.min = "0";
    slider.max = "0";
    slider.value = "0";
    sliderVal.textContent = "0 nhóm";
    sliderHelp.textContent = total > 0 ? "Bạn đã bỏ chọn hết nhóm. Hãy tích chọn ít nhất 1 nhóm ở trên để bắt đầu." : "Không thể đăng vì chưa có nhóm nào phù hợp với bộ lọc quận.";
    slider.disabled = true;
    btnStart.disabled = true;
  }"""

new_slider_calc = """  // Update Target Count Badge & Inputs (Bỏ thanh trượt giới hạn)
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
  renderDistrictTargetChips();"""

if old_slider_calc in js:
    js = js.replace(old_slider_calc, new_slider_calc, 1)
    print("Updated recalcMatchingGroups slider calculation")
else:
    print("Warning: old_slider_calc not found")

# 5. Insert campaign_functions before DOMContentLoaded or after setupTemplatePhotoDropzone
js = js + "\n" + campaign_functions

# 6. Call loadCampaignSettings on startup
old_init = "loadConfig();"
new_init = "loadConfig();\n  loadCampaignSettings();"
if old_init in js:
    js = js.replace(old_init, new_init, 1)
    print("Added loadCampaignSettings to init")
else:
    print("Warning: old_init not found")

# 7. Update Tab 2 matrix slot rendering to use rot.max_groups or district config instead of hardcoded 'Top 10 nhóm'
js = js.replace(
    '<span style="font-size: 11px; color: #059669; font-weight: 600;">Top 10 nhóm</span>',
    '<span style="font-size: 11px; color: #059669; font-weight: 600;">Top ${rot.max_groups || 10} nhóm</span>'
)
js = js.replace(
    'Đăng: <strong style="color: #0284c7;">Top 10 nhóm</strong>',
    'Đăng: <strong style="color: #0284c7;">Top ${rot.max_groups || 10} nhóm</strong>'
)

with open('static/app.js', 'w', encoding='utf-8') as f:
    f.write(js)
print("Saved static/app.js successfully")
