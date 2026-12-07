#!/usr/bin/env python3
"""Patch #284: Wire FallbackResolver (DoH) into TCPConnector."""
import pathlib, shutil, sys, time, py_compile

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
APP = BASE / "app/src/main/assets/srv/app.py"
bak = APP.with_suffix(f".py.bak_{TS}")
shutil.copy2(APP, bak)
print(f"💾 {bak.name}")

s = APP.read_text(encoding="utf-8")

# Add import
if "from stream_core import FallbackResolver" not in s:
    # Find import block
    anchor = "from subtitle_auto import close_shared_session as close_subtitle_session, subtitle_auto_handler"
    if anchor in s:
        s = s.replace(
            anchor,
            anchor + "\nfrom stream_core import FallbackResolver  # STADIUM-284: DoH resolver"
        )
        print("   ✓ import FallbackResolver")
    else:
        print("❌ import anchor not found")
        sys.exit(1)

# Modify on_start to use FallbackResolver
old_start = '''async def on_start(app):
    jar = aiohttp.CookieJar(unsafe=True)
    app["s"] = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=30),
        connector=aiohttp.TCPConnector(limit=10, ssl=False, force_close=True),
        cookie_jar=jar,
    )
    app["s_live"] = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=30),
        connector=aiohttp.TCPConnector(limit=10, ssl=False, force_close=False),
        cookie_jar=jar,
    )
    global _RTSP_SEM
    _RTSP_SEM = asyncio.Semaphore(2)
    log.info("الخادم يعمل على http://127.0.0.1:8000")'''

new_start = '''async def on_start(app):
    jar = aiohttp.CookieJar(unsafe=True)
    # STADIUM-284: DoH fallback resolver for blocked domains (siiir.online etc.)
    resolver = FallbackResolver()
    app["_doh_resolver"] = resolver
    app["s"] = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=30),
        connector=aiohttp.TCPConnector(limit=10, ssl=False, force_close=True, resolver=resolver),
        cookie_jar=jar,
    )
    app["s_live"] = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=30),
        connector=aiohttp.TCPConnector(limit=10, ssl=False, force_close=False, resolver=resolver),
        cookie_jar=jar,
    )
    global _RTSP_SEM
    _RTSP_SEM = asyncio.Semaphore(2)
    log.info("الخادم يعمل على http://127.0.0.1:8000 (DoH enabled)")'''

if old_start in s:
    s = s.replace(old_start, new_start)
    print("   ✓ on_start: FallbackResolver wired")
else:
    print("❌ on_start anchor not found — aborting")
    sys.exit(1)

# Cleanup resolver on_stop
old_stop = '''async def on_stop(app):
    for key in ("s", "s_live"):'''
new_stop = '''async def on_stop(app):
    # STADIUM-284: close DoH resolver
    resolver = app.get("_doh_resolver")
    if resolver is not None:
        try:
            await resolver.close()
        except Exception:
            pass
    for key in ("s", "s_live"):'''

if old_stop in s:
    s = s.replace(old_stop, new_stop)
    print("   ✓ on_stop: resolver cleanup")

APP.write_text(s, encoding="utf-8")

try:
    py_compile.compile(str(APP), doraise=True)
    print("\n✅ patch #284 complete")
    print(f"💾 backup: {bak.name}")
    print("\n📋 Effect:")
    print("   - siiir.online (blocked from Yemen ISP) now resolvable via DoH")
    print("   - Fallback to 1.1.1.1 and 8.8.8.8 DNS-over-HTTPS")
    print("   - No VPN needed for siiir extraction")
except py_compile.PyCompileError as e:
    shutil.copy2(bak, APP)
    print(f"❌ syntax error: {e}")
    sys.exit(1)
