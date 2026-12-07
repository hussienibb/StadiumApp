#!/usr/bin/env python3
"""Patch #280: Fix CSS validity + ArtPlayer theme in player-pro.js."""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"

FILES = ["index.orig.html", "index.html", "player-pro.js", "audio-guard.js", "subtitle-manager.js"]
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
    print("   ↩ rollback complete")
    sys.exit(1)

def edit(path, replacements):
    if not path.exists():
        die(f"missing: {path}")
    s = path.read_text(encoding="utf-8")
    applied = 0
    for old, new, label in replacements:
        if old in s:
            s = s.replace(old, new)
            applied += 1
            print(f"   ✓ {path.name}: {label}")
    path.write_text(s, encoding="utf-8")
    return applied

# === Fix 1: index.orig.html ===
orig = STATIC / "index.orig.html"
edit(orig, [
    (
        "--r:var(--r);--r2:var(--r2);--rd:var(--rd);--ok:",
        "--r:#e11d2e;--r2:#ff4d5e;--rd:#8a0c19;--r-glow:rgba(225,29,46,.53);--r-shadow:rgba(225,29,46,.25);--ok:",
        "fix :root circular + add glow vars"
    ),
    ("box-shadow:0 0 40px var(--r)88", "box-shadow:0 0 40px var(--r-glow)", "fix .ph .pi shadow"),
    ("box-shadow:0 4px 14px var(--r)55", "box-shadow:0 4px 14px var(--r-shadow)", "fix .seg button shadow"),
    ("box-shadow:0 6px 18px var(--r)40", "box-shadow:0 6px 18px var(--r-shadow)", "fix .btn shadow"),
])

# === Fix 2: player-pro.js ===
edit(STATIC / "player-pro.js", [
    ('theme: "#e11d2e"', 'theme: "var(--r)"', "ArtPlayer theme → var(--r)"),
    ("background:rgba(225,29,46,.92)", "background:rgba(var(--accent-rgb, 225, 29, 46), .92)", "#lv LIVE badge"),
    ("color:#ff4d5e", "color:var(--r2)", "#swipe-ov color"),
])

# === Fix 3: audio-guard.js ===
edit(STATIC / "audio-guard.js", [
    ('"background:linear-gradient(135deg,#e11d2e,#8a0c19)"',
     '"background:linear-gradient(135deg,var(--r,#e11d2e),var(--rd,#8a0c19))"',
     "manual button gradient"),
    ('"box-shadow:0 4px 20px rgba(225,29,46,.5)"',
     '"box-shadow:0 4px 20px var(--r-glow, rgba(225,29,46,.5))"',
     "manual button shadow"),
])

# === Fix 4: subtitle-manager.js ===
edit(STATIC / "subtitle-manager.js", [
    ("#subm .b.on{background:linear-gradient(135deg,#e11d2e,#8a0c19);border-color:transparent}",
     "#subm .b.on{background:linear-gradient(135deg,var(--r,#e11d2e),var(--rd,#8a0c19));border-color:transparent}",
     "subtitle button gradient"),
])

# === Verify ===
print("\n🔍 Verification:")
s = orig.read_text(encoding="utf-8")
assert "--r:var(--r)" not in s, "--r still circular"
assert "var(--r)88" not in s and "var(--r)40" not in s and "var(--r)55" not in s, "broken vars remain"
print("   ✓ index.orig.html clean")

s = (STATIC / "player-pro.js").read_text(encoding="utf-8")
assert 'theme: "#e11d2e"' not in s, "player-pro still hardcoded"
print("   ✓ player-pro.js clean")

# === Regenerate index.html ===
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py failed: {r.stderr}")
print(f"   {r.stdout.strip()[:200]}")

# === Final verify ===
s = (STATIC / "index.html").read_text(encoding="utf-8")
assert "--r:var(--r)" not in s, "index.html still has circular --r"
print("\n✅ patch #280 complete!")
print(f"💾 backups: .bak_{TS}")
print("\n📋 Test:")
print("   1. Build & install APK")
print("   2. All shadow/warm colors should render correctly (no invisible elements)")
print("   3. ArtPlayer controls should follow --r variable (red still default)")
