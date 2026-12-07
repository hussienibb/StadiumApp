#!/usr/bin/env python3
"""Patch #283: Replace stale sirtv.top → siiir.online in all files."""
import pathlib, shutil, sys, time, py_compile

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
SRV = BASE / "app/src/main/assets/srv"

# Files that may contain the stale domain
TARGETS = [
    SRV / "app.py",
    SRV / "stream_core.py",
    SRV / "static/index.orig.html",
    SRV / "static/index.html",
]

OLD = "912acsss8af382.sirtv.top"
NEW = "912acsss8af382.siiir.online"

baks = []
total = 0
for p in TARGETS:
    if not p.exists():
        continue
    s = p.read_text(encoding="utf-8")
    if OLD not in s:
        print(f"   ⊘ {p.name}: no matches")
        continue
    b = p.with_suffix(p.suffix + f".bak_{TS}")
    shutil.copy2(p, b)
    baks.append((p, b))
    n = s.count(OLD)
    s = s.replace(OLD, NEW)
    p.write_text(s, encoding="utf-8")
    total += n
    print(f"   ✓ {p.name}: {n} replacements")
    print(f"💾 {b.name}")

if total == 0:
    print("⚠️ no occurrences found — patch may already be applied")
    sys.exit(0)

# Verify syntax of .py files
for p in TARGETS:
    if p.suffix == ".py" and p.exists():
        try:
            py_compile.compile(str(p), doraise=True)
        except py_compile.PyCompileError as e:
            for orig, bak in baks:
                shutil.copy2(bak, orig)
            print(f"❌ syntax error in {p.name}: {e}")
            print("   ↩ rollback")
            sys.exit(1)

print(f"\n✅ patch #283 complete — {total} replacements")
print(f"💾 backups: .bak_{TS}")
print("\n📋 Next: verify no more stale domains:")
print(f"   grep -rn 'sirtv\\.top' app/src/main/assets/srv/ | wc -l")
print(f"   # should be 0")
