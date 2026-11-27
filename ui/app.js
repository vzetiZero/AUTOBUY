/* AUTO BUY — Electron renderer */
"use strict";

const API = window.AB_API || "http://127.0.0.1:8790";

// ------------------------------------------------------------------ utils
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
};
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, options = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) throw new Error((data && (data.detail || data.error)) || res.statusText);
  return data;
}

function toast(msg, kind = "") {
  const t = el("div", "toast " + kind, msg);
  $("#toasts").appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity .3s"; }, 3200);
  setTimeout(() => t.remove(), 3600);
}

// Tiếng "bíp" ngắn khi bắt được link (Web Audio, không cần file âm thanh)
let _audioCtx = null;
function beep() {
  try {
    _audioCtx = _audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t0 = _audioCtx.currentTime;
    [880, 1180].forEach((freq, i) => {
      const osc = _audioCtx.createOscillator();
      const gain = _audioCtx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, t0 + i * 0.16);
      gain.gain.exponentialRampToValueAtTime(0.18, t0 + i * 0.16 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + i * 0.16 + 0.14);
      osc.connect(gain).connect(_audioCtx.destination);
      osc.start(t0 + i * 0.16);
      osc.stop(t0 + i * 0.16 + 0.16);
    });
  } catch { /* trình duyệt chặn audio — bỏ qua */ }
}

const state = {
  tab: "tasks",
  accounts: [],
  tasks: [],
  proxies: [],
  profiles: [],
  settings: {},
  monitor: {},
  logLines: [],
  logSeq: 0,
  logTask: null,
  logFilter: "",
  logLevel: "",
  selected: { account: null, proxy: null, profile: null, task: null },
  taskLog: [],
};

// ------------------------------------------------------------------ modal
function modal({ title, fields = [], html = "", okText = "Lưu", onOk }) {
  $("#modal-title").textContent = title;
  const body = $("#modal-body");
  body.innerHTML = html;
  const inputs = {};
  fields.forEach((f) => {
    const row = el("div", "row");
    if (f.label) {
      const l = el("label", "lbl", f.label);
      row.appendChild(l);
    }
    let input;
    if (f.type === "checkbox") {
      input = el("input");
      input.type = "checkbox";
      input.checked = !!f.value;
      row.appendChild(input);
      if (f.text) row.appendChild(el("span", "", f.text));
    } else {
      input = el("input");
      input.type = f.type || "text";
      if (f.placeholder) input.placeholder = f.placeholder;
      if (f.value != null) input.value = f.value;
      input.classList.add("full");
      row.appendChild(input);
    }
    inputs[f.name] = input;
    body.appendChild(row);
  });
  const foot = $("#modal-foot");
  foot.innerHTML = "";
  const cancel = el("button", "btn", "Huỷ");
  cancel.onclick = closeModal;
  const ok = el("button", "btn danger", okText);
  ok.onclick = async () => {
    const data = {};
    Object.entries(inputs).forEach(([k, i]) => {
      data[k] = i.type === "checkbox" ? i.checked : i.value;
    });
    try {
      await onOk(data);
      closeModal();
    } catch (e) {
      toast(e.message, "err");
    }
  };
  foot.append(cancel, ok);
  $("#modal-mask").classList.add("show");
  const first = Object.values(inputs)[0];
  if (first) setTimeout(() => first.focus(), 30);
}
const closeModal = () => $("#modal-mask").classList.remove("show");
$("#modal-x").onclick = closeModal;
$("#modal-mask").addEventListener("click", (e) => {
  if (e.target.id === "modal-mask") closeModal();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeModal();
});

// ------------------------------------------------------------------ tabs
function setTab(name) {
  state.tab = name;
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === "panel-" + name));
  if (name === "log") renderLog();
  if (name === "monitor") loadMonitor();
}
$$(".tab").forEach((b) => (b.onclick = () => setTab(b.dataset.tab)));

// ------------------------------------------------------------------ accounts cache
async function loadAccounts() {
  state.accounts = await api("/api/accounts");
  renderAccountPicker();
  if (!state._formRestored) { state._formRestored = true; restoreTaskForm(); }
  renderAccountsTable();
  renderMonitorAccounts();
}

function renderAccountPicker() {
  const box = $("#account-picker");
  box.innerHTML = "";
  if (!state.accounts.length) {
    box.appendChild(el("div", "muted", "Chưa có tài khoản — thêm ở tab Account."));
    return;
  }
  state.accounts.forEach((a) => {
    const row = el("div", "acc-row");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = a.id;
    cb.checked = a.enabled;
    cb.dataset.acc = a.id;
    const label = el("span", "", `${a.enabled ? "▸" : "·"} ${esc(a.name)} — ${esc(a.email)}`);
    row.append(cb, label);
    box.appendChild(row);
  });
}

function renderAccountsTable() {
  const tb = $("#acc-table tbody");
  tb.innerHTML = "";
  if (!state.accounts.length) {
    const tr = el("tr", "empty");
    tr.appendChild(el("td", "", "Chưa có tài khoản"));
    tr.querySelector("td").colSpan = 6;
    tb.appendChild(tr);
    return;
  }
  state.accounts.forEach((a) => {
    const tr = el("tr");
    tr.dataset.id = a.id;
    tr.innerHTML = `
      <td>${esc(a.id)}</td>
      <td>${esc(a.name)}</td>
      <td>${esc(a.email)}</td>
      <td>${esc(a.profile || "—")}</td>
      <td>${esc(a.proxy_label || "-")}</td>
      <td><span class="dot ${a.enabled ? "on" : ""}"></span> ${a.enabled ? "Bật" : "Tắt"}</td>`;
    tr.onclick = () => selectRow("#acc-table", tr, "account", a.id);
    tb.appendChild(tr);
  });
}

function renderMonitorAccounts() {
  const box = $("#m-accounts");
  box.innerHTML = "";
  state.accounts.forEach((a) => {
    const row = el("div", "acc-row");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = a.id;
    cb.dataset.macc = a.id;
    row.append(cb, el("span", "", `${esc(a.name)} — ${esc(a.email)}`));
    box.appendChild(row);
  });
}

function selectRow(tableSel, tr, key, id) {
  $$(tableSel + " tbody tr").forEach((r) => r.classList.remove("sel"));
  tr.classList.add("sel");
  state.selected[key] = id;
}

// ------------------------------------------------------------------ TASKS
function taskPayload() {
  const accountIds = $$("#account-picker input[data-acc]")
    .filter((c) => c.checked)
    .map((c) => c.dataset.acc);
  return {
    account_ids: accountIds,
    product_url: $("#f-url").value.trim(),
    quantity: Number($("#f-qty").value || 1),
    max_to_cart: $("#f-maxcart").checked,
    max_price: Number($("#f-maxprice").value || 0),
    max_total: Number($("#f-maxtotal").value || 0),
    auto_confirm: $("#f-autoconfirm").checked,
    dry_run: $("#f-dryrun").checked,
    open_at_jst: $("#f-openat").value.trim(),
    login_now: $("#f-loginnow").checked,
    clear_cart: $("#f-clearcart").checked,
  };
}

$("#f-url-clear").onclick = () => ($("#f-url").value = "");

