package com.stadium.app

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
