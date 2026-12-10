package com.stadium.app

import android.content.Intent
import android.content.pm.ActivityInfo
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.view.WindowManager
import android.webkit.JavascriptInterface
import androidx.core.view.WindowCompat
import com.chaquo.python.Python

/** الجسر بين الواجهة (JS) والطبقة الأصلية: window.StadiumNative */
class Bridge(private val a: MainActivity) {

    @JavascriptInterface fun version(): String = BuildConfig_VERSION(a)

    @JavascriptInterface fun isLowRam(): Boolean =
        (a.getSystemService(android.content.Context.ACTIVITY_SERVICE) as android.app.ActivityManager).isLowRamDevice

    @JavascriptInterface fun sdk(): Int = Build.VERSION.SDK_INT

    @JavascriptInterface fun getSettings(): String = Prefs.raw(a)

    @JavascriptInterface fun saveSettings(json: String) {
        try { org.json.JSONObject(json) } catch (_: Exception) { return }
        Prefs.save(a, json)
    }

    @JavascriptInterface fun keepScreenOn(on: Boolean) = a.runOnUiThread {
        if (on) a.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else a.window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    /** mode: auto | landscape | portrait | system */
    @JavascriptInterface fun setOrientation(mode: String) = a.runOnUiThread {
        a.requestedOrientation = when (mode) {
            "landscape" -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            "portrait" -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
            "auto" -> ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR
            else -> ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }

    @JavascriptInterface fun setBarColor(color: String, lightIcons: Boolean) = a.runOnUiThread {
        try {
            val c = Color.parseColor(color)
            a.window.statusBarColor = c; a.window.navigationBarColor = c; a.setRootColor(c)
            WindowCompat.getInsetsController(a.window, a.window.decorView).apply {
                isAppearanceLightStatusBars = lightIcons; isAppearanceLightNavigationBars = lightIcons
            }
        } catch (_: Exception) {}
    }

    @JavascriptInterface fun playNative(url: String, ref: String, ua: String, title: String, sub: String) {
        a.startActivity(Intent(a, NativePlayerActivity::class.java)
            .putExtra("url", url).putExtra("ref", ref).putExtra("ua", ua)
            .putExtra("title", title).putExtra("sub", sub))
    }

    @JavascriptInterface fun openExternal(url: String) {
        try { a.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (_: Exception) {}
    }

    @JavascriptInterface fun share(text: String) {
        a.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), null)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    /** تصدير نص (JSON) إلى ملف يختاره المستخدم. */
    @JavascriptInterface fun exportText(filename: String, content: String) = a.runOnUiThread { a.exportText(filename, content) }

    /** استيراد: يستدعي window.__stadiumImport(text) عند الاختيار. */
    @JavascriptInterface fun importText() = a.runOnUiThread { a.importText() }

    @JavascriptInterface fun clearCache(): Int {
        a.runOnUiThread { a.webView.clearCache(true) }
        return try { Python.getInstance().getModule("android_boot").callAttr("clear_cache", a.filesDir.absolutePath).toInt() } catch (_: Exception) { 0 }
    }

    @JavascriptInterface fun serverError(): String =
        try { Python.getInstance().getModule("android_boot").callAttr("last_error").toString() } catch (e: Exception) { e.toString() }

    private fun BuildConfig_VERSION(c: MainActivity): String =
        c.packageManager.getPackageInfo(c.packageName, 0).versionName ?: ""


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
                maxWait = 150,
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
            so.put("ua", st.ua)
            so.put("origin", st.origin)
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

}
