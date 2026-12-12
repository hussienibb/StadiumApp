/* STADIUM-311 */
/* subtitle-manager.js v1
 * ترجمة يدوية (SRT/VTT من الهاتف أو من رابط) + مسارات الترجمة المدمجة في HLS.
 * ملف مستقل: يرسم الترجمة بنفسه داخل #stage (لا يعتمد على art.subtitle) فلا يمسّ
 * player-pro.js ولا audio-guard.js ولا index.html (سوى وسم script واحد).
 * للتشخيص: localStorage.setItem("pp_debug","1")
 */
(() => {
"use strict";
const $ = id => document.getElementById(id);
const stage = $("stage");
if (!stage) { console.warn("[SUB] #stage غير موجود، تخطي"); return; }

const lsGet = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
const DBG = lsGet("pp_debug") === "1";
const log = (...a) => { if (DBG) console.log("[SUB]", ...a); };
const say = (m, t) => { try { if (typeof toast === "function") toast(m, t); else console.log("[SUB]", m); } catch (e) {} };

/* ============================================================
 * 1) دوال نقية: فك الترميز + تحليل SRT/VTT + البحث عن الترجمة الحالية
 * ============================================================ */
function sniffKind(u8) {
  if (u8[0] === 0x50 && u8[1] === 0x4B && u8[2] === 0x03 && u8[3] === 0x04) return "zip";
  if (u8[0] === 0x1F && u8[1] === 0x8B) return "gzip";
  let head = "";
  for (let i = 0; i < Math.min(u8.length, 300); i++) head += String.fromCharCode(u8[i]);
  head = head.trimStart().toLowerCase();
  if (head.startsWith("<!doctype") || head.startsWith("<html")) return "html";
  return "text";
}
function decodeBytes(buf, enc) {
  const u8 = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let e = enc || "auto";
  if (e === "auto") {
    if (u8[0] === 0xFF && u8[1] === 0xFE) e = "utf-16le";
    else if (u8[0] === 0xFE && u8[1] === 0xFF) e = "utf-16be";
    else {
      try { return { text: new TextDecoder("utf-8", { fatal: true }).decode(u8).replace(/^\uFEFF/, ""), enc: "utf-8" }; }
      catch (_) { e = "windows-1256"; }
    }
  }
  return { text: new TextDecoder(e).decode(u8).replace(/^\uFEFF/, ""), enc: e };
}
function parseTime(x) {
  const m = /^(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})$/.exec(String(x == null ? "" : x).trim());
  if (!m) return 0; // STADIUM-PT: نمط غير مطابق → 0 بدل TypeError
  return (+(m[1] || 0)) * 3600 + (+m[2]) * 60 + (+m[3]) + (+m[4].padEnd(3, "0")) / 1000;
}
function cleanText(s) {
  return s.replace(/\{\\[^}]*\}/g, "").replace(/<\/?[^>]+>/g, "").replace(/\\N/g, "\n")
    .replace(/&nbsp;/g, " ").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&").trim();
}
function parseSubs(text) {
  text = text.replace(/\r\n?/g, "\n");
  const cues = [];
  // تعبير نمطي قوي يلتقط التوقيت والنص بأي تنسيق
  const RE = /(?:\d+\n)?(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*\n([\s\S]*?)(?=\n\n|\n*$)/g;
  let match;
  while ((match = RE.exec(text)) !== null) {
    const s = parseTime(match[1]);
    const e = parseTime(match[2]);
    const t = match[3].replace(/<[^>]+>/g, "").trim();
    if (t && e > s) cues.push({ s, e, t });
  }
  return cues.sort((a, b) => a.s - b.s);
}
function cueAt(cues, t) {
  let lo = 0, hi = cues.length - 1, active = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid].s <= t) { active = mid; lo = mid + 1; } else hi = mid - 1;
  }
  for (let i = active; i >= 0; i--) {
    if (cues[i].e > t) return [cues[i]];
  }
  return [];
}

/* ============================================================
 * 2) الحالة والتفضيلات
 * ============================================================ */
let prefs = { size: "M", enc: "auto", autoAr: true };
try { Object.assign(prefs, JSON.parse(lsGet("sub_prefs") || "{}")); } catch (e) {}
const savePrefs = () => lsSet("sub_prefs", JSON.stringify(prefs));
const SIZE_K = { S: 0.058, M: 0.075, L: 0.095 };

let cues = [], shift = 0, raw = null, fname = "", usedEnc = "";
let mode = "off";
let subKey = "", curKey = "", timer = 0, lastSig = "", lastH = 0;
let emb = [], embSel = -1, userPicked = false;
const getHls = () => { try { return typeof hls !== "undefined" ? hls : null; } catch (e) { return null; } };
const vid = () => stage.querySelector("video");

