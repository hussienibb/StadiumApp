(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const stage = $("stage"), art = $("art");
  if (!stage || !art) return;
  const SANDBOX = "allow-scripts allow-same-origin allow-presentation allow-forms";
  const style = document.createElement("style");
  style.textContent = `#stage.embed-mode #gs,#stage.embed-mode #cpb,#stage.embed-mode .art-bottom,#stage.embed-mode .art-settings{display:none!important}
  #embedBar{position:absolute;top:8px;left:8px;z-index:30;display:flex;gap:6px}
  #embedBar button{background:#000a;color:#fff;border:1px solid #fff3;border-radius:10px;padding:6px 10px;font:700 12px system-ui;cursor:pointer}`;
  document.head.appendChild(style);

  function mount(url, sandboxed) {
    art.innerHTML = "";
    const f = document.createElement("iframe");
    f.src = url;
    f.allow = "autoplay; fullscreen; encrypted-media; picture-in-picture";
    f.allowFullscreen = true;
    if (sandboxed) f.setAttribute("sandbox", SANDBOX);
    f.style.cssText = "width:100%;height:100%;border:0;background:#000;display:block;position:absolute;inset:0;";
    art.appendChild(f);
    const bar = document.createElement("div");
    bar.id = "embedBar";
    const mk = (t, fn) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = t;
      b.onclick = e => { e.stopPropagation(); fn(); };
      bar.appendChild(b);
    };
    mk("✕", () => { try { stopAll(); } catch (e) {} });
    mk("↻", () => mount(url, sandboxed));
    mk(sandboxed ? "🛡 بدون حماية" : "🛡 مع حماية", () => mount(url, !sandboxed));
    art.appendChild(bar);
  }

  window.ppEmbed = function (url) {
    if (!/^https?:\/\//i.test(url || "")) return;
    try { stopAll(); } catch (e) {}
    stage.classList.add("run", "embed-mode");
    stage.classList.remove("load", "idle");
    const ph = $("ph"); if (ph) ph.classList.remove("err");
    const t = $("tTitle");
    if (t) {
      try { t.textContent = "بث مضمّن · " + new URL(url).hostname; } catch (e) { t.textContent = "بث مضمّن"; }
    }
    mount(url, true);
    try { toast("تم فتح المشغّل المضمّن — إن لم يعمل جرّب «بدون حماية»", "ok"); } catch (e) {}
  };
  const baseStop = window.stopAll;
  if (typeof baseStop === "function") {
    window.stopAll = function () {
      stage.classList.remove("embed-mode");
      return baseStop.apply(this, arguments);
    };
  }
})();
