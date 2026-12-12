/* STADIUM Settings v1 — إعدادات شاملة: شبكة/بث، ترجمة، مظهر وثيمات، بيانات. */
(() => {
"use strict";
const NATIVE = window.StadiumNative || null;
const KEY = "stadium.settings";
const DEF = {
  theme: "sport", uiSize: "M",
  net: { perf: "stable", timeoutSec: 15, ua: "" },
  sub: { lang: "ar", size: 20, color: "#FFFFFF", opacity: 100, bg: "box", bgOpacity: 55, edge: "outline",
         edgeColor: "#000000", font: "sans", bottom: 8, delay: 0, autoFetch: true },
  subSources: [],
  screen: { keepOn: true, orient: "system" }
};
const FONTS = { sans: 'system-ui,"Noto Sans Arabic",Tahoma,sans-serif', serif: '"Noto Naskh Arabic","Traditional Arabic",serif',
  mono: "monospace", bold: '"Noto Kufi Arabic","Noto Sans Arabic",system-ui,sans-serif' };
const THEMES = [["sport","رياضي داكن","linear-gradient(135deg,#4d0b16,#060307)"],["night","ليلي عميق","linear-gradient(135deg,#0d2147,#05080f)"],
  ["light","نهاري فاتح","linear-gradient(135deg,#fff,#e9e2dc)"],["green","ملعب أخضر","linear-gradient(135deg,#0b3a1e,#030a06)"]];
const merge = (a, b) => { const o = Array.isArray(a) ? [] : {}; for (const k in a) o[k] = (a[k] && typeof a[k] === "object" && !Array.isArray(a[k])) ? merge(a[k], (b || {})[k]) : ((b && k in b) ? b[k] : a[k]); return o; };
const clone = o => JSON.parse(JSON.stringify(o));
let S;
function load() {
  let raw = null; try { raw = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
  if (!raw && NATIVE) { try { raw = JSON.parse(NATIVE.getSettings()); } catch (e) {} }
  S = merge(DEF, raw || {});
  if (!raw && NATIVE) { try { if (NATIVE.isLowRam()) S.net.perf = "saver"; } catch (e) {} }
  S.subSources = Array.isArray((raw || {}).subSources) ? raw.subSources : [];
}
function save() {
  const j = JSON.stringify(S);
  try { localStorage.setItem(KEY, j); } catch (e) {}
  if (NATIVE) { try { NATIVE.saveSettings(j); } catch (e) {} }
}
const $ = (s, r) => (r || document).querySelector(s);
const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const rgba = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
const toast = m => { try { (window.toast || alert)(m); } catch (e) {} };

/* ---------- تنسيق الترجمة (يُستخدم للمعاينة وللطبقة المرسومة فوق الفيديو) ---------- */
function subCss(s, sizePx) {
  const t = s.edge === "outline" ? [[-1,-1],[1,-1],[-1,1],[1,1]].map(([x, y]) => `${x}px ${y}px 0 ${s.edgeColor}`).join(",")
    : s.edge === "shadow" ? `0 2px 4px ${s.edgeColor},0 0 6px ${s.edgeColor}` : "none";
  return `color:${rgba(s.color, s.opacity / 100)};font-family:${FONTS[s.font] || FONTS.sans};font-weight:${s.font === "bold" ? 800 : 700};` +
    `background:${s.bg === "none" ? "transparent" : rgba("#000000", s.bgOpacity / 100)};text-shadow:${t};` + (sizePx ? `font-size:${sizePx}px;` : "");
}
function applyAll() {
  const h = document.documentElement;
  h.dataset.theme = S.theme; h.dataset.uiSize = S.uiSize;
  const bg = getComputedStyle(h).getPropertyValue("--bg").trim() || "#060307";
  const meta = $('meta[name="theme-color"]'); if (meta) meta.content = bg;
  if (NATIVE) { try { NATIVE.setBarColor(bg.startsWith("#") && bg.length === 7 ? bg : "#060307", S.theme === "light"); } catch (e) {} }
  let st = $("#sdm-subcss"); if (!st) { st = document.createElement("style"); st.id = "sdm-subcss"; document.head.appendChild(st); }
  const s = S.sub;
  document.documentElement.style.setProperty("--sub-scale", (s.size / 20).toFixed(2));
  st.textContent = `#subov{bottom:${s.bottom}%!important}#stage.pp-ui #subov{bottom:calc(${s.bottom}% + 46px)!important}#subov div{${subCss(s)}}`;
  window.STADIUM_SUB_DELAY = Number(s.delay) || 0;
  // وضع الأداء ← مفاتيح المشغّل الحالية
  const map = { stable: "stable", balanced: "fast", saver: "saver" };
  if (window.__sdmPerf !== S.net.perf) try { window.__sdmPerf = S.net.perf; localStorage.setItem("pp", JSON.stringify(map[S.net.perf] || "stable")); (0, eval)(`if(typeof ppKey!=="undefined"){ppKey=${JSON.stringify(map[S.net.perf] || "stable")};if(typeof paintSaver==="function")paintSaver()}`); } catch (e) {}
  if (NATIVE) { try { NATIVE.keepScreenOn(!!S.screen.keepOn); NATIVE.setOrientation(S.screen.orient); } catch (e) {} }
  try { window.dispatchEvent(new Event("stadium:settings-changed")); } catch (e) {}
}

/* ---------- الواجهة ---------- */
const root = document.createElement("div"); root.id = "sdm";
root.innerHTML = `<header><button class="x" id="sdmX" aria-label="إغلاق">✕</button><b>الإعدادات</b></header><nav id="sdmNav"></nav><div class="body" id="sdmBody"></div>`;
let tab = "net";
const TABS = [["net","البث والشبكة"],["sub","الترجمة"],["src","مصادر الترجمة"],["look","المظهر"],["data","البيانات"],["about","حول"]];
const sw = (id, on) => `<span class="sw"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><i></i></span>`;
const rng = (id, min, max, v, step) => `<input type="range" id="${id}" min="${min}" max="${max}" step="${step || 1}" value="${v}"><span class="val" id="${id}V">${v}</span>`;
const sel = (id, opts, v) => `<select id="${id}">${opts.map(([k, t]) => `<option value="${k}" ${k === v ? "selected" : ""}>${t}</option>`).join("")}</select>`;

function render() {
  $("#sdmNav").innerHTML = TABS.map(([k, t]) => `<button data-t="${k}" class="${k === tab ? "on" : ""}">${t}</button>`).join("");
  const b = $("#sdmBody"), n = S.net, s = S.sub;
  if (tab === "net") b.innerHTML = `
   <div class="card"><h4>وضع الأداء</h4>
    <div class="row"><label>الوضع</label>${sel("perf", [["stable","مستقر (تخزين أكبر)"],["balanced","متوازن"],["saver","توفير البيانات"]], n.perf)}</div>
    <div class="row"><label>مهلة الاتصال (ثانية)</label>${rng("tmo", 5, 60, n.timeoutSec)}</div>
    <div class="row"><label>User-Agent افتراضي</label></div><div class="row"><input type="text" id="ua" style="width:100%" dir="ltr" placeholder="VLC/3.0.20 LibVLC/3.0.20" value="${esc(n.ua)}"></div>
    <div class="hint">زر ▶︎ في شريط المشغّل يفتح المشغّل الأصلي (Media3): أنسب للأجهزة الضعيفة وللترميزات التي يعجز المتصفح عنها.</div></div>
   <div class="card"><h4>الكاش</h4><div class="row"><button class="b d" id="clr">مسح الكاش والملفات المؤقتة</button></div></div>`;
  if (tab === "sub") b.innerHTML = `
   <div class="card"><h4>معاينة</h4><div class="prev"><div id="pv" style="margin-bottom:${s.bottom}%">ترجمة تجريبية بالعربية
سطر ثانٍ لاختبار الوضوح</div></div></div>
   <div class="card"><h4>الخط واللون</h4>
    <div class="row"><label>نوع الخط</label>${sel("font", [["sans","واضح (Sans)"],["serif","نسخ (Serif)"],["bold","كوفي عريض"],["mono","أحادي"]], s.font)}</div>
    <div class="row"><label>الحجم</label>${rng("size", 12, 40, s.size)}</div>
    <div class="row"><label>لون النص</label><input type="color" id="color" value="${s.color}">
      <button class="b" data-c="#FFFFFF">أبيض</button><button class="b" data-c="#FFD400">أصفر</button></div>
    <div class="row"><label>شفافية النص</label>${rng("op", 10, 100, s.opacity)}</div></div>
   <div class="card"><h4>الخلفية والحواف</h4>
    <div class="row"><label>الخلفية</label>${sel("bg", [["box","صندوق شبه شفاف"],["none","بدون خلفية"]], s.bg)}</div>
    <div class="row"><label>شفافية الصندوق</label>${rng("bgop", 0, 100, s.bgOpacity)}</div>
    <div class="row"><label>الحواف</label>${sel("edge", [["outline","إطار"],["shadow","ظل"],["none","بدون"]], s.edge)}<input type="color" id="edgec" value="${s.edgeColor}"></div></div>
   <div class="card"><h4>الموضع والتزامن</h4>
    <div class="row"><label>الارتفاع عن الحافة السفلية (%)</label>${rng("bot", 0, 30, s.bottom)}</div>
    <div class="row"><label>إزاحة التزامن (ثانية)</label>${rng("dly", -10, 10, s.delay, 0.1)}</div>
    <div class="row"><label>اللغة الافتراضية</label>${sel("lang", [["ar","العربية"],["en","English"],["fr","Français"],["tr","Türkçe"]], s.lang)}</div>
    <div class="row"><label>جلب الترجمة تلقائيًا</label>${sw("af", s.autoFetch)}</div></div>`;
  if (tab === "src") b.innerHTML = `
   <div class="card"><h4>مصادر الترجمة المخصصة</h4>
    <div class="hint">أضف رابط قالب يعيد ملف ترجمة (SRT/VTT/ASS) مباشرة. استخدم <b dir="ltr">{q}</b> للاستعلام و<b dir="ltr">{lang}</b> للغة. تُجرَّب المصادر المفعّلة بالترتيب.</div>
    <div id="srcList"></div>
    <div class="row"><input type="text" id="sn" placeholder="اسم المصدر" style="flex:1"></div>
    <div class="row"><input type="url" id="su" dir="ltr" placeholder="https://example.com/sub?q={q}&lang={lang}" style="width:100%"></div>
    <div class="row"><button class="b p" id="sadd">إضافة</button><button class="b" id="sfetch">جلب ترجمة للبث الحالي</button></div></div>
   <div class="card"><h4>OpenSubtitles (الجلب التلقائي)</h4>
    <div class="row"><input type="text" id="osk" dir="ltr" placeholder="API Key" style="width:100%"></div>
    <div class="row"><button class="b p" id="oskS">حفظ المفتاح</button><span class="hint" id="oskH"></span></div></div>`;
  if (tab === "look") b.innerHTML = `
   <div class="card"><h4>الثيم</h4><div class="themes">${THEMES.map(([k, t, g]) => `<button class="th ${k === S.theme ? "on" : ""}" data-th="${k}"><i style="background:${g}"></i>${t}</button>`).join("")}</div></div>
   <div class="card"><h4>الواجهة والشاشة</h4>
    <div class="row"><label>حجم خط الواجهة</label>${sel("ui", [["S","صغير"],["M","عادي"],["L","كبير"],["XL","كبير جدًا"]], S.uiSize)}</div>
    <div class="row"><label>إبقاء الشاشة مضاءة</label>${sw("ko", S.screen.keepOn)}</div>
    <div class="row"><label>التدوير</label>${sel("or", [["system","حسب النظام"],["auto","تلقائي"],["landscape","أفقي"],["portrait","عمودي"]], S.screen.orient)}</div></div>`;
  if (tab === "data") b.innerHTML = `
   <div class="card"><h4>نسخ احتياطي واستعادة</h4>
    <div class="hint">يشمل الإعدادات ومصادر الترجمة والحسابات/القوائم والمفضلة والسجل.</div>
    <div class="row"><button class="b p" id="exp">تصدير</button><button class="b" id="imp">استيراد</button><button class="b d" id="rst">إعادة الضبط</button></div></div>`;
  if (tab === "about") b.innerHTML = `<div class="card"><h4>STADIUM</h4><div class="hint">الإصدار: ${NATIVE ? esc(NATIVE.version()) : "web"}<br>الخادم المحلي: 127.0.0.1:8000<br><span id="hl">…</span></div></div>`;
  bind(); if (tab === "src") renderSrc(); if (tab === "sub") pv(); if (tab === "about") health();
}
function pv() { const e = $("#pv"); if (!e) return; const h = $(".prev").clientHeight || 150; e.style.cssText = subCss(S.sub, Math.round(h * 0.075 * S.sub.size / 20 * 1.5)) + `margin-bottom:${S.sub.bottom}%`; }
function renderSrc() {
  const L = $("#srcList"); L.innerHTML = S.subSources.length ? "" : '<div class="hint">لا توجد مصادر مضافة.</div>';
  S.subSources.forEach((x, i) => { const d = document.createElement("div"); d.className = "src";
    d.innerHTML = `<span class="sw"><input type="checkbox" ${x.enabled ? "checked" : ""}><i></i></span><span class="n">${esc(x.name)}</span><button data-u>▲</button><button data-d>▼</button><button data-x>✕</button>`;
    d.querySelector("input").onchange = e => { x.enabled = e.target.checked; save(); };
    d.querySelector("[data-u]").onclick = () => { if (i) { [S.subSources[i-1], S.subSources[i]] = [S.subSources[i], S.subSources[i-1]]; save(); renderSrc(); } };
    d.querySelector("[data-d]").onclick = () => { if (i < S.subSources.length - 1) { [S.subSources[i+1], S.subSources[i]] = [S.subSources[i], S.subSources[i+1]]; save(); renderSrc(); } };
    d.querySelector("[data-x]").onclick = () => { S.subSources.splice(i, 1); save(); renderSrc(); };
    L.appendChild(d); });
}
async function health() { try { const r = await fetch("/api/health"); $("#hl").textContent = r.ok ? "حالة الخادم: يعمل ✓" : "الخادم لا يستجيب"; } catch (e) { $("#hl").textContent = "الخادم لا يستجيب"; } }
function bind() {
  const on = (id, ev, fn) => { const e = $("#" + id); if (e) e.addEventListener(ev, fn); };
  const num = (id, set) => on(id, "input", e => { set(+e.target.value); const v = $("#" + id + "V"); if (v) v.textContent = e.target.value; save(); applyAll(); pv(); });
  const val = (id, set, ev) => on(id, ev || "change", e => { set(e.target.type === "checkbox" ? e.target.checked : e.target.value); save(); applyAll(); pv(); });
  val("perf", v => S.net.perf = v); num("tmo", v => S.net.timeoutSec = v); val("ua", v => S.net.ua = v.trim(), "input"); val("pn", v => S.net.preferNative = v);
  on("clr", "click", () => { let n = 0; try { n = NATIVE ? NATIVE.clearCache() : 0; } catch (e) {} toast("تم مسح الكاش" + (n ? ` (${n})` : "")); });
  val("font", v => S.sub.font = v); num("size", v => S.sub.size = v); val("color", v => S.sub.color = v, "input"); num("op", v => S.sub.opacity = v);
  val("bg", v => S.sub.bg = v); num("bgop", v => S.sub.bgOpacity = v); val("edge", v => S.sub.edge = v); val("edgec", v => S.sub.edgeColor = v, "input");
  num("bot", v => S.sub.bottom = v); num("dly", v => S.sub.delay = v); val("lang", v => S.sub.lang = v); val("af", v => S.sub.autoFetch = v);
  root.querySelectorAll("[data-c]").forEach(b => b.onclick = () => { S.sub.color = b.dataset.c; save(); applyAll(); render(); });
  root.querySelectorAll("[data-th]").forEach(b => b.onclick = () => { S.theme = b.dataset.th; save(); applyAll(); render(); });
  val("ui", v => S.uiSize = v); val("ko", v => S.screen.keepOn = v); val("or", v => S.screen.orient = v);
  on("sadd", "click", () => { const n = $("#sn").value.trim(), u = $("#su").value.trim();
    if (!/^https?:\/\//i.test(u)) return toast("أدخل رابطًا يبدأ بـ http(s)://");
    S.subSources.push({ id: Date.now().toString(36), name: n || new URL(u).hostname, url: u, enabled: true }); save(); $("#sn").value = $("#su").value = ""; renderSrc(); });
  on("sfetch", "click", fetchCustomSubs);
  fetch("/api/settings/os-key").then(r => r.json()).then(j => { const h = $("#oskH"); if (h) h.textContent = j.has_key ? "المفتاح محفوظ ✓" : "لا يوجد مفتاح"; }).catch(() => {});
  on("oskS", "click", async () => { const k = $("#osk").value.trim(); try { await fetch("/api/settings/os-key", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key: k }) }); $("#oskH").textContent = k ? "تم الحفظ ✓" : "تم الحذف"; $("#osk").value = ""; } catch (e) { toast("تعذّر الحفظ"); } });
  on("exp", "click", exportAll); on("imp", "click", () => NATIVE ? NATIVE.importText() : pickFile());
  on("rst", "click", () => { if (confirm("إعادة ضبط كل الإعدادات؟")) { S = clone(DEF); save(); applyAll(); render(); } });
}

/* ---------- الترجمة المخصصة ---------- */
async function fetchCustomSubs() {
  const srcs = S.subSources.filter(x => x.enabled); if (!srcs.length) return toast("لا توجد مصادر مفعّلة");
  const q = (($("#tTitle") || {}).textContent || "").trim(); if (!q) return toast("شغّل بثًّا أولًا");
  toast("جاري البحث عن ترجمة…");
  try {
    const r = await fetch("/api/subtitle/custom", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: q, language: S.sub.lang, sources: srcs }) });
    const j = await r.json();
    if (j.ok && window.ppSub) { window.ppSub.loadBuffer(j.text, "custom.srt"); toast("تم تحميل الترجمة من: " + j.source); close(); }
    else toast("لم يُعثر على ترجمة");
  } catch (e) { toast("تعذّر الاتصال"); }
}