/* ============================================================
 * 3) الطبقة المرسومة فوق الفيديو
 * ============================================================ */
const css = document.createElement("style");
css.textContent = `
#subov{position:absolute;left:4%;right:4%;bottom:14px;z-index:70;display:flex;flex-direction:column;align-items:center;gap:2px;text-align:center;pointer-events:none;direction:rtl}
#stage.pp-ui #subov{bottom:58px}
#subov div{max-width:100%;padding:2px 10px;border-radius:6px;background:var(--st-sub-bg,rgba(0,0,0,.55));color:#fff;font-family:var(--st-sub-font,"Cairo","Noto Naskh Arabic",system-ui,sans-serif);font-weight:700;line-height:1.5;text-shadow:0 1px 3px #000;white-space:pre-wrap;unicode-bidi:plaintext}
#subm{position:fixed;left:0;right:0;bottom:0;z-index:400;display:none;max-height:82vh;overflow:auto;padding:14px;padding-bottom:calc(14px + env(safe-area-inset-bottom,0px));background:linear-gradient(var(--panel1),var(--panel2));border-top:1px solid var(--ln,#2d1219);border-radius:20px 20px 0 0;color:var(--tx);direction:rtl;font-size:14px}
#subm.on{display:block}
#subm .sh{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
#subm button,#subm select,#subm input[type=text]{font:inherit;color:inherit}
#subm .b{border:1px solid var(--ln,#2d1219);background:rgba(255,255,255,.07);border-radius:10px;padding:9px 12px;cursor:pointer}
#subm .b.on{background:linear-gradient(135deg,var(--r,#e11d2e),var(--rd,#8a0c19));border-color:transparent}
#subm .r{display:flex;gap:8px;align-items:center;margin:8px 0;flex-wrap:wrap}
#subm .r>*{flex:none}
#subm input[type=text],#subm select{flex:1;min-width:0;padding:10px;border-radius:10px;border:1px solid var(--ln,#2d1219);background:var(--in);outline:none}
#subm .l{color:var(--mut);font-size:12px;width:100%}
#subm .st{color:var(--mut);font-size:12px;margin-top:6px;line-height:1.7}
#subm .opt{width:100%;text-align:right}`;
document.head.appendChild(css);

const ov = document.createElement("div");
ov.id = "subov";
stage.appendChild(ov);

function paint(list) {
  const sig = list.map(c => c.s).join(",");
  if (sig === lastSig) return;
  lastSig = sig;
  ov.textContent = "";
  for (const c of list) for (const ln of c.t.split("\n")) {
    const d = document.createElement("div");
    d.setAttribute("dir", "auto");
    d.textContent = ln;
    ov.appendChild(d);
  }
}
function tick() {
  const h = stage.clientHeight;
  if (h && h !== lastH) {
    lastH = h;
    /* STADIUM-288: read CSS vars set by stadium-settings or fallback sync */
    const rs = getComputedStyle(document.documentElement);
    const scale = parseFloat(rs.getPropertyValue('--st-sub-scale')) || 1.0;
    const baseK = SIZE_K[prefs.size] || 0.075;
    ov.style.fontSize = Math.max(11, Math.round(h * baseK * scale)) + "px";
    const font = rs.getPropertyValue('--st-sub-font').trim();
    if (font) ov.style.fontFamily = font;
  }
  const v = vid();
  if (mode !== "ext" || !cues.length || !v) return paint([]);
  const time = isNaN(v.currentTime) ? 0 : v.currentTime;
  paint(cueAt(cues, time - shift - (window.STADIUM_SUB_DELAY || 0)));
}
const startTimer = () => { if (!timer) timer = setInterval(tick, 150); };

