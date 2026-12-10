package com.stadium.app

import android.app.PictureInPictureParams
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.util.Rational
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.media3.common.*
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.upstream.LoadErrorHandlingPolicy
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import androidx.media3.ui.SubtitleView
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.activity.result.contract.ActivityResultContracts
import androidx.media3.common.util.UnstableApi
import org.json.JSONObject

/**
 * المشغّل الأصلي (Media3/ExoPlayer): HLS/DASH/MP4/TS مع ترويسات مخصصة،
 * إعادة محاولة ذكية عند التقطع، وتنسيق كامل للترجمة من الإعدادات.
 */
@UnstableApi
class NativePlayerActivity : AppCompatActivity() {
    private var player: ExoPlayer? = null
    private lateinit var view: PlayerView
    private lateinit var status: TextView
    private var retries = 0
    private lateinit var url: String
    private val settings by lazy { Prefs.obj(this) }
private var pendingSub: String? = null
private val subPick = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
    pendingSub = uri?.toString(); rebuildWithSub()
}

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        view = PlayerView(this).apply {
            setShowSubtitleButton(true); controllerShowTimeoutMs = 3500
            setShowBuffering(PlayerView.SHOW_BUFFERING_WHEN_PLAYING)
        }
        status = TextView(this).apply {
            setTextColor(Color.WHITE); setBackgroundColor(0x99000000.toInt()); setPadding(24, 12, 24, 12)
            textSize = 13f; visibility = View.GONE
        }
        root.addView(view, FrameLayout.LayoutParams(-1, -1))
        root.addView(status, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { topMargin = 48 })
val resize = TextView(this).apply { text = "⛶"; setTextColor(Color.WHITE); setBackgroundColor(0x99000000.toInt()); setPadding(30,10,30,10); textSize = 16f; gravity = Gravity.CENTER }
root.addView(resize, FrameLayout.LayoutParams(-2,-2, Gravity.TOP or Gravity.END).apply { topMargin = 48; marginEnd = 130 })
resize.setOnClickListener {
    view.resizeMode = when (view.resizeMode) {
        AspectRatioFrameLayout.RESIZE_MODE_FIT -> AspectRatioFrameLayout.RESIZE_MODE_ZOOM
        AspectRatioFrameLayout.RESIZE_MODE_ZOOM -> AspectRatioFrameLayout.RESIZE_MODE_FILL
        else -> AspectRatioFrameLayout.RESIZE_MODE_FIT
    }
}
val cc = TextView(this).apply { text = "CC"; setTextColor(Color.WHITE); setBackgroundColor(0x99000000.toInt()); setPadding(24,10,24,10); textSize = 13f; gravity = Gravity.CENTER }
root.addView(cc, FrameLayout.LayoutParams(-2,-2, Gravity.TOP or Gravity.END).apply { topMargin = 48; marginEnd = 40 })
cc.setOnClickListener { subPick.launch(arrayOf("text/plain", "application/x-subrip", "*/*")) }
        setContentView(root)
        hideBars()

        url = intent.getStringExtra("url").orEmpty()
        if (url.isBlank()) { finish(); return }
