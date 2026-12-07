#!/usr/bin/env python3
"""Patch #292: Android WebView SmartExtractor (extract_siiir.py equivalent)."""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
KOT = BASE / "app/src/main/java/com/stadium/app"
STATIC = BASE / "app/src/main/assets/srv/static"

baks = []
def backup(p):
    if p.exists():
        b = p.with_suffix(p.suffix + f".bak_{TS}")
        shutil.copy2(p, b)
        baks.append((p, b))
        print(f"💾 {b.name}")

def die(msg):
    print(f"❌ {msg}")
    for orig, bak in baks:
        if bak.exists(): shutil.copy2(bak, orig)
    print("   ↩ rollback")
    sys.exit(1)

# ═══════════════════════════════════════════════════════════════
# 1) SmartExtractor.kt
# ═══════════════════════════════════════════════════════════════
SMART_KT = r'''package com.stadium.app

import android.annotation.SuppressLint
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.ViewGroup
import android.webkit.*
import org.json.JSONArray
import org.json.JSONObject
import java.util.Collections
import java.util.concurrent.atomic.AtomicBoolean

/**
 * STADIUM-292: Android WebView-based SmartExtractor
 * Equivalent of extract_siiir.py + extract_robotiva_v4.py using Android's built-in Chromium.
 *
 * Flow:
 *   1. Load main page in hidden WebView
 *   2. Intercept all network requests (m3u8/ts/mp4/flv/m4s)
 *   3. Scan DOM for iframes + video src + inline m3u8 scripts
 *   4. Click all .btn-server buttons (kora/robotiva)
 *   5. Visit each iframe, click play, intercept more
 *   6. Return aggregated streams
 */
class SmartExtractor(
    private val context: Context,
    private val initialUrl: String,
    private val maxWait: Int = 90,
    private val onProgress: (String) -> Unit,
    private val onComplete: (SmartExtractResult) -> Unit
) {
    companion object {
        private const val TAG = "SmartExtractor"
        private val MEDIA_PATTERN = Regex("""\.(m3u8|mp4|ts|m4s|flv|mpd)(\?|&|#|$)""", RegexOption.IGNORE_CASE)
        private val M3U8_HINT = Regex("""m3u8""", RegexOption.IGNORE_CASE)
    }

    data class Stream(val url: String, val kind: String, val source: String, val ref: String)
    data class SmartExtractResult(
        val streams: List<Stream>,
        val iframes: List<String>,
        val stages: List<String>,
        val error: String?,
        val durationMs: Long
    )

    private val handler = Handler(Looper.getMainLooper())
    private val streams = Collections.synchronizedList(mutableListOf<Stream>())
    private val seenUrls = Collections.synchronizedSet(mutableSetOf<String>())
    private val iframes = Collections.synchronizedList(mutableListOf<String>())
    private val stages = Collections.synchronizedList(mutableListOf<String>())
    private val started = AtomicBoolean(false)
    private val cancelled = AtomicBoolean(false)
    private var webView: WebView? = null
    private var startTime = 0L
    private var serverClicked = false

    @SuppressLint("SetJavaScriptEnabled")
    fun start() {
        if (!started.compareAndSet(false, true)) return
        startTime = System.currentTimeMillis()

        handler.post {
            try {
                createWebView()
                stages.add("loading_main")
                onProgress("جاري تحميل الصفحة…")
                webView?.loadUrl(initialUrl)

                handler.postDelayed({
                    if (!cancelled.get()) finish("انتهت المهلة (${maxWait}ث)")
                }, maxWait * 1000L)
            } catch (t: Throwable) {
                finish("خطأ في التهيئة: ${t.message?.take(80)}")
            }
        }
    }

    fun cancel() {
        cancelled.set(true)
        cleanup()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun createWebView() {
        val wv = WebView(context)
        val settings = wv.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.mediaPlaybackRequiresUserGesture = false
        settings.loadWithOverviewMode = true
        settings.useWideViewPort = true
        settings.cacheMode = WebSettings.LOAD_NO_CACHE
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
        settings.userAgentString =
            "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36"

        try {
            CookieManager.getInstance().setAcceptCookie(true)
            CookieManager.getInstance().setAcceptThirdPartyCookies(wv, true)
        } catch (_: Throwable) {}

        wv.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(
                view: WebView?,
                request: WebResourceRequest?
            ): WebResourceResponse? {
                try {
                    val url = request?.url?.toString() ?: return null
                    val headers = request.requestHeaders ?: emptyMap()
                    val ref = headers["Referer"] ?: ""
                    if (MEDIA_PATTERN.containsMatchIn(url) || M3U8_HINT.containsMatchIn(url)) {
                        addStream(url, kindOf(url), "webview-net", ref.ifBlank { view?.url ?: initialUrl })
                    }
                } catch (t: Throwable) {
                    Log.w(TAG, "intercept: ${t.message}")
                }
                return null
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                if (cancelled.get()) return
                scanPage(view, url ?: "")
            }
        }

        wv.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(msg: ConsoleMessage?): Boolean = true
        }

        wv.layoutParams = ViewGroup.LayoutParams(1, 1)
        webView = wv
    }

    private fun scanPage(view: WebView?, pageUrl: String) {
        if (cancelled.get()) return
        view ?: return

        val js = """
            (function() {
                const out = { iframes: [], videos: [], m3u8s: [], streams: [] };
                try {
                    document.querySelectorAll('iframe').forEach(f => {
                        const src = f.src || f.getAttribute('data-src') || f.getAttribute('data-lazy-src');
                        if (src && src.startsWith('http')) out.iframes.push(src);
                    });
                } catch(e) {}
                try {
                    document.querySelectorAll('video, source').forEach(v => {
                        const s = v.currentSrc || v.src;
                        if (s && s.startsWith('http')) out.videos.push(s);
                    });
                } catch(e) {}
                try {
                    const html = document.documentElement.innerHTML;
                    const m = html.match(/https?:\/\/[^\s"'<>\\]+?\.m3u8[^\s"'<>\\]*/gi);
                    if (m) out.m3u8s = m.slice(0, 20);
                } catch(e) {}
                try {
                    document.querySelectorAll('script').forEach(s => {
                        if (s.textContent) {
                            const m = s.textContent.match(/["'](https?:\/\/[^\s"'<>]+?\.(?:m3u8|mp4|ts|flv)(?:\?[^\s"'<>]*)?)["']/gi);
                            if (m) m.forEach(x => out.streams.push(x.replace(/^["']|["']$/g, '')));
                        }
                    });
                } catch(e) {}
                return JSON.stringify(out);
            })();
        """.trimIndent()

        view.evaluateJavascript(js) { result ->
            if (cancelled.get() || result == null) return@evaluateJavascript
            try {
                val inner = org.json.JSONTokener(result).nextValue() as? String ?: result
                val obj = JSONObject(inner)

                val iframeArr = obj.optJSONArray("iframes") ?: JSONArray()
                for (i in 0 until iframeArr.length()) {
                    val u = iframeArr.optString(i, "")
                    if (u.isNotEmpty() && u !in iframes) {
                        iframes.add(u)
                        Log.i(TAG, "iframe: ${u.take(80)}")
                    }
                }
                val videos = obj.optJSONArray("videos") ?: JSONArray()
                for (i in 0 until videos.length()) {
                    val u = videos.optString(i, "")
                    addStream(u, kindOf(u), "video-el", pageUrl)
                }
                val m3u8s = obj.optJSONArray("m3u8s") ?: JSONArray()
                for (i in 0 until m3u8s.length()) {
                    addStream(m3u8s.optString(i, ""), "hls", "dom-m3u8", pageUrl)
                }
                val streamArr = obj.optJSONArray("streams") ?: JSONArray()
                for (i in 0 until streamArr.length()) {
                    addStream(streamArr.optString(i, ""), kindOf(streamArr.optString(i, "")), "js-scan", pageUrl)
                }

                if (pageUrl == initialUrl && iframes.isNotEmpty() && !serverClicked) {
                    clickServerButtons(view, pageUrl)
                } else if (pageUrl == initialUrl && iframes.isEmpty() && !serverClicked) {
                    serverClicked = true
                    visitIframes(view, 0)
                }
            } catch (t: Throwable) {
                Log.w(TAG, "scan: ${t.message}")
            }
        }
    }

    private fun clickServerButtons(view: WebView, pageUrl: String) {
        if (cancelled.get() || serverClicked) return
        serverClicked = true

        val js = """
            (function() {
                const btns = Array.from(document.querySelectorAll('.btn-server'));
                return JSON.stringify({count: btns.length});
            })();
        """.trimIndent()

        view.evaluateJavascript(js) { result ->
            if (cancelled.get()) return@evaluateJavascript
            try {
                val inner = org.json.JSONTokener(result).nextValue() as? String ?: result
                val obj = JSONObject(inner)
                val count = obj.optInt("count", 0)
                if (count > 0) {
                    stages.add("clicking_servers")
                    onProgress("تجربة $count سيرفر…")
                    clickNextButton(view, pageUrl, 0, count)
                } else {
                    visitIframes(view, 0)
                }
            } catch (t: Throwable) {
                visitIframes(view, 0)
            }
        }
    }

    private fun clickNextButton(view: WebView, pageUrl: String, index: Int, total: Int) {
        if (cancelled.get() || index >= total) {
            visitIframes(view, 0)
            return
        }
        val js = """
            (function() {
                const btns = document.querySelectorAll('.btn-server');
                if (btns[${index}]) { try { btns[${index}].click(); return 'ok'; } catch(e) { return 'err'; } }
                return 'nf';
            })();
        """.trimIndent()

        view.evaluateJavascript(js) { result ->
            if (cancelled.get()) return@evaluateJavascript
            Log.i(TAG, "btn $index/$total: $result")
            handler.postDelayed({
                if (cancelled.get()) return@postDelayed
                scanPage(view, pageUrl)
                handler.postDelayed({
                    clickNextButton(view, pageUrl, index + 1, total)
                }, 1000)
            }, 4000)
        }
    }

    private fun visitIframes(view: WebView, index: Int) {
        if (cancelled.get()) return
        if (index >= iframes.size) {
            finish(null)
            return
        }
        val iframeUrl = iframes[index]
        stages.add("visiting_iframe_${index + 1}")
        onProgress("زيارة iframe ${index + 1}/${iframes.size}…")
        Log.i(TAG, "visit iframe ${index + 1}: ${iframeUrl.take(100)}")

        view.loadUrl(iframeUrl)

        handler.postDelayed({
            if (cancelled.get()) return@postDelayed
            view.evaluateJavascript("""
                (function() {
                    const sels = ['button[class*="play"]', '.vjs-big-play-button', '.play-btn', 'video', '[role="button"]', '.jw-icon-playback'];
                    for (const sel of sels) {
                        try {
                            const el = document.querySelector(sel);
                            if (el) { el.click(); return 'ok:' + sel; }
                        } catch(e) {}
                    }
                    return 'none';
                })();
            """.trimIndent()) { r -> Log.i(TAG, "play: $r") }

            handler.postDelayed({
                if (cancelled.get()) return@postDelayed
                scanPage(view, iframeUrl)
                visitIframes(view, index + 1)
            }, 6000)
        }, 4000)
    }

    private fun addStream(url: String, kind: String, source: String, ref: String) {
        if (url.isEmpty()) return
        if (!url.startsWith("http://") && !url.startsWith("https://")) return
        if (url in seenUrls) return
        seenUrls.add(url)
        streams.add(Stream(url, kind, source, ref.ifBlank { initialUrl }))
        Log.i(TAG, "stream [$source] ${url.take(80)}")
    }

    private fun kindOf(url: String): String {
        val u = url.lowercase()
        return when {
            u.contains(".m3u8") -> "hls"
            u.contains(".mp4") -> "mp4"
            u.contains(".flv") -> "flv"
            u.contains(".mpd") -> "mpd"
            u.contains(".ts") -> "ts"
            u.contains(".m4s") -> "ts"
            u.contains("m3u8") -> "hls"
            else -> "hls"
        }
    }

    private fun finish(error: String?) {
        if (cancelled.get() && error == null) return
        cancelled.set(true)

        val result = SmartExtractResult(
            streams = streams.toList(),
            iframes = iframes.toList(),
            stages = stages.toList(),
            error = error,
            durationMs = System.currentTimeMillis() - startTime
        )
        Log.i(TAG, "finish: ${streams.size} streams, ${iframes.size} iframes, error=$error")
        cleanup()
        handler.post { onComplete(result) }
    }

    private fun cleanup() {
        handler.post {
            try {
                webView?.stopLoading()
                webView?.loadUrl("about:blank")
                webView?.removeAllViews()
                webView?.destroy()
            } catch (t: Throwable) {
                Log.w(TAG, "cleanup: ${t.message}")
            }
            webView = null
        }
    }
}
'''

