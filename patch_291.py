#!/usr/bin/env python3
"""Patch #291: Cleanup — remove last sirtv.top occurrence."""
import pathlib, shutil, sys, time, py_compile

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
SRV = BASE / "app/src/main/assets/srv"

# Find remaining occurrences
found = []
for p in SRV.rglob("*"):
    if not p.is_file(): continue
    if ".bak" in p.name: continue
    try:
        s = p.read_text(encoding="utf-8")
        if "sirtv.top" in s:
            found.append(p)
    except Exception:
        pass

if not found:
    print("✅ no sirtv.top occurrences remain")
    sys.exit(0)

for p in found:
    b = p.with_suffix(p.suffix + f".bak_{TS}")
    shutil.copy2(p, b)
    s = p.read_text(encoding="utf-8")
    n = s.count("sirtv.top")
    s = s.replace("sirtv.top", "siiir.online")
    p.write_text(s, encoding="utf-8")
    print(f"   ✓ {p.relative_to(SRV)}: {n} replacements")
    print(f"💾 {b.name}")
    if p.suffix == ".py":
        py_compile.compile(str(p), doraise=True)

print("\n✅ patch #291 complete")