/* STADIUM-311: جسر قراءة الإعدادات الحقيقية (stadium.settings) بصيغة subSize/subBg القديمة */
function __stSet() {
  try {
    const n = JSON.parse(localStorage.getItem("stadium.settings") || "null");
    if (n && n.sub) return JSON.stringify({ subSize: Math.round((Number(n.sub.size) || 20) / 20 * 100), subBg: n.sub.bg !== "none" });
  } catch (e) {}
  return localStorage.getItem("stadium_settings_v2");
}
/* STADIUM-288: independent sync from localStorage.stadium_settings_v2 */
(function syncSubtitleVars() {
  try {
    const raw = __stSet();
    if (!raw) return;
    const settings = JSON.parse(raw);
    const subSize = Number(settings.subSize) || 100;
    const subBg = settings.subBg !== false;
    const root = document.documentElement;
    root.style.setProperty('--st-sub-scale', (subSize / 100).toFixed(2));
    root.style.setProperty('--st-sub-bg', subBg ? 'rgba(0,0,0,0.75)' : 'transparent');
  } catch (e) {}
  lastH = 0; /* force re-measure */
})();
window.addEventListener('stadium:settings-changed', () => {
  try {
    const raw = __stSet();
    if (!raw) return;
    const settings = JSON.parse(raw);
    const subSize = Number(settings.subSize) || 100;
    const subBg = settings.subBg !== false;
    const root = document.documentElement;
    root.style.setProperty('--st-sub-scale', (subSize / 100).toFixed(2));
    root.style.setProperty('--st-sub-bg', subBg ? 'rgba(0,0,0,0.75)' : 'transparent');
    lastH = 0;
  } catch (e) {}
});
setInterval(() => {
  try {
    const raw = __stSet();
    if (!raw) return;
    const settings = JSON.parse(raw);
    const subSize = Number(settings.subSize) || 100;
    const subBg = settings.subBg !== false;
    const root = document.documentElement;
    const curScale = parseFloat(root.style.getPropertyValue('--st-sub-scale')) || 1.0;
    const newScale = (subSize / 100);
    if (Math.abs(curScale - newScale) > 0.001) {
      root.style.setProperty('--st-sub-scale', newScale.toFixed(2));
      root.style.setProperty('--st-sub-bg', subBg ? 'rgba(0,0,0,0.75)' : 'transparent');
      lastH = 0;
    }
  } catch (e) {}
}, 2000);
const stopTimer = () => { if (timer) { clearInterval(timer); timer = 0; } };

/* ============================================================
 * 4) تحميل الترجمة
 * ============================================================ */
