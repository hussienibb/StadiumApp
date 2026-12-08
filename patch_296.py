#!/usr/bin/env python3
"""Patch #296: bump versionCode + cache-bust extractor.js."""
import pathlib, shutil, sys, time, subprocess, re

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"
GRADLE = BASE / "app/build.gradle.kts"
ORIG = STATIC / "index.orig.html"

baks = []
def backup(p):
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

# ═══ 1. Bump version ═══
backup(GRADLE)
s = GRADLE.read_text(encoding="utf-8")

vc_match = re.search(r'versionCode\s*=\s*(\d+)', s)
vn_match = re.search(r'versionName\s*=\s*"([^"]+)"', s)

if not vc_match:
    die("versionCode not found")

old_vc = int(vc_match.group(1))
new_vc = old_vc + 1
s = s.replace(f"versionCode = {old_vc}", f"versionCode = {new_vc}", 1)
print(f"   ✓ versionCode: {old_vc} → {new_vc}")

if vn_match:
    old_vn = vn_match.group(1)
    parts = old_vn.split(".")
    if len(parts) >= 2:
        try:
            parts[-1] = str(int(parts[-1]) + 1)
            new_vn = ".".join(parts)
        except ValueError:
            new_vn = old_vn + ".1"
    else:
        new_vn = old_vn + ".1"
    s = s.replace(f'versionName = "{old_vn}"', f'versionName = "{new_vn}"', 1)
    print(f"   ✓ versionName: {old_vn} → {new_vn}")

GRADLE.write_text(s, encoding="utf-8")

# ═══ 2. Cache-bust extractor.js ═══
backup(ORIG)
s = ORIG.read_text(encoding="utf-8")

for js in ["extractor.js", "player-pro.js", "stadium-settings.js", "subtitle-manager.js", "audio-guard.js"]:
    m = re.search(rf'{js}\?v=(\d+)', s)
    if m:
        old_v = int(m.group(1))
        new_v = old_v + 1
        s = s.replace(f"{js}?v={old_v}", f"{js}?v={new_v}")
        print(f"   ✓ {js}?v: {old_v} → {new_v}")
    else:
        # No version tag — add one
        if js == "extractor.js":
            s = s.replace(f'<script src="/static/{js}"></script>', f'<script src="/static/{js}?v=12"></script>', 1)
            print(f"   ✓ {js}?v=12 added (was missing)")

ORIG.write_text(s, encoding="utf-8")

# ═══ 3. Regenerate index.html ═══
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py: {r.stderr[:200]}")

# ═══ 4. Verify ═══
print("\n═══ Verification ═══")
s = GRADLE.read_text(encoding="utf-8")
vc = re.search(r'versionCode\s*=\s*(\d+)', s)
vn = re.search(r'versionName\s*=\s*"([^"]+)"', s)
print(f"   versionCode: {vc.group(1)}")
print(f"   versionName: {vn.group(1)}")

s = (STATIC / "index.html").read_text(encoding="utf-8")
m = re.search(r'extractor\.js\?v=(\d+)', s)
print(f"   extractor.js version in html: {m.group(1) if m else 'NOT FOUND'}")

# Check extractor.js still has the buttons
s = (STATIC / "extractor.js").read_text(encoding="utf-8")
print(f"   exGoSmart (patch 292): {'✓' if 'exGoSmart' in s else '❌'}")
print(f"   exImport (patch 294): {'✓' if 'exImport' in s else '❌'}")

print("\n✅ Patch #296 complete!")
print(f"💾 backups: .bak_{TS}")
