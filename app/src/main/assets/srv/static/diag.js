/* لقاح #273 — Observability-first (واجهة).
   window.__STADIUM_DIAG__ = { events, log(), snapshot(), full() }
   - لا يعدّل أي دالة موجودة، ولا يغلّف fetch/XHR.
   - يلتقط أخطاء window و unhandledrejection ويرسل المهم للخادم (مع تحديد المعدل).
   - من الـ Console:  await __STADIUM_DIAG__.full()  */
(function () {
  "use strict";
  if (window.__STADIUM_DIAG__) return;
  var MAX = 200, MAX_SEND_PER_MIN = 20;
  var events = [], sent = [];

  function clip(v) {
    if (v === null || v === undefined) return v;
    if (typeof v === "number" || typeof v === "boolean") return v;
    return String(v).slice(0, 200);
  }

  function send(rec) {
    try {
      var now = Date.now();
      sent = sent.filter(function (t) { return now - t < 60000; });
      if (sent.length >= MAX_SEND_PER_MIN) return;
      sent.push(now);
      fetch("/api/diag/event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(rec),
        keepalive: true
      }).catch(function () {});
    } catch (e) {}
  }

  function log(kind, data, opts) {
    try {
      var rec = { t: Date.now(), k: String(kind).slice(0, 40) };
      if (data && typeof data === "object") {
        Object.keys(data).slice(0, 12).forEach(function (key) { rec[key] = clip(data[key]); });
      }
      events.push(rec);
      if (events.length > MAX) events.splice(0, events.length - MAX);
      if (opts && opts.send) {
        var out = { kind: rec.k };
        Object.keys(rec).forEach(function (key) { if (key !== "k" && key !== "t") out[key] = rec[key]; });
        send(out);
      }
    } catch (e) {}
  }

  function snapshot() {
    return {
      t: Date.now(),
      href: location.href,
      ua: navigator.userAgent,
      screen: [screen.width, screen.height, window.devicePixelRatio || 1],
      native: typeof window.StadiumNative,
      events: events.slice()
    };
  }

  function full() {
    return fetch("/api/diag/snapshot?limit=200", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (srv) { return { client: snapshot(), server: srv }; })
      .catch(function (e) { return { client: snapshot(), server: { ok: false, error: String(e) } }; });
  }

  window.__STADIUM_DIAG__ = { events: events, log: log, snapshot: snapshot, full: full };

  window.addEventListener("error", function (e) {
    log("error", { msg: e.message, src: (e.filename || "").split("/").pop(), line: e.lineno, col: e.colno }, { send: true });
  });
  window.addEventListener("unhandledrejection", function (e) {
    var r = e.reason;
    log("rejection", { msg: (r && (r.message || r)) || "unknown" }, { send: true });
  });
  window.addEventListener("load", function () {
    log("boot", { native: typeof window.StadiumNative, hls: !!window.Hls, art: !!window.Artplayer, mpegts: !!window.mpegts }, { send: true });
  });
})();
