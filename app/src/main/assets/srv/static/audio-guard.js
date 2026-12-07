/* audio-guard.js — v9-clean
 * مبدأ: لا remux تلقائي أبداً.
 * AAC/MP3/Opus يعمل مباشرة.
 * AC3/DTS → زر يدوي يظهر للمستخدم.
 */
(function() {
"use strict";

if (typeof window.play !== "function") {
  console.warn("[AG] player-pro غير محمّل — تخطي");
  return;
}

const stage = document.getElementById("stage");
const vid = () => stage && stage.querySelector("video");
const seqNow = () => { try { return seq; } catch(e) { return undefined; } };
const abs = u => { try { return new URL(u, location.href).href; } catch(e) { return u; } };
const isRemux = u => /\/remux\/[0-9a-f]{16}\//.test(u);
const DBG = (() => { try { return localStorage.getItem("pp_debug") === "1"; } catch(e) { return false; } })();
const log = (...a) => { if (DBG) console.log("[AG]", ...a); };

// ═══════ فحص دعم ترميز الصوت ═══════
const AUDIO_MIME = {
  aac:   'audio/mp4; codecs="mp4a.40.2"',
  mp4a:  'audio/mp4; codecs="mp4a.40.2"',
  mp3:   "audio/mpeg",
  opus:  'audio/webm; codecs="opus"',
  vorbis:'audio/webm; codecs="vorbis"',
  flac:  "audio/flac",
  ac3:   'audio/mp4; codecs="ac-3"',
  eac3:  'audio/mp4; codecs="ec-3"',
};
const NEVER = new Set([
  "dts","truehd","mlp","mp2",
  "pcm_s24le","pcm_s32le","pcm_bluray","pcm_dvd",
  "wmav1","wmav2","wmapro","cook","amr_nb","amr_wb"
]);

function canMse(c) {
  c = String(c || "").split(",")[0].trim().toLowerCase();
  if (!c) return true;
  if (c === "aac" || c === "mp4a" || /^mp4a\.40/.test(c)) return true; // AAC variants مدعومة
  if (NEVER.has(c)) return false;
  const m = AUDIO_MIME[c] || ('audio/mp4; codecs="' + c + '"');
  try {
    return !window.MediaSource || !MediaSource.isTypeSupported || MediaSource.isTypeSupported(m);
  } catch(e) { return true; }
}

// ═══════ الحالة ═══════
let cur = null, wdT = null, manualBtn = null;
// STADIUM-AG: epoch يُلغي أي تحويل جارٍ إن غيّر المستخدم القناة أو أوقف البث
let epoch = 0, selfPlay = false, internalStop = false;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const withTimeout = (p, ms, msg) => { let t; return Promise.race([p, new Promise((_, rej) => { t = setTimeout(() => rej(new Error(msg)), ms); })]).finally(() => clearTimeout(t)); };
function openNative(st) {   // على أندرويد لا يوجد ffmpeg: المشغّل الأصلي (Media3) بديل التحويل
  try {
    const t = ((document.getElementById("tTitle") || {}).textContent || "STADIUM").trim();
    window.StadiumNative.playNative(abs(st.url), "", "", t, "");
    internalStop = true;
    try { if (typeof window.stopAll === "function") window.stopAll(); } finally { internalStop = false; }
  } catch (e) { if (window.toast) window.toast("تعذر فتح المشغّل الأصلي", "error"); }
}

const stale = st => !st || cur !== st || (seqNow() !== undefined && st.my !== seqNow());

function clearWatcher() {
  if (wdT) { clearInterval(wdT); wdT = null; }
}
function removeButton() {
  if (manualBtn && manualBtn.parentNode) manualBtn.remove();
  manualBtn = null;
}

// ═══════ الزر اليدوي (الوحيد) ═══════
function showManual(st, codecHint) {
  if (stale(st) || st.remux) return;
  if (manualBtn && manualBtn.parentNode) return; // موجود

  manualBtn = document.createElement("button");
  manualBtn.id = "pp-manual-btn";
  manualBtn.textContent = (window.StadiumNative ? "▶︎ تشغيل بالمشغّل الأصلي" : "🔄 تحويل الصوت") + (codecHint ? " (" + codecHint + ")" : "");
  manualBtn.style.cssText = [
    "position:fixed", "bottom:90px", "left:50%",
    "transform:translateX(-50%)",
    "z-index:99999",
    "padding:12px 24px",
    "background:linear-gradient(135deg,var(--r,#e11d2e),var(--rd,#8a0c19))",
    "color:#fff", "border:0", "border-radius:12px",
    "font-weight:800", "font-size:14px",
    "box-shadow:0 4px 20px var(--r-glow, rgba(225,29,46,.5))",
    "cursor:pointer"
  ].join(";");

  manualBtn.onclick = async () => {
    removeButton();
    if (window.StadiumNative) return openNative(st);
    const myEpoch = ++epoch, alive = () => epoch === myEpoch;
    const inp = document.getElementById("pageUrl"), uaIn = document.getElementById("uaIn"), refIn = document.getElementById("refIn");
    const prev = { u: inp ? inp.value : "", ua: uaIn ? uaIn.value : "", ref: refIn ? refIn.value : "" };
    const stageEl = document.getElementById("stage");
    const unload = () => { if (stageEl) stageEl.classList.remove("load"); };
    const v_ = vid(), pos = v_ ? v_.currentTime : 0;
    const fmt = s => { s = Math.floor(s || 0); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
    // عند أي فشل نعيد البث الأصلي بدل ترك الواجهة عالقة على شاشة التحميل
    const restore = async why => {
      unload();
      if (window.toast) window.toast("تعذر التحويل: " + why, "error");
      if (!alive() || !inp) return;
      inp.value = prev.u; if (uaIn) uaIn.value = prev.ua; if (refIn) refIn.value = prev.ref;
      selfPlay = true;
      try { if (typeof loadStream === "function") await withTimeout(loadStream(), 45000, "timeout"); }
      catch (e) { unload(); } finally { selfPlay = false; }
    };
    try {
      if (window.toast) window.toast("جاري التحويل إلى AAC...", "ok");
      internalStop = true;   // أوقف المشغّل أولاً لتحرير اتصال Xtream
      try { if (typeof window.stopAll === "function") window.stopAll("🔄 جاري تحويل الصوت... سيستأنف من " + fmt(pos)); }
      finally { internalStop = false; }
      if (stageEl) stageEl.classList.add("load");
      for (let i = 0; i < 30 && alive(); i++) await sleep(200);   // 6s، وتُقطع فورًا إن تدخّل المستخدم
      if (!alive()) return unload();
      const q = new URLSearchParams({ url: abs(st.url), a: "0", live: "0", enc: "1" });
      const ctl = new AbortController(), tm = setTimeout(() => ctl.abort(), 25000);
      let j;
      try { j = await (await fetch("/api/remux/start?" + q, { signal: ctl.signal })).json(); }
      finally { clearTimeout(tm); }
      if (!alive()) return unload();
      if (!j || j.error || !j.src) throw new Error((j && j.error) || "فشل التحويل");
      if (inp) inp.value = j.src;
      if (uaIn) uaIn.value = "";
      if (refIn) refIn.value = "";
      window.ppForceVod = !j.live;
      selfPlay = true;
      try {
        if (typeof loadStream !== "function") throw new Error("loadStream غير متاح");
        await withTimeout(loadStream(), 45000, "انتهت مهلة بدء البث");
      } finally { selfPlay = false; window.ppForceVod = false; }
      const mySeq = seqNow();
      if (pos > 3) {
        const _trySeek = n => {
          if (!alive() || seqNow() !== mySeq) return;   // تغيّر البث → لا نقفز داخل بث آخر
          const vv = vid();
          if (!vv || n > 10) return;
          if (vv.readyState >= 2) { try { vv.currentTime = pos; } catch (e) {} return; }
          setTimeout(() => _trySeek(n + 1), 500);
        };
        setTimeout(() => _trySeek(0), 1000);
      }
      if (window.toast) window.toast("تم التحويل — يستأنف من " + Math.round(pos) + "s", "ok");
    } catch (e) {
      console.error("[AG] manual failed", e);
      await restore(e && e.name === "AbortError" ? "انتهت مهلة الخادم" : ((e && e.message) || "خطأ"));
    }
  };

  document.body.appendChild(manualBtn);
  if (window.toast) window.toast("لا يوجد صوت — اضغط الزر للتحويل", "error");
  setTimeout(() => { if (manualBtn && manualBtn.parentNode) removeButton(); }, 30000);
}

// ═══════ المراقب: يظهر الزر بعد 20 ثانية صمت مؤكد ═══════
function armWatch(st) {
  clearWatcher();
  removeButton();
  if (st.remux) return;

  let quiet = 0;
  const started = Date.now();

  wdT = setInterval(() => {
    if (stale(st) || Date.now() - started > 180000) return clearWatcher();
    const v = vid(); if (!v) return;

    const ab = v.webkitAudioDecodedByteCount;
    if (typeof ab !== "number") return clearWatcher(); // الخاصية غير متاحة

    if (ab > 0) { log("audio ok"); return clearWatcher(); }

    // شروط صارمة: الفيديو يعمل فعلاً
    if (v.paused || v.seeking || v.muted) { quiet = 0; return; }
    if (v.readyState < 4 || v.videoWidth === 0) { quiet = 0; return; }
    if (v.currentTime < 5) { quiet = 0; return; }

    if (++quiet >= 20) {
      clearWatcher();
      log("silent 20s → manual button");
      showManual(st);
    }
  }, 1000);
}

// ═══════ تغليف دوال window (يُعاد تثبيته إن أُعيد تعريفها لاحقًا) ═══════
function wrapPlay(base) {
  const w = function (url, type, my) {
    const st = { url, type, my, remux: isRemux(url) };
    cur = st; if (!selfPlay) epoch++;
    clearWatcher(); removeButton();
    const r = base.apply(this, arguments);
    armWatch(st);
    return r;
  };
  w.__ag = true; return w;
}
function wrapRaw(base) {
  const w = function (src, type, my) {
    const st = { url: src, type, my, remux: false };
    cur = st; if (!selfPlay) epoch++;
    clearWatcher(); removeButton();
    const r = base.apply(this, arguments);
    armWatch(st);
    return r;
  };
  w.__ag = true; return w;
}
function wrapStop(base) {
  const w = function () {
    clearWatcher(); removeButton(); cur = null;
    if (!internalStop) epoch++;       // إيقاف المستخدم يُلغي أي تحويل جارٍ
    return base.apply(this, arguments);
  };
  w.__ag = true; return w;
}
function ensureWrapped() {
  if (typeof window.play === "function" && !window.play.__ag) window.play = wrapPlay(window.play);
  if (typeof window.playRaw === "function" && !window.playRaw.__ag) window.playRaw = wrapRaw(window.playRaw);
  if (typeof window.stopAll === "function" && !window.stopAll.__ag) window.stopAll = wrapStop(window.stopAll);
}
ensureWrapped();
window.addEventListener("load", ensureWrapped);
setTimeout(ensureWrapped, 1500); setTimeout(ensureWrapped, 5000);

// ═══════ API لـ startHls: no-op (لا remux تلقائي) ═══════
window.ppAudio = {
  ok: canMse,
  // fallback() هنا لا تحوّل — تُظهر زراً يدوياً فقط
  fallback(why) {
    log("fallback requested:", why);
    if (cur) showManual(cur, why);
    return true; // "تعاملنا معها" — يمنع startHls من الفشل
  },
  onNativeError(code) {
    log("native error code:", code);
    return false; // لا تدخل في المسار
  }
};

console.log("[AG] v9-clean loaded — no auto-remux");
})();
