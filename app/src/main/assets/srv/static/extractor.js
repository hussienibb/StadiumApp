/* STADIUM-311 */
(() => {
const E = id => document.getElementById(id);

function _q305(L){
  var f = (L || []).filter(function(r){
    return (r.url || "").indexOf("/v1/segment/") < 0;
  });
  function sc(r){
    var u = (r.url || "").toLowerCase();
    if (/_uhd|_4k/.test(u)) return 100;
    if (/_hd/.test(u)) return 90;
    if (/_hlv/.test(u)) return 80;
    if (/_sd/.test(u)) return 60;
    if (r.kind === "hls") return 50;
    if (r.kind === "ts") return 10;
    return 20;
  }
  return f.sort(function(a,b){ return sc(b) - sc(a); });
}

const X = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
if (!E("goBtn") || !E("pageUrl")) return;
const KIND = {hls: "HLS", flv: "FLV", ts: "TS", mp4: "MP4", wss: "WSS"};
const SRC = {html: "من الصفحة", iframe: "من إطار", "yt-dlp": "yt-dlp", streamlink: "streamlink"};
const HK = "ex_hist";
let ctl = null, tick = null, useTools = true, results = [];
const hget = () => { try { return JSON.parse(localStorage.getItem(HK)) || []; } catch (e) { return []; } };
const hput = u => { try { localStorage.setItem(HK, JSON.stringify([u, ...hget().filter(x => x !== u)].slice(0, 6))); } catch (e) {} };
const hostOf = u => { try { return new URL(u).hostname; } catch (e) { return ""; } };
const label = (r, i) => "سيرفر " + (i + 1) + (r.quality ? " - " + r.quality : "");
const css = document.createElement("style");
css.textContent = `
#toast{z-index:400}
.acts{flex-wrap:wrap}
#exBtn{flex:1;min-width:158px;white-space:nowrap;background:linear-gradient(135deg,var(--card2),var(--in));border:1px solid var(--r);box-shadow:0 0 18px rgba(var(--accent-rgb,225,29,46),0.19)}
#exm{position:fixed;inset:0;z-index:310;background:#000b;display:none;align-items:flex-end}
#exm.on{display:flex}
.exp{width:100%;max-width:600px;margin:0 auto;height:min(92vh,760px);display:flex;flex-direction:column;background:linear-gradient(var(--panel1),var(--panel2));border:1px solid var(--ln);border-radius:24px 24px 0 0;padding:16px;padding-bottom:calc(16px + env(safe-area-inset-bottom))}
.exh{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:12px}
.exh small{display:block;color:var(--mut);font-size:12px;margin-top:3px}
.exin-row1{display:flex;gap:8px;margin-bottom:8px}
.exin-row2{display:flex;gap:8px}
#exUrl{flex:1;min-width:0;direction:ltr;text-align:left}
#exm .chips{margin-top:10px;flex:none}
#exBody{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;margin-top:6px;padding-bottom:6px}
.exc{background:var(--gl);border:1px solid var(--ln);border-radius:16px;padding:12px;margin-bottom:10px;backdrop-filter:blur(10px)}
.exc.dead{opacity:.55}
.exr{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.exb{font-weight:800;font-size:14px;margin-inline-end:auto}
.exg{font-size:11px;padding:2px 9px;border-radius:99px;border:1px solid var(--ln);color:var(--mut)}
.exg.q{background:linear-gradient(135deg,var(--r),var(--rd));border-color:transparent;color:#fff}
.exg.ok{color:var(--ok);border-color:#2ee59d55}
.exg.bad{color:var(--bad-tx);border-color:rgba(var(--accent-rgb,225,29,46),0.40)}
.exu{direction:ltr;text-align:left;font-size:11px;color:var(--mut);margin:9px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.exa{display:flex;gap:8px;margin-top:10px}
.exa .btn{padding:10px 14px}
.exa .btn:first-child{flex:1}
.exw,.exn{text-align:center;color:var(--mut);font-size:13px;line-height:1.8;padding:18px 8px}
.exw{display:flex;flex-direction:column;align-items:center;gap:12px}
.exn.err{color:var(--bad-tx)}
.exn.l{text-align:start}
.exl{font-size:12px;color:var(--mut);margin:2px 2px 10px}
.exban{background:rgba(255,184,107,.1);border:1px solid #ffb86b66;color:#ffcf9a;border-radius:12px;padding:10px 12px;font-size:12px;line-height:1.7;margin-bottom:10px}`;
document.head.appendChild(css);
const btn = document.createElement("button");
btn.id = "exBtn"; btn.type = "button"; btn.className = "btn g"; btn.textContent = "🔍 استخراج من صفحة";
E("goBtn").after(btn);
const modal = document.createElement("div");
modal.id = "exm";
modal.innerHTML = `
<div class="exp" role="dialog" aria-modal="true" aria-label="المستخرج الذكي">
  <div class="exh">
    <div><b>🔍 المستخرج الذكي</b><small>ضع رابط صفحة المباراة وسنبحث عن روابط البث داخلها</small></div>
    <button class="ib sm" id="exX" aria-label="إغلاق">✕</button>
  </div>
  <div class="exin-row1">
    <input id="exUrl" type="url" inputmode="url" placeholder="https://example.com/match-1" autocapitalize="off" autocomplete="off" spellcheck="false">
    <button class="ib" id="exPaste" aria-label="لصق" style="flex:none;">📋</button>
  </div>
  <div class="exin-row2">
    <button class="btn" id="exGo" style="flex:1; background:linear-gradient(135deg,var(--r),var(--rd));color:#fff;border:0;">🔍 فحص ذكي (شامل)</button>
  </div>
  <div class="chips" id="exChips"></div>
  <div id="exBody"><div class="exn">الصق رابط الصفحة ثم اضغط «فحص».</div></div>
</div>`;
document.body.appendChild(modal);
const show = h => { E("exBody").innerHTML = h; };
const waitHtml = t => `<div class="exw"><div class="spin"></div><div id="exStep">${X(t)}</div><button class="btn g" id="exCancel" style="padding:8px 18px">إلغاء</button></div>`;
function chips() {
  E("exChips").innerHTML =
    `<button id="exTools" class="${useTools ? "on" : ""}">${useTools ? "✓" : "✗"} yt-dlp / streamlink</button>` +
    hget().map((u, i) => `<button data-h="${i}">${X(hostOf(u) || u.slice(0, 24))}</button>`).join("");
}
function stopScan() { if (ctl) ctl.abort(); ctl = null; clearInterval(tick); }
function openM() { chips(); modal.classList.add("on"); setTimeout(() => E("exUrl").focus(), 120); }
function closeM() { stopScan(); modal.classList.remove("on"); }
function card(r, i) {
  const v = r.verified === true ? '<span class="exg ok">✓ تم التحقق</span>'
          : r.verified === false ? '<span class="exg bad">قد لا يعمل</span>' : "";
  const w = r.kind === "wss" ? '<span class="exg bad">ينتهي خلال دقيقة</span>' : "";
  const q = r.quality ? `<span class="exg q">${X(r.quality)}</span>` : "";
  const pr = r.probe ? `<span class="exg ok">${X(r.probe.codec)}${r.probe.h ? " · " + r.probe.h + "p" : ""}</span>` : "";
  return `<div class="exc${r.verified === false ? " dead" : ""}">
    <div class="exr"><span class="exb">${X(label(r, i))}</span>${q}<span class="exg">${KIND[r.kind] || X(r.kind)}</span>${v}${pr}${w}</div>
    <div class="exu">${X(r.url)}</div>
    <div class="exr"><span class="exg">${X(SRC[r.source] || r.source)}${r.depth ? " · عمق " + r.depth : ""}</span><span class="exg">Referer: ${X(hostOf(r.ref))}</span></div>
    <div class="exa">
      <button class="btn" data-p="${i}">▶ تشغيل</button>
      <button class="btn g" data-b="${i}">🌐 المتصفح</button>
      <button class="btn g" data-c="${i}">نسخ</button>
    </div>
  </div>`;
}
const notesHtml = n => n && n.length ? `<div class="exn l">${n.map(x => "• " + X(x)).join("<br>")}</div>` : "";
const endedHtml = w => w ? `<div class="exban">⚠ عنوان الصفحة يشير إلى انتهاء البث («${X(w)}»). إن لم تجد بثاً نشطاً فغالباً انتهت المباراة.</div>` : "";
async function run() {
  const url = E("exUrl").value.replace(/\s+/g, "");
  if (!/^https?:\/\/\S+$/i.test(url)) return show(`<div class="exn err">أدخل رابطاً صحيحاً</div>`);
  stopScan();
  const my = new AbortController();
  ctl = my;
  hput(url); chips();
  
  let sec = 0;
  const steps = [
    "⚡ فحص سريع للصفحة...",
    "🔍 تحليل السيرفرات المتاحة...",
    "🕵️ فتح المتصفح الخفي (Playwright)...",
    "🌐 تجاوز الحماية واعتراض الشبكة...",
    "📥 استخراج وتنقية الروابط..."
  ];
  
  show(waitHtml(steps[0]));
  tick = setInterval(() => {
    sec++;
    const t = E("exStep");
    if (t) {
      let stepIdx = Math.floor(sec / 6);
      if (stepIdx >= steps.length) stepIdx = steps.length - 1;
      t.textContent = steps[stepIdx] + ` (${sec}ث)`;
    }
  }, 1000);

  const to = setTimeout(() => my.abort(), 140000);
  try {
    const r = await fetch(`/api/extract/smart?url=${encodeURIComponent(url)}`, { signal: my.signal });
    const d = await r.json();
    if (!r.ok || d.error) throw new Error(d.error || "خطأ " + r.status);
    if (ctl !== my) return;
    
    results = d.results || [];
  results = _q305(results);
window.__stadiumCandidates = results.slice(); window.__stadiumCandIdx = -1;
    if (results.length) {
      show(`<div class="exl">${results.length} رابط · ${d.took}ث</div>` + results.map(card).join(""));
    } else {
      show(`<div class="exn">لم نعثر على روابط. قد تكون المباراة منتهية أو الصفحة تحتاج لتفاعل بشري.</div><div class="exn"><button class="btn g" id="exRetry">إعادة المحاولة</button></div>`);
    }
  } catch (e) {
    if (ctl !== my) return;
    show(`<div class="exn err">${X(my.signal.aborted ? "انتهت المهلة" : e.message)}</div><div class="exn"><button class="btn g" id="exRetry">إعادة المحاولة</button></div>`);
  } finally {
    clearTimeout(to);
    if (ctl === my) clearInterval(tick);
  }
}

function playItem(r, i) {
window.__stadiumCandIdx = i;
  // لقاح #80: التحقق من انتهاء صلاحية التوكن (خاصة روابط koora)
  const age = (Date.now() / 1000) - (r.found_at || 0);
  if (r.expires_in && age > r.expires_in) {
    return toast("⚠️ انتهت صلاحية هذا الرابط (التوكن ينتهي بسرعة). أعد الفحص.", "error");
  }
  E("pageUrl").value = r.url;
  E("uaIn").value = r.ua || "";
  E("refIn").value = r.ref || "";
  E("rt").style.display = "none";
  curCh = {name: label(r, i), logo: "", group: "مستخرج", url: r.url};
  closeM();
  loadStream();
}
btn.onclick = openM;
E("exX").onclick = closeM;
modal.addEventListener("click", e => { if (e.target === modal) closeM(); });
E("exGo").onclick = run;
E("exUrl").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); run(); } });
E("exPaste").onclick = async () => {
  try { E("exUrl").value = (await navigator.clipboard.readText()).trim(); }
  catch (e) { toast("تعذّر اللصق التلقائي", "error"); }
};
E("exChips").addEventListener("click", e => {
  if (e.target.closest("#exTools")) { useTools = !useTools; return chips(); }
  const h = e.target.closest("[data-h]");
  if (h) { E("exUrl").value = hget()[+h.dataset.h] || ""; run(); }
});
E("exBody").addEventListener("click", e => {
  const p = e.target.closest("[data-p]"), c = e.target.closest("[data-c]"), b = e.target.closest("[data-b]");
  if (b) {
    const r = results[+b.dataset.b];
    const target = (r.ref && r.ref.startsWith("http")) ? r.ref : r.url;
    // لقاح #91: فتح الرابط في تبويب جديد داخل المتصفح الحالي (بدل أمر am start الذي تحظره أندرويد)
    window.open(target, '_blank');
    toast("تم فتح الصفحة في تبويب جديد", "ok");
    closeM();
    return;
  }
  if (p) return playItem(results[+p.dataset.p], +p.dataset.p);
  if (c) {
    const r = results[+c.dataset.c];
    return navigator.clipboard.writeText(r.url).then(() => toast("تم نسخ الرابط", "ok"), () => toast("تعذّر النسخ", "error"));
  }
  if (e.target.closest("#exCancel")) { stopScan(); show(`<div class="exn">أُلغي الفحص.</div>`); }
  if (e.target.closest("#exRetry")) run();
});