smart_path = KOT / "SmartExtractor.kt"
backup(smart_path)
smart_path.write_text(SMART_KT, encoding="utf-8")
print("   ✓ SmartExtractor.kt created")

# ═══════════════════════════════════════════════════════════════
# 2) Bridge.kt — add startSmartExtract
# ═══════════════════════════════════════════════════════════════
bridge = KOT / "Bridge.kt"
backup(bridge)
s = bridge.read_text(encoding="utf-8")

if "startSmartExtract" in s:
    print("   ⊘ Bridge.kt already patched")
else:
    ADDITION = r'''
    @JavascriptInterface
    fun startSmartExtract(url: String, requestId: String) {
        try { a.activeExtractor?.cancel() } catch (_: Exception) {}
        a.activeExtractor = null

        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            a.webView.post {
                try {
                    a.webView.evaluateJavascript(
                        "window.__onSmartExtractResult && window.__onSmartExtractResult({error:'invalid_url'}, '${escJs(requestId)}')",
                        null
                    )
                } catch (_: Exception) {}
            }
            return
        }

        a.runOnUiThread {
            val extractor = SmartExtractor(
                context = a,
                initialUrl = url,
                maxWait = 90,
                onProgress = { msg ->
                    a.webView.post {
                        try {
                            a.webView.evaluateJavascript(
                                "window.__onSmartExtractProgress && window.__onSmartExtractProgress('${escJs(msg)}')",
                                null
                            )
                        } catch (_: Exception) {}
                    }
                },
                onComplete = { result ->
                    val json = try { buildExtractJson(result) } catch (t: Throwable) {
                        "{\"error\":\"json_error\"}"
                    }
                    a.webView.post {
                        try {
                            a.webView.evaluateJavascript(
                                "window.__onSmartExtractResult && window.__onSmartExtractResult($json, '${escJs(requestId)}')",
                                null
                            )
                        } catch (_: Exception) {}
                    }
                    a.activeExtractor = null
                }
            )
            a.activeExtractor = extractor
            extractor.start()
        }
    }

    private fun buildExtractJson(r: SmartExtractor.SmartExtractResult): String {
        val o = org.json.JSONObject()
        val sa = org.json.JSONArray()
        r.streams.forEach { st ->
            val so = org.json.JSONObject()
            so.put("url", st.url)
            so.put("kind", st.kind)
            so.put("source", st.source)
            so.put("ref", st.ref)
            sa.put(so)
        }
        o.put("streams", sa)
        val ia = org.json.JSONArray()
        r.iframes.forEach { ia.put(it) }
        o.put("iframes", ia)
        val sta = org.json.JSONArray()
        r.stages.forEach { sta.put(it) }
        o.put("stages", sta)
        r.error?.let { o.put("error", it) }
        o.put("durationMs", r.durationMs)
        return o.toString()
    }

    private fun escJs(s: String): String {
        val sb = StringBuilder()
        for (c in s) {
            when (c) {
                '\\' -> sb.append("\\\\")
                '\'' -> sb.append("\\'")
                '\n' -> sb.append(" ")
                '\r' -> sb.append(" ")
                else -> sb.append(c)
            }
        }
        return sb.toString()
    }
'''
    idx = s.rfind("}")
    if idx < 0:
        die("Bridge.kt: no closing brace")
    s = s[:idx] + "\n" + ADDITION + "\n}\n"
    bridge.write_text(s, encoding="utf-8")
    print("   ✓ Bridge.kt: startSmartExtract added")

