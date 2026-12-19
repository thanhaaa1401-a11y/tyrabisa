const $ = (s) => document.querySelector(s);
const DEFAULTS = { serverUrl: "http://127.0.0.1:8501" };

async function getSettings() {
  const { settings } = await chrome.storage.local.get("settings");
  return { ...DEFAULTS, ...(settings || {}) };
}

async function setStatus(text, kind = "") {
  const el = $("#status");
  el.textContent = text;
  el.className = `status ${kind}`;
}

async function init() {
  const settings = await getSettings();
  $("#server-url").value = settings.serverUrl;
  setStatus(`Đang dùng ${settings.serverUrl}`);
}

$("#btn-save").onclick = async () => {
  let url = $("#server-url").value.trim();
  if (!/^https?:\/\//.test(url)) url = `http://${url}`;
  url = url.replace(/\/+$/, "");
  const { settings } = await chrome.storage.local.get("settings");
  await chrome.storage.local.set({ settings: { ...(settings || {}), serverUrl: url } });
  $("#server-url").value = url;
  setStatus(`Đã lưu ${url}`, "ok");
};

$("#btn-test").onclick = async () => {
  setStatus("Đang kiểm tra…");
  try {
    const settings = await getSettings();
    const res = await fetch(`${settings.serverUrl}/api/health`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    setStatus(`Kết nối OK · pid ${data.pid}`, "ok");
  } catch (err) {
    setStatus(`Không kết nối được: ${err.message} — chạy "npm start" trong thư mục app.`, "err");
  }
};

$("#btn-open").onclick = async () => {
  const settings = await getSettings();
  await chrome.tabs.create({ url: settings.serverUrl });
};

init();