// Ghi nhớ form Tasks + tài khoản đã tick giữa các lần mở app
const TASK_FORM_KEY = "ab.taskform.v1";
function saveTaskForm(payload) {
  try {
    const picked = $$("#account-picker input[data-acc]").filter((c) => c.checked).map((c) => c.dataset.acc);
    localStorage.setItem(TASK_FORM_KEY, JSON.stringify({ ...payload, account_ids: picked }));
  } catch { /* ignore */ }
}
function restoreTaskForm() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(TASK_FORM_KEY) || "null"); } catch { saved = null; }
  if (!saved) return;
  const set = (sel, v) => { const n = $(sel); if (n && v != null) n.value = v; };
  const chk = (sel, v) => { const n = $(sel); if (n && typeof v === "boolean") n.checked = v; };
  set("#f-url", saved.product_url);
  set("#f-qty", saved.quantity);
  set("#f-maxprice", saved.max_price);
  set("#f-maxtotal", saved.max_total);
  set("#f-openat", saved.open_at_jst);
  chk("#f-maxcart", saved.max_to_cart);
  chk("#f-autoconfirm", saved.auto_confirm);
  chk("#f-dryrun", saved.dry_run);
  chk("#f-loginnow", saved.login_now);
  chk("#f-clearcart", saved.clear_cart);
  const picked = new Set(saved.account_ids || []);
  $$("#account-picker input[data-acc]").forEach((c) => {
    if (picked.size) c.checked = picked.has(c.dataset.acc);
  });
}

$("#btn-start").onclick = async () => {
  const payload = taskPayload();
  if (!payload.account_ids.length) return toast("Chưa tick tài khoản nào.", "warn");
  if (!payload.product_url) return toast("Chưa nhập URL sản phẩm.", "warn");
  saveTaskForm(payload);
  try {
    const r = await api("/api/tasks/start", { method: "POST", body: payload });
    const n = (r.ids || []).length;
    const skipped = (r.skipped || []).length;
    toast(`Đã tạo ${n} task${skipped ? ` · bỏ qua ${skipped}` : ""}.`, skipped ? "warn" : "ok");
    (r.warnings || []).forEach((w) => toast(`${w.account || w.account_id}: ${w.reason}`, "warn"));
    state.logTask = null;
    await refreshTasks();
  } catch (e) { toast(e.message, "err"); }
};

$("#btn-stopall").onclick = async () => {
  try {
    const r = await api("/api/tasks/stop-all", { method: "POST" });
    toast(`Đã yêu cầu dừng ${r.stopped} task.`, "warn");
    await refreshTasks();
  } catch (e) { toast(e.message, "err"); }
};

$("#btn-pausetask").onclick = async () => {
  const id = state.selected.task;
  if (!id) return toast("Chọn một task trong bảng trước.", "warn");
  try {
    await api(`/api/tasks/${id}/pause`, { method: "POST" });
    toast("Task sẽ dừng lại trước bước thanh toán.", "");
    await refreshTasks();
  } catch (e) { toast(e.message, "err"); }
};

$("#btn-resumetask").onclick = async () => {
  const id = state.selected.task;
  if (!id) return toast("Chọn một task trong bảng trước.", "warn");
  try {
    await api(`/api/tasks/${id}/resume`, { method: "POST" });
    toast("Đã tiếp tục task.", "ok");
    await refreshTasks();
  } catch (e) { toast(e.message, "err"); }
};

$("#btn-clearfinished").onclick = async () => {
  try {
    const r = await api("/api/tasks/clear", { method: "POST" });
    toast(`Đã dọn ${r.removed} task đã xong.`, "ok");
    await refreshTasks();
  } catch (e) { toast(e.message, "err"); }
};

$("#btn-precheck").onclick = async () => {
  const payload = taskPayload();
  if (!payload.product_url) return toast("Chưa nhập URL sản phẩm.", "warn");
  toast("Đang kiểm tra link…", "");
  try {
    const r = await api("/api/check-link", {
      method: "POST",
      body: { url: payload.product_url, account_id: payload.account_ids[0] || "" },
    });
    toast(
      r.ok ? `Link OK ${r.status} · ${r.ms} ms — ${r.title || r.url}` : `Link lỗi: ${r.error || "HTTP " + r.status}`,
      r.ok ? "ok" : "err"
    );
  } catch (e) { toast(e.message, "err"); }
};

$("#btn-clearcart").onclick = async () => {
  const payload = taskPayload();
  if (!payload.account_ids.length) return toast("Chưa tick tài khoản nào.", "warn");
  try {
    const r = await api("/api/tasks/clear-cart", { method: "POST", body: { account_ids: payload.account_ids } });
    toast(`Đã mở Chrome dọn giỏ cho ${r.count} tài khoản.`, "ok");
    await refreshTasks();
  } catch (e) { toast(e.message, "err"); }
};

async function refreshTasks() {
  try {
    state.tasks = await api("/api/tasks");
  } catch { return; }
  const tb = $("#task-table tbody");
  tb.innerHTML = "";
  if (!state.tasks.length) {
    const tr = el("tr", "empty");
    const td = el("td", "", "Chưa có task — bấm Bắt đầu để chạy.");
    td.colSpan = 4;
    tr.appendChild(td);
    tb.appendChild(tr);
  } else {
    state.tasks.forEach((t) => {
      const tr = el("tr");
      if (state.selected.task === t.id) tr.classList.add("sel");
      const dotCls = t.status === "running" ? "run" : t.status === "error" ? "err" : t.status === "done" ? "on" : "";
      tr.innerHTML = `
        <td>${esc(t.account)}</td>
        <td><span class="dot ${dotCls}"></span> ${esc(statusVi(t.status))}</td>
        <td>${esc(stepVi(t.step))}</td>
        <td>${fmtTime(t.elapsed)}</td>`;
      tr.onclick = () => { state.selected.task = t.id; state.logTask = t.id; refreshTasks(); };
      tr.ondblclick = () => { state.logTask = t.id; setTab("log"); };
      tb.appendChild(tr);
    });
  }
  renderLogTaskList();
  refreshHistory();
}

async function refreshHistory() {
  const tb = $("#hist-table tbody");
  if (!tb) return;
  let rows = [];
  try { rows = await api("/api/tasks/history?limit=20"); } catch { return; }
  tb.innerHTML = "";
  if (!rows.length) {
    const tr = el("tr", "empty");
    const td = el("td", "", "Chưa có lượt chạy nào được ghi.");
    td.colSpan = 5;
    tr.appendChild(td);
    tb.appendChild(tr);
    return;
  }
  rows.forEach((r) => {
    const tr = el("tr");
    tr.innerHTML = `
      <td>${esc(r.account)}</td>
      <td>${esc(stepVi(r.step || r.status))}</td>
      <td>${esc(sourceVi(r.source))}</td>
      <td title="${esc(r.product_url)}">${esc((r.product_url || "").slice(0, 60))}</td>
      <td>${esc((r.started_at || "").replace("T", " "))}</td>`;
    tr.onclick = () => { state.logTask = r.id; setTab("log"); };
    tb.appendChild(tr);
  });
}

function sourceVi(s) {
  return ({ tasks: "Tasks", monitor: "Monitor", test: "Test", hold: "Treo" }[s] || s || "—");
}

function statusVi(s) {
  return ({ queued: "Chờ", running: "Đang chạy", paused: "Tạm dừng", done: "Xong", error: "Lỗi", stopped: "Đã dừng" }[s] || s);
}

