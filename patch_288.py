#!/usr/bin/env python3
"""Patch #288: Unify subtitle system across ArtPlayer + NativePlayer.
- stadium-settings.css: subtitle CSS vars + RTL
- stadium-settings.js: sync subSize/subBg → sub_prefs + Native Bridge
- subtitle-manager.js: read --st-sub-scale/font/bg in tick()
- NativePlayerActivity.kt: font mapping + fallback
"""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"
KOT = BASE / "app/src/main/java/com/stadium/app"

FILES = [
    STATIC / "stadium-settings.css",
    STATIC / "stadium-settings.js",
    STATIC / "subtitle-manager.js",
    KOT / "NativePlayerActivity.kt",
]
baks = []
for p in FILES:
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

# ═══ 1) stadium-settings.css: add subtitle vars ═══
css = STATIC / "stadium-settings.css"
s = css.read_text(encoding="utf-8")
if "STADIUM-288" not in s:
    s += """
/* ═══ STADIUM-288: Unified subtitle variables ═══ */
html {
    --st-sub-scale: 1.0;
    --st-sub-bg: rgba(0,0,0,0.75);
    --st-sub-font: 'Cairo', 'Noto Naskh Arabic', 'Droid Arabic Naskh', 'Noto Sans Arabic', system-ui, sans-serif;
    --st-sub-weight: 700;
    --st-sub-shadow: 0 1px 3px rgba(0,0,0,0.9);
    --st-sub-bottom: 14px;
}
#subov { direction: rtl; }
"""
    css.write_text(s, encoding="utf-8")
    print("   ✓ stadium-settings.css: subtitle vars added")

# ═══ 2) stadium-settings.js: sync to sub_prefs + Native Bridge ═══
js = STATIC / "stadium-settings.js"
s = js.read_text(encoding="utf-8")
if "STADIUM-288" not in s:
    # Find the line that sets --st-sub-bg
    anchor = "    root.style.setProperty('--st-sub-bg', s.subBg ? 'rgba(0,0,0,0.75)' : 'transparent');"
    if anchor not in s:
        die("stadium-settings.js anchor not found")
    
    sync_code = anchor + """

    // STADIUM-288: sync to subtitle-manager's localStorage + Native Bridge
    try {
        var sp = JSON.parse(localStorage.getItem('sub_prefs') || '{}');
        sp.size = (s.subSize >= 130) ? 'L' : ((s.subSize >= 90) ? 'M' : 'S');
        if (!sp.enc) sp.enc = 'auto';
        if (sp.autoAr === undefined) sp.autoAr = true;
        localStorage.setItem('sub_prefs', JSON.stringify(sp));
    } catch (e) {}

    // STADIUM-288: sync to Native Player via Bridge
    try {
        if (window.StadiumNative && window.StadiumNative.saveSettings) {
            var native = JSON.parse(localStorage.getItem('stadium_settings_v2') || '{}');
            native.sub = native.sub || {};
            native.sub.size = Math.round((s.subSize / 100) * 20);
            native.sub.bg = s.subBg ? 'box' : 'none';
            native.sub.bgOpacity = 55;
            native.sub.color = '#FFFFFF';
            native.sub.opacity = 100;
            native.sub.edge = 'outline';
            native.sub.edgeColor = '#000000';
            native.sub.font = 'sans';
            native.sub.bottom = 8;
            window.StadiumNative.saveSettings(JSON.stringify(native));
        }
    } catch (e) {}"""
    
    s = s.replace(anchor, sync_code, 1)
    js.write_text(s, encoding="utf-8")
    print("   ✓ stadium-settings.js: sync to sub_prefs + Native Bridge")

# ═══ 3) subtitle-manager.js: CSS vars in tick() ═══
sm = STATIC / "subtitle-manager.js"
s = sm.read_text(encoding="utf-8")

if "STADIUM-288" not in s:
    # Update tick() function
    old_tick = """function tick() {
  const h = stage.clientHeight;
  if (h && h !== lastH) { lastH = h; ov.style.fontSize = Math.max(11, Math.round(h * (SIZE_K[prefs.size] || 0.075))) + "px"; }"""
    
    new_tick = """function tick() {
  const h = stage.clientHeight;
  if (h && h !== lastH) {
    lastH = h;
    // STADIUM-288: read CSS vars set by stadium-settings.js
    const rs = getComputedStyle(document.documentElement);
    const scale = parseFloat(rs.getPropertyValue('--st-sub-scale')) || 1.0;
    const baseK = SIZE_K[prefs.size] || 0.075;
    ov.style.fontSize = Math.max(11, Math.round(h * baseK * scale)) + "px";
    const font = rs.getPropertyValue('--st-sub-font').trim();
    if (font) ov.style.fontFamily = font;
  }"""
    
    if old_tick not in s:
        die("subtitle-manager.js tick() anchor not found")
    s = s.replace(old_tick, new_tick, 1)
    print("   ✓ subtitle-manager.js: tick() reads CSS vars")
    
    # Update CSS in css.textContent
    old_css_div = '#subov div{max-width:100%;padding:1px 8px;border-radius:6px;background:rgba(0,0,0,.55);color:#fff;font-weight:700;line-height:1.45;text-shadow:0 1px 3px #000;white-space:pre-wrap;unicode-bidi:plaintext}'
    new_css_div = '#subov div{max-width:100%;padding:2px 10px;border-radius:6px;background:var(--st-sub-bg,rgba(0,0,0,.55));color:#fff;font-family:var(--st-sub-font,"Cairo","Noto Naskh Arabic",system-ui,sans-serif);font-weight:700;line-height:1.5;text-shadow:0 1px 3px #000;white-space:pre-wrap;unicode-bidi:plaintext}'
    
    if old_css_div in s:
        s = s.replace(old_css_div, new_css_div, 1)
        print("   ✓ subtitle-manager.js: #subov div uses CSS vars")
    
    sm.write_text(s, encoding="utf-8")

# ═══ 4) NativePlayerActivity.kt: font mapping ═══
kt = KOT / "NativePlayerActivity.kt"
s = kt.read_text(encoding="utf-8")

if "STADIUM-288" not in s:
    old_font = """        val face = when (s.optString("font", "sans")) {
            "serif" -> Typeface.SERIF; "mono" -> Typeface.MONOSPACE
            "bold" -> Typeface.create("sans-serif-medium", Typeface.BOLD)
            else -> Typeface.SANS_SERIF
        }"""
    
    new_font = """        val face = when (s.optString("font", "sans")) {
            "serif", "naskh" -> Typeface.create("serif", Typeface.NORMAL)
            "mono" -> Typeface.MONOSPACE
            "bold", "cairo" -> Typeface.create("sans-serif-medium", Typeface.BOLD)
            "tajawal", "almarai" -> Typeface.create("sans-serif", Typeface.BOLD)
            else -> Typeface.create("sans-serif", Typeface.NORMAL)
        }"""
    
    if old_font in s:
        s = s.replace(old_font, new_font, 1)
        kt.write_text(s, encoding="utf-8")
        print("   ✓ NativePlayerActivity.kt: font mapping (STADIUM-288)")

# ═══ Regenerate index.html ═══
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py: {r.stderr}")

print("\n✅ patch #288 complete!")
print(f"💾 backups: .bak_{TS}")
print("\n📋 Test (after build):")
print("   1. Settings → Subtitles → change size 70%→130%")
print("   2. Load a movie → subtitle should visibly grow/shrink")
print("   3. Change bg → subtitle background toggles")
print("   4. Settings → Text now synced in ArtPlayer AND Native")
