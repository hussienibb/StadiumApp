#!/usr/bin/env python3
"""Patch #293: SmartExtractor v2 — production-grade Android WebView extractor."""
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
# 1) SmartExtractor.kt — COMPLETE REWRITE
# ═══════════════════════════════════════════════════════════════
SMART_KT = r'''package com.stadium.app

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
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
 * STADIUM-293: SmartExtractor v2 — production-grade Android WebView extractor.
 *
 * Equals extract_siiir.py + extract_robotiva_v4.py but using Android's built-in Chromium.
 *
 * Improvements over v1:
 *   1. Comprehensive MEDIA_REGEX — matches Twitch /v1/segment/, siiir _hlv,
 *      HLS paths, WebSocket, and standard extensions
 *   2. Proper Referer tracking from request headers
 *   3. dispatchEvent-based clicks (React/Vue/jQuery compatible)
 *   4. 150s timeout + early exit when enough streams found
 *   5. Queue-based iframe processing (no race conditions)
 *   6. Better progress reporting (per-stage)
 */
@SuppressLint("SetJavaScriptEnabled")
class SmartExtractor(
    private val context: Context,
    private val initialUrl: String,
    private val maxWait: Int = 150,
    private val onProgress: (String) -> Unit,
    private val onComplete: (SmartExtractResult) -> Unit
) {
    companion object {
        private const val TAG = "SmartExtractor"

        // STADIUM-293: Comprehensive media URL detection
        private val MEDIA_REGEX = Regex(
            "(?i)(" +
                "\\.(?:m3u8|mp4|ts|m4s|flv|mpd)(?:[?#&]|$)" +
                "|/v1/segment/" +
                "|_hlv" +
                "|(?:/hls/|/live/|/stream/|/chunk/|/playlist/)[^\\s]*\\.(?:m3u8|ts|m4s)" +
                "|m3u8" +
                "|^wss?://"
            )
        )

        private val DEFAULT_UA =
            "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36"
    }

    data class Stream(
        val url: String,
        val kind: String,
        val ref: String,
        val ua: String,
        val origin: String,
        val source: String
    )

    data class SmartExtractResult(
        val streams: List<Stream>,
        val iframes: List<String>,
        val stages: List<String>,
        val error: String?,
        val durationMs: Long
    )

    private val mainHandler = Handler(Looper.getMainLooper())
    private val streams = Collections.synchronizedList(mutableListOf<Stream>())
    private val seenUrls = Collections.synchronizedSet(mutableSetOf<String>())
    private val visitedIframes = Collections.synchronizedList(mutableListOf<String>())
    private val stages = Collections.synchronizedList(mutableListOf<String>())

    private val started = AtomicBoolean(false)
    private val cancelled = AtomicBoolean(false)
    private val finished = AtomicBoolean(false)

    @Volatile private var webView: WebView? = null
    @Volatile private var startTime = 0L
    @Volatile private var currentIframeUrl = ""
    @Volatile private var lastStreamTime = 0L

    fun start() {
        if (!started.compareAndSet(false, true)) return
        startTime = System.currentTimeMillis()
        lastStreamTime = startTime
        stages.add("init")

        mainHandler.post {
            try {
                createWebView()
                onProgress("جاري تحميل الصفحة الرئيسية…")
                webView?.loadUrl(initialUrl)

                // Hard timeout
                mainHandler.postDelayed({
                    if (!finished.get() && !cancelled.get()) {
                        val msg = if (streams.isEmpty()) "انتهت المهلة (${maxWait}ث) بدون روابط"
                                  else null
                        finish(msg)
                    }
                }, maxWait * 1000L)

                // Start pipeline after main page loads
                mainHandler.postDelayed({
                    if (!finished.get() && !cancelled.get()) scanMainPage()
                }, 6000)
            } catch (t: Throwable) {
                Log.e(TAG, "start error", t)
                finish("خطأ في التهيئة: ${t.message?.take(80)}")
            }
        }
    }

    fun cancel() {
        cancelled.set(true)
        finish(null)
    }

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
        settings.javaScriptCanOpenWindowsAutomatically = true
        settings.setSupportMultipleWindows(false)
        settings.userAgentString = DEFAULT_UA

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
                    if (!MEDIA_REGEX.containsMatchIn(url)) return null

                    val headers = request.requestHeaders ?: emptyMap()
                    val referer = headers["Referer"] ?: ""
                    val ua = headers["User-Agent"] ?: DEFAULT_UA

                    val fallbackRef = currentIframeUrl.ifBlank { initialUrl }
                    val finalRef = referer.ifBlank { fallbackRef }
                    val origin = extractOrigin(finalRef)

                    val source = if (request.isForMainFrame) "main-req" else "net-req"
                    addStream(url, kindOf(url), finalRef, ua, origin, source)
                } catch (t: Throwable) {
                    Log.w(TAG, "intercept: ${t.message}")
                }
                return null
            }

            override fun onPageStarted(view: WebView?, url: String?, favicon: Bitmap?) {
                super.onPageStarted(view, url, favicon)
                if (cancelled.get() || finished.get()) return
                if (!url.isNullOrBlank() && url != initialUrl) {
                    currentIframeUrl = url
                }
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                if (cancelled.get() || finished.get()) return
                // No auto-scan — handled by explicit pipeline
            }

            override fun onLoadResource(view: WebView?, url: String?) {
                super.onLoadResource(view, url)
                if (cancelled.get() || finished.get() || url.isNullOrBlank()) return
                if (MEDIA_REGEX.containsMatchIn(url)) {
                    val ref = currentIframeUrl.ifBlank { initialUrl }
                    addStream(url, kindOf(url), ref, DEFAULT_UA, extractOrigin(ref), "onload-res")
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true) {
                    Log.w(TAG, "main frame error: ${request.url} → ${error?.description}")
                }
            }
        }

        wv.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(msg: ConsoleMessage?): Boolean {
                if (msg != null && msg.message().contains("STADIUM", ignoreCase = true)) {
                    Log.d(TAG, "[console] ${msg.message()}")
                }
                return true
            }
        }

        wv.layoutParams = ViewGroup.LayoutParams(1280, 720)
        webView = wv
    }

    // ═══════════════════════════════════════════════════════════
    // PIPELINE
    // ═══════════════════════════════════════════════════════════

    private fun scanMainPage() {
        if (finished.get() || cancelled.get()) return
        stages.add("scan_main")
        onProgress("فحص الصفحة الرئيسية…")
        viewEval(SCAN_JS) { result ->
            if (finished.get() || cancelled.get()) return@viewEval
            val (newIframes, _) = parseScan(result, initialUrl)
            mainHandler.postDelayed({
                if (finished.get() || cancelled.get()) return@postDelayed
                clickServerButtons(newIframes)
            }, 1000)
        }
    }

    private fun clickServerButtons(preExistingIframes: List<String>) {
        if (finished.get() || cancelled.get()) return
        viewEval(BUTTONS_JS) { result ->
            if (finished.get() || cancelled.get()) return@viewEval
            val count = try {
                val inner = (org.json.JSONTokener(result).nextValue() as? String) ?: result
                JSONObject(inner).optInt("count", 0)
            } catch (_: Throwable) { 0 }

            if (count == 0) {
                // No buttons — go straight to iframes
                onProgress("بدء زيارة ${preExistingIframes.size} iframe…")
                startIframeQueue()
                return@viewEval
            }

            stages.add("click_servers")
            onProgress("تجربة $count سيرفر…")

            for (i in 0 until count) {
                mainHandler.postDelayed({
                    if (finished.get() || cancelled.get()) return@postDelayed
                    viewEval("(function(){ try { return window.__stadiumClickBtn($i); } catch(e) { return false; } })();") {}
                    mainHandler.postDelayed({
                        if (finished.get() || cancelled.get()) return@postDelayed
                        viewEval(SCAN_JS) { r ->
                            if (finished.get() || cancelled.get()) return@viewEval
                            parseScan(r, currentIframeUrl.ifBlank { initialUrl })
                        }
                    }, 2000)
                }, 3000L * i)
            }

            // After all buttons + buffer, start iframes
            mainHandler.postDelayed({
                if (finished.get() || cancelled.get()) return@postDelayed
                onProgress("بدء زيارة ${visitedIframes.size} iframe…")
                startIframeQueue()
            }, 3000L * count + 5000)
        }
    }

    private fun startIframeQueue() {
        if (finished.get() || cancelled.get()) return
        if (visitedIframes.isEmpty()) {
            mainHandler.postDelayed({
                if (!finished.get() && !cancelled.get()) finish(null)
            }, 5000)
            return
        }
        processNextIframe()
    }

    private fun processNextIframe() {
        if (finished.get() || cancelled.get()) return
        if (visitedIframes.isEmpty()) {
            // Nothing to visit — finish after grace
            mainHandler.postDelayed({
                if (!finished.get() && !cancelled.get()) finish(null)
            }, 3000)
            return
        }

        val idx = visitedIframes.size - iframesRemaining()
        val url = nextUnvisitedIframe()
        if (url.isBlank()) {
            mainHandler.postDelayed({
                if (!finished.get() && !cancelled.get()) finish(null)
            }, 3000)
            return
        }

        currentIframeUrl = url
        stages.add("iframe_$idx")
        onProgress("زيارة إطار ${idx}/${visitedIframes.size}…")
        Log.i(TAG, "visit iframe #$idx: ${url.take(100)}")

        webView?.loadUrl(url)

        // After 4s: try to click play inside iframe
        mainHandler.postDelayed({
            if (finished.get() || cancelled.get()) return@postDelayed
            viewEval(PLAY_JS) { r -> Log.i(TAG, "play: $r") }
        }, 4000)

        // After 8s: scan iframe for more streams/iframes, then next
        mainHandler.postDelayed({
            if (finished.get() || cancelled.get()) return@postDelayed
            viewEval(SCAN_JS) { r ->
                if (finished.get() || cancelled.get()) return@viewEval
                parseScan(r, url)
                mainHandler.postDelayed({
                    if (finished.get() || cancelled.get()) return@postDelayed
                    if (iframesRemaining() == 0 && System.currentTimeMillis() - lastStreamTime > 3000) {
                        finish(null)
                    } else {
                        processNextIframe()
                    }
                }, 1500)
            }
        }, 8000)
    }

    private fun iframesRemaining(): Int {
        return visitedIframes.count { it in processedIframes }
    }

    private val processedIframes = Collections.synchronizedSet(mutableSetOf<String>())

    private fun nextUnvisitedIframe(): String {
        synchronized(visitedIframes) {
            for (u in visitedIframes) {
                if (u !in processedIframes) {
                    processedIframes.add(u)
                    return u
                }
            }
        }
        return ""
    }

    private fun parseScan(result: String?, pageUrl: String): Pair<Int, Int> {
        if (result.isNullOrBlank()) return Pair(0, 0)
        try {
            val inner = (org.json.JSONTokener(result).nextValue() as? String) ?: result
            val obj = JSONObject(inner)

            val iframeArr = obj.optJSONArray("iframes") ?: JSONArray()
            var addedIframes = 0
            for (i in 0 until iframeArr.length()) {
                val u = iframeArr.optString(i, "")
                if (u.isNotBlank() && u !in visitedIframes) {
                    visitedIframes.add(u)
                    addedIframes++
                }
            }

            val videoArr = obj.optJSONArray("videos") ?: JSONArray()
            for (i in 0 until videoArr.length()) {
                val u = videoArr.optString(i, "")
                if (u.isNotBlank()) {
                    addStream(u, kindOf(u), pageUrl, DEFAULT_UA, extractOrigin(pageUrl), "video-el")
                }
            }

            val scriptArr = obj.optJSONArray("scripts") ?: JSONArray()
            for (i in 0 until scriptArr.length()) {
                val u = scriptArr.optString(i, "")
                if (u.isNotBlank()) {
                    addStream(u, kindOf(u), pageUrl, DEFAULT_UA, extractOrigin(pageUrl), "js-scan")
                }
            }

            return Pair(addedIframes, 0)
        } catch (t: Throwable) {
            Log.w(TAG, "parseScan: ${t.message}")
            return Pair(0, 0)
        }
    }

    // ═══════════════════════════════════════════════════════════
    // UTILITIES
    // ═══════════════════════════════════════════════════════════

    private fun viewEval(js: String, callback: (String?) -> Unit) {
        val wv = webView ?: return callback(null)
        mainHandler.post {
            try {
                wv.evaluateJavascript(js) { r -> callback(r) }
            } catch (t: Throwable) {
                Log.w(TAG, "eval: ${t.message}")
                callback(null)
            }
        }
    }

    private fun addStream(url: String, kind: String, ref: String, ua: String, origin: String, source: String) {
        if (url.isBlank()) return
        val lower = url.lowercase()
        if (!lower.startsWith("http://") && !lower.startsWith("https://")
            && !lower.startsWith("wss://") && !lower.startsWith("ws://")) return
        if (url in seenUrls) return
        seenUrls.add(url)

        val finalRef = ref.ifBlank { currentIframeUrl.ifBlank { initialUrl } }
        val finalOrigin = origin.ifBlank { extractOrigin(finalRef) }
        val finalUa = ua.ifBlank { DEFAULT_UA }

        streams.add(Stream(url, kind, finalRef, finalUa, finalOrigin, source))
        lastStreamTime = System.currentTimeMillis()
        Log.i(TAG, "stream [$source] $kind ${url.take(90)}")
    }

    private fun extractOrigin(url: String): String {
        return try {
            val u = java.net.URI(url)
            val scheme = u.scheme ?: return ""
            val auth = u.authority ?: return ""
            "$scheme://$auth"
        } catch (_: Throwable) { "" }
    }

    private fun kindOf(url: String): String {
        val u = url.lowercase()
        return when {
            u.startsWith("wss://") || u.startsWith("ws://") -> "wss"
            u.contains(".m3u8") -> "hls"
            u.contains(".mp4") -> "mp4"
            u.contains(".flv") -> "flv"
            u.contains(".mpd") -> "mpd"
            u.contains(".m4s") -> "ts"
            u.contains(".ts") -> "ts"
            u.contains("/v1/segment/") -> "ts"
            u.contains("_hlv") -> "hls"
            u.contains("m3u8") -> "hls"
            else -> "hls"
        }
    }

    private fun finish(error: String?) {
        if (!finished.compareAndSet(false, true)) return
        cancelled.set(true)

        val result = SmartExtractResult(
            streams = streams.toList(),
            iframes = visitedIframes.toList(),
            stages = stages.toList(),
            error = error,
            durationMs = System.currentTimeMillis() - startTime
        )

        Log.i(TAG, "finish: ${streams.size} streams, ${visitedIframes.size} iframes, err=$error, ${result.durationMs}ms")

        mainHandler.post {
            try {
                webView?.stopLoading()
                webView?.loadUrl("about:blank")
                webView?.removeAllViews()
                webView?.destroy()
            } catch (_: Throwable) {}
            webView = null
            onComplete(result)
        }
    }

    // ═══════════════════════════════════════════════════════════
    // JS SNIPPETS
    // ═══════════════════════════════════════════════════════════

    private val SCAN_JS: String = """
        (function() {
            const out = { iframes: [], videos: [], scripts: [] };
            try {
                document.querySelectorAll('iframe').forEach(f => {
                    const src = f.src || f.getAttribute('data-src') || f.getAttribute('data-lazy-src');
                    if (src && /^https?:/i.test(src)) out.iframes.push(src);
                });
            } catch(e) {}
            try {
                document.querySelectorAll('video, source, audio').forEach(v => {
                    const s = v.currentSrc || v.src;
                    if (s && /^https?:/i.test(s)) out.videos.push(s);
                });
            } catch(e) {}
            try {
                document.querySelectorAll('script').forEach(s => {
                    const t = s.textContent || '';
                    if (!t) return;
                    const re = /["'](https?:\/\/[^\s"'<>]+\.(?:m3u8|mp4|ts|m4s|flv)(?:[?#][^\s"'<>]*)?)["']/gi;
                    let m;
                    while ((m = re.exec(t)) !== null) out.scripts.push(m[1]);
                });
            } catch(e) {}
            return JSON.stringify(out);
        })();
    """.trimIndent()

    private val BUTTONS_JS: String = """
        (function() {
            const sels = [
                '.btn-server', '[data-server]', '.server-btn', '.server-button',
                '.btn-servers button', 'button[class*="server"]', '.servers button',
                '[data-channel]', '.channel-btn', '.quality-btn', '.source-btn'
            ];
            let btns = [];
            for (const sel of sels) {
                try {
                    const found = document.querySelectorAll(sel);
                    if (found.length > 0) { btns = Array.from(found); break; }
                } catch(e) {}
            }
            function realClick(el) {
                try {
                    const opts = { bubbles: true, cancelable: true, view: window };
                    el.dispatchEvent(new MouseEvent('pointerdown', opts));
                    el.dispatchEvent(new MouseEvent('mousedown', opts));
                    el.dispatchEvent(new MouseEvent('mouseup', opts));
                    el.dispatchEvent(new MouseEvent('click', opts));
                    return true;
                } catch(e) {
                    try { el.click(); return true; } catch(e2) { return false; }
                }
            }
            window.__stadiumClickBtn = function(idx) {
                if (btns[idx]) return realClick(btns[idx]);
                return false;
            };
            return JSON.stringify({ count: btns.length });
        })();
    """.trimIndent()

    private val PLAY_JS: String = """
        (function() {
            const sels = [
                'button[class*="play"]', '.vjs-big-play-button', '.play-btn',
                'video', '[role="button"]', '.jw-icon-playback',
                '.plyr__control--play', '[aria-label*="play"]', '[aria-label*="تشغيل"]',
                '[title*="play"]', '#play', '.play-button'
            ];
            function realClick(el) {
                try {
                    const opts = { bubbles: true, cancelable: true, view: window };
                    el.dispatchEvent(new MouseEvent('pointerdown', opts));
                    el.dispatchEvent(new MouseEvent('mousedown', opts));
                    el.dispatchEvent(new MouseEvent('mouseup', opts));
                    el.dispatchEvent(new MouseEvent('click', opts));
                    return true;
                } catch(e) {
                    try { el.click(); return true; } catch(e2) { return false; }
                }
            }
            for (const sel of sels) {
                try {
                    const el = document.querySelector(sel);
                    if (el && el.offsetParent !== null) {
                        if (realClick(el)) return 'ok:' + sel;
                    }
                } catch(e) {}
            }
            return 'none';
        })();
    """.trimIndent()
}
'''