// Bước/kết quả nghiệp vụ do engine trả về
const STEP_VI = {
  pending: "Chuẩn bị",
  ordered: "Đã đặt hàng",
  dry_run: "Dry-run xong",
  out_of_stock: "Hết hàng",
  price_skip: "Giá vượt mức",
  awaiting_confirm: "Chờ xác nhận",
  add_failed: "Không thêm được giỏ",
  checkout_failed: "Không vào thanh toán",
  confirm_failed: "Không bấm được xác nhận",
  unverified: "Chưa xác nhận được",
  stopped: "Đã dừng",
  error: "Lỗi",
};
function stepVi(s) {
  if (!s) return "—";
  return STEP_VI[s] || s;
}
function fmtTime(sec) {
  sec = Math.max(0, Number(sec) || 0);
  const m = Math.floor(sec / 60), s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

// ------------------------------------------------------------------ LOG
function renderLogTaskList() {
  const list = $("#log-tasklist");
  list.innerHTML = "";
  const all = el("div", "tl" + (state.logTask === null ? " active" : ""), "Tất cả");
  all.onclick = () => { state.logTask = null; state.logLines = []; state.logSeq = 0; renderLogTaskList(); renderLog(); };
  list.appendChild(all);
  state.tasks.forEach((t) => {
    const d = el("div", "tl" + (state.logTask === t.id ? " active" : ""));
    d.innerHTML = `<span class="dot ${t.status === "running" ? "run" : ""}"></span> ${esc(t.account)}`;
    d.onclick = () => { state.logTask = t.id; state.logLines = []; state.logSeq = 0; renderLogTaskList(); renderLog(); };
    list.appendChild(d);
  });
}

async function pullLogs() {
  try {
    const q = state.logSeq ? `?after=${state.logSeq}&task_id=${encodeURIComponent(state.logTask || "")}` : `?task_id=${encodeURIComponent(state.logTask || "")}`;
    const r = await api("/api/logs" + (state.logTask && !state.logSeq ? "" : q));
    const lines = r.lines || [];
    if (lines.length) {
      if (!state.logSeq) state.logLines = state.logTask ? lines : state.logLines;
      else state.logLines = state.logLines.concat(lines);
      const last = lines[lines.length - 1];
      if (last) state.logSeq = last.seq;
      if (state.logLines.length > 4000) state.logLines = state.logLines.slice(-3000);
      if (state.tab === "log") renderLog();
    }
  } catch { /* backend đang khởi động */ }
}

function renderLog() {
  const tb = $("#log-rows");
  if (!tb) return;
  const q = state.logFilter.toLowerCase();
  const rows = state.logLines.filter(
    (l) => (!state.logLevel || l.level === state.logLevel) && (!q || (l.text || "").toLowerCase().includes(q))
  );
  tb.innerHTML = "";
  rows.slice(-1500).forEach((l) => {
    const lv = state.logTask ? l.task_id : "";
    const tr = el("tr");
    tr.innerHTML = `
      <td>${esc(l.at || "")}</td>
      <td class="lv-${esc(l.level)}">${esc(l.level)}</td>
      <td class="log-src">${esc(state.logTask ? l.task_id : l.task_id || "app")}</td>
      <td class="lv-${esc(l.level)}">${esc(l.text)}</td>`;
    tb.appendChild(tr);
  });
  if ($("#log-follow").checked) {
    const wrap = tb.closest(".table-wrap");
    if (wrap) wrap.scrollTop = wrap.scrollHeight;
  }
}

$("#log-search").oninput = (e) => { state.logFilter = e.target.value; renderLog(); };
$("#log-level").onchange = (e) => { state.logLevel = e.target.value; renderLog(); };
$("#log-clear").onclick = async () => {
  state.logLines = [];
  renderLog();
  try {
    await api("/api/logs" + (state.logTask ? "?task_id=" + encodeURIComponent(state.logTask) : ""), { method: "DELETE" });
    await pullLogs();
  } catch { /* backend có thể đã tắt */ }
};
$("#log-copy").onclick = async () => {
  const text = state.logLines.map((l) => `${l.at} ${l.level.toUpperCase()} ${l.text}`).join("\n");
  await navigator.clipboard.writeText(text);
  toast("Đã sao chép nhật ký.", "ok");
};
$("#log-save").onclick = () => {
  const text = state.logLines.map((l) => `${l.at}\t${l.level}\t${l.text}`).join("\n");
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const a = el("a");
  a.href = URL.createObjectURL(blob);
  a.download = `autobuy-log-${Date.now()}.txt`;
  a.click();
  URL.revokeObjectURL(a.href);
};
$("#log-folder").onclick = () => window.AB_OPEN_LOG && window.AB_OPEN_LOG();

// ------------------------------------------------------------------ ACCOUNT actions
$("#acc-add").onclick = () =>
  modal({
    title: "Thêm tài khoản",
    fields: [
      { name: "name", label: "Nhãn", placeholder: "acc1" },
      { name: "email", label: "Email" },
      { name: "password", label: "Mật khẩu", type: "password" },
      { name: "profile", label: "Tên profile (tuỳ chọn)" },
    ],
    okText: "Thêm",
    onOk: async (d) => {
      if (!d.email) throw new Error("Email không được trống.");
      await api("/api/accounts", { method: "POST", body: d });
      await loadAccounts();
      toast("Đã thêm tài khoản.", "ok");
    },
  });

$("#acc-edit").onclick = () => {
  const id = state.selected.account;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  const a = state.accounts.find((x) => x.id === id);
  modal({
    title: `Sửa ${a.name}`,
    fields: [
      { name: "name", label: "Nhãn", value: a.name },
      { name: "email", label: "Email", value: a.email },
      { name: "password", label: "Mật khẩu mới", type: "password", placeholder: "để trống = giữ nguyên" },
      { name: "profile", label: "Tên profile", value: a.profile || "" },
      { name: "note", label: "Ghi chú", value: a.note || "" },
    ],
    onOk: async (d) => {
      await api("/api/accounts/" + id, { method: "PUT", body: d });
      await loadAccounts();
      toast("Đã cập nhật.", "ok");
    },
  });
};

$("#acc-del").onclick = async () => {
  const id = state.selected.account;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  if (!confirm("Xoá tài khoản này?")) return;
  await api("/api/accounts/" + id, { method: "DELETE" });
  state.selected.account = null;
  await loadAccounts();
  toast("Đã xoá.", "ok");
};

$("#acc-toggle").onclick = async () => {
  const id = state.selected.account;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  await api(`/api/accounts/${id}/toggle`, { method: "POST" });
  await loadAccounts();
};

// ------------------------------------------------------------------ PROXY
async function loadProxies() {
  state.proxies = await api("/api/proxies");
  const tb = $("#proxy-table tbody");
  tb.innerHTML = "";
  state.proxies.forEach((p) => {
    const tr = el("tr");
    tr.dataset.id = p.account_id;
    const t = p.test || {};
    const s = p.site || {};
    const res = t.ok === true ? "OK" : t.ok === false ? "Lỗi" : "Chưa test";
    // Proxy sống nhưng bị site chặn là trường hợp phổ biến → hiện riêng
    const siteTxt =
      s.ok === true ? "Mở được" : s.ok === false ? `Bị chặn${s.status ? ` (${s.status})` : ""}` : "Chưa test";
    tr.innerHTML = `
      <td>${esc(p.account)}</td>
      <td>${esc(p.proxy)}</td>
      <td>${esc(res)}</td>
      <td>${esc(t.ip || "-")}</td>
      <td>${t.ms != null ? esc(t.ms) : "-"}</td>
      <td class="${s.ok === false ? "cell-bad" : s.ok === true ? "cell-good" : ""}">${esc(siteTxt)}</td>
      <td>${esc(t.at || "-")}</td>`;
    tr.onclick = () => selectRow("#proxy-table", tr, "proxy", p.account_id);
    tb.appendChild(tr);
  });
}

async function testProxy(accountId) {
  try {
    const r = await api(`/api/proxies/${accountId}/test`, { method: "POST" });
    toast(r.ok ? `Proxy OK · IP ${r.ip} · ${r.ms}ms` : `Proxy lỗi: ${r.error || ""}`, r.ok ? "ok" : "err");
  } catch (e) { toast(e.message, "err"); }
  await loadProxies();
}

async function testProxySite(accountId) {
  try {
    const r = await api(`/api/proxies/${accountId}/test-site`, { method: "POST", body: {} });
    toast(
      r.ok ? `Yodobashi OK · HTTP ${r.status} · ${r.ms}ms` : `Proxy bị site chặn: ${r.error || ""}`,
      r.ok ? "ok" : "err",
    );
  } catch (e) { toast(e.message, "err"); }
  await loadProxies();
}

$("#px-test1").onclick = () => state.selected.proxy ? testProxy(state.selected.proxy) : toast("Chọn một dòng trước.", "warn");
$("#px-testall").onclick = async () => {
  const list = state.proxies.filter((p) => p.proxy !== "-");
  if (!list.length) return toast("Chưa có proxy nào để test.", "warn");
  toast(`Đang test ${list.length} proxy…`, "");
  try {
    const res = await api("/api/proxies/test-all", { method: "POST" });
    const okCount = res.filter((r) => r.ok).length;
    toast(`Test xong: ${okCount}/${res.length} proxy sống.`, okCount === res.length ? "ok" : "warn");
  } catch (e) { toast(e.message, "err"); }
  await loadProxies();
};
$("#px-sitetest").onclick = async () => {
  const list = state.proxies.filter((p) => p.proxy !== "-");
  if (!list.length) return toast("Chưa có proxy nào để test.", "warn");
  toast(`Đang thử mở yodobashi.com qua ${list.length} proxy…`, "");
  try {
    const res = await api("/api/proxies/test-site", { method: "POST", body: {} });
    const okCount = res.filter((r) => r.ok).length;
    toast(
      `${okCount}/${res.length} proxy mở được Yodobashi${okCount < res.length ? " — còn lại bị chặn" : ""}.`,
      okCount === res.length ? "ok" : "warn",
    );
  } catch (e) { toast(e.message, "err"); }
  await loadProxies();
};
$("#px-edit").onclick = () => {
  const id = state.selected.proxy;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  const cur = state.proxies.find((p) => p.account_id === id);
  modal({
    title: "Sửa proxy",
    html: `<p class="note">Dạng: <code>host:port:user:pass</code> hoặc <code>user:pass@host:port</code></p>`,
    fields: [{ name: "proxy", label: "Proxy", value: cur && cur.proxy !== "-" ? cur.proxy : "", placeholder: "1.2.3.4:8080:user:pass" }],
    onOk: async (d) => {
      await api("/api/proxies/" + id, { method: "PUT", body: d });
      await loadProxies();
      toast("Đã lưu proxy.", "ok");
    },
  });
};
$("#px-del").onclick = async () => {
  const id = state.selected.proxy;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  await api("/api/proxies/" + id, { method: "PUT", body: { proxy: "" } });
  await loadProxies();
  toast("Đã xoá proxy.", "ok");
};
// ---- nhập danh sách proxy / tải file ----
function countProxyLines() {
  const text = $("#px-bulk-text").value;
  const n = text
    .trim()
    .startsWith("[")
    ? (() => {
        try {
          const arr = JSON.parse(text);
          const list = Array.isArray(arr) ? arr : arr.proxies || arr.list || arr.items || [];
          return Array.isArray(list) ? list.length : 0;
        } catch { return 0; }
      })()
    : text
        .split("\n")
        .map((s) => s.trim())
        .filter((s) => s && !s.startsWith("#") && !s.startsWith("//") && (s.includes(":") || s.includes(","))).length;
  $("#px-bulk-status").textContent = `${n} proxy trong danh sách`;
  return n;
}
$("#px-bulk-text").oninput = countProxyLines;

$("#px-file").onclick = () => $("#px-file-input").click();

$("#px-file-input").onchange = async (e) => {
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  try {
    const text = await file.text();
    const box = $("#px-bulk-text");
    box.value = box.value.trim() ? box.value.trim() + "\n" + text.trim() : text.trim();
    countProxyLines();
    toast(`Đã nạp ${file.name}`, "ok");
  } catch (err) {
    toast("Không đọc được file: " + err.message, "err");
  } finally {
    e.target.value = "";
  }
};

async function applyBulkProxies(mode = "none") {
  const text = $("#px-bulk-text").value;
  if (!countProxyLines()) return toast("Danh sách proxy trống.", "warn");
  const target = $("#px-bulk-target").value;
  const body = {
    text,
    target,
    mode: $("#px-bulk-mode") ? $("#px-bulk-mode").value : "each",
    clear: $("#px-bulk-clear").checked,
    account_ids: target === "selected" ? state.accounts.filter((a) => a.id === state.selected.proxy).map((a) => a.id) : [],
  };
  if (target === "selected" && !body.account_ids.length) return toast("Chọn một tài khoản trong bảng trước.", "warn");
  try {
    const r = await api("/api/proxies/bulk", { method: "POST", body });
    const extra = [r.missing ? `${r.missing} acc thiếu proxy` : "", r.unused ? `${r.unused} dòng dư` : ""]
      .filter(Boolean).join(" · ");
    toast(`Đã gán ${r.applied}/${r.targets} proxy${extra ? ` · ${extra}` : ""}`, "ok");
    await loadProxies();
    if (mode !== "none" && r.applied) {
      const site = mode === "site";
      toast(`Đang ${site ? "mở thử yodobashi.com qua" : "test"} ${r.applied} proxy…`, "");
      const res = await api(site ? "/api/proxies/test-site" : "/api/proxies/test-all", { method: "POST", body: {} });
      const okCount = res.filter((x) => x.ok).length;
      toast(
        site
          ? `${okCount}/${res.length} proxy mở được Yodobashi${okCount < res.length ? " — còn lại bị chặn" : ""}.`
          : `Test xong: ${okCount}/${res.length} proxy sống.`,
        okCount === res.length ? "ok" : "warn",
      );
      await loadProxies();
    }
  } catch (e) { toast(e.message, "err"); }
}

$("#px-bulk-apply").onclick = () => applyBulkProxies("none");
$("#px-bulk-test").onclick = () => applyBulkProxies("connect");
$("#px-bulk-site").onclick = () => applyBulkProxies("site");

$("#px-prune").onclick = async () => {
  const blocked = state.proxies.filter((p) => p.has_proxy && p.site && p.site.ok === false);
  if (!blocked.length) return toast("Không có proxy nào đã test và bị chặn.", "");
  if (!confirm(`Xoá proxy của ${blocked.length} tài khoản đã bị Yodobashi chặn?\n\n${blocked.map((p) => p.account.split(" · ")[0]).join(", ")}`)) return;
  try {
    const r = await api("/api/proxies/prune-blocked", { method: "POST", body: {} });
    toast(`Đã xoá proxy của ${r.removed} tài khoản.`, "ok");
    await loadProxies();
  } catch (e) { toast(e.message, "err"); }
};

// ------------------------------------------------------------------ PROFILE
async function loadProfiles() {
  state.profiles = await api("/api/profiles");
  const tb = $("#profile-table tbody");
  tb.innerHTML = "";
  state.profiles.forEach((p) => {
    const tr = el("tr");
    tr.dataset.id = p.id;
    tr.innerHTML = `<td>${esc(p.id)}</td><td>${esc(p.name)}</td><td>${esc(p.card_number || "—")}</td><td>${esc(p.note || "")}</td>`;
    tr.onclick = () => selectRow("#profile-table", tr, "profile", p.id);
    tb.appendChild(tr);
  });
}

$("#pf-add").onclick = () =>
  modal({
    title: "Thêm profile thẻ",
    fields: [
      { name: "name", label: "Tên", placeholder: "Tên in trên thẻ" },
      { name: "card_number", label: "Số thẻ", type: "password" },
      { name: "card_exp", label: "Hết hạn (MM/YY)", placeholder: "12/28" },
      { name: "cvv", label: "CVV", type: "password" },
      { name: "note", label: "Ghi chú", value: "Chỉ CVV (thẻ lưu trên Yodobashi)" },
    ],
    okText: "Thêm",
    onOk: async (d) => {
      if (!d.name) throw new Error("Tên không được trống.");
      await api("/api/profiles", { method: "POST", body: d });
      await loadProfiles();
      toast("Đã thêm profile.", "ok");
    },
  });

$("#pf-cvv").onclick = () => {
  const id = state.selected.profile;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  modal({
    title: "Đặt CVV",
    fields: [{ name: "cvv", label: "CVV", type: "password" }],
    onOk: async (d) => {
      await api("/api/profiles/" + id, { method: "PUT", body: d });
      await loadProfiles();
      toast("Đã lưu CVV.", "ok");
    },
  });
};

$("#pf-del").onclick = async () => {
  const id = state.selected.profile;
  if (!id) return toast("Chọn một dòng trước.", "warn");
  if (!confirm("Xoá profile này?")) return;
  await api("/api/profiles/" + id, { method: "DELETE" });
  await loadProfiles();
  toast("Đã xoá.", "ok");
};

// ------------------------------------------------------------------ SETTINGS
async function loadSettings() {
  state.settings = await api("/api/settings");
  const s = state.settings;
  $("#s-autoconfirm").checked = !!s.auto_confirm;
  $("#s-headless").checked = !!s.headless;
  $("#s-timeout").value = s.timeout_request ?? 15;
  $("#s-cycle").value = s.monitor_cycle ?? 5;
  $("#s-lead").value = s.login_before_min ?? 4;
  $("#s-3ds").value = s.wait_3ds ?? 180;
  $("#s-cardnext").value = s.wait_card_next ?? 45;
  $("#s-checkout").value = s.wait_checkout ?? 45;
  $("#s-webhook").value = "";
  $("#s-webhook").placeholder = s.has_webhook ? "Đã lưu webhook (để trống = giữ nguyên)" : "https://discord.com/api/webhooks/...";
}

$("#s-save").onclick = async () => {
  const body = {
    auto_confirm: $("#s-autoconfirm").checked,
    headless: $("#s-headless").checked,
    timeout_request: Number($("#s-timeout").value || 15),
    monitor_cycle: Number($("#s-cycle").value || 5),
    login_before_min: Number($("#s-lead").value || 4),
    wait_3ds: Number($("#s-3ds").value || 180),
    wait_card_next: Number($("#s-cardnext").value || 45),
    wait_checkout: Number($("#s-checkout").value || 45),
  };
  const hook = $("#s-webhook").value.trim();
  if (hook) body.webhook_url = hook;
  try {
    await api("/api/settings", { method: "PUT", body });
    $("#s-webhook").value = "";
    await loadSettings();
    toast("Đã lưu cài đặt.", "ok");
  } catch (e) { toast(e.message, "err"); }
};

$("#s-testhook").onclick = async () => {
  try {
    const r = await api("/api/settings/webhook-test", { method: "POST" });
    toast(r.ok ? "Webhook OK." : `Webhook lỗi (HTTP ${r.status})`, r.ok ? "ok" : "err");
  } catch (e) { toast(e.message, "err"); }
};

$("#s-backup").onclick = async () => {
  try {
    const r = await api("/api/db/backup", { method: "POST" });
    toast(`Đã sao lưu (${Math.round((r.size || 0) / 1024)} KB).`, "ok");
    await loadSystemInfo();
  } catch (e) { toast(e.message, "err"); }
};

$("#s-openlogs").onclick = () => window.AB_OPEN_LOG && window.AB_OPEN_LOG();

$("#s-cleanup").onclick = async () => {
  try {
    const r = await api("/api/system/cleanup", { method: "POST", body: { days: 14 } });
    toast(`Đã xoá ${r.removed} tệp cũ.`, "ok");
  } catch (e) { toast(e.message, "err"); }
};

async function loadSystemInfo() {
  try {
    const h = await api("/api/health");
    $("#s-version").textContent = h.version || "—";
    $("#s-count-acc").textContent = (h.db && h.db.accounts) || 0;
    $("#s-count-runs").textContent = (h.db && h.db.runs) || 0;
    const bk = await api("/api/db/backups");
    $("#s-backup-count").textContent = bk.length;
  } catch { /* backend đang khởi động */ }
}

// ------------------------------------------------------------------ MONITOR
async function loadMonitor() {
  try {
    state.monitor = await api("/api/monitor");
  } catch { return; }
  const m = state.monitor;
  $("#m-autostart").checked = !!m.auto_start;
  $("#m-kw-any").value = (m.keywords_any || []).join(", ");
  $("#m-kw-all").value = (m.keywords_all || []).join(", ");
  $("#m-kw-oos").value = (m.keywords_out_of_stock || []).join("\n");
  $("#m-kw-excl").value = (m.keywords_exclude || []).join("\n");
  $("#m-autotask").checked = !!m.auto_task;
  $("#m-mode").value = m.mode || "Auto Checkout (tự bấm xác nhận)";
  $("#m-qty").value = m.quantity ?? 1;
  $("#m-maxqty").checked = !!m.max_quantity;
  $("#m-maxprice").value = m.max_price ?? 0;
  $("#m-dedupe").value = m.dedupe_seconds ?? 60;
  $("#m-hold").checked = !!m.hold_accounts;
  $("#m-holdmax").value = m.hold_max ?? 3;
  $("#m-sound").checked = !!m.sound;

  const running = !!m.running;
  $("#m-status").textContent = running
    ? `Đang nghe${m.dry ? " · chế độ nghe thử" : ""}${m.user ? " · " + m.user : ""}`
    : "Chưa nghe";
  $("#m-dot").className = "dot " + (running ? "run" : "");
  const dryBtn = $("#m-dry");
  if (dryBtn) dryBtn.textContent = running && m.dry ? "Tắt nghe thử" : "Nghe thử (không mua)";
  $("#m-token").placeholder = m.has_token
    ? "Đã lưu token — để trống = giữ nguyên"
    : "Discord user token — chưa có token";
  const stats = m.stats || {};
  $("#m-stat-scanned").textContent = stats.scanned || 0;
  $("#m-stat-filtered").textContent = stats.filtered || 0;
  $("#m-stat-links").textContent = stats.links || 0;

  $$("#m-accounts input[data-macc]").forEach((c) => {
    c.checked = (m.account_ids || []).includes(c.dataset.macc);
  });

  const chBox = $("#m-channels");
  chBox.innerHTML = "";
  (m.channels || []).forEach((c, i) => {
    const row = el("div", "channel-row");
    row.innerHTML = `<span class="nm">${esc(c.guild ? c.guild + " / " : "")}${esc(c.name || c.id)}</span>`;
    const del = el("button", "btn ghost sm", "✕");
    del.onclick = () => {
      const chans = (state.monitor.channels || []).filter((_, j) => j !== i);
      api("/api/monitor", { method: "PUT", body: { channels: chans } }).then(loadMonitor);
    };
    row.appendChild(del);
    chBox.appendChild(row);
  });
  $("#m-held").textContent = (m.held || []).length
    ? `Đã treo ${m.held.length} account: ${m.held.map((h) => h.account).join(", ")}`
    : "Chưa treo account nào (bấm Đăng nhập & treo ngay)";

  const q = m.queue || [];
  $("#m-stat-links").textContent = stats.links || q.length || 0;
  // "Âm thanh khi nổ": kêu 1 tiếng khi hàng đợi có link mới
  const seen = state.queueSeen || 0;
  if (q.length > seen && $("#m-sound") && $("#m-sound").checked) beep();
  state.queueSeen = q.length;
  const qBox = $("#m-queue");
  if (qBox) {
    qBox.innerHTML = "";
    if (!q.length) {
      qBox.appendChild(el("div", "muted", "Chưa bắt được link nào."));
    } else {
      q.slice().reverse().forEach((item) => {
        const row = el("div", "queue-row");
        row.innerHTML = `<span class="t">${esc(item.at || "")}</span>
          <span class="u" title="${esc(item.url)}">${esc((item.url || "").slice(0, 70))}</span>
          <span class="ch">${esc(item.author || "")}</span>`;
        row.onclick = () => { $("#f-url").value = item.url || ""; setTab("tasks"); toast("Đã đưa link vào tab Tasks.", "ok"); };
        qBox.appendChild(row);
      });
    }
  }
}

function monitorPayload() {
  const accountIds = $$("#m-accounts input[data-macc]").filter((c) => c.checked).map((c) => c.dataset.macc);
  const split = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);
  const lines = (v) => v.split("\n").map((s) => s.trim()).filter(Boolean);
  return {
    auto_start: $("#m-autostart").checked,
    keywords_any: split($("#m-kw-any").value),
    keywords_all: split($("#m-kw-all").value),
    keywords_out_of_stock: lines($("#m-kw-oos").value),
    keywords_exclude: lines($("#m-kw-excl").value),
    auto_task: $("#m-autotask").checked,
    account_ids: accountIds,
    mode: $("#m-mode").value,
    quantity: Number($("#m-qty").value || 1),
    max_quantity: $("#m-maxqty").checked,
    max_price: Number($("#m-maxprice").value || 0),
    dedupe_seconds: Number($("#m-dedupe").value || 60),
    hold_accounts: $("#m-hold").checked,
    hold_max: Number($("#m-holdmax").value || 3),
    sound: $("#m-sound").checked,
  };
}

