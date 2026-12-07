#!/usr/bin/env python3
"""Patch #281: Activate full theme switching (v2 — corrected)."""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"

FILES = ["stadium-settings.js", "stadium-settings.css", "index.orig.html", "index.html"]
baks = []
for f in FILES:
    p = STATIC / f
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

# === Fix 1: stadium-settings.js — defaults to sport/red ===
js = STATIC / "stadium-settings.js"
s = js.read_text(encoding="utf-8")

s = s.replace(
    "theme: 'midnight',\n    accent: '#2ea043'",
    "theme: 'sport',\n    accent: '#e11d2e'"
)
print("   ✓ defaults → sport/red")

if "{ id: 'sport'" not in s:
    old_first = "  var THEMES = [\n    { id: 'midnight',"
    if old_first in s:
        new_first = "  var THEMES = [\n    { id: 'sport', label: 'رياضي (افتراضي)', desc: 'الثيم الكلاسيكي STADIUM', bg: '#060307', card: '#12070b', accent: '#e11d2e' },\n    { id: 'midnight',"
        s = s.replace(old_first, new_first)
        print("   ✓ 'sport' theme added (default)")

js.write_text(s, encoding="utf-8")

# === Fix 2: stadium-settings.css — add sport + bridge aliases ===
css = STATIC / "stadium-settings.css"
s = css.read_text(encoding="utf-8")

if "STADIUM-281-SPORT" not in s:
    s += """
/* ═══ STADIUM-281: Sport theme (matches index.orig.html) ═══ */
html[data-theme="sport"] {
    --bg: #060307;
    --card: #12070b;
    --card2: #1c0b11;
    --line: #2d1219;
    --text: #f7eeee;
    --muted: #a38a8e;
    --warn: #d97706;
    --bad: #f87171;
}

/* ═══ STADIUM-281: Bridge --r/--ln/--tx ← --accent/--line/--text ═══ */
html[data-theme], html:not([data-theme]) {
    --ln: var(--line, #2d1219);
    --tx: var(--text, #f7eeee);
    --mut: var(--muted, #a38a8e);
    --r: var(--accent, #e11d2e);
    --r2: var(--accent2, #ff4d5e);
    --rd: var(--accent2, #8a0c19);
    --gl: rgba(var(--accent-rgb, 225, 29, 46), 0.08);
    --r-glow: rgba(var(--accent-rgb, 225, 29, 46), 0.53);
    --r-shadow: rgba(var(--accent-rgb, 225, 29, 46), 0.25);
}
"""
    css.write_text(s, encoding="utf-8")
    print("   ✓ stadium-settings.css: sport theme + bridge aliases")

# === ⚠️ DO NOT add stadium-settings.js to index.orig.html — patch_srv.py handles it! ===
print("   ⊘ index.orig.html: unchanged (patch_srv.py manages stadium-settings.js loading)")

# === Regenerate ===
print("\n🔄 Regenerating index.html via patch_srv.py...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py failed: {r.stderr}")

# === Verify ===
s = (STATIC / "index.html").read_text(encoding="utf-8")
assert "stadium-settings.js" in s, "index.html lost stadium-settings.js!"
assert "stadium-settings.css" in s, "index.html missing stadium-settings.css!"
print("   ✓ index.html: both JS + CSS loaded")

print("\n✅ patch #281 complete!")
print(f"💾 backups: .bak_{TS}")
