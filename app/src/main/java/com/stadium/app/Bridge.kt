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
}