$("#m-save").onclick = async () => {
  try {
    await api("/api/monitor", { method: "PUT", body: monitorPayload() });
    toast("Đã lưu cấu hình monitor.", "ok");
    await loadMonitor();
  } catch (e) { toast(e.message, "err"); }
};

$("#m-start").onclick = async () => {
  const token = $("#m-token").value.trim();
  if (token) {
    await api("/api/settings", { method: "PUT", body: { discord_token: token } });
    $("#m-token").value = "";
  }
  try {
    await api("/api/monitor", { method: "PUT", body: monitorPayload() });
    await api("/api/monitor/start", { method: "POST", body: {} });
    toast("Monitor đã bật.", "ok");
    await loadMonitor();
  } catch (e) { toast(e.message, "err"); }
};

$("#m-stop").onclick = async () => {
  await api("/api/monitor/stop", { method: "POST" });
  toast("Đã dừng monitor.", "warn");
  await loadMonitor();
};

$("#m-dry").onclick = async () => {
  try {
    if (state.monitor && state.monitor.running) {
      // đang chạy: bật/tắt chế độ nghe thử ngay, không cần khởi động lại
      const next = !state.monitor.dry;
      await api("/api/monitor/dry", { method: "POST", body: { dry: next } });
      toast(next ? "Đang nghe thử (không mua)." : "Đã tắt nghe thử — link mới sẽ mua thật.", next ? "ok" : "warn");
    } else {
      await api("/api/monitor/start", { method: "POST", body: { dry: true } });
      toast("Đang nghe thử (không mua).", "ok");
    }
    await loadMonitor();
  } catch (e) { toast(e.message, "err"); }
};