// STADIUM-308: containers native cannot handle
if (url.startsWith("ws://") || url.startsWith("wss://") || url.contains(".flv")) {
    android.widget.Toast.makeText(this, "هذا النوع (FLV/WS) يعمل في المشغل الاحترافي فقط", android.widget.Toast.LENGTH_LONG).show()
    finish(); return
}
        view.subtitleView?.let { styleSubtitles(it) }
        addOnPictureInPictureModeChangedListener { info -> view.useController = !info.isInPictureInPictureMode }
        buildPlayer()
    }

    private fun perfCfg(): Triple<Int, Int, Int> = when (settings.optJSONObject("net")?.optString("perf", "stable")) {
        "saver" -> Triple(10_000, 20_000, 2_500)
        "balanced" -> Triple(15_000, 40_000, 2_000)
        else -> Triple(30_000, 60_000, 2_500)       // stable
    }

    private fun buildPlayer() {
        player?.release()
        val net = settings.optJSONObject("net") ?: JSONObject()
        val timeout = net.optInt("timeoutSec", 15).coerceIn(5, 60) * 1000
        val ua = intent.getStringExtra("ua").orEmpty().ifBlank { net.optString("ua", "").ifBlank { "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36" } }
        val ref = intent.getStringExtra("ref").orEmpty()
        val headers = mutableMapOf<String, String>()
        if (ref.isNotBlank()) {
            headers["Referer"] = ref
            runCatching { java.net.URI(ref).let { headers["Origin"] = "${it.scheme}://${it.authority}" } }
        }
        val http = DefaultHttpDataSource.Factory().setUserAgent(ua).setAllowCrossProtocolRedirects(true)
            .setConnectTimeoutMs(timeout).setReadTimeoutMs(timeout).setDefaultRequestProperties(headers)
        val (minB, maxB, playB) = perfCfg()
        val lowRam = (getSystemService(ACTIVITY_SERVICE) as android.app.ActivityManager).isLowRamDevice
        val load = DefaultLoadControl.Builder().setBufferDurationsMs(minB, maxB, playB, 5_000)
            .apply { if (lowRam) setTargetBufferBytes(16 * 1024 * 1024).setPrioritizeTimeOverSizeThresholds(false) }.build()
        // لا نُعيد المحاولة داخليًا على أخطاء دائمة (404/410/530): نُظهر الرسالة فورًا
        val policy = object : DefaultLoadErrorHandlingPolicy(4) {
            override fun getRetryDelayMsFor(info: LoadErrorHandlingPolicy.LoadErrorInfo): Long {
                val e = info.exception
                if (e is androidx.media3.datasource.HttpDataSource.InvalidResponseCodeException &&
                    e.responseCode in setOf(404, 410, 403, 530, 1033)) return C.TIME_UNSET
                return super.getRetryDelayMsFor(info)
            }
        }
        val p = ExoPlayer.Builder(this)
            .setLoadControl(load)
            .setMediaSourceFactory(DefaultMediaSourceFactory(http).setLoadErrorHandlingPolicy(policy))
            .setHandleAudioBecomingNoisy(true)
            .build()
        val mi = MediaItem.Builder().setUri(url)
            .setMediaMetadata(MediaMetadata.Builder().setTitle(intent.getStringExtra("title")).build())
        intent.getStringExtra("sub")?.takeIf { it.isNotBlank() }?.let { s ->
            val mime = if (s.contains(".vtt", true)) MimeTypes.TEXT_VTT else MimeTypes.APPLICATION_SUBRIP
            mi.setSubtitleConfigurations(listOf(
                MediaItem.SubtitleConfiguration.Builder(android.net.Uri.parse(s)).setMimeType(mime)
                    .setLanguage("ar").setSelectionFlags(C.SELECTION_FLAG_DEFAULT).build()))
        }
        p.setMediaItem(mi.build())
        p.addListener(object : Player.Listener {
            override fun onPlaybackStateChanged(st: Int) {
                when (st) {
                    Player.STATE_BUFFERING -> show("جاري التخزين المؤقت…")
                    Player.STATE_READY -> { retries = 0; hideStatus() }
                    else -> {}
                }
            }
            override fun onVideoSizeChanged(v: VideoSize) { /* مؤشر الجودة */
                if (v.height > 0) view.setKeepContentOnPlayerReset(true)
            }
            override fun onPlayerError(e: PlaybackException) = handleError(e)
        })
        p.prepare(); p.playWhenReady = true
        player = p; view.player = p
    }

    private fun handleError(e: PlaybackException) {
        val cause = e.cause
        val code = (cause as? androidx.media3.datasource.HttpDataSource.InvalidResponseCodeException)?.responseCode
        val permanent = code in setOf(404, 410, 403, 530, 1033)
        val msg = when {
            code == 530 || code == 1033 -> "المصدر الخارجي معطّل (خطأ $code) — جرّب رابطًا آخر"
            code == 404 || code == 410 -> "الرابط غير موجود أو منتهي الصلاحية ($code)"
            code == 403 -> "المصدر رفض الطلب (403) — قد يحتاج Referer مختلفًا"
            e.errorCode == PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW -> null
            else -> "انقطاع الاتصال"
        }
        if (e.errorCode == PlaybackException.ERROR_CODE_BEHIND_LIVE_WINDOW) {
            player?.seekToDefaultPosition(); player?.prepare(); return
        }
        if (permanent || retries >= 6) { show(msg ?: "تعذّر التشغيل", sticky = true); return }
        retries++
        val delay = (1000L * (1 shl (retries - 1))).coerceAtMost(8000L)
        show("$msg — محاولة $retries/6")
        view.postDelayed({ player?.let { it.prepare(); it.play() } }, delay)
    }

    private fun styleSubtitles(sv: SubtitleView) {
        val s = settings.optJSONObject("sub") ?: JSONObject()
        val alpha = (s.optInt("opacity", 100).coerceIn(10, 100) * 255 / 100)
        val fg = Color.parseColor(s.optString("color", "#FFFFFF")).let { Color.argb(alpha, Color.red(it), Color.green(it), Color.blue(it)) }
        val boxA = (s.optInt("bgOpacity", 55).coerceIn(0, 100) * 255 / 100)
        val bg = if (s.optString("bg", "box") == "none") Color.TRANSPARENT else Color.argb(boxA, 0, 0, 0)
        val edgeType = when (s.optString("edge", "outline")) {
            "shadow" -> CaptionStyleCompat.EDGE_TYPE_DROP_SHADOW
            "none" -> CaptionStyleCompat.EDGE_TYPE_NONE
            else -> CaptionStyleCompat.EDGE_TYPE_OUTLINE
        }
        // STADIUM-288: expanded font mapping
        val face = when (s.optString("font", "sans")) {
            "serif", "naskh" -> Typeface.create("serif", Typeface.NORMAL)
            "mono" -> Typeface.MONOSPACE
            "bold", "cairo" -> Typeface.create("sans-serif-medium", Typeface.BOLD)
            "tajawal", "almarai" -> Typeface.create("sans-serif", Typeface.BOLD)
            else -> Typeface.create("sans-serif", Typeface.NORMAL)
        }
        sv.setStyle(CaptionStyleCompat(fg, bg, Color.TRANSPARENT, edgeType, Color.parseColor(s.optString("edgeColor", "#000000")), face))
        sv.setFixedTextSize(TypedValue.COMPLEX_UNIT_SP, s.optInt("size", 20).coerceIn(10, 48).toFloat())
        sv.setBottomPaddingFraction((s.optInt("bottom", 8) / 100f).coerceIn(0f, 0.4f))
    }

    private fun rebuildWithSub() {
    val p = player ?: return
    val mi = p.currentMediaItem ?: return
    val u = pendingSub ?: return
    val pos = p.currentPosition
    val b = mi.buildUpon()
    b.setSubtitleConfigurations(listOf(
        MediaItem.SubtitleConfiguration.Builder(android.net.Uri.parse(u))
            .setMimeType(if (u.contains(".vtt", true)) MimeTypes.TEXT_VTT else MimeTypes.APPLICATION_SUBRIP)
            .setLanguage("ar").setSelectionFlags(C.SELECTION_FLAG_DEFAULT).build()))
    p.setMediaItem(b.build()); p.prepare(); p.seekTo(pos); p.playWhenReady = true
}
private fun show(t: String, sticky: Boolean = false) { status.text = t; status.visibility = View.VISIBLE
        if (!sticky) status.removeCallbacks(hide).also { status.postDelayed(hide, 6000) } }
    private val hide = Runnable { status.visibility = View.GONE }
    private fun hideStatus() { status.visibility = View.GONE }

    private fun hideBars() = WindowInsetsControllerCompat(window, window.decorView).run {
        systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        hide(WindowInsetsCompat.Type.systemBars())
    }

    override fun onUserLeaveHint() {
        val pipAuto = settings.optJSONObject("screen")?.optBoolean("pipAuto", false) ?: false
        if (pipAuto && Build.VERSION.SDK_INT >= 26 && player?.isPlaying == true && packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_PICTURE_IN_PICTURE))
            enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build())
    }
    override fun onWindowFocusChanged(f: Boolean) { super.onWindowFocusChanged(f); if (f) hideBars() }
    override fun onStop() { super.onStop(); if (!isInPictureInPictureMode) player?.pause() }
    override fun onDestroy() { player?.release(); player = null; super.onDestroy() }
}
