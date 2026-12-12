/* STADIUM-311 */
(function () {
    "use strict";
    /* subtitle-auto-patch.js v7 — جلب تلقائي بمطابقة أدق + زر «ترجمة أخرى».
     * الجديد: يرسل مدة الفيديو (للتحقق من طول الترجمة) واسم الإصدار، ويعرض ثقة المطابقة،
     * ويتذكر الترجمات المجرّبة ليجلب بديلاً مختلفاً عند الضغط على «ترجمة أخرى». */
    const ENDPOINT = "/api/subtitle/auto";
    let busy = false;
    const S = { query: "", tried: [] };

    const curChannel = () => { try { return (typeof curCh !== "undefined" && curCh) ? curCh : null; } catch (e) { return null; } };
    const videoDuration = () => {
        try {
            const v = document.querySelector("#stage video");
            const d = v && v.duration;
            return (isFinite(d) && d > 600) ? Math.round(d) : 0;
        } catch (e) { return 0; }
    };
    const say = (m, t) => { try { toast(m, t); } catch (e) { console.log("[SUB-AUTO]", m); } };

    function setBusy(on) {
        const a = document.getElementById("btnAutoSub"), n = document.getElementById("btnAutoSubNext");
        if (a) { a.disabled = on; a.textContent = on ? "⏳" : "🔍 جلب تلقائي"; }
        if (n) { n.disabled = on || !S.query; }
    }

    async function fetchAuto(next) {
        if (busy) { say("جاري الجلب...", "error"); return; }
        busy = true;
        setBusy(true);
        try {
            const ch = curChannel();
            let query = S.query;
            if (!next) {
                const userQuery = await _showInputModal("أدخل اسم الفيلم بالإنجليزية (الأفضل مع السنة، أو S01E02 للمسلسل)", (ch && ch.name) || "");
                if (userQuery === null || userQuery === undefined) return;
                if (!userQuery.trim()) { say("اسم الفيلم مطلوب للبحث.", "error"); return; }
                query = userQuery.trim();
                S.query = query;
                S.tried = [];
            } else if (!query) {
                say("ابدأ بـ «جلب تلقائي» أولاً.", "error");
                return;
            }
            const body = {
                query, language: "ar",
                imdb_id: (ch && ch.imdb_id) || "",
                filename: (ch && ch.name) ? ch.name + ".mp4" : "movie.mp4",
                release_hint: (ch && ch.name) || "",
                duration: videoDuration(),
                skip: S.tried
            };
            const src = ch && (ch.url || ch.stream_url);
            if (src) body.stream_url = src;
            console.log("[SUB-AUTO] Searching:", query, next ? "(بديل)" : "", "duration=" + body.duration);

            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 30000);
            let data;
            try {
                const res = await fetch(ENDPOINT, {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body), signal: controller.signal
                });
                clearTimeout(timeoutId);
                data = await res.json().catch(() => ({}));
                if (!res.ok && !data.error) throw new Error("HTTP " + res.status);
            } catch (e) {
                clearTimeout(timeoutId);
                if (e.name === "AbortError") throw new Error("انتهت المهلة (30s)");
                throw e;
            }
            if (!data.ok) {
                const hint = {
                    NO_SUBTITLE_FOUND: "لا توجد ترجمة مطابقة — جرّب العنوان بالإنجليزية مع السنة",
                    OPENSUBTITLES_DOWNLOAD_QUOTA_EXCEEDED: "انتهت حصة التحميل اليومية في OpenSubtitles",
                    SUBTITLE_PROCESSING_FAILED: "الملف غير صالح (" + (data.detail || "") + ")"
                }[data.error];
                throw new Error(hint || data.error || data.detail || "فشل الجلب");
            }

            if (data.file_id) S.tried.push(data.file_id);
            const loaded = window.ppSub && typeof window.ppSub.loadBuffer === "function"
                ? window.ppSub.loadBuffer(data.content, "auto_sub.srt") : null;
            if (loaded === null) { say("⚠️ دالة العرض غير متاحة.", "error"); return; }

            const name = (data.matched_movie || "") + (data.matched_year ? " (" + data.matched_year + ")" : "");
            let msg = (data.low_confidence ? "⚠️ " : "✅ ") + (name || "تم جلب الترجمة");
            if (data.exact_match) msg += " · تطابق تام بالملف";
            else if (data.low_confidence) msg += " — تطابق ضعيف، جرّب «ترجمة أخرى»";
            if (data.warning === "DURATION_MISMATCH") msg += " · ⚠️ طولها لا يطابق الفيديو";
            if (loaded === false) msg = "⚠️ تم الجلب لكن الترجمة غير متوافقة.";
            say(msg, (loaded !== false && !data.low_confidence && !data.warning) ? "ok" : "error");
            console.log("[SUB-AUTO]", data.release, "| score", data.score, "| ثقة:", data.confidence, "| أسباب:", (data.reasons || []).join(" "));
        } catch (e) {
            console.error("[SUB-AUTO]", e);
            say("تعذر جلب الترجمة: " + (e.message || "خطأ"), "error");
        } finally {
            busy = false;
            setBusy(false);
        }
    }

    function _showInputModal(title, defaultValue) {
        return new Promise((resolve) => {
            const overlay = document.createElement("div");
            overlay.style.cssText = "position:fixed;inset:0;z-index:99999;background:#000c;display:flex;align-items:center;justify-content:center;";
            const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
            overlay.innerHTML = '<div style="width:90%;max-width:400px;background:var(--card);border:1px solid var(--ln);border-radius:16px;padding:20px;direction:rtl;">' +
                '<div style="font-weight:800;margin-bottom:12px;color:#fff;">' + title + '</div>' +
                '<input id="_subInputModal" style="width:100%;padding:12px;border-radius:10px;border:1px solid var(--ln);background:var(--in);color:#fff;font-size:14px;outline:none;box-sizing:border-box;" value="' + esc(defaultValue) + '">' +
                '<div style="display:flex;gap:8px;margin-top:14px;">' +
                '<button id="_subOk" style="flex:1;padding:10px;border-radius:10px;border:0;background:linear-gradient(135deg,var(--r),var(--rd));color:#fff;font-weight:800;cursor:pointer;">بحث</button>' +
                '<button id="_subCancel" style="padding:10px 16px;border-radius:10px;border:1px solid var(--ln);background:rgba(255,255,255,.07);color:var(--mut);font-weight:700;cursor:pointer;">إلغاء</button>' +
                '</div></div>';
            document.body.appendChild(overlay);
            const inp = overlay.querySelector("#_subInputModal");
            inp.focus();
            inp.setSelectionRange(inp.value.length, inp.value.length);
            const close = (val) => { try { overlay.remove(); } catch (e) {} resolve(val); };
            overlay.querySelector("#_subOk").onclick = (e) => { e.stopPropagation(); close(inp.value.trim()); };
            overlay.querySelector("#_subCancel").onclick = (e) => { e.stopPropagation(); close(null); };
            inp.addEventListener("keydown", (e) => {
                if (e.key === "Enter") { e.preventDefault(); close(inp.value.trim()); }
                if (e.key === "Escape") { e.preventDefault(); close(null); }
            });
            overlay.addEventListener("click", (e) => { if (e.target === overlay) close(null); });
        });
    }

    function injectBtn() {
        const panel = document.getElementById("subm");
        if (!panel || panel.querySelector("#btnAutoSub")) return;
        const row = panel.querySelector(".r");
        if (!row) return;
        const b = document.createElement("button");
        b.id = "btnAutoSub"; b.type = "button"; b.className = "b";
        b.style.cssText = "background:linear-gradient(135deg,var(--r2),var(--rd));border-color:transparent;font-weight:800;margin-inline-start:8px;";
        b.textContent = "🔍 جلب تلقائي";
        b.onclick = () => fetchAuto(false);
        row.appendChild(b);
        const n = document.createElement("button");
        n.id = "btnAutoSubNext"; n.type = "button"; n.className = "b";
        n.style.cssText = "margin-inline-start:6px;font-weight:700;";
        n.textContent = "⏭ ترجمة أخرى";
        n.disabled = !S.query;
        n.onclick = () => fetchAuto(true);
        row.appendChild(n);
    }

    setInterval(injectBtn, 1000);
    console.log("[SUB-AUTO] v7.0 ready");
})();

// --- SURGICAL_GUARD_SUB_AUTO_PATCH ---
window.__subAutoReady = function() {
  return !!(document.getElementById('subm') && document.getElementById('btnAutoSub'));
};
