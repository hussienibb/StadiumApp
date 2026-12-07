#!/usr/bin/env python3
"""Patch #288 v2: Subtitle unification WITHOUT touching stadium-settings.js.
Robust approach: subtitle-manager reads CSS vars + has fallback to localStorage.
"""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"
KOT = BASE / "app/src/main/java/com/stadium/app"

FILES = [
    STATIC / "stadium-settings.css",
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

# ═══ 1) stadium-settings.css: add subtitle vars (append only) ═══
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
}
#subov { direction: rtl; }
"""
    css.write_text(s, encoding="utf-8")
    print("   ✓ stadium-settings.css: subtitle vars added")

# ═══ 2) subtitle-manager.js: read CSS vars + fallback to localStorage ═══
sm = STATIC / "subtitle-manager.js"
s = sm.read_text(encoding="utf-8")

if "STADIUM-288" in s:
    print("   ⊘ subtitle-manager.js: already patched")
else:
    # ── 2a) Update tick() to read CSS vars ──
    old_tick = """function tick() {
  const h = stage.clientHeight;
  if (h && h !== lastH) { lastH = h; ov.style.fontSize = Math.max(11, Math.round(h * (SIZE_K[prefs.size] || 0.075))) + "px"; }"""
    
    new_tick = """function tick() {
  const h = stage.clientHeight;
  if (h && h !== lastH) {
    lastH = h;
    /* STADIUM-288: read CSS vars set by stadium-settings or fallback sync */
    const rs = getComputedStyle(document.documentElement);
    const scale = parseFloat(rs.getPropertyValue('--st-sub-scale')) || 1.0;
    const baseK = SIZE_K[prefs.size] || 0.075;
    ov.style.fontSize = Math.max(11, Math.round(h * baseK * scale)) + "px";
    const font = rs.getPropertyValue('--st-sub-font').trim();
    if (font) ov.style.fontFamily = font;
  }"""
    
    if old_tick not in s:
        die("tick() anchor not found in subtitle-manager.js")
    s = s.replace(old_tick, new_tick, 1)
    print("   ✓ subtitle-manager.js: tick() reads CSS vars")
    
    # ── 2b) Update #subov div CSS ──
    old_div = '#subov div{max-width:100%;padding:1px 8px;border-radius:6px;background:rgba(0,0,0,.55);color:#fff;font-weight:700;line-height:1.45;text-shadow:0 1px 3px #000;white-space:pre-wrap;unicode-bidi:plaintext}'
    new_div = '#subov div{max-width:100%;padding:2px 10px;border-radius:6px;background:var(--st-sub-bg,rgba(0,0,0,.55));color:#fff;font-family:var(--st-sub-font,"Cairo","Noto Naskh Arabic",system-ui,sans-serif);font-weight:700;line-height:1.5;text-shadow:0 1px 3px #000;white-space:pre-wrap;unicode-bidi:plaintext}'
    if old_div in s:
        s = s.replace(old_div, new_div, 1)
        print("   ✓ subtitle-manager.js: #subov div uses CSS vars")
    
    # ── 2c) Add fallback sync from localStorage (independent of stadium-settings.js) ──
    # Find a safe injection point - right after the state/prefs declarations
    fallback_anchor = 'const startTimer = () => { if (!timer) timer = setInterval(tick, 150); };'
    
    fallback_sync = '''const startTimer = () => { if (!timer) timer = setInterval(tick, 150); };

/* STADIUM-288: independent sync from localStorage.stadium_settings_v2 */
(function syncSubtitleVars() {
  try {
    const raw = localStorage.getItem('stadium_settings_v2');
    if (!raw) return;
    const settings = JSON.parse(raw);
    const subSize = Number(settings.subSize) || 100;
    const subBg = settings.subBg !== false;
    const root = document.documentElement;
    root.style.setProperty('--st-sub-scale', (subSize / 100).toFixed(2));
    root.style.setProperty('--st-sub-bg', subBg ? 'rgba(0,0,0,0.75)' : 'transparent');
  } catch (e) {}
  lastH = 0; /* force re-measure */
})();
window.addEventListener('stadium:settings-changed', () => {
  try {
    const raw = localStorage.getItem('stadium_settings_v2');
    if (!raw) return;
    const settings = JSON.parse(raw);
    const subSize = Number(settings.subSize) || 100;
    const subBg = settings.subBg !== false;
    const root = document.documentElement;
    root.style.setProperty('--st-sub-scale', (subSize / 100).toFixed(2));
    root.style.setProperty('--st-sub-bg', subBg ? 'rgba(0,0,0,0.75)' : 'transparent');
    lastH = 0;
  } catch (e) {}
});
setInterval(() => {
  try {
    const raw = localStorage.getItem('stadium_settings_v2');
    if (!raw) return;
    const settings = JSON.parse(raw);
    const subSize = Number(settings.subSize) || 100;
    const subBg = settings.subBg !== false;
    const root = document.documentElement;
    const curScale = parseFloat(root.style.getPropertyValue('--st-sub-scale')) || 1.0;
    const newScale = (subSize / 100);
    if (Math.abs(curScale - newScale) > 0.001) {
      root.style.setProperty('--st-sub-scale', newScale.toFixed(2));
      root.style.setProperty('--st-sub-bg', subBg ? 'rgba(0,0,0,0.75)' : 'transparent');
      lastH = 0;
    }
  } catch (e) {}
}, 2000);'''
    
    if fallback_anchor in s:
        s = s.replace(fallback_anchor, fallback_sync, 1)
        print("   ✓ subtitle-manager.js: fallback localStorage sync added")
    else:
        print("   ⚠️ subtitle-manager.js: startTimer anchor not found (fallback skipped)")
    
    sm.write_text(s, encoding="utf-8")

# ═══ 3) NativePlayerActivity.kt: font mapping ═══
kt = KOT / "NativePlayerActivity.kt"
s = kt.read_text(encoding="utf-8")

if "STADIUM-288" in s:
    print("   ⊘ NativePlayerActivity.kt: already patched")
else:
    old_font = """        val face = when (s.optString("font", "sans")) {
            "serif" -> Typeface.SERIF; "mono" -> Typeface.MONOSPACE
            "bold" -> Typeface.create("sans-serif-medium", Typeface.BOLD)
            else -> Typeface.SANS_SERIF
        }"""
    
    new_font = """        // STADIUM-288: expanded font mapping
        val face = when (s.optString("font", "sans")) {
            "serif", "naskh" -> Typeface.create("serif", Typeface.NORMAL)
            "mono" -> Typeface.MONOSPACE
            "bold", "cairo" -> Typeface.create("sans-serif-medium", Typeface.BOLD)
            "tajawal", "almarai" -> Typeface.create("sans-serif", Typeface.BOLD)
            else -> Typeface.create("sans-serif", Typeface.NORMAL)
        }"""
    
    if old_font not in s:
        die("font anchor not found in NativePlayerActivity.kt")
    s = s.replace(old_font, new_font, 1)
    kt.write_text(s, encoding="utf-8")
    print("   ✓ NativePlayerActivity.kt: font mapping")

# ═══ Regenerate ═══
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py: {r.stderr}")

# ═══ Final verify ═══
print("\n═══ Final Check ═══")
s = (STATIC / "stadium-settings.css").read_text(encoding="utf-8")
print(f"CSS STADIUM-288:  {('STADIUM-288' in s)}")
s = (STATIC / "subtitle-manager.js").read_text(encoding="utf-8")
print(f"SM STADIUM-288:   {('STADIUM-288' in s)}")
s = (KOT / "NativePlayerActivity.kt").read_text(encoding="utf-8")
print(f"KT STADIUM-288:   {('STADIUM-288' in s)}")

print("\n✅ patch #288 v2 complete!")
print(f"💾 backups: .bak_{TS}")
