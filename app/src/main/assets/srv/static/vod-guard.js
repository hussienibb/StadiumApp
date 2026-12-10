/* STADIUM-309: VOD Guard — nudge stalled video */
(function(){
"use strict";
if (window.__stadiumVodGuard) return; window.__stadiumVodGuard = true;
var chip = document.createElement("div");
chip.id = "vod-guard-chip";
chip.style.cssText = "position:absolute;top:10px;right:10px;z-index:999;background:rgba(0,0,0,0.7);color:#fff;padding:4px 8px;border-radius:12px;font-size:11px;display:none;pointer-events:none;";
document.body.appendChild(chip);
var lastNudge = 0;
function vid() { var v = document.querySelector("#stage video"); return v; }
async function poll() {
    var v = vid();
    if (!v) { chip.style.display = "none"; return; }
    try {
        var r = await fetch("/api/vod/stats", { cache: "no-store" });
        var j = await r.json();
        var active = j.active || [];
        if (active.length > 0) {
            chip.style.display = "block";
            chip.textContent = "VOD Engine: Active";
            if (!v.paused && v.readyState < 3) {
                var now = Date.now();
                if (!lastNudge || now - lastNudge > 3000) {
                    lastNudge = now;
                    var b = v.buffered;
                    if (b.length > 0) {
                        var end = b.end(b.length - 1);
                        if (v.currentTime < end - 2) {
                            try { v.currentTime = end - 0.1; } catch(e) {}
                        }
                    }
                }
            } else {
                lastNudge = 0;
            }
        } else {
            chip.style.display = "none";
        }
    } catch(e) {}
}
setInterval(poll, 3000);
})();
