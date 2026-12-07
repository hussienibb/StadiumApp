#!/usr/bin/env python3
"""Patch #285: Call playwright_intercept from scan() as fallback."""
import pathlib, shutil, sys, time, py_compile

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
EXT = BASE / "app/src/main/assets/srv/extractor.py"
bak = EXT.with_suffix(f".py.bak_{TS}")
shutil.copy2(EXT, bak)
print(f"💾 {bak.name}")

s = EXT.read_text(encoding="utf-8")

# Modify scan() to call playwright_intercept when no results found
old_scan_end = '''    probe_all(sess, found, ua)

    print("===JSON_START===")
    print(json.dumps(list(found.values()), ensure_ascii=False, default=str))
    print("===JSON_END===")

    return {"found": list(found.values()), "notes": notes, "pages": pages, "ended": ended}'''

new_scan_end = '''    probe_all(sess, found, ua)

    # STADIUM-285: If BFS found nothing useful, try Playwright fallback
    has_usable = any(v.get("verified") is not False for v in found.values())
    if not has_usable and playwright_available():
        info("BFS found nothing — trying Playwright fallback")
        try:
            pw_results, pw_err = playwright_intercept(page, ua, wait=15)
            if pw_results:
                for r in pw_results:
                    if r["url"] not in found:
                        found[r["url"]] = r
                info(f"Playwright added {len(pw_results)} streams")
            if pw_err:
                notes.append(f"Playwright: {pw_err}")
        except Exception as e:
            notes.append(f"Playwright failed: {type(e).__name__}: {str(e)[:100]}")

    print("===JSON_START===")
    print(json.dumps(list(found.values()), ensure_ascii=False, default=str))
    print("===JSON_END===")

    return {"found": list(found.values()), "notes": notes, "pages": pages, "ended": ended}'''

if old_scan_end in s:
    s = s.replace(old_scan_end, new_scan_end)
    print("   ✓ scan(): Playwright fallback added")
else:
    print("❌ scan end anchor not found")
    sys.exit(1)

EXT.write_text(s, encoding="utf-8")

try:
    py_compile.compile(str(EXT), doraise=True)
    print("\n✅ patch #285 complete")
    print(f"💾 backup: {bak.name}")
    print("\n⚠️ Note:")
    print("   - Requires CHROMIUM_BIN in env to work")
    print("   - On Android/Chaquopy: chromium NOT bundled — will skip silently")
    print("   - On Termux with chromium installed: will work")
except py_compile.PyCompileError as e:
    shutil.copy2(bak, EXT)
    print(f"❌ syntax error: {e}")
    sys.exit(1)
