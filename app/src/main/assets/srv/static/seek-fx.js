/* STADIUM-297 — مؤشر التقديم/إعادة التخزين + قياس زمني */
(function () {
  "use strict";
  if (window.__stadiumSeekFx) return;
  window.__stadiumSeekFx = true;
  var stage = document.getElementById("stage");
  if (!stage) return;

  var st = document.createElement("style");
  st.textContent = "#sfx{position:absolute;inset:0;display:none;align-items:center;justify-content:center;flex-direction:column;gap:8px;pointer-events:none;z-index:93;background:rgba(0,0,0,.22);color:#fff;font:600 12px system-ui,sans-serif}#sfx.on{display:flex}#sfx .spin{margin:0}";
  document.head.appendChild(st);
  var el = document.createElement("div");
  el.id = "sfx";
  var sp = document.createElement("div"); sp.className = "spin";
  var lbl = document.createElement("span");
  el.appendChild(sp); el.appendChild(lbl);
  stage.appendChild(el);

  var showT = null, seekInfo = null, waitT0 = 0, rb = { n: 0, ms: 0 };
  function dlog(kind, data, send) {
    try { if (window.__STADIUM_DIAG__) window.__STADIUM_DIAG__.log(kind, data, send ? { send: true } : undefined); } catch (e) {}
  }
  function isVideo(e) { return e && e.target && e.target.tagName === "VIDEO" ? e.target : null; }
  function inBuf(v, t) {
    var b = v.buffered;
    for (var i = 0; i < b.length; i++) if (t >= b.start(i) - 0.05 && t <= b.end(i) + 0.05) return true;
    return false;
  }
  function show(txt, delay) {
    clearTimeout(showT);
    showT = setTimeout(function () { lbl.textContent = txt; el.classList.add("on"); }, delay);
  }
  function hide() { clearTimeout(showT); showT = null; el.classList.remove("on"); }
  function now() { return (window.performance && performance.now) ? performance.now() : Date.now(); }
  function on(name, fn) { document.addEventListener(name, fn, true); }

  on("seeking", function (e) {
    var v = isVideo(e); if (!v) return;
    var t = v.currentTime, inb = inBuf(v, t);
    seekInfo = { t0: now(), to: t, inb: inb };
    if (!inb) show("جارٍ التحميل…", 150);
  });
  on("seeked", function (e) {
    var v = isVideo(e); if (!v || !seekInfo) return;
    var lat = Math.round(now() - seekInfo.t0);
    dlog("seek", { to: Math.round(seekInfo.to * 10) / 10, inb: seekInfo.inb, lat_ms: lat, ready: v.readyState }, lat > 800 || !seekInfo.inb);
    seekInfo = null;
    if (v.readyState >= 3) hide();
  });
  on("waiting", function (e) {
    var v = isVideo(e); if (!v || v.seeking) return;
    if (!waitT0) { waitT0 = now(); rb.n++; }
    show("تخزين مؤقت…", 600);
  });
  function resumed(e) {
    var v = isVideo(e); if (!v) return;
    if (waitT0) {
      var d = Math.round(now() - waitT0);
      waitT0 = 0; rb.ms += d;
      if (d > 400) dlog("rebuf", { ms: d, n: rb.n, total_ms: rb.ms, at: Math.round(v.currentTime) }, true);
    }
    if (!v.seeking) hide();
  }
  on("playing", resumed);
  on("canplay", resumed);
  on("pause", function (e) { if (isVideo(e)) hide(); });

  var obs = new MutationObserver(function() {
    if (!el.classList.contains("on")) return;
    var v = stage.querySelector("video");
    if (!v || (v.paused && !v.seeking) || (!v.seeking && v.readyState >= 3)) { waitT0 = 0; hide(); }
  });
  obs.observe(stage, { childList: true, subtree: true });
})();
