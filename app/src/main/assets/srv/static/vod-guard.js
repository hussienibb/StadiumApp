/* STADIUM-310: VOD Guard — مؤشر حالة فقط. لا يقفز بـ currentTime أبداً */
(function(){
"use strict";
if (window.__stadiumVodGuard) return; window.__stadiumVodGuard = true;
var chip = document.createElement("div");
chip.id = "vod-guard-chip";
chip.style.cssText = "position:absolute;top:10px;right:10px;z-index:999;background:rgba(0,0,0,0.7);color:#fff;padding:4px 8px;border-radius:12px;font-size:11px;display:none;pointer-events:none;";
document.body.appendChild(chip);
function vid() { return document.querySelector("#stage video"); }
async function poll() {
    if (document.hidden) return;
    var v = vid();
    if (!v) { chip.style.display = "none"; return; }
    try {
        var r = await fetch("/api/vod/stats", { cache: "no-store" });
        var j = await r.json();
        var s = (j.sessions || []).filter(function (x) { return x.running || x.readers > 0; })[0];
        if (s) {
            chip.style.display = "block";
            chip.textContent = "VOD ⚡ " + s.ahead_mb + " / " + s.lead_mb + " MB";
        } else {
            chip.style.display = "none";
        }
    } catch (e) {}
}
setInterval(poll, 4000);
})();