# ═══════════════════════════════════════════════════════════════
# 3) MainActivity.kt — add activeExtractor field
# ═══════════════════════════════════════════════════════════════
main = KOT / "MainActivity.kt"
backup(main)
s = main.read_text(encoding="utf-8")

if "activeExtractor" in s:
    print("   ⊘ MainActivity.kt already has activeExtractor")
else:
    anchor = "    lateinit var webView: WebView"
    if anchor not in s:
        die("MainActivity.kt: anchor missing")
    s = s.replace(anchor, anchor + "\n    var activeExtractor: SmartExtractor? = null", 1)
    main.write_text(s, encoding="utf-8")
    print("   ✓ MainActivity.kt: activeExtractor added")

# ═══════════════════════════════════════════════════════════════
# 4) extractor.js — add smart button + callbacks
# ═══════════════════════════════════════════════════════════════
ext = STATIC / "extractor.js"
backup(ext)
s = ext.read_text(encoding="utf-8")

if "exGoSmart" in s or "STADIUM-292" in s:
    print("   ⊘ extractor.js already patched")
else:
    JS_ADDITION = r'''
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
                        ua: navigator.userAgent,
                        found_at: Date.now() / 1000 | 0,
                        expires_in: 300
                    };
                });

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
'''
    idx = s.rfind("})();")
    if idx < 0:
        die("extractor.js: closing IIFE not found")
    s = s[:idx] + JS_ADDITION + "\n" + s[idx:]
    ext.write_text(s, encoding="utf-8")
    print("   ✓ extractor.js: smart button added")

