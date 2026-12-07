#!/usr/bin/env python3
"""Patch #282: Fix Live Capture fingerprint + increase buffer."""
import pathlib, shutil, sys, time, py_compile

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
APP = BASE / "app/src/main/assets/srv/app.py"
bak = APP.with_suffix(f".py.bak_{TS}")
shutil.copy2(APP, bak)
print(f"💾 {bak.name}")

s = APP.read_text(encoding="utf-8")
applied = 0

# Fix 1: _stream_fingerprint — drop unique_id from fingerprint
old_fp = '''def _stream_fingerprint(u: str) -> str:
    try:
        p = up.urlparse(u)
        parts = [x for x in (p.path or "").split("/") if x]
        prefix = "/".join(parts[:3]) if parts else ""
        return f"{p.netloc.lower()}|{prefix}"
    except Exception:
        return u[:60]'''

new_fp = '''def _stream_fingerprint(u: str) -> str:
    """STADIUM-282: Stable fingerprint — host + first 2 path segments only.
    Ignores unique segment IDs (e.g., /v1/segment/<uuid>) that change per segment."""
    try:
        p = up.urlparse(u)
        parts = [x for x in (p.path or "").split("/") if x]
        # Use only first 2 path parts, drop UUIDs/hashes
        prefix = "/".join(parts[:2]) if parts else ""
        return f"{p.netloc.lower()}|{prefix}"
    except Exception:
        return u[:60]'''

if old_fp in s:
    s = s.replace(old_fp, new_fp)
    applied += 1
    print("   ✓ _stream_fingerprint: drop unique_id")

# Fix 2: Increase deque maxlen from 10 to 40
if "_LIVE_CAPTURE_SEGS = deque(maxlen=10)" in s:
    s = s.replace(
        "_LIVE_CAPTURE_SEGS = deque(maxlen=10)",
        "_LIVE_CAPTURE_SEGS = deque(maxlen=40)"
    )
    applied += 1
    print("   ✓ deque maxlen: 10 → 40 (40-160s buffer)")

# Fix 3: Increase TTL from 45 to 180 (matches larger deque)
if "_LIVE_SEGMENT_TTL = 45.0" in s:
    s = s.replace(
        "_LIVE_SEGMENT_TTL = 45.0",
        "_LIVE_SEGMENT_TTL = 180.0"
    )
    applied += 1
    print("   ✓ TTL: 45s → 180s")

# Fix 4: handle_hls — HTML defense for media extensions
old_hls = '''    async with resp:
        head = await resp.content.read(2048)
        text = ""
        if head.lstrip(b"\\xef\\xbb\\xbf \\r\\n").startswith(b"#EXTM3U"):'''

new_hls = '''    async with resp:
        head = await resp.content.read(2048)
        text = ""
        # STADIUM-282: Block HTML responses for media extensions
        _u_lower = url.lower()
        _is_media_ext = any(x in _u_lower for x in (".ts", ".m4s", ".mp4", ".flv"))
        _is_playlist = head.lstrip(b"\\xef\\xbb\\xbf\\r\\n ").startswith(b"#EXTM3U")
        _ct = (resp.headers.get("Content-Type") or "").lower()
        if _is_media_ext and not _is_playlist and ("html" in _ct or _ct.startswith("text/")):
            diag_bus.log("hls_html_block", url=url, ct=_ct[:32], status=resp.status)
            return web.Response(status=502, text="upstream returned HTML for media segment", headers=CORS)
        if head.lstrip(b"\\xef\\xbb\\xbf \\r\\n").startswith(b"#EXTM3U"):'''

if old_hls in s:
    s = s.replace(old_hls, new_hls)
    applied += 1
    print("   ✓ handle_hls: HTML defense added")

if applied == 0:
    print("❌ no anchors found — aborting")
    sys.exit(1)

APP.write_text(s, encoding="utf-8")

# Verify syntax
try:
    py_compile.compile(str(APP), doraise=True)
    print("\n✅ patch #282 complete — syntax OK")
    print(f"💾 backup: {bak.name}")
except py_compile.PyCompileError as e:
    shutil.copy2(bak, APP)
    print(f"❌ syntax error: {e}")
    print("   ↩ rollback")
    sys.exit(1)
