package com.stadium.app

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/** خدمة أمامية تُبقي الخادم المحلي حيًّا أثناء المشاهدة (ومع إطفاء الشاشة). */
class PythonService : Service() {
    private var wake: PowerManager.WakeLock? = null
    private val booting = AtomicBoolean(false)

    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val pi = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val n: Notification = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notif).setContentTitle("STADIUM")
            .setContentText(getString(R.string.notif_text)).setContentIntent(pi)
            .setOngoing(true).setPriority(NotificationCompat.PRIORITY_LOW).build()
        // قد يُرفض الإقلاع كخدمة أمامية (Android 12+ من الخلفية / قيود 14-15): نكمل تشغيل الخادم على أي حال
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else startForeground(1, n)
        } catch (_: Exception) {}

        if (wake == null) {
            wake = (getSystemService(Context.POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "stadium:server")
                .apply { setReferenceCounted(false); acquire(6 * 60 * 60 * 1000L) }
        }

        if (booting.compareAndSet(false, true)) {
            thread(name = "py-boot") {
                try {
                    val r = ServerBoot.ensure(application)
                    sendBroadcast(Intent(ACTION_READY).setPackage(packageName)
                        .putExtra("ok", r.ok).putExtra("error", r.error).putExtra("portBusy", r.portBusy))
                } finally { booting.set(false) }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        try { wake?.takeIf { it.isHeld }?.release() } catch (_: Exception) {}
        wake = null
        super.onDestroy()
    }

    companion object {
        const val CHANNEL = "stadium_server"
        const val ACTION_READY = "com.stadium.app.SERVER_READY"
    }
}