$("#m-test").onclick = async () => {
  const token = $("#m-token").value.trim();
  if (token) await api("/api/settings", { method: "PUT", body: { discord_token: token } });
  try {
    const r = await api("/api/monitor/discord/test", { method: "POST" });
    toast(r.ok ? `Kết nối OK: ${r.user}` : `Lỗi: ${r.error}`, r.ok ? "ok" : "err");
    $("#m-token").value = "";
    await loadSettings();
  } catch (e) { toast(e.message, "err"); }
};

$("#m-token-help").onclick = () => {
  setTab("guide");
  toast("Xem mục 4.1 trong Hướng dẫn.", "");
};

$("#m-addchannel").onclick = async () => {
  modal({
    title: "Thêm kênh Discord",
    html: `<p class="note">Dán ID kênh, hoặc bấm "Dò kênh" để liệt kê kênh của token đã lưu.</p>`,
    fields: [{ name: "id", label: "Channel ID" }, { name: "name", label: "Tên gợi nhớ" }],
    okText: "Thêm",
    onOk: async (d) => {
      if (!d.id) throw new Error("Channel ID trống.");
      const chans = [...(state.monitor.channels || []), { id: d.id, name: d.name || d.id }];
      await api("/api/monitor", { method: "PUT", body: { channels: chans } });
      await loadMonitor();
    },
  });
};