# ═══════════════════════════════════════════════════════════════
# 5) Regenerate index.html
# ═══════════════════════════════════════════════════════════════
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py: {r.stderr[:300]}")

# ═══════════════════════════════════════════════════════════════
# 6) Syntax check
# ═══════════════════════════════════════════════════════════════
print("\n═══ Verification ═══")
r = subprocess.run(["node", "--check", str(ext)], capture_output=True, text=True)
if r.returncode != 0:
    die(f"node --check failed:\n{r.stderr[:400]}")
print("   ✓ extractor.js syntax OK")

s = bridge.read_text(encoding="utf-8")
print(f"   Bridge startSmartExtract: {'startSmartExtract' in s}")
s = main.read_text(encoding="utf-8")
print(f"   MainActivity activeExtractor: {'activeExtractor' in s}")
s = ext.read_text(encoding="utf-8")
print(f"   extractor.js exGoSmart: {'exGoSmart' in s}")
print(f"   SmartExtractor.kt exists: {smart_path.exists()}")

print("\n✅ Patch #292 complete!")
print(f"💾 backups: .bak_{TS}")
print("\n📋 Next steps:")
print("   1. git add -A && git commit -m 'patch #292: Android WebView SmartExtractor'")
print("   2. git push origin main")
print("   3. Watch GitHub Actions (3-5 min)")
print("   4. Install APK from Run #13")
print("   5. Test: robotiva.online or siiir.online URL")
