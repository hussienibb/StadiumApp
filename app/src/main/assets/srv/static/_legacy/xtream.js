(() => {
const $ = id => document.getElementById(id);
const KEY = "xt_cfg";
let cfg = {portal: "", user: "", pass: "", ua: "", fmt: "m3u8"};
let mode = "live", prev = null;
try { Object.assign(cfg, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch (e) {} };

const st = document.createElement("style");
st.textContent = `
#xt input[type=password]{width:100%;padding:12px;border-radius:12px;border:1px solid var(--line);background:#0a1020;color:var(--tx);font-size:15px;outline:none}
#xt input[type=password]:focus{border-color:var(--acc)}
#xt .xi{font-size:12px;color:var(--ok);margin-top:10px;line-height:1.7}
#xt .xt-title{display:flex;align-items:center;gap:8px;font-weight:800;margin-bottom:10px}
#xt .xt-title b{background:linear-gradient(90deg,var(--acc),var(--acc2));-webkit-background-clip:text;background-clip:text;color:transparent}
#xt .xt-title small{color:var(--mut);font-size:11px;font-weight:400}`;
document.head.appendChild(st);

const box = document.createElement("div");
box.className = "glass"; box.id = "xt";
box.innerHTML = `
<div class="xt-title">🔑 <b>Xtream Codes</b><small>بوابة + مستخدم + كلمة مرور</small></div>
<label for="xtPortal">عنوان البوابة (Portal URL)</label>
<input id="xtPortal" type="text" placeholder="http://domain.com:8080" autocapitalize="off" autocomplete="off">
<div class="row">
  <div><label for="xtUser">المستخدم</label><input id="xtUser" type="text" autocapitalize="off" autocomplete="off"></div>
  <div><label for="xtPass">كلمة المرور</label><input id="xtPass" type="password" autocomplete="off"></div>
</div>
<details><summary>إعدادات متقدمة</summary>
  <label style="margin-top:10px" for="xtUa">User-Agent (اختياري)</label>
  <input id="xtUa" type="text" placeholder="VLC/3.0.20 LibVLC/3.0.20">
</details>
<div class="acts"><button class="btn" id="xtGo">🔌 اتصال</button><button class="btn g" id="xtForget">نسيان</button></div>
<div class="xi" id="xtInfo"></div>
<div id="xtBrowse" style="display:none">
  <div class="chips" id="xtModes">
    <button data-m="live" class="on">📡 مباشر</button>
    <button data-m="vod">🎬 أفلام</button>
    <button data-m="series">📺 مسلسلات</button>
  </div>
  <select id="xtCat"></select>
  <button class="btn g" id="xtBack" style="display:none;margin-top:10px;width:100%">↩ رجوع للمسلسلات</button>
</div>`;
const anchor = $("chips");
if (!anchor) return;
anchor.before(box);

$("xtPortal").value = cfg.portal; $("xtUser").value = cfg.user;
$("xtPass").value = cfg.pass; $("xtUa").value = cfg.ua;

async function api(path, extra = {}) {
  const p = new URLSearchParams({portal: cfg.portal, user: cfg.user, pass: cfg.pass, ...extra});
  if (cfg.ua) p.set("ua", cfg.ua);
  const r = await fetch(`/api/xtream/${path}?${p}`);
  let d = {}; try { d = await r.json(); } catch (e) {}
  if (!r.ok || d.error) throw new Error(d.error || `خطأ ${r.status}`);
  return d;
}

function readForm() {
  cfg.portal = $("xtPortal").value.trim(); cfg.user = $("xtUser").value.trim();
  cfg.pass = $("xtPass").value; cfg.ua = $("xtUa").value.trim();
}

async function connect() {
  readForm();
  if (!cfg.portal || !cfg.user || !cfg.pass) return setStatus("أكمل حقول Xtream", "error");
  setStatus("جاري الاتصال بالمزود...");
  try {
    const d = await api("login");
    cfg.fmt = (d.formats.length && !d.formats.includes("m3u8")) ? "ts" : "m3u8";
    save();
    const exp = d.exp_date && !isNaN(d.exp_date) ? new Date(d.exp_date * 1000).toLocaleDateString("ar") : "غير محدد";
    $("xtInfo").textContent = `✅ الحساب: ${d.status || "—"} · ينتهي: ${exp} · الاتصالات: ${d.active_cons ?? "?"}/${d.max_connections ?? "?"} · الصيغة: ${cfg.fmt}`;
    $("xtBrowse").style.display = "block";
    setStatus("تم تسجيل الدخول ✅", "ok");
    await setMode(mode);
  } catch (e) { setStatus(e.message, "error"); }
}

async function setMode(m) {
  mode = m; prev = null; $("xtBack").style.display = "none";
  document.querySelectorAll("#xtModes button").forEach(b => b.classList.toggle("on", b.dataset.m === m));
  const sel = $("xtCat");
  sel.innerHTML = '<option value="__none">جاري جلب التصنيفات...</option>';
  try {
    const d = await api("categories", {type: m});
    sel.innerHTML = '<option value="__none">— اختر تصنيفاً —</option><option value="">الكل (حتى 5000 عنصر)</option>';
    d.categories.forEach(c => {
      const o = document.createElement("option");
      o.value = c.id; o.textContent = c.name || "بدون اسم"; sel.appendChild(o);
    });
    setStatus(`${d.categories.length} تصنيف. اختر واحداً لعرض المحتوى.`, "ok");
  } catch (e) { sel.innerHTML = ""; setStatus(e.message, "error"); }
}

async function loadStreams() {
  const v = $("xtCat").value;
  if (v === "__none") return;
  prev = null; $("xtBack").style.display = "none";
  setStatus("جاري جلب القائمة...");
  try {
    const d = await api("streams", {type: mode, cat: v, fmt: cfg.fmt});
    if (!d.channels.length) return setStatus("لا يوجد محتوى في هذا التصنيف.", "error");
    setChannels(d.channels);
    setStatus(`تم جلب ${d.channels.length} عنصر` + (d.truncated ? ` (من ${d.total}، المعروض أول 5000)` : ""), "ok");
  } catch (e) { setStatus(e.message, "error"); }
}

async function openSeries(ch) {
  setStatus("جاري جلب الحلقات...");
  try {
    const d = await api("series", {series_id: ch.series_id});
    if (!d.channels.length) return setStatus("لا توجد حلقات متاحة.", "error");
    prev = allChannels;
    setChannels(d.channels);
    $("xtBack").style.display = "block";
    setStatus(`${ch.name}: ${d.channels.length} حلقة`, "ok");
  } catch (e) { setStatus(e.message, "error"); }
}

const origPlay = window.playChannel;
window.playChannel = ch => (ch && ch.series_id != null && !ch.url) ? openSeries(ch) : origPlay(ch);

$("xtGo").onclick = connect;
$("xtCat").onchange = loadStreams;
$("xtBack").onclick = () => { if (prev) { setChannels(prev); prev = null; $("xtBack").style.display = "none"; } };
$("xtModes").onclick = e => { const b = e.target.closest("button"); if (b) setMode(b.dataset.m); };
$("xtForget").onclick = () => {
  try { localStorage.removeItem(KEY); } catch (e) {}
  cfg = {portal: "", user: "", pass: "", ua: "", fmt: "m3u8"};
  ["xtPortal", "xtUser", "xtPass", "xtUa"].forEach(i => $(i).value = "");
  $("xtInfo").textContent = ""; $("xtBrowse").style.display = "none";
  setStatus("تم مسح بيانات Xtream.", "ok");
};
})();