$("#m-fetchchannels").onclick = async () => {
  let list = [];
  try {
    list = await api("/api/monitor/discord/channels");
  } catch (e) {
    return toast(e.message, "err");
  }
  if (!list.length) return toast("Token không đọc được kênh nào.", "warn");
  const have = new Set((state.monitor.channels || []).map((c) => c.id));
  const rows = list
    .map(
      (c, i) => `<label class="chk" style="display:flex;gap:6px;align-items:center;padding:2px 0">
        <input type="checkbox" data-ch="${i}" ${have.has(c.id) ? "checked" : ""} />
        <span>${esc(c.guild ? c.guild + " / " : "")}${esc(c.name || c.id)}</span>
        <span class="muted">${esc(c.id)}</span>
      </label>`
    )
    .join("");
  modal({
    title: `Kênh token đọc được (${list.length})`,
    html: `<div class="channels" style="max-height:340px;overflow:auto">${rows}</div>
      <p class="note">Tick các kênh muốn theo dõi. Bỏ tick hết = theo dõi tất cả.</p>`,
    okText: "Lưu kênh",
    onOk: async () => {
      const picked = $$("#modal-body input[data-ch]")
        .filter((c) => c.checked)
        .map((c) => list[Number(c.dataset.ch)]);
      await api("/api/monitor", {
        method: "PUT",
        body: { channels: picked.map((c) => ({ id: c.id, name: c.name || c.id, guild: c.guild || "" })) },
      });
      await loadMonitor();
      toast(`Đã lưu ${picked.length} kênh.`, "ok");
    },
  });
};

