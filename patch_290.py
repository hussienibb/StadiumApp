#!/usr/bin/env python3
"""Patch #290: Responsive player button layout (portrait/landscape)."""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"
ORIG = STATIC / "index.orig.html"

bak = ORIG.with_suffix(f".html.bak_{TS}")
shutil.copy2(ORIG, bak)
print(f"💾 {bak.name}")

s = ORIG.read_text(encoding="utf-8")

if "STADIUM-290" in s:
    print("⚠️ already applied")
    sys.exit(0)

# Add responsive CSS before </style>
css_anchor = "</style></head><body>"
new_css = """
/* ═══ STADIUM-290: Responsive player top-bar ═══ */
.tb { flex-wrap: nowrap; overflow: hidden; }
.tb .tbb { flex-shrink: 0; }
.tb .tt { min-width: 0; overflow: hidden; text-overflow: ellipsis; }

/* Portrait: hide save button + shrink gaps */
@media (orientation: portrait) and (max-width: 500px) {
    .tb { gap: 4px; padding: 6px; }
    .tb #bSave { display: none !important; }
    .tb .tbb { width: 34px; height: 34px; }
    .tb .tbb .ic { width: 16px; height: 16px; }
    .tb .tt { font-size: 12px; padding: 0 2px; }
}

/* Very narrow (360px and below): hide prev/next too */
@media (orientation: portrait) and (max-width: 380px) {
    .tb #bPrev, .tb #bNext { display: none !important; }
    .tb .tt { font-size: 11px; }
}

/* Landscape: spread + more breathing room */
@media (orientation: landscape) {
    .tb { padding: 8px 14px; gap: 8px; }
    .tb .tbb { width: 40px; height: 40px; }
    .tb .tt { font-size: 14px; padding: 0 8px; }
}
"""
if css_anchor in s:
    s = s.replace(css_anchor, new_css + css_anchor, 1)
    print("   ✓ CSS: responsive player top-bar")

ORIG.write_text(s, encoding="utf-8")

print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    print(f"❌ {r.stderr}")
    sys.exit(1)

print("\n✅ patch #290 complete!")
print(f"💾 backup: {bak.name}")
print("\n📋 Test (after build):")
print("   1. Play video in portrait → top bar not clipped")
print("   2. Rotate to landscape → buttons spread out")
print("   3. On 360px phones → prev/next hidden, only close+title+save hidden too")