// ═══ STADIUM-292: Android WebView SmartExtractor button ═══
(function () {
    "use strict";
    try {
        if (typeof E !== "function" || typeof modal === "undefined" || !modal) return;
        const row2 = modal.querySelector(".exin-row2");
        if (!row2) return;

        const smartBtn = document.createElement("button");
        smartBtn.id = "exGoSmart";
        smartBtn.className = "btn";
        smartBtn.style.cssText = "background:linear-gradient(135deg,#8b5cf6,#5b21b6);color:#fff;border:0;margin-top:6px;width:100%;";
        smartBtn.textContent = "🚀 استخراج ذكي v2 (Android WebView)";
        row2.after(smartBtn);

        const hasNative = () =>
            (typeof window.StadiumNative !== "undefined") &&
            (typeof window.StadiumNative.startSmartExtract === "function");

        if (!hasNative()) {
            smartBtn.style.display = "none";
        }

        smartBtn.onclick = function () {
            if (!hasNative()) {
                return (typeof toast === "function") ? toast("هذه الميزة متاحة فقط داخل التطبيق", "error") : alert("Not in app");
            }
            const urlEl = E("exUrl");
            const url = urlEl ? urlEl.value.replace(/\s+/g, "") : "";
            if (!/^https?:\/\/\S+$/i.test(url)) {
                return show('<div class="exn err">أدخل رابطاً صحيحاً</div>');
            }
            hput(url);
            chips();
            const requestId = "re_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8);
            show('<div class="exw"><div class="spin"></div><div id="exStep">جاري التهيئة…</div><button class="btn g" id="exCancel" style="padding:8px 18px">إلغاء</button></div>');
            try {
                window.StadiumNative.startSmartExtract(url, requestId);
            } catch (e) {
                show('<div class="exn err">خطأ في البدء: ' + X(e.message) + '</div>');
            }
        };

        window.__onSmartExtractProgress = function (msg) {
            const t = E("exStep");
            if (t) t.textContent = msg;
        };

        window.__onSmartExtractResult = function (d, requestId) {
            try {
                d = d || {};
                const streams = d.streams || [];
                const iframes = d.iframes || [];
                const error = d.error;
                const duration = d.durationMs || 0;

                if (error && !streams.length) {
                    show('<div class="exn err">فشل: ' + X(error) + '</div><div class="exn"><button class="btn g" id="exRetry">إعادة المحاولة</button></div>');
                    return;
                }
                if (!streams.length) {
                    const extra = iframes.length ? " (" + iframes.length + " iframe مفحوص لكن بدون روابط)" : "";
                    show('<div class="exn">لم نعثر على روابط' + X(extra) + '.</div><div class="exn"><button class="btn g" id="exRetry">إعادة المحاولة</button></div>');
                    return;
                }

                results = streams.map(function (s) {
                    return {
                        url: s.url,
                        kind: s.kind || "hls",
                        quality: "",
                        source: s.source || "webview",
                        verified: null,
                        ref: s.ref || "",
                        ua: s.ua || navigator.userAgent,
                        found_at: Date.now() / 1000 | 0,
                        expires_in: 300
                    };
                });

                window.__stadiumCandidates = results.slice(); window.__stadiumCandIdx = -1;
const dur = (duration / 1000).toFixed(1);
                const info = iframes.length
                    ? (iframes.length + " iframe · " + dur + "ث")
                    : (dur + "ث");
                show('<div class="exl">' + results.length + ' رابط · ' + info + ' (WebView)</div>' + results.map(card).join(""));
            } catch (e) {
                show('<div class="exn err">خطأ في الاستقبال: ' + X(e.message) + '</div>');
            }
        };
    } catch (e) {
        console.warn("[STADIUM-292] smart button setup failed:", e);
    }
})();


