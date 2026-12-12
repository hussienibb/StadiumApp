/* STADIUM-311 */
(() => {
"use strict";
const $ = id => document.getElementById(id);
const stage = $("stage"), tb = $("tb");
if (!stage || !tb || typeof loadStream !== "function") return;

const SV = (p, f) => `<svg class="ic${f ? " f" : ""}" viewBox="0 0 24 24">${p}</svg>`;
const ICO = {
  play: SV('<path d="M7 4l13 8-13 8z"/>', 1), pause: SV('<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>', 1),
  fs: SV('<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>'), fsx: SV('<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>'),
  rew: SV('<path d="M11 6L4 12l7 6z"/><path d="M20 6l-7 6 7 6z"/>', 1), fwd: SV('<path d="M13 6l7 6-7 6z"/><path d="M4 6l7 6-7 6z"/>', 1),
  contain: SV('<rect x="3" y="5" width="18" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/>'), cover: SV('<path d="M8 3H5a2 2 0 0 0-2 2v3M16 3h3a2 2 0 0 1 2 2v3M8 21H5a2 2 0 0 1-2-2v-3M16 21h3a2 2 0 0 0 2-2v-3"/><rect x="8" y="8" width="8" height="8" rx="1"/>'), fill: SV('<path d="M3 12h18M7 8l-4 4 4 4M17 8l4 4-4 4"/>')
};
const FIT = ["contain", "cover", "fill"];
const FITN = {contain: "ملاءمة الشاشة", cover: "قص لملء الشاشة", fill: "تمدد"};
const UI = "pp-ui", HIDE_MS = 3500, SWIPE_SPAN = 15, SEEK_DEBOUNCE = 180, HOLD_MS = 350;
const DBG = (() => { try { return localStorage.getItem("pp_debug") === "1"; } catch (e) { return false; } })();
const dbg = (...a) => { if (DBG) console.log("[PP]", ...a); };

const css = document.createElement("style");
css.textContent = `
#stage{touch-action:manipulation;-webkit-user-select:none;user-select:none;position:relative;overflow:hidden}
#stage:fullscreen{width:100vw!important;height:100%!important;max-width:none;aspect-ratio:auto;border-radius:0;border:0;background:#000}
#stage:-webkit-full-screen{width:100vw!important;height:100%!important;max-width:none;aspect-ratio:auto;border-radius:0;border:0;background:#000}
#stage.webfs{position:fixed;inset:0;z-index:250;width:100%!important;height:100dvh!important;max-width:none;aspect-ratio:auto;border-radius:0;border:0}
#stage .art-loading,#stage .art-state,#stage .art-notice,#stage .art-info,#stage .art-mini-progress-bar,
#stage .art-control-fullscreen,#stage .art-control-fullscreenWeb{display:none!important}
#stage .art-video-player{--art-control-height:40px;--art-control-icon-size:30px;--art-control-icon-scale:1.1;--art-bottom-gap:6px;--art-font-size:12px}
#art,#stage .art-video-player,#stage .art-video,#stage .art-mask,#stage video{touch-action:pan-y;-webkit-tap-highlight-color:transparent}
#stage .art-bottom{touch-action:none}
#stage .tb{transition:opacity .22s;padding-top:max(8px,env(safe-area-inset-top));z-index:100}
#stage .art-bottom,#stage .art-settings{transition:opacity .22s,visibility .22s;z-index:90}
#stage:not(.${UI}) .tb,#stage:not(.${UI}) .tb>*{opacity:0!important;pointer-events:none!important}
#stage.${UI} .tb{opacity:1!important}
#stage.${UI} .tb>*{pointer-events:auto!important}
#stage:not(.${UI}) .art-bottom,#stage:not(.${UI}) .art-settings{opacity:0!important;visibility:hidden!important;pointer-events:none!important}
#stage.${UI} .art-bottom{opacity:1!important;visibility:visible!important;pointer-events:auto!important}
#stage:not(.${UI}) .art-video-player{cursor:none}
#stage .tbb{width:34px;height:34px;background:rgba(0,0,0,.6);backdrop-filter:blur(4px)}
#stage .tbb .ic{width:18px;height:18px}
#stage .ov{gap:8px;padding:10px;background:rgba(0,0,0,.62);font-size:12px;z-index:110}
#stage .spin{width:30px;height:30px;border-width:3px}
#stage #ovT{font-size:12px;color:#ddd;text-align:center;direction:rtl}
#stage #ovX{padding:6px 16px;font-size:12px;border-radius:99px}
#stage .ph{font-size:12px;gap:8px;z-index:100;background:radial-gradient(circle at 50% 40%,var(--ph1),var(--ph2) 70%)}
#stage .ph .pi{width:48px;height:48px}
#cpb{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:56px;height:56px;border-radius:50%;border:0;background:rgba(10,3,6,.55);backdrop-filter:blur(6px);color:#fff;display:none;align-items:center;justify-content:center;z-index:95;box-shadow:0 0 0 1px rgba(255,255,255,.12),0 8px 24px #000a}
#cpb .ic{width:26px;height:26px}
#stage.run:not(.load).${UI} #cpb{display:flex}
#stage.swiping #cpb{display:none!important}
#art{position:absolute;inset:0;z-index:1}
#gs{position:absolute;inset:0;z-index:2;touch-action:none;display:none;-webkit-tap-highlight-color:transparent;pointer-events:auto}
#stage.run:not(.load) #gs{display:block}
#stage.pp-ui #gs{pointer-events:none}
#lv{position:absolute;right:10px;bottom:10px;z-index:96;display:none;padding:4px 12px;border:0;border-radius:99px;background:rgba(var(--accent-rgb, 225, 29, 46), .92);color:#fff;font-size:11px;font-weight:800}
#stage.pp-ui #lv{bottom:52px}
#stage.behind #lv{display:block}
.rip{position:absolute;top:0;bottom:0;width:38%;z-index:94;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:3px;font-size:12px;font-weight:800;color:#fff;direction:ltr;background:radial-gradient(circle,rgba(255,255,255,.24),rgba(255,255,255,.07) 62%,transparent 72%);opacity:0;pointer-events:none}
.rip.l{left:0;border-radius:0 60% 60% 0}
.rip.r{right:0;border-radius:60% 0 0 60%}
.rip .ic{width:22px;height:22px}
.rip.on{animation:rp .65s ease-out}
@keyframes rp{0%{opacity:0}15%{opacity:1}100%{opacity:0}}
#stoast{position:absolute;left:50%;bottom:56px;transform:translateX(-50%);z-index:120;max-width:86%;padding:5px 14px;border-radius:99px;background:rgba(10,3,6,.82);border:1px solid var(--ln);font-size:12px;text-align:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:0;pointer-events:none;transition:opacity .2s}
#stoast.on{opacity:1}
#swipe-ov{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);z-index:101;background:rgba(0,0,0,.78);padding:12px 24px;border-radius:14px;color:#fff;text-align:center;display:none;pointer-events:none;backdrop-filter:blur(8px);border:1px solid rgba(255,255,255,.15);box-shadow:0 8px 32px rgba(0,0,0,.5);direction:ltr}
#swipe-ov b{display:block;font-size:22px;font-weight:800;margin-bottom:2px;color:var(--r2)}
#swipe-ov span{font-size:12px;color:#aaa}`;
document.head.appendChild(css);

const mk = (tag, id, cls) => { const e = document.createElement(tag); if (id) e.id = id; if (cls) e.className = cls; return e; };
const bAsp = mk("button", "bAsp", "tbb"), bFs = mk("button", "bFs", "tbb");
bAsp.type = bFs.type = "button"; bAsp.setAttribute("aria-label", "تغيير العرض"); bFs.setAttribute("aria-label", "ملء الشاشة");
tb.append(bAsp, bFs);
const cpb = mk("button", "cpb"); cpb.type = "button"; cpb.setAttribute("aria-label", "تشغيل/إيقاف");
const ripL = mk("div", "", "rip l"), ripR = mk("div", "", "rip r"), st = mk("div", "stoast"), swipeOv = mk("div", "swipe-ov");
const gs = mk("div", "gs");
const lv = mk("button", "lv"); lv.type = "button";
stage.append(ripL, ripR, cpb, st, swipeOv, gs, lv);

const getArt = () => { try { if (typeof art !== "undefined" && art) return art; } catch (e) {} return window.art || null; };
const getHls = () => { try { if (typeof hls !== "undefined" && hls) return hls; } catch (e) {} return window.hls || null; };
const vid = () => stage.querySelector("video");

const ZONE = ".art-video,.art-mask,.art-poster,.art-layers,.art-subtitle,.art-danmuku,.art-video-player,#art,video";
const BLOCK = ".art-bottom,.art-controls,.art-control,.art-progress,.art-volume-panel,.art-settings,.art-setting-panel,.art-contextmenus,.art-state,.art-notice,.art-info,.art-layer-lock,.tb,#cpb,.ov,.ph,button,a,input,select,textarea,[role=button],[data-no-gesture]";
const inZone = t => !!(t && t.closest) && !t.closest(BLOCK) && (!!t.closest(ZONE) || t === stage);

let uiOn = false, lastAct = 0, stT;
function stoast(m) { st.textContent = m; st.classList.add("on"); clearTimeout(stT); stT = setTimeout(() => st.classList.remove("on"), 1800); }
function settingsOpen() {
  const a = getArt();
  try { if (a && a.setting && a.setting.show) return true; } catch (e) {}
  return !!stage.querySelector(".art-setting-show");
}
function syncArt() {
  const a = getArt(); if (!a) return;
  try { if (a.controls && "show" in a.controls && a.controls.show !== uiOn) a.controls.show = uiOn; } catch (e) {}
  try { if (!uiOn && a.setting && a.setting.show) a.setting.show = false; } catch (e) {}
  const P = a.template && a.template.$player;
  if (P) { P.classList.toggle("art-control-show", uiOn); if (!uiOn) P.classList.remove("art-hover"); }
}
function showUI(on) {
  uiOn = !!on;
  stage.classList.toggle(UI, uiOn);
  stage.classList.remove("ui-on");
  if (uiOn) lastAct = Date.now();
  syncArt();
  dbg("UI", uiOn ? "show" : "hide");
}
function toggleUI() { showUI(!uiOn); }
function togglePlay() {
  const a = getArt(), v = vid(); if (!v) return;
  if (a && typeof a.toggle === "function") a.toggle();
  else v.paused ? v.play().catch(() => {}) : v.pause();
  lastAct = Date.now();
}

function fmt(t) {
  if (!isFinite(t) || t < 0) t = 0;
  const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = Math.floor(t % 60);
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0");
}
function lastRange(r) {
  if (!r || !r.length) return null;
  const a = r.start(0), b = r.end(r.length - 1);
  return (isFinite(a) && isFinite(b) && b > a) ? [a, b] : null;
}
function isLive(v) {
  const h = getHls();
  try {
    const lv = h && h.media === v && h.levels && h.levels[h.currentLevel];
    if (lv && lv.details) {
      // لقاح #73: EVENT playlist من ffmpeg هو VOD متنكر، وليس بثاً مباشراً
      if (lv.details.type === "EVENT" || lv.details.type === "VOD") return false;
      if (lv.details.live === false) return false;
    }
  } catch (e) {}
  if (!isFinite(v.duration)) return true;
  return false;
}
function seekWindow(v) {
  const live = isLive(v), sk = lastRange(v.seekable), bf = lastRange(v.buffered);
  if (!sk && !bf) return null;
  if (!live) { const r = sk || bf; return { a: r[0], b: Math.max(r[0], r[1] - 0.3), live }; }
  const a = Math.min(sk ? sk[0] : Infinity, bf ? bf[0] : Infinity) + 0.5;
  const h = getHls(), lvx = h && h.levels && h.levels[h.currentLevel];
  const td = (lvx && lvx.details && lvx.details.targetduration) || 4;
  const b = Math.max(sk ? sk[1] : 0, bf ? bf[1] : 0) - Math.max(3, td * 1.5);
  if (b - a < 4) return { live, none: true };
  return { a, b, live };
}
let pend = null, pendT = null, pendSeq = 0;
const curPos = v => pend != null ? pend : v.currentTime;

// إلغاء أي طلب seek معلق عند تبديل القناة (يمنع تطبيق seek قديم على فيديو جديد)
function cancelPendingSeek() {
  pendSeq++;
  clearTimeout(pendT);
  pendT = null;
  pend = null;
}
window.ppCancelPendingSeek = cancelPendingSeek;

// تحقق من أن الموضع المستهدف داخل النطاق الفعلي القابل للتقديم
function canSeekTo(v, target) {
  if (!v || !isFinite(target)) return { ok: false, reason: "موضع غير صالح" };
  const w = seekWindow(v);
  if (!w) return { ok: false, reason: "التقديم غير متاح" };
  if (w.none) return { ok: false, reason: "هذا البث لا يحتفظ بنافذة رجوع" };
  if (target < w.a - 0.5 || target > w.b + 0.5) {
    return { ok: false, reason: "خارج نطاق البث المتاح" };
  }
  return { ok: true };
}
window.ppCanSeekTo = canSeekTo;

function queueSeek(t, delay) {
  const mySeq = pendSeq;
  pend = t;
  clearTimeout(pendT);
  pendT = setTimeout(() => {
    if (mySeq !== pendSeq) return;   // تم إلغاؤه (تبديل قناة أو seek أحدث)
    commitSeek();
  }, delay);
}
function commitSeek() {
  clearTimeout(pendT); pendT = null;
  const v = vid(), t = pend; pend = null;
  if (!v || !v.isConnected || t == null || !isFinite(t) || Math.abs(v.currentTime - t) < 0.3) return;
  try {
    // تحديد آمن: أبقِ الهدف داخل النافذة القابلة للتقديم قبل الإسناد
    const w = seekWindow(v), tt = w ? Math.max(w.a, Math.min(t, w.b)) : t;
    v.currentTime = tt;
    if (v.paused) try { v.play().catch(()=>{}); } catch (e) {}
    dbg("seek →", tt.toFixed(1));
    // لقاح #220: watchdog واحد فقط لمنع تراكم المؤقتات
    clearTimeout(window._seekWatchdog);
    window._seekWatchdog = setTimeout(() => {
      const vv = vid();
      if (!vv || !vv.isConnected || vv.seeking) return;
      if (Math.abs(vv.currentTime - t) > 3) {
        stoast("التقديم يحتاج انتظار التحميل…");
      }
    }, 3500);
  } catch (e) { stoast("تعذّر التقديم"); }
}
let accV = 0, accT;
function ripple(side, d) {
  if (Math.sign(accV) !== Math.sign(d)) accV = 0;
  accV += d; clearTimeout(accT); accT = setTimeout(() => { accV = 0; }, 900);
  const el = side < 0 ? ripL : ripR;
  el.innerHTML = (side < 0 ? ICO.rew : ICO.fwd) + "<span>" + Math.abs(accV) + " ث</span>";
  el.classList.remove("on"); void el.offsetWidth; el.classList.add("on");
}
// لقاح P5: سرعة السحب الديناميكية حسب طول الفيديو
function getSeekSpan(duration) {
  // لقاح #253: قيمة ثابتة — استعادة سلاسة السحب
  return 15;
}

function seekBy(d) {
  const v = vid(); if (!v) return;
  const w = seekWindow(v);
  if (!w) return stoast("التقديم غير متاح");
  if (w.none) return stoast("البث المباشر لا يحتفظ بنافذة رجوع");
  // لقاح #253b: لا تسريع — قيمة d مباشرة
  const cur = curPos(v), t = Math.max(w.a, Math.min(cur + d, w.b));
  if (Math.abs(t - cur) < 0.5) return stoast(d > 0 ? (w.live ? "أنت عند حافة البث المباشر" : "نهاية الفيديو") : "لا يمكن الرجوع أكثر");
  const chk = canSeekTo(v, t);
  if (!chk.ok) return stoast(chk.reason);
  
  // اهتزاز خفيف للتأكيد
  try { if (navigator.vibrate) navigator.vibrate(10); } catch(e) {}
  
  ripple(d < 0 ? -1 : 1, Math.round(t - cur));
  queueSeek(t, SEEK_DEBOUNCE);
  lastAct = Date.now();
}

let g = null, lastTap = 0, lastX = 0, tapT = null;
function clearHold() {
  if (g && g.holdT) { clearTimeout(g.holdT); g.holdT = null; }
  if (g) g.hold = false;
}
function endSwipeUI() {
  clearHold();
  stage.classList.remove("swiping");
  swipeOv.style.display = "none";
}
function showSwipeHud(base, target, live, bVal) {
  const d = Math.round(target - base);
  if (!swipeOv._b) {
    swipeOv.textContent = "";
    swipeOv._b = document.createElement("b");
    swipeOv._s = document.createElement("span");
    swipeOv.appendChild(swipeOv._b);
    swipeOv.appendChild(swipeOv._s);
  }
  swipeOv._b.textContent = (d > 0 ? "+" : d < 0 ? "-" : "") + Math.abs(d) + " ث";
  swipeOv._s.textContent = live ? "-" + fmt(Math.max(0, bVal - target)) + " عن المباشر" : fmt(target);
  swipeOv.style.display = "block";
}

gs.addEventListener("pointerdown", e => {
  if (!e.isPrimary) return;
  if (g && g.holdT) { clearTimeout(g.holdT); g.holdT = null; }
  if (settingsOpen()) { g = null; return; }
  const _stageRect = stage.getBoundingClientRect();
  const state = {
    id: e.pointerId, x: e.clientX, y: e.clientY, t: Date.now(),
    swipe: false, moved: false, hold: false, holdT: null,
    w: null, base: 0, target: null, span: SWIPE_SPAN,
    width: _stageRect.width || window.innerWidth, warned: false
  };
  g = state;
  try { gs.setPointerCapture(e.pointerId); } catch (_) {}
  state.holdT = setTimeout(() => {
    if (!g || g !== state || g.id !== e.pointerId || g.swipe) return;
    state.holdT = null;
    state.hold = true;
    try { if (navigator.vibrate) navigator.vibrate(8); } catch (_) {}
    if (stage.classList.contains("run")) {
      const v = vid(), w = v && seekWindow(v);
      if (w && !w.none) {
        state.w = w;
        state.base = curPos(v);
        state.target = state.base;
        state.span = getSeekSpan(v.duration) || SWIPE_SPAN;
        showSwipeHud(state.base, state.target, w.live, w.b);
      }
    }
  }, HOLD_MS);
}, { passive: true });

gs.addEventListener("pointermove", e => {
  if (e.pointerType === "mouse" && !g) {
    if (stage.classList.contains("run")) { if (!uiOn) showUI(true); else lastAct = Date.now(); }
    return;
  }
  if (!g || e.pointerId !== g.id) return;
  const dx = e.clientX - g.x, dy = e.clientY - g.y;
  if (Math.hypot(dx, dy) > 12) g.moved = true;
  if (!g.swipe) {
    if (!g.hold) return;
    if (Math.abs(dx) < 14 || Math.abs(dx) < Math.abs(dy) * 1.35 || !stage.classList.contains("run")) return;
    const v = vid(), w = g.w || (v && seekWindow(v));
    if (!w || w.none) {
      if (!g.warned) { g.warned = true; stoast(w ? "البث المباشر لا يحتفظ بنافذة رجوع" : "التقديم غير متاح"); }
      return;
    }
    g.swipe = true;
    g.w = w;
    if (!g.base && g.base !== 0) g.base = curPos(v);
    g.span = g.span || getSeekSpan(v.duration) || SWIPE_SPAN;
    clearTimeout(tapT); tapT = null;
    try { stage.setPointerCapture(e.pointerId); } catch (_) {}
    stage.classList.add("swiping");
  }
  const width = g.width || 400;
  // لقاح #253c: سرعة ثابتة — لا مضاعف
  const effectiveSpan = g.span || SWIPE_SPAN;
  g.target = Math.max(g.w.a, Math.min(g.base + (dx / width) * effectiveSpan, g.w.b));
  showSwipeHud(g.base, g.target, g.w.live, g.w.b);
}, { passive: true });

gs.addEventListener("pointerup", e => {
  const s = g; g = null;
  if (!s || e.pointerId !== s.id) return;
  if (s.holdT) { clearTimeout(s.holdT); s.holdT = null; }
  if (s.swipe) {
    endSwipeUI();
    const v = vid();
    if (v && v.isConnected && isFinite(s.target)) {
      const chk = canSeekTo(v, s.target);
      if (chk.ok) queueSeek(Math.max(0, s.target), 0);
      else stoast(chk.reason);
    }
    showUI(true);
    return;
  }
  if (s.hold) {
    endSwipeUI();
    return;
  }
  if (s.moved || Date.now() - s.t > 400) return;
  if (settingsOpen()) { try { getArt().setting.show = false; } catch (_) {} return; }
  if (!stage.classList.contains("run")) return;
  const r = stage.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, now = Date.now();
  if (now - lastTap < 300 && Math.abs(x - lastX) < 0.3) {
    clearTimeout(tapT); tapT = null; lastTap = now; lastX = x;
    if (x < 0.4) seekBy(-10); else if (x > 0.6) seekBy(10); else togglePlay();
  } else {
    lastTap = now; lastX = x; clearTimeout(tapT);
    tapT = setTimeout(() => { tapT = null; dbg("tap → toggle"); toggleUI(); }, 300);
  }
}, { passive: true });

stage.addEventListener("pointercancel", e => {
  if (g && g.holdT) { clearTimeout(g.holdT); g.holdT = null; }
  if (g) endSwipeUI();
  g = null;
}, { passive: true });

["click", "dblclick", "mousedown", "mouseup", "mousemove", "contextmenu"].forEach(t =>
  stage.addEventListener(t, e => { if (inZone(e.target)) e.stopPropagation(); }, true));

function paintFit() { bAsp.innerHTML = ICO[FIT.includes(fitMode) ? fitMode : "contain"]; }
function cycleFit() { const i = FIT.indexOf(fitMode); fitMode = FIT[(i + 1) % FIT.length]; LS.set("fit", fitMode); applyFit(); paintFit(); stoast(FITN[fitMode]); showUI(true); }
const fsEl = () => document.fullscreenElement || document.webkitFullscreenElement;
const isFs = () => fsEl() === stage || stage.classList.contains("webfs");
function paintFs() { bFs.innerHTML = isFs() ? ICO.fsx : ICO.fs; }
async function enterFs() { const f = stage.requestFullscreen || stage.webkitRequestFullscreen; if (f) { try { await f.call(stage); try { await screen.orientation.lock("landscape"); } catch (e) {} return; } catch (e) {} } stage.classList.add("webfs"); paintFs(); }
function exitFs() { if (fsEl()) { try { Promise.resolve((document.exitFullscreen || document.webkitExitFullscreen).call(document)).catch(() => {}); } catch (e) {} } stage.classList.remove("webfs"); try { screen.orientation.unlock(); } catch (e) {} paintFs(); }
function toggleFs() { if (isFs()) exitFs(); else enterFs(); showUI(true); }
function onFs() { if (!fsEl()) { stage.classList.remove("webfs"); try { screen.orientation.unlock(); } catch (e) {} } paintFs(); showUI(true); }
document.addEventListener("fullscreenchange", onFs); document.addEventListener("webkitfullscreenchange", onFs);

bAsp.onclick = cycleFit; bFs.onclick = toggleFs; cpb.onclick = togglePlay;
document.addEventListener("keydown", e => {
  if (!stage.classList.contains("run") || /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
  if (e.key === " " || e.key === "k") { e.preventDefault(); togglePlay(); showUI(true); }
  else if (e.key === "ArrowLeft") { seekBy(-10); showUI(true); }
  else if (e.key === "ArrowRight") { seekBy(10); showUI(true); }
  else if (e.key === "f" || e.key === "F") toggleFs();
});

window.seekBy = seekBy; window.togglePlay = togglePlay; window.toggleUI = toggleUI; window.showUI = showUI;
window.wake = () => { lastAct = Date.now(); };
window.ppResetSwipe = () => {
    try {
        clearHold();
        if (typeof swipeOv !== "undefined" && swipeOv) swipeOv.style.display = "none";
        if (typeof stage !== "undefined" && stage) stage.classList.remove("swiping");
        g = null;
    } catch (e) {}
};
window.showLoad = function () { stage.classList.add("run", "load"); stage.classList.remove("idle"); t0 = Date.now(); ovT.textContent = "جاري التحميل…"; clearInterval(tick); tick = setInterval(() => { ovT.textContent = "جاري التحميل · " + Math.floor((Date.now() - t0) / 1000) + " / 60 ث"; }, 1000); showUI(true); };
const _stop = window.stopAll; window.stopAll = function () { exitFs(); cancelPendingSeek(); uiOn = false; stage.classList.remove(UI, "ui-on"); return _stop.apply(this, arguments); };
const _toast = window.toast; window.toast = function (m, t) { if (isFs()) stoast(m); else _toast(m, t); };

window.play = function (url, type, my) {
  const p = PP[ppKey] || PP.stable; liveNow = type !== "mp4" && !window.ppForceVod;
  try {
    art = new Artplayer({
      container: "#art", url, type, autoplay: true, muted: false, volume: .8, isLive: liveNow,
      setting: true, playbackRate: !liveNow, aspectRatio: false, fullscreen: false, fullscreenWeb: false, pip: true,
      lock: false, gesture: false, fastForward: false, autoOrientation: false, miniProgressBar: false,
      theme: "var(--r)", lang: "ar", i18n: {ar: I18N},
      moreVideoAttr: {playsInline: true, "webkit-playsinline": true},
      customType: { hls: (v, u, a) => startHls(v, u, a, p, my), ts: (v, u) => startMp(v, u, "mpegts", my), flv: (v, u) => startMp(v, u, "flv", my) }
    });
  } catch (e) { return fail("تعذّر تهيئة المشغل: " + e.message); }
  let netErrCount = 0;
  art.on("video:error", () => {
    if (my !== seq) return;
    const v = art.video, code = v && v.error ? v.error.code : 0;
    const h = getHls();
    
    // التقاط أخطاء فك الترميز (كود 3) أو الصيغة (كود 4) وإجبار المشغل على تبديل الجودة
    if (code === 3 || code === 4) {
        if (h && typeof h._rescue === "function" && h._rescue("video-error-" + code)) {
            stoast("جاري التبديل إلى جودة متوافقة…");
            return;
        }
    }

    if (h && h.media === v) return;
    if (type === "ts" || type === "flv") return;
    if (window.ppAudio && window.ppAudio.onNativeError(code)) return;
    if (code === 2 && netErrCount < 3) {
      netErrCount++; const pos = v.currentTime;
      stoast("خطأ في الشبكة. جاري المحاولة...");
      setTimeout(() => {
        if (my !== seq || !art.video) return;
        v.addEventListener("loadedmetadata", () => { try { if (pos > 0) v.currentTime = pos; } catch (e) {} v.play().catch(() => {}); }, { once: true });
        v.load();
      }, 1000);
      return;
    }
    fail("تعذّر تشغيل الفيديو (كود " + code + "). جرّب تغيير نمط الجودة.");
  });
  art.on("ready", () => {
    applyFit(); kick(art.video); syncArt();
    try { art.setting.add({
      name: "fit", html: "العرض", tooltip: FITN[fitMode],
      selector: FIT.map(k => ({ html: FITN[k], value: k, default: k === fitMode })),
      onSelect(it) { fitMode = it.value; LS.set("fit", fitMode); applyFit(); paintFit(); return it.html; }
    }); } catch (e) {}
  });
  art.on("video:playing", () => { netErrCount = 0; lastAct = Date.now(); onPlaying(art.video, my); });
  art.on("video:pause", () => { if (my === seq) { playing = false; showUI(true); } });
};
window.playRaw = function (src, type, my) {
  liveNow = true; const v = document.createElement("video"); v.autoplay = true; v.playsInline = true; v.setAttribute("webkit-playsinline", "");
  v.style.cssText = "width:100%;height:100%;background:#000"; $("art").appendChild(v); applyFit();
  v.addEventListener("playing", () => { lastAct = Date.now(); onPlaying(v, my); });
  v.addEventListener("pause", () => { if (my === seq) { playing = false; showUI(true); } });
  startMp(v, src, type, my);
};

let wasPlaying = null, hinted = false; try { hinted = localStorage.getItem("hint_dt") === "1"; } catch (e) {}
setInterval(() => {
  const v = vid(), pl = !!v && !v.paused && !v.ended;
  if (pl !== wasPlaying) { wasPlaying = pl; cpb.innerHTML = pl ? ICO.pause : ICO.play; if (!pl && stage.classList.contains("run")) showUI(true); }
  if (v && v.style.objectFit !== fitMode) v.style.objectFit = fitMode;
  if (uiOn && pl && !g && !stage.classList.contains("load") && !settingsOpen() && Date.now() - lastAct > HIDE_MS) showUI(false);
  else syncArt();
  if (pl && !hinted && stage.classList.contains("run") && !stage.classList.contains("load")) {
    hinted = true; try { localStorage.setItem("hint_dt", "1"); } catch (e) {}
    stoast("انقر مرتين على الجانب للتقديم 10 ث، أو اسحب أفقياً");
  }
  if (swipeOv.style.display === "block" && !(g && g.swipe)) {
    swipeOv.style.display = "none";
    stage.classList.remove("swiping");
  }
  const w = v && seekWindow(v), hlsX = getHls();
  const ref = hlsX && hlsX.media === v && isFinite(hlsX.liveSyncPosition) ? hlsX.liveSyncPosition : (w && w.b);
  const gap = (w && w.live && !w.none && ref) ? ref - v.currentTime : 0;
  stage.classList.toggle("behind", gap > 8);
  if (gap > 8) { lv.textContent = "● المباشر −" + Math.round(gap) + " ث"; }
  lv.onclick = () => {
  if (!ref) return;
  const v = vid();
  if (v) {
    const chk = canSeekTo(v, ref);
    if (chk.ok) queueSeek(ref, 0);
    else stoast(chk.reason || "تعذر تحديد موضع البث");
  }
};
}, 400);
paintFit(); paintFs(); cpb.innerHTML = ICO.play;
})();

// --- SURGICAL_GUARD_PLAYER_PRO ---
window.__ppSafeRef = function(name) {
  try { return window[name] || null; } catch (_) { return null; }
};
window.__ppBindLiveOnce = function(el, fn) {
  if (!el || typeof fn !== 'function') return;
  if (el.dataset && el.dataset.ppBound === '1') return;
  if (el.dataset) el.dataset.ppBound = '1';
  el.onclick = fn;
};
