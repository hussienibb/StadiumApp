package com.stadium.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.*
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import java.net.InetSocketAddress
import java.net.Socket
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {
    lateinit var webView: WebView
    var activeExtractor: SmartExtractor? = null
    lateinit var root: FrameLayout
    private lateinit var boot: LinearLayout
    private lateinit var bootText: TextView
    private lateinit var bootBar: ProgressBar
    private lateinit var retry: Button
    private var customView: View? = null
    private var customCb: WebChromeClient.CustomViewCallback? = null
    private var loaded = false
    private var lastBack = 0L
    private var pendingExport: String = ""

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context?, i: Intent?) {
            if (i?.getBooleanExtra("ok", false) == true) loadUi()
            else showBootError(i?.getStringExtra("error").orEmpty(), i?.getBooleanExtra("portBusy", false) == true)
        }
    }

    private val createDoc = registerForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        uri?.let { contentResolver.openOutputStream(it)?.use { o -> o.write(pendingExport.toByteArray()) }
            Toast.makeText(this, "تم التصدير", Toast.LENGTH_SHORT).show() }
    }
    private val openDoc = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let {
            val txt = contentResolver.openInputStream(it)?.bufferedReader()?.use { r -> r.readText() }.orEmpty()
            val esc = org.json.JSONObject.quote(txt)
            webView.evaluateJavascript("window.__stadiumImport&&window.__stadiumImport($esc)", null)
        }
    }
    private val notifPerm = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    fun exportText(name: String, content: String) { pendingExport = content; createDoc.launch(name) }
    fun importText() { openDoc.launch(arrayOf("application/json", "text/plain", "*/*")) }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WindowCompat.setDecorFitsSystemWindows(window, false)   // edge-to-edge موحّد من API 24 إلى الأحدث
        buildLayout()
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            notifPerm.launch(Manifest.permission.POST_NOTIFICATIONS)

        val f = IntentFilter(PythonService.ACTION_READY)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiver, f, Context.RECEIVER_NOT_EXPORTED) else registerReceiver(receiver, f)

        applySavedSettings()
        startServer()

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (customView != null) { exitCustomView(); return }
                if (!loaded) { finish(); return }
                // الواجهة تغلق اللوحات/الملء بنفسها وتعيد true إن عالجت الرجوع
                webView.evaluateJavascript("(window.__stadiumBack&&window.__stadiumBack())||false") { r ->
                    if (r != "true") {
                        val now = System.currentTimeMillis()
                        if (now - lastBack < 2000) finish() else { lastBack = now
                            Toast.makeText(this@MainActivity, "اضغط مرة أخرى للخروج", Toast.LENGTH_SHORT).show() }
                    }
                }
            }
        })
    }

    private fun buildLayout() {
        root = FrameLayout(this).apply { setBackgroundColor(Color.parseColor("#060307")) }
        webView = WebView(this).apply {
            layoutParams = ViewGroup.LayoutParams(-1, -1)
            setBackgroundColor(Color.parseColor("#060307"))
            visibility = View.INVISIBLE
        }
        boot = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            layoutParams = FrameLayout.LayoutParams(-1, -1)
        }
        val logo = TextView(this).apply { text = "STADIUM"; textSize = 32f; setTextColor(Color.parseColor("#E11D2E")); typeface = android.graphics.Typeface.DEFAULT_BOLD; gravity = Gravity.CENTER }
        bootBar = ProgressBar(this).apply { isIndeterminate = true }
        bootText = TextView(this).apply { text = "جاري تهيئة الخادم…"; setTextColor(Color.parseColor("#A38A8E")); gravity = Gravity.CENTER; setPadding(40, 24, 40, 24) }
        retry = Button(this).apply { text = getString(R.string.retry); visibility = View.GONE; setOnClickListener { startServer() } }
        boot.addView(logo); boot.addView(bootBar); boot.addView(bootText); boot.addView(retry)
        root.addView(webView); root.addView(boot)
        setContentView(root)
        // نعالج الحواف يدويًا: أشرطة النظام + الثقب/النوتش + لوحة المفاتيح. في ملء الشاشة بلا حواف.
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            if (customView != null) v.setPadding(0, 0, 0, 0)
            else {
                val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
                v.setPadding(b.left, b.top, b.right, b.bottom)
            }
            WindowInsetsCompat.CONSUMED
        }
        setupWebView()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() = webView.settings.run {
        javaScriptEnabled = true; domStorageEnabled = true
        mediaPlaybackRequiresUserGesture = false
        mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
        allowFileAccess = false; allowContentAccess = false
        cacheMode = WebSettings.LOAD_DEFAULT
        useWideViewPort = true; loadWithOverviewMode = true
        setSupportZoom(false); builtInZoomControls = false
        webView.addJavascriptInterface(Bridge(this@MainActivity), "StadiumNative")
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                val u = r.url
                if (u.host == "127.0.0.1" || u.host == "localhost") return false
                try { startActivity(Intent(Intent.ACTION_VIEW, u)) } catch (_: Exception) {}
                return true
            }
            override fun onReceivedError(v: WebView, r: WebResourceRequest, e: WebResourceError) {
                if (r.isForMainFrame && !loaded) showBootError("خطأ تحميل الواجهة: ${e.description}")
            }
            override fun onPageFinished(v: WebView, url: String) {
                loaded = true; boot.visibility = View.GONE; webView.visibility = View.VISIBLE
            }
            override fun onRenderProcessGone(v: WebView, d: RenderProcessGoneDetail): Boolean {
                // لا ننهار عند موت عملية الـ WebView: نعيد التحميل
                recreate(); return true
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowCustomView(view: View, cb: CustomViewCallback) {
                if (customView != null) { cb.onCustomViewHidden(); return }
                customView = view; customCb = cb
                root.addView(view, FrameLayout.LayoutParams(-1, -1)); webView.visibility = View.INVISIBLE
                ViewCompat.requestApplyInsets(root)
                WindowInsetsControllerCompat(window, window.decorView).apply {
                    systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                    hide(WindowInsetsCompat.Type.systemBars())
                }
            }
            override fun onHideCustomView() { exitCustomView() }
            override fun onPermissionRequest(req: PermissionRequest) { req.deny() }
            override fun onConsoleMessage(m: ConsoleMessage): Boolean = true
        }
    }

    private fun exitCustomView() {
        customView?.let { root.removeView(it) }
        customView = null; customCb?.onCustomViewHidden(); customCb = null
        webView.visibility = View.VISIBLE
        WindowInsetsControllerCompat(window, window.decorView).show(WindowInsetsCompat.Type.systemBars())
        ViewCompat.requestApplyInsets(root)
    }

    private fun applySavedSettings() {
        val o = Prefs.obj(this).optJSONObject("screen") ?: return
        if (o.optBoolean("keepOn", true)) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        requestedOrientation = when (o.optString("orient", "system")) {
            "landscape" -> android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            "portrait" -> android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
            "auto" -> android.content.pm.ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR
            else -> android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        }
    }

    private fun startServer() {
        retry.visibility = View.GONE; bootBar.visibility = View.VISIBLE; bootText.text = "جاري تهيئة الخادم…"
        try {
            ContextCompat.startForegroundService(this, Intent(this, PythonService::class.java))
        } catch (e: Exception) {
            // رفض النظام بدء الخدمة الأمامية (قيود الخلفية): نشغّل الخادم مباشرة بدونها
            thread(name = "py-boot-direct") {
                val r = ServerBoot.ensure(application)
                runOnUiThread { if (r.ok) loadUi() else showBootError(r.error, r.portBusy) }
            }
            return
        }
        // إن كان الخادم يعمل أصلاً (إعادة فتح التطبيق) لا ننتظر الإشعار.
        // «مغلق» = لم يقلع بعد (ننتظر الإشعار). «غريب» لا يُعتمد إلا بعد 3 محاولات متتالية ومع انتهاء تهيئتنا.
        thread(name = "port-probe") {
            var foreign = 0
            repeat(12) {
                when (probe()) {
                    Probe.OURS -> { runOnUiThread { loadUi() }; return@thread }
                    Probe.FOREIGN -> if (!ServerBoot.booting && ++foreign >= 3) {
                        runOnUiThread { showBootError("", true) }; return@thread
                    }
                    Probe.CLOSED -> foreign = 0
                }
                Thread.sleep(500)
            }
        }
    }

    private enum class Probe { OURS, FOREIGN, CLOSED }

    /** يتحقق أن من يستمع على 8000 هو خادمنا فعلًا (وليس تطبيقًا آخر). */
    private fun probe(): Probe {
        try { Socket().use { it.connect(InetSocketAddress("127.0.0.1", 8000), 300) } } catch (_: Exception) { return Probe.CLOSED }
        return try {
            val c = java.net.URL("http://127.0.0.1:8000/api/health").openConnection() as java.net.HttpURLConnection
            c.connectTimeout = 800; c.readTimeout = 800
            val body = c.inputStream.bufferedReader().use { it.readText() }
            if (body.contains("\"ok\"")) Probe.OURS else Probe.FOREIGN
        } catch (_: Exception) { Probe.FOREIGN }
    }

    fun setRootColor(c: Int) { root.setBackgroundColor(c) }

    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        if (level >= android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW) webView.clearCache(false)
    }

    private fun loadUi() {
        if (loaded) return
        // بعد تحديث التطبيق قد يحتفظ WebView بنسخ قديمة من ملفات JS (نفس ?v=): نمسح الكاش مرة لكل إصدار
        val sp = getSharedPreferences("stadium_prefs", 0)
        val ver = ServerBoot.versionKey(this)
        if (sp.getString("ui_ver", "") != ver) { webView.clearCache(true); sp.edit().putString("ui_ver", ver).apply() }
        webView.loadUrl("http://127.0.0.1:8000/")
    }

    private fun showBootError(msg: String, portBusy: Boolean = false) {
        bootBar.visibility = View.GONE; retry.visibility = View.VISIBLE
        bootText.text = if (portBusy) "المنفذ 8000 مشغول بعملية أخرى.\nأغلق التطبيق الذي يستخدمه (مثل نسخة Termux القديمة) ثم أعد المحاولة."
                        else getString(R.string.boot_failed) + "\n" + msg
    }

    override fun onDestroy() {
        try { unregisterReceiver(receiver) } catch (_: Exception) {}
        if (isFinishing) stopService(Intent(this, PythonService::class.java))
        webView.destroy()
        super.onDestroy()
    }
}