/* ---------- نسخ احتياطي ---------- */
function exportAll() {
  const dump = { app: "stadium", v: 1, settings: S, ls: {} };
  for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k !== KEY) dump.ls[k] = localStorage.getItem(k); }
  /* STADIUM-311: لا تُصدِّر كلمات المرور إلا بموافقة صريحة (النسخة تحتوي بيانات اشتراكات) */
  let keep = true;
  try { if (/"pass"/.test(dump.ls.profiles || "")) keep = confirm("تضمين كلمات مرور الحسابات في النسخة الاحتياطية؟\nاختر «إلغاء» لإخفائها (ستُدخلها يدويًا بعد الاستعادة)."); } catch (e) {}
  if (!keep) {
    try { const P = JSON.parse(dump.ls.profiles); P.forEach(x => { if (x && x.pass) x.pass = ""; }); dump.ls.profiles = JSON.stringify(P); } catch (e) {}
    ["recents", "favs"].forEach(k => { if (dump.ls[k]) dump.ls[k] = dump.ls[k].replace(/\/(movie|series|live)\/[^\/"]+\/[^\/"]+\//g, (m, t) => "/" + t + "/***/***/"); });
  }
  const txt = JSON.stringify(dump, null, 1), name = "stadium-backup-" + new Date().toISOString().slice(0, 10) + ".json";
  if (NATIVE) NATIVE.exportText(name, txt);
  else { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([txt], { type: "application/json" })); a.download = name; a.click(); }
}
function importAll(txt) {
  try { const d = JSON.parse(txt); if (d.app !== "stadium") throw 0;
    S = merge(DEF, d.settings || {}); S.subSources = (d.settings || {}).subSources || []; save();
    Object.entries(d.ls || {}).forEach(([k, v]) => { if (!/^[\w.\-]{1,64}$/.test(k) || typeof v !== "string" || v.length > 3e6) return; try { localStorage.setItem(k, v); } catch (e) {} });
    toast("تمت الاستعادة — سيُعاد التحميل"); setTimeout(() => location.reload(), 900);
  } catch (e) { toast("ملف غير صالح"); }
}
window.__stadiumImport = importAll;
function pickFile() { const i = document.createElement("input"); i.type = "file"; i.accept = ".json"; i.onchange = () => i.files[0] && i.files[0].text().then(importAll); i.click(); }

/* ---------- الفتح/الإغلاق والأزرار ---------- */
const open = t => { if (t) tab = t; render(); root.classList.add("on"); };
const close = () => root.classList.remove("on");
window.StadiumSettings = { open, close };
window.__stadiumBack = () => { if (root.classList.contains("on")) { close(); return true; }
  const sh = $("#sheet.on"); if (sh) { sh.classList.remove("on"); return true; }
  const st = $("#stage.webfs"); if (st) { st.classList.remove("webfs"); return true; }
  if (document.fullscreenElement) { document.exitFullscreen(); return true; } return false; };

let lastPlay = null;
function hookPlay() {
  ["playRaw", "play"].forEach(n => { const f = window[n]; if (typeof f !== "function" || f.__sdm) return;
    const w = function (src) { if (typeof src === "string") lastPlay = { src, via: n }; return f.apply(this, arguments); }; w.__sdm = 1; w.__ag = f.__ag; window[n] = w; });
}
function playNative() {
  if (!NATIVE) return toast("متاح داخل التطبيق فقط");
  if (!lastPlay) return toast("شغّل قناة أولًا");
  let u = lastPlay.src; if (!/^https?:/i.test(u)) u = location.origin + (u.startsWith("/") ? "" : "/hls?u=") + (u.startsWith("/") ? u : encodeURIComponent(u));
  const t = (($("#tTitle") || {}).textContent || "STADIUM").trim();
  // روابط /hls?u=…&ref=…&ua=… تحمل ترويساتها بنفسها عبر الوكيل المحلي؛ الروابط الخارجية المباشرة تأخذ Referer/UA من حقول الواجهة
  const local = u.startsWith(location.origin);
  NATIVE.playNative(u, local ? "" : (($("#refIn") || {}).value || ""), local ? "" : (($("#uaIn") || {}).value || ""), t, "");
}
function addButtons() {
  if (!$("#sdm-fab")) { const f = document.createElement("button"); f.id = "sdm-fab"; f.setAttribute("aria-label", "إعدادات التطبيق");
    f.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>';
    f.onclick = () => open(); document.body.appendChild(f); }
  const tb = $("#tb"); if (tb && !$("#sdm-tbgear")) {
    const mk = (id, txt, fn, label) => { const b = document.createElement("button"); b.className = "tbb"; b.id = id; b.type = "button"; b.setAttribute("aria-label", label); b.textContent = txt; b.style.cssText = "font-size:13px;font-weight:800"; b.onclick = fn; tb.appendChild(b); };
    mk("sdm-tbgear", "⚙", () => open("sub"), "إعدادات"); mk("sdm-tbnat", "▶︎", playNative, "المشغّل الأصلي"); }
}
function init() { load(); document.body.appendChild(root); $("#sdmX").onclick = close;
  $("#sdmNav").onclick = e => { const b = e.target.closest("[data-t]"); if (b) { tab = b.dataset.t; render(); } };
  applyAll(); addButtons(); hookPlay(); setTimeout(() => { hookPlay(); addButtons(); }, 1500); }
document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", init) : init();
})();
