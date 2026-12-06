package com.stadium.app

import android.content.Context
import org.json.JSONObject

/** إعدادات التطبيق (JSON واحد تكتبه الواجهة وتقرؤه الطبقة الأصلية). */
object Prefs {
    private const val FILE = "stadium_prefs"
    private const val KEY = "settings_json"

    fun raw(c: Context): String = c.getSharedPreferences(FILE, 0).getString(KEY, "{}") ?: "{}"
    fun save(c: Context, json: String) { c.getSharedPreferences(FILE, 0).edit().putString(KEY, json).apply() }
    fun obj(c: Context): JSONObject = try { JSONObject(raw(c)) } catch (_: Exception) { JSONObject() }
}