// ═══ STADIUM-294: Import from Termux ═══
(function () {
    "use strict";
    try {
        if (typeof E !== "function" || typeof modal === "undefined" || !modal) return;
        const row2 = modal.querySelector(".exin-row2");
        if (!row2) return;

        const importBtn = document.createElement("button");
        importBtn.id = "exImport";
        importBtn.className = "btn";
        importBtn.style.cssText = "background:linear-gradient(135deg,#10b981,#065f46);color:#fff;border:0;margin-top:6px;width:100%;";
        importBtn.innerHTML = "📥 جلب من Termux <span id='exImportBadge' style='display:none;background:#fff;color:#065f46;border-radius:99px;padding:1px 7px;font-size:11px;margin-inline-start:6px;font-weight:800;'>0</span>";
        row2.after(importBtn);

        // Update badge on modal open
        async function refreshBadge() {
            try {
                const r = await fetch("/api/extract/imported", { cache: "no-store" });
                const d = await r.json();
                const badge = E("exImportBadge");
                if (badge) {
                    if (d && d.count > 0) {
                        badge.textContent = d.count;
                        badge.style.display = "inline-block";
                    } else {
                        badge.style.display = "none";
                    }
                }
            } catch (e) {}
        }
        refreshBadge();
        // Refresh on open
        const _origOpen = openM;
        window.__exRefreshBadge = refreshBadge;

        // Poll badge every 5s while modal open
        setInterval(() => {
            if (modal.classList.contains("on")) refreshBadge();
        }, 5000);

        importBtn.onclick = async function () {
            try {
                const r = await fetch("/api/extract/imported", { cache: "no-store" });
                const d = await r.json();
                if (!d || !d.ok) throw new Error("رد غير صالح");
                const items = d.items || [];
                if (!items.length) {
                    show('<div class="exn">لا توجد نتائج مستوردة بعد.</div><div class="exn" style="text-align:right;font-size:12px;line-height:1.9;">' +
                        '📋 <b>الخطوات:</b><br>' +
                        '1. اذهب إلى Termux<br>' +
                        '2. شغّل: <code style="background:#000;padding:2px 6px;border-radius:4px;">~/extract_all.py</code><br>' +
                        '3. الصق رابط الصفحة عند الطلب<br>' +
                        '4. انتظر 60-120 ثانية<br>' +
                        '5. ارجع هنا واضغط "📥" مرة أخرى' +
                        '</div>');
                    return;
                }
                // Convert to results format
                results = items.map(function (s) {
                    return {
                        url: s.url,
                        kind: s.kind || "hls",
                        quality: s.quality || "",
                        source: s.source || "termux",
                        verified: s.verified,
                        ref: s.ref || "",
                        ua: s.ua || navigator.userAgent,
                        found_at: s.found_at || (Date.now() / 1000 | 0),
                        expires_in: s.expires_in || 3600,
                        depth: 0
                    };
                });
  results = _q305(results);
                window.__stadiumCandidates = results.slice(); window.__stadiumCandIdx = -1;
const ago = d.age_sec != null ? ` (قبل ${Math.round(d.age_sec)}ث)` : "";
                const host = (function(){ try { return new URL(d.page).hostname; } catch(e) { return d.page || "?"; } })();
                const header = '<div class="exl" style="background:linear-gradient(135deg,#065f46,#10b981);color:#fff;padding:8px 12px;border-radius:10px;font-weight:800;">' +
                    '✅ ' + results.length + ' رابط من Termux' + ago +
                    '<div style="font-size:11px;opacity:.9;margin-top:2px;">من: ' + X(host) + ' · نوع: ' + X(d.kind || "auto") + '</div>' +
                    '</div>';
                show(header + results.map(card).join(""));
                if (typeof toast === "function") toast("تم جلب " + results.length + " رابط", "ok");
            } catch (e) {
                show('<div class="exn err">تعذر الجلب: ' + X(e.message || e) + '</div>' +
                     '<div class="exn" style="font-size:12px;">تأكد أن خادم التطبيق يعمل (الشاشة الرئيسية).</div>');
            }
        };
    } catch (e) {
        console.warn("[STADIUM-294] import button setup failed:", e);
    }
})();

})();

// --- SURGICAL_GUARD_STATIC_EXTRACTOR ---
window.__exSafeHttpUrl = function(u) {
  const s = String(u || '').trim();
  return /^https?:\/\//i.test(s) ? s : '';
};