$("#m-h3x-login").onclick = async () => {
  try {
    const r = await api("/api/discover", { method: "POST", body: { url: $("#m-h3x").value.trim() || "https://www.yodobashi.com/" } });
    toast("Đã mở Chrome riêng — đăng nhập rồi đóng cửa sổ.", "ok");
  } catch (e) { toast(e.message, "err"); }
};
$("#m-h3x-check").onclick = async () => {
  const url = ($("#m-h3x").value || "").trim() || (state.monitor && state.monitor.queue && state.monitor.queue.length
    ? state.monitor.queue[state.monitor.queue.length - 1].url
    : "");
  if (!url) return toast("Chưa có link để kiểm tra — dán link h3xagon hoặc chờ monitor bắt link.", "warn");
  $("#m-h3x-status").textContent = "Đang kiểm tra…";
  $("#m-h3x-dot").className = "dot";
  try {
    const r = await api("/api/check-link", { method: "POST", body: { url } });
    $("#m-h3x-dot").className = "dot " + (r.ok ? "on" : "err");
    $("#m-h3x-status").textContent = r.ok
      ? `OK ${r.status} · ${r.ms} ms${r.via_proxy ? " · qua proxy" : ""}`
      : `Lỗi: ${r.error || "HTTP " + r.status}`;
    toast(r.ok ? `Link mở được: ${r.title || r.url}` : `Link lỗi: ${r.error || r.status}`, r.ok ? "ok" : "err");
  } catch (e) {
    $("#m-h3x-dot").className = "dot err";
    $("#m-h3x-status").textContent = e.message;
    toast(e.message, "err");
  }
};

$("#m-holdstart").onclick = async () => {
  const ids = $$("#m-accounts input[data-macc]").filter((c) => c.checked).map((c) => c.dataset.macc);
  if (!ids.length) return toast("Tick tài khoản cần treo trước.", "warn");
  try {
    const r = await api("/api/tasks/hold/start", {
      method: "POST",
      body: { account_ids: ids, limit: Number($("#m-holdmax").value || 3) },
    });
    toast(`Đang treo ${r.held.length} tài khoản — Chrome đã mở, đăng nhập sẵn.`, "ok");
    await loadMonitor();
  } catch (e) { toast(e.message, "err"); }
};

$("#m-holdstop").onclick = async () => {
  try {
    await api("/api/tasks/hold/stop", { method: "POST", body: {} });
    toast("Đã bỏ treo toàn bộ tài khoản.", "warn");
    await loadMonitor();
  } catch (e) { toast(e.message, "err"); }
};

$("#m-queueclear").onclick = async () => {
  try {
    await api("/api/monitor/queue/clear", { method: "POST" });
    renderMonitorLog();
    toast("Đã xoá hàng đợi link.", "ok");
  } catch (e) { toast(e.message, "err"); }
};

$("#m-clear").onclick = async () => {
  $("#m-log").innerHTML = "";
  try {
    await api("/api/logs?task_id=monitor", { method: "DELETE" });
    await pullLogs();
  } catch { /* ignore */ }
};
$("#m-sound").onchange = async () => {
  try {
    await api("/api/monitor", { method: "PUT", body: { sound: $("#m-sound").checked } });
  } catch { /* ignore */ }
};

// ------------------------------------------------------------------ polling
async function tick() {
  await Promise.allSettled([refreshTasks(), pullLogs()]);
  if (state.tab === "monitor") {
    try {
      const m = await api("/api/monitor");
      state.monitor = { ...state.monitor, ...m };
      const running = !!m.running;
      $("#m-status").textContent = running ? `Đang nghe${m.user ? " · " + m.user : ""}` : "Chưa nghe";
      $("#m-dot").className = "dot " + (running ? "run" : "");
      const s = m.stats || {};
      $("#m-stat-scanned").textContent = s.scanned || 0;
      $("#m-stat-filtered").textContent = s.filtered || 0;
      $("#m-stat-links").textContent = s.links || 0;
      renderMonitorLog();
    } catch { /* ignore */ }
  }
  tickHealth();
}

async function tickHealth() {
  try {
    const h = await api("/api/health");
    $("#sb-api").textContent = "API: OK";
    $("#s-api").textContent = "OK · " + h.time;
    const sel = $("#s-selenium");
    if (sel) sel.textContent = h.selenium || "—";
    const mon = $("#sb-text");
    if (mon) {
      mon.textContent = state.monitor && state.monitor.running
        ? `Monitor: đang nghe${state.monitor.user ? " · " + state.monitor.user : ""}`
        : "Sẵn sàng";
    }
  } catch {
    $("#sb-api").textContent = "API: mất kết nối";
  }
}

function renderMonitorLog() {
  const pane = $("#m-log");
  if (!pane) return;
  const lines = state.logLines.filter((l) => l.task_id === "monitor").slice(-300);
  const atBottom = pane.scrollTop + pane.clientHeight >= pane.scrollHeight - 30;
  pane.innerHTML = "";
  lines.forEach((l) => {
    const d = el("div", "lv-" + l.level, `${l.at}  ${l.text}`);
    pane.appendChild(d);
  });
  if (atBottom) pane.scrollTop = pane.scrollHeight;
}

