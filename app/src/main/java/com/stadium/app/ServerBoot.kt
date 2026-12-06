package com.stadium.app

import android.app.Application
import android.content.Context
import android.os.Build
import com.chaquo.python.Python
import java.io.File

/** تهيئة الخادم المحلي: نسخ ملفات assets ثم تشغيل بايثون. آمن للاستدعاء من أكثر من خيط. */
object ServerBoot {
    data class Result(val ok: Boolean, val error: String, val portBusy: Boolean = false)

    /** صحيح أثناء تهيئة الخادم: يميّز «ما زال يقلع» عن «المنفذ مشغول بعملية أخرى». */
    @Volatile var booting = false

    @Synchronized
    fun ensure(app: Application): Result {
        booting = true
        return try {
            val dir = prepareServerDir(app)
            val py = Python.getInstance().getModule("android_boot")
            val ok = py.callAttr("start", dir.absolutePath, app.filesDir.absolutePath).toBoolean()
            val err = py.callAttr("last_error").toString().let { if (it == "None") "" else it }
            val busy = err.contains("Address already in use", true) || err.contains("EADDRINUSE") || err.contains("Errno 98")
            Result(ok && err.isEmpty(), err, busy)
        } catch (t: Throwable) {
            Result(false, t.toString())
        } finally {
            booting = false
        }
    }

    /** مفتاح إصدار التطبيق (يُستخدم لتجديد ملفات الخادم ومسح كاش الواجهة بعد التحديث). */
    fun versionKey(c: Context): String {
        val info = c.packageManager.getPackageInfo(c.packageName, 0)
        @Suppress("DEPRECATION")
        val code = if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()
        return "${info.versionName}-$code"
    }

    /** ينسخ assets/srv إلى filesDir/srv عند أول تشغيل أو الترقية. النسخ ذرّي: مجلد مؤقت ثم إعادة تسمية. */
    private fun prepareServerDir(app: Application): File {
        val dir = File(app.filesDir, "srv")
        val marker = File(dir, ".version")
        val ver = versionKey(app)
        if (marker.exists() && marker.readText() == ver) return dir

        // تنظيف بقايا نسخ سابقة انقطعت (srv.new) قبل البدء من جديد
        File(app.filesDir, "srv.new").deleteRecursively()
        val tmp = File(app.filesDir, "srv.new")
        copyAssets(app, "srv", tmp)
        File(tmp, ".version").writeText(ver)
        dir.deleteRecursively()
        if (!tmp.renameTo(dir)) { // احتياط نادر: فشل rename
            tmp.copyRecursively(dir, overwrite = true); tmp.deleteRecursively()
        }
        return dir
    }

    private fun copyAssets(app: Application, path: String, dest: File) {
        val list = app.assets.list(path)
        if (list == null || list.isEmpty()) {            // ملف
            dest.parentFile?.mkdirs()
            app.assets.open(path).use { i -> dest.outputStream().use { o -> i.copyTo(o) } }
            return
        }
        dest.mkdirs()
        for (n in list) copyAssets(app, "$path/$n", File(dest, n))
    }
}