function loadBuffer(buf, name, keepShift) {
  let u8;
  if (typeof buf === "string") {
    u8 = new TextEncoder().encode(buf);
  } else {
    u8 = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  }
  if (u8.length > 2 * 1024 * 1024) return say("الملف كبير جداً (> 2MB)", "error"), false;
  const kind = sniffKind(u8);
  if (kind === "zip" || kind === "gzip") return say("الملف مضغوط. فكّ الضغط ثم اختر ملف SRT", "error"), false;
  if (kind === "html") return say("الرابط أعاد صفحة ويب وليس ملف ترجمة", "error"), false;
  const dec = decodeBytes(u8, prefs.enc);
  let text = dec.text;
  if (/\[Script Info\]/i.test(text) || name.toLowerCase().endsWith(".ass") || name.toLowerCase().endsWith(".ssa")) {
    const out = [];
    let idx = 1;
    for (const line of text.split(/\r?\n/)) {
      if (line.startsWith("Dialogue:")) {
        const parts = line.split(",");
        if (parts.length >= 10) {
          const start = parts[1].trim(), end = parts[2].trim();
          const txt = parts.slice(9).join(",").replace(/\{[^}]*\}/g, "").replace(/\\N/g, "\n").trim();
          if (txt) out.push(`${idx++}\n${start} --> ${end}\n${txt}`);
        }
      }
    }
    text = out.join("\n\n");
  }
  const list = parseSubs(text);
  if (!list.length) return say("لم أجد ترجمة صالحة. تحقق من الصيغة (SRT/VTT) والترميز", "error"), false;
  cues = list; raw = u8; fname = name || "ترجمة"; usedEnc = dec.enc;
  if (!keepShift) shift = 0;
  if (!subKey) subKey = curKey;
  userPicked = true;
  setMode("ext");
  say(`تم تحميل ${list.length} سطر ترجمة (${dec.enc})`, "ok");
  return true;
}
async function loadUrl(url) {
  url = String(url || "").trim();
  if (!/^https?:\/\//i.test(url)) return say("أدخل رابطاً يبدأ بـ http", "error");
  say("جاري جلب الترجمة…");
  try {
    const r = await fetch("/hls?u=" + encodeURIComponent(url), { cache: "no-store" });
    if (!r.ok) return say("رفض الموقع الطلب (HTTP " + r.status + ")", "error");
    loadBuffer(await r.arrayBuffer(), decodeURIComponent((url.split("?")[0].split("/").pop() || "ترجمة")));
  } catch (e) { say("تعذّر الجلب: " + e.message, "error"); }
}
function clearSub(silent) {
  cues = []; raw = null; fname = ""; usedEnc = ""; shift = 0; subKey = "";
  if (mode === "ext") mode = "off";
  paint([]); lastSig = ""; stopTimer(); renderPanel();
  if (!silent) say("أُزيلت الترجمة", "ok");
}

/* ============================================================
 * 5) الأوضاع: إيقاف / ملف / مسار مدمج في HLS
 * ============================================================ */
function setMode(m, idx) {
  const h = getHls();
  mode = m;
  if (m === "emb" && h) { try { h.subtitleDisplay = true; h.subtitleTrack = idx; embSel = idx; } catch (e) { log("subtitleTrack", e); } }
  else if (h && embSel >= 0) { try { h.subtitleTrack = -1; } catch (e) {} embSel = -1; }
  if (m === "ext") startTimer();
  if (m !== "ext") { paint([]); }
  renderPanel();
}
function watchEmbedded(h) {
  if (!window.Hls || !Hls.Events || !Hls.Events.SUBTITLE_TRACKS_UPDATED) return;
  h.on(Hls.Events.SUBTITLE_TRACKS_UPDATED, () => {
    if (getHls() !== h) return;
    emb = (h.subtitleTracks || []).map((t, i) => ({ i, name: t.name || t.lang || ("مسار " + (i + 1)), lang: String(t.lang || "").toLowerCase() }));
    log("مسارات ترجمة مدمجة:", emb);
    if (prefs.autoAr && !userPicked && mode === "off") {
      const a = emb.find(t => /^(ar|ara)/.test(t.lang) || /عرب|arab/i.test(t.name));
      if (a) setMode("emb", a.i);
    }
    renderPanel();
  });
}
if (typeof window.startHls === "function") {
  const baseHls = window.startHls;
  window.startHls = function () {
    emb = []; embSel = -1;
    const r = baseHls.apply(this, arguments);
    const h = getHls();
    if (h) { try { watchEmbedded(h); } catch (e) { log("watchEmbedded", e); } }
    return r;
  };
}

function keyOf(url) {
  try {
    const u = new URL(url, location.href);
    if (/\/remux\/[0-9a-f]{16}\//.test(u.pathname)) return "";
    return u.pathname === "/hls" ? (u.searchParams.get("u") || "") : u.href;
  } catch (e) { return ""; }
}
if (typeof window.play === "function") {
  const basePlay = window.play;
  window.play = function (url) {
    try {
      const k = keyOf(url);
      if (k) {
        if (cues.length && subKey && subKey !== k) { clearSub(true); say("أُزيلت الترجمة (تشغيل عنصر آخر)"); }
        if (cues.length && !subKey) subKey = k;
        curKey = k; userPicked = false;
      }
    } catch (e) { log("play wrap", e); }
    return basePlay.apply(this, arguments);
  };
  window.play.__ag = basePlay.__ag; // STADIUM-AGFLAG
}

/* ============================================================
 * 6) الواجهة: زر CC في الشريط العلوي + لوحة الإعدادات
 * ============================================================ */
const tb = $("tb");
const btn = document.createElement("button");
btn.id = "bSub"; btn.type = "button"; btn.className = "tbb"; btn.textContent = "CC";
btn.setAttribute("aria-label", "الترجمة");
btn.style.cssText = "font-size:11px;font-weight:800";
if (tb) tb.appendChild(btn);
else { btn.style.cssText += ";position:absolute;top:8px;left:52px;z-index:100;width:34px;height:34px;border-radius:50%;border:0;background:rgba(0,0,0,.6);color:#fff"; stage.appendChild(btn); }

const panel = document.createElement("div");
panel.id = "subm";
panel.innerHTML =
  '<div class="sh"><b>الترجمة</b><button type="button" class="b" data-a="close">✕</button></div>' +
  '<div id="smList"></div>' +
  '<div class="r"><button type="button" class="b" data-a="file">📂 ملف من الهاتف</button>' +
  '<input type="file" id="smFile" accept=".srt,.vtt,.txt,.sub" hidden></div>' +
  '<div class="r"><input type="text" id="smUrl" placeholder="رابط ملف الترجمة https://…" autocapitalize="off" autocomplete="off">' +
  '<button type="button" class="b" data-a="url">تحميل</button></div>' +
  '<div class="r"><span class="l">الحجم</span><button type="button" class="b" data-size="S">صغير</button>' +
  '<button type="button" class="b" data-size="M">متوسط</button><button type="button" class="b" data-size="L">كبير</button></div>' +
  '<div class="r"><span class="l">التوقيت</span><button type="button" class="b" data-a="early">⏪ أبكر 0.5</button>' +
  '<button type="button" class="b" data-a="late">⏩ أبطأ 0.5</button><span id="smShift" class="l" style="width:auto"></span>' +
  '<button type="button" class="b" data-a="reset">صفر</button></div>' +
  '<div class="r"><span class="l">الترميز</span><select id="smEnc"><option value="auto">تلقائي</option>' +
  '<option value="utf-8">UTF-8</option><option value="windows-1256">Windows-1256 (عربي قديم)</option>' +
  '<option value="windows-1252">Windows-1252 (لاتيني)</option></select></div>' +
  '<div class="st" id="smSt"></div>';

const fsEl = () => document.fullscreenElement || document.webkitFullscreenElement || null;
function openPanel() { (fsEl() || document.body).appendChild(panel); renderPanel(); panel.classList.add("on"); }
function closePanel() { panel.classList.remove("on"); }

function renderPanel() {
  btn.classList.toggle("on", mode !== "off");
  const list = panel.querySelector("#smList");
  if (!list) return;
  const items = [{ k: "off", label: "⛔ إيقاف الترجمة", on: mode === "off" }];
  if (cues.length) items.push({ k: "ext", label: "📄 " + fname + " (" + cues.length + ")", on: mode === "ext" });
  if (cues.length && cues.length < 50) items.push({ k: "warn", label: "⚠️ الترجمة قصيرة جداً (خاطئة)", on: false });
  for (const t of emb) items.push({ k: "emb:" + t.i, label: "🎞 " + t.name, on: mode === "emb" && embSel === t.i });
  list.textContent = "";
  for (const it of items) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "b opt" + (it.on ? " on" : ""); b.setAttribute("data-pick", it.k); b.textContent = it.label;
    list.appendChild(b);
  }
  panel.querySelectorAll("[data-size]").forEach(x => x.classList.toggle("on", x.getAttribute("data-size") === prefs.size));
  const sel = panel.querySelector("#smEnc"); if (sel) sel.value = prefs.enc;
  const sh = panel.querySelector("#smShift"); if (sh) sh.textContent = (shift > 0 ? "+" : "") + shift.toFixed(1) + " ث";
  const st = panel.querySelector("#smSt");
  if (st) st.textContent = cues.length ? ("الملف: " + fname + " | الترميز المستخدم: " + usedEnc + " | إن ظهرت رموز غريبة غيّر الترميز.")
    : "لم تُحمَّل ترجمة. اختر ملف SRT/VTT أو الصق رابطه. الأحرف العربية المشوّهة تعني غالباً ترميز Windows-1256.";
}
btn.addEventListener("click", e => { e.stopPropagation(); openPanel(); });
panel.addEventListener("click", e => {
  const t = e.target.closest ? e.target.closest("button") : null;
  if (!t) return;
  const a = t.getAttribute("data-a"), pick = t.getAttribute("data-pick"), size = t.getAttribute("data-size");
  if (a === "close") return closePanel();
  if (a === "file") return panel.querySelector("#smFile").click();
  if (a === "url") return loadUrl(panel.querySelector("#smUrl").value);
  if (a === "early") { shift = Math.round((shift - 0.5) * 10) / 10; return renderPanel(); }
  if (a === "late") { shift = Math.round((shift + 0.5) * 10) / 10; return renderPanel(); }
  if (a === "reset") { shift = 0; return renderPanel(); }
  if (size) { prefs.size = size; savePrefs(); lastH = 0; return renderPanel(); }
  if (pick) {
    userPicked = true;
    if (pick === "off") return setMode("off");
    if (pick === "ext") return setMode("ext");
    if (pick.startsWith("emb:")) return setMode("emb", +pick.slice(4));
  }
});
panel.querySelector("#smFile").addEventListener("change", async e => {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  try { loadBuffer(await f.arrayBuffer(), f.name); } catch (er) { say("تعذّر قراءة الملف", "error"); }
  e.target.value = "";
});
panel.querySelector("#smEnc").addEventListener("change", e => {
  prefs.enc = e.target.value; savePrefs();
  if (raw) loadBuffer(raw, fname, true);
});

window.ppSub = { loadBuffer, loadUrl, clearSub, setMode, getState: () => ({ cues: cues.length, mode, shift, subKey, usedEnc }),
  __t: { decodeBytes, parseSubs, cueAt, sniffKind, keyOf, tick } };
renderPanel();
console.log("[SUB] v1 جاهز" + (DBG ? " (تشخيص مفعّل)" : ""));
})();

// --- SURGICAL_GUARD_SUB_MANAGER ---
window.__subSafeParseTime = function(x) {
  if (!x) return 0;
  const m = /^(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})$/.exec(String(x).trim());
  if (!m) return 0;
  return (+(m[1] || 0)) * 3600 + (+m[2]) * 60 + (+m[3]) + (+(m[4] || '0').padEnd(3, '0')) / 1000;
};
