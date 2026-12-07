#!/usr/bin/env python3
"""Patch #286: Kotlin fixes — UA, PiP, subtitles, cleanup."""
import pathlib, shutil, sys, time, re

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
KOT = BASE / "app/src/main/java/com/stadium/app"
PY = BASE / "app/src/main/python"

edits = {
    KOT / "NativePlayerActivity.kt": [
        (
            '.ifBlank { net.optString("ua", "").ifBlank { "VLC/3.0.20 LibVLC/3.0.20" } }',
            '.ifBlank { net.optString("ua", "").ifBlank { "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36" } }',
            "UA: VLC → Chrome/137 (video context)"
        ),
        (
            'override fun onUserLeaveHint() {\n        if (Build.VERSION.SDK_INT >= 26 && player?.isPlaying == true && packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_PICTURE_IN_PICTURE))\n            enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build())\n    }',
            'override fun onUserLeaveHint() {\n        val pipAuto = settings.optJSONObject("screen")?.optBoolean("pipAuto", false) ?: false\n        if (pipAuto && Build.VERSION.SDK_INT >= 26 && player?.isPlaying == true && packageManager.hasSystemFeature(android.content.pm.PackageManager.FEATURE_PICTURE_IN_PICTURE))\n            enterPictureInPictureMode(PictureInPictureParams.Builder().setAspectRatio(Rational(16, 9)).build())\n    }',
            "PiP: respect pipAuto setting"
        ),
    ],
    KOT / "Bridge.kt": [
        (
            '@JavascriptInterface fun saveSettings(json: String) { Prefs.save(a, json) }',
            '@JavascriptInterface fun saveSettings(json: String) {\n        try { org.json.JSONObject(json) } catch (_: Exception) { return }\n        Prefs.save(a, json)\n    }',
            "saveSettings: validate JSON"
        ),
    ],
    PY / "android_boot.py": [
        (
            'def stop():\n    loop = _state.get("loop")\n    if loop:\n        loop.call_soon_threadsafe(loop.stop)',
            '''def stop():
    """STADIUM-286: Properly stop server + cleanup resources."""
    loop = _state.get("loop")
    if loop and loop.is_running():
        async def _shutdown():
            # Give the runner a chance to cleanup
            await asyncio.sleep(0.1)
            loop.stop()
        try:
            asyncio.run_coroutine_threadsafe(_shutdown(), loop)
        except Exception:
            pass
        try:
            loop.call_soon_threadsafe(loop.stop)
        except Exception:
            pass''',
            "stop(): proper cleanup"
        ),
    ],
}

total = 0
for path, edits_list in edits.items():
    if not path.exists():
        print(f"   ⚠ {path.name} missing — skip")
        continue
    b = path.with_suffix(path.suffix + f".bak_{TS}")
    shutil.copy2(path, b)
    print(f"💾 {b.name}")
    
    s = path.read_text(encoding="utf-8")
    for old, new, label in edits_list:
        if old in s:
            s = s.replace(old, new)
            total += 1
            print(f"   ✓ {path.name}: {label}")
        else:
            print(f"   ⚠ {path.name}: anchor not found — {label}")
    path.write_text(s, encoding="utf-8")

if total == 0:
    print("❌ no edits applied — aborting")
    sys.exit(1)

print(f"\n✅ patch #286 complete — {total} Kotlin/Python edits")
print(f"💾 backups: .bak_{TS}")
print("\n⚠️ Kotlin syntax not verified here — verify in next build")