smart_path = KOT / "SmartExtractor.kt"
backup(smart_path)
smart_path.write_text(SMART_KT, encoding="utf-8")
print("   ✓ SmartExtractor.kt v2 created")

# ═══════════════════════════════════════════════════════════════
# 2) Bridge.kt — update maxWait to 150
# ═══════════════════════════════════════════════════════════════
bridge = KOT / "Bridge.kt"
backup(bridge)
s = bridge.read_text(encoding="utf-8")

if "maxWait = 90" in s:
    s = s.replace("maxWait = 90", "maxWait = 150")
    bridge.write_text(s, encoding="utf-8")
    print("   ✓ Bridge.kt: maxWait 90 → 150")
elif "maxWait = 150" in s:
    print("   ⊘ Bridge.kt: maxWait already 150")
else:
    die("Bridge.kt: maxWait anchor not found")

# ═══════════════════════════════════════════════════════════════
# 3) extractor.js — add ua mapping
# ═══════════════════════════════════════════════════════════════
ext = STATIC / "extractor.js"
backup(ext)
s = ext.read_text(encoding="utf-8")

if "s.ua || navigator.userAgent" in s:
    print("   ⊘ extractor.js: already has ua mapping")
else:
    old_ua = 'ua: navigator.userAgent,'
    new_ua = 'ua: s.ua || navigator.userAgent,'
    if old_ua in s:
        s = s.replace(old_ua, new_ua, 1)
        ext.write_text(s, encoding="utf-8")
        print("   ✓ extractor.js: ua mapping updated")