// ------------------------------------------------------------------ guide
const GUIDE = `
<h3>1. Tổng quan</h3>
<p>App gồm 2 phần: <b>engine Python</b> (FastAPI + Selenium, chạy Chrome thật cho từng tài khoản) và <b>giao diện Electron</b>.
Engine chạy cục bộ trên máy này; dữ liệu nhạy cảm (mật khẩu, thẻ, token) được mã hoá DPAPI trong database <code>data/yodobashi.db</code>.</p>
<ul>
<li><b>Tasks</b> — chạy mua/đặt hàng cho các tài khoản đã tick; xem lịch sử 20 lượt gần nhất.</li>
<li><b>Nhật ký</b> — log chi tiết từng task, tìm/lọc/sao chép/lưu file.</li>
<li><b>Monitor</b> — nghe kênh Discord, bắt link Yodobashi mới vào hàng đợi rồi tự tạo task.</li>
<li><b>Account / Proxy / Tên profile</b> — quản lý tài khoản, proxy riêng từng acc, hồ sơ thẻ.</li>
<li><b>Settings</b> — webhook, thời gian chờ, chế độ Chrome ẩn, sao lưu &amp; bảo trì.</li>
</ul>
<p class="note">Kiến trúc theo MVC: <code>ui/</code> (View) → <code>engine/controllers</code> (Controller) → <code>engine/services</code> (nghiệp vụ) → <code>engine/store.py</code> + <code>engine/db.py</code> (Model).</p>

<h3>2. Cài đặt &amp; chạy</h3>
<ul>
<li>Cài Python 3.10+ và Node.js 18+.</li>
<li>Chạy <code>install.bat</code> — tạo <code>.venv</code>, cài thư viện Python và Electron.</li>
<li>Chạy <code>start.bat</code> — bật backend rồi mở giao diện.</li>
<li>Backend riêng: <code>.venv\\Scripts\\python.exe start.py --web</code> · API docs: <code>http://127.0.0.1:8790/docs</code></li>
</ul>

<h3>3. Quy trình mua</h3>
<ul>
<li>Thêm tài khoản ở tab <b>Account</b> (email + mật khẩu). Cột Trạng thái cho biết acc đã sẵn sàng chưa.</li>
<li>Tạo hồ sơ thẻ ở tab <b>Tên profile</b> rồi gán tên profile cho tài khoản.</li>
<li>Gán proxy riêng ở tab <b>Proxy</b> nếu Yodobashi chặn IP.</li>
<li>Dán URL sản phẩm ở tab <b>Tasks</b>, tick tài khoản, đặt giờ mở bán JST (nếu có).</li>
<li>Bấm <b>Bắt đầu</b>. Theo dõi bảng Task, dùng <b>Tạm dừng</b>/<b>Tiếp tục</b> để can thiệp trước bước xác nhận.</li>
</ul>

<h3>4. Proxy</h3>
<ul>
<li><b>Nhập danh sách</b>: dán nhiều dòng, mỗi dòng một proxy — <code>host:port:user:pass</code>, <code>user:pass@host:port</code>, <code>http://host:port</code>, <code>socks5://host:port</code>, CSV <code>host,port,user,pass</code>, hoặc file JSON.</li>
<li><b>Tải file proxy</b>: hỗ trợ .txt / .csv / .json; dòng trống và dòng bắt đầu bằng <code>#</code> bị bỏ qua.</li>
<li>Chọn phạm vi gán: <b>tài khoản đang bật</b>, <b>tài khoản đã chọn</b>, hoặc <b>tất cả</b>, cùng cách chia: lần lượt / lặp vòng / dùng chung.</li>
<li><b>Test kết nối</b> chỉ cho biết proxy có sống (đổi được IP).</li>
<li><b>Test Yodobashi</b> mở thử yodobashi.com bằng Chrome thật qua proxy — cột <b>Yodobashi</b> hiện <span style="color:#4ade80">Mở được</span> hoặc <span style="color:#f87171">Bị chặn (403)</span>.</li>
<li><b>Quan trọng:</b> proxy sống vẫn có thể bị Yodobashi chặn (IP datacenter). Chỉ những proxy <b>Mở được</b> mới nên dùng để mua.</li>
<li><b>Bắt đầu</b> sẽ tự bỏ qua tài khoản có proxy đã test và bị chặn, kèm lý do. Bật <b>Dry-run</b> nếu chỉ muốn kiểm tra. Proxy <i>chưa test</i> chỉ hiện cảnh báo vàng, vẫn chạy.</li>
<li><b>Dọn proxy bị chặn</b> xoá proxy của các tài khoản đã chắc chắn bị chặn; proxy chưa test được giữ nguyên.</li>
<li>Lưu ý: SOCKS có mật khẩu không dùng được vì Chrome không hỗ trợ. Proxy HTTP có mật khẩu đi qua relay nội bộ nên vẫn chạy được.</li>
</ul>

<h3>5. Monitor Discord</h3>
<h3 style="font-size:12px">5.1 Lấy token</h3>
<ul>
<li>Mở Discord bản web (discord.com/app), bấm <code>F12</code> → tab <b>Network</b>.</li>
<li>Lọc <code>api</code>, chọn một request bất kỳ, xem <b>Request Headers</b> → copy giá trị <code>authorization</code>.</li>
<li>Dán token vào ô ở tab Monitor rồi bấm <b>Test kết nối</b>. Token được lưu mã hoá, không cần đăng nhập lại theo phiên.</li>
<li><b>Cảnh báo:</b> self-bot vi phạm điều khoản Discord — dùng tài khoản phụ.</li>
</ul>
<h3 style="font-size:12px">5.2 Lọc từ khoá</h3>
<ul>
<li><b>Từ khoá chung</b>: khớp nếu chứa ít nhất 1 từ; để trống = nhận mọi tin.</li>
<li><b>Từ khoá bắt buộc</b>: phải chứa đủ tất cả.</li>
<li><b>Hết hàng</b>: có từ này thì bỏ qua (Out of Stock, 在庫なし…).</li>
<li><b>Loại trừ</b>: có từ này là bỏ ngay.</li>
</ul>
<h3 style="font-size:12px">5.3 Hàng đợi &amp; treo phiên</h3>
<ul>
<li>Link bắt được đưa vào <b>Hàng đợi link</b>; bấm một dòng để đưa URL sang tab Tasks.</li>
<li><b>Treo sẵn account</b>: mở Chrome và đăng nhập trước, giữ phiên chờ link — <b>Bỏ treo tất cả</b> để đóng.</li>
<li><b>Chế độ</b> khi nổ link: Auto Checkout (mua ngay) · Dừng ở trang xác nhận · Chỉ báo (không mua).</li>
</ul>

<h3>6. Chờ 3-D Secure</h3>
<p>Khi ngân hàng gửi OTP, app dừng ở bước xác thực trong thời gian <code>Chờ 3-D Secure</code>.
Bạn nhập OTP trực tiếp trong cửa sổ Chrome đang mở. Tăng thời gian này nếu ngân hàng chậm gửi mã.</p>

<h3>7. Lỗi thường gặp</h3>
<table>
<tr><th>Hiện tượng</th><th>Cách xử lý</th></tr>
<tr><td>Trang báo IP bị chặn</td><td>Gán proxy khác ở tab Proxy, test lại rồi chạy.</td></tr>
<tr><td>Không thấy nút thêm giỏ</td><td>Sửa selector trong <code>engine/selectors.json</code> (mục <code>product.add_to_cart</code>).</td></tr>
<tr><td>Token Discord 401</td><td>Token hết hạn — lấy lại theo mục 5.1.</td></tr>
<tr><td>Chrome báo profile đang mở</td><td>Đóng cửa sổ Chrome của acc đó rồi chạy lại.</td></tr>
</table>

<h3>8. Cấu trúc dự án</h3>
<ul>
<li><code>engine/api.py</code> — lắp ráp app FastAPI (chỉ include router).</li>
<li><code>engine/container.py</code> — composition root: một chỗ tạo Store + service + controller.</li>
<li><code>engine/controllers/</code> — router HTTP cho từng tài nguyên (không chứa nghiệp vụ).</li>
<li><code>engine/services/</code> — nghiệp vụ: account, proxy, profile, settings, task, monitor, system.</li>
<li><code>engine/errors.py</code> — lỗi nghiệp vụ (mã HTTP đi kèm).</li>
<li><code>engine/yodobashi.py</code> — luồng mua (login → giỏ → thanh toán → xác nhận).</li>
<li><code>engine/browser.py</code> — tạo Chrome riêng từng acc + proxy, và <code>probe_site()</code> để thử proxy với đúng trang đích.</li>
<li><code>engine/proxy_relay.py</code> — relay 127.0.0.1 giúp Chrome dùng được proxy có user/pass (Chrome 137+ đã chặn extension).</li>
<li><code>engine/discord_monitor.py</code> — gateway Discord.</li>
<li><code>engine/db.py</code> · <code>engine/store.py</code> — SQLite + mã hoá dữ liệu.</li>
<li><code>engine/selectors.json</code> — selector site (sửa khi site đổi).</li>
<li><code>desktop/main.js</code> — cửa sổ Electron.</li>
<li><code>ui/</code> — giao diện.</li>
<li><code>ROADMAP.md</code> — bản đồ tab → endpoint → service → bảng, kèm checklist kiểm tra.</li>
</ul>
`;

// ------------------------------------------------------------------ bootstrap
async function boot() {
  $("#guide-body").innerHTML = GUIDE;
  tickHealth();
  try {
    await Promise.all([loadAccounts(), loadProxies(), loadProfiles(), loadSettings(), loadMonitor()]);
  } catch (e) {
    toast("Không kết nối được backend: " + e.message, "err");
  }
  await refreshTasks();
  await pullLogs();
  await loadSystemInfo();
  setInterval(tick, 1500);
  setInterval(loadSettings, 30000);
  setInterval(loadSystemInfo, 30000);
}

boot();