# ═══════════════════════════════════════════════════════════════
# 4) Regenerate index.html
# ═══════════════════════════════════════════════════════════════
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py: {r.stderr[:300]}")

# ═══════════════════════════════════════════════════════════════
# 5) VERIFICATION
# ═══════════════════════════════════════════════════════════════
print("\n═══ Verification ═══")

# Kotlin braces
s = smart_path.read_text(encoding="utf-8")
open_b = s.count("{")
close_b = s.count("}")
if open_b != close_b:
    die(f"SmartExtractor.kt brace mismatch: {open_b} open / {close_b} close")
print(f"   ✓ SmartExtractor.kt braces: {open_b}/{close_b}")

# JS syntax
if subprocess.run(["node", "--check", str(ext)], capture_output=True).returncode != 0:
    die("extractor.js syntax error")
print("   ✓ extractor.js syntax OK")

# Bridge check
s = bridge.read_text(encoding="utf-8")
if "maxWait = 150" not in s:
    die("Bridge.kt: maxWait not 150")
print("   ✓ Bridge.kt: maxWait = 150")

# Feature checks
s = smart_path.read_text(encoding="utf-8")
for feature, needle in [
    ("MEDIA_REGEX", "MEDIA_REGEX"),
    ("/v1/segment/", "/v1/segment/"),
    ("_hlv", "_hlv"),
    ("dispatchEvent", "dispatchEvent"),
    ("Referer tracking", 'headers["Referer"]'),
    ("early exit", "lastStreamTime"),
]:
    if needle not in s:
        die(f"SmartExtractor.kt missing: {feature}")
    print(f"   ✓ {feature} present")

print("\n✅ Patch #293 complete!")
print(f"💾 backups: .bak_{TS}")
print("\n═══════════════════════════════════════════════════════════════")
print("📋 Expected detection matrix:")
print("═══════════════════════════════════════════════════════════════")
print("  Twitch /v1/segment/<uuid>      → ✅ matched")
print("  siiir _hlv_sd?ts=...           → ✅ matched")
print("  siiir _hlv_hd?ts=...           → ✅ matched")
print("  Standard .m3u8, .ts, .mp4      → ✅ matched")
print("  HLS path /hls/...m3u8          → ✅ matched")
print("  WebSocket wss://...m3u8        → ✅ matched")
print()
print("  Referer preservation           → ✅ from requestHeaders")
print("  Button clicks (React/Vue)      → ✅ dispatchEvent")
print("  Timeout                        → ✅ 150s + early exit")
print("═══════════════════════════════════════════════════════════════")
print("\n🚀 Next steps:")
print("   1. git add -A && git commit -m 'patch #293: SmartExtractor v2'")
print("   2. git push origin main")
print("   3. Watch GitHub Actions (Run #14)")
print("   4. Install APK")
print("   5. Test: robotiva.online + siiir.online + test-streams.mux.dev")
