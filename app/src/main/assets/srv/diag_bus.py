"""لقاح #273 — Observability-first.
حافلة تشخيص خفيفة: قراءة/تسجيل فقط، لا تغيّر أي سلوك للبث.
- DIAG: deque(maxlen=500) في الذاكرة (لا قرص، لا تكلفة تُذكر).
- أي حقل اسمه url أو ينتهي بـ _url يُنقَّى تلقائياً (host + أول مقطع فقط)
  لأن Xtream يضع user/pass داخل المسار.
- المسارات: GET /api/diag/snapshot ، POST /api/diag/event ، POST /api/diag/clear
- لا CORS عمداً: same-origin فقط (WebView داخل التطبيق).
"""
import json
import time
import urllib.parse as up
from collections import deque

from aiohttp import web

DIAG = deque(maxlen=500)
_T0 = time.time()
_COUNTS = {}
_MAX_STR = 200
_MAX_EVENT_BYTES = 4096
_MAX_JS_KEYS = 12
_SAME_ORIGIN = ("http://127.0.0.1:8000", "http://localhost:8000")
_NO_STORE = {"Cache-Control": "no-store"}


def scrub_url(u):
    """host/أول-مقطع .امتداد — بلا استعلام ولا بقية المسار."""
    try:
        p = up.urlparse(str(u))
        segs = [x for x in (p.path or "").split("/") if x]
        first = segs[0] if segs else ""
        if len(first) > 24:
            first = first[:6] + "…"
        ext = ""
        if segs and "." in segs[-1]:
            ext = "." + segs[-1].rsplit(".", 1)[-1][:5]
        out = f"{p.netloc}/{first}" if p.netloc else str(u)[:40]
        return (out + (" " + ext if ext else ""))[:_MAX_STR]
    except Exception:
        return "?"


def _clean(k, v):
    if k == "url" or k.endswith("_url"):
        return scrub_url(v)
    if v is None or isinstance(v, (bool, int, float)):
        return v
    return str(v)[:_MAX_STR]


def log(kind, **kw):
    """يسجّل حدثاً. لا يرفع استثناءً أبداً."""
    try:
        k = str(kind)[:40]
        rec = {"t": round(time.time(), 3), "k": k}
        for key, val in kw.items():
            rec[str(key)[:30]] = _clean(str(key), val)
        DIAG.append(rec)
        _COUNTS[k] = _COUNTS.get(k, 0) + 1
    except Exception:
        pass


def snapshot(limit=100, kind="", extra=None):
    try:
        limit = max(1, min(int(limit), 500))
    except Exception:
        limit = 100
    evs = [e for e in DIAG if (not kind or e.get("k") == kind)]
    out = {
        "ok": True,
        "now": round(time.time(), 3),
        "uptime_s": int(time.time() - _T0),
        "buffered": len(DIAG),
        "counts": dict(_COUNTS),
        "events": evs[-limit:],
    }
    if extra:
        try:
            out["extra"] = extra()
        except Exception as e:
            out["extra"] = {"error": type(e).__name__}
    return out


def _same_origin_ok(request):
    o = request.headers.get("Origin", "")
    return (not o) or (o in _SAME_ORIGIN)


async def h_snapshot(request):
    q = request.query
    data = snapshot(q.get("limit", "100"), q.get("kind", ""), request.app.get("diag_extra"))
    return web.json_response(data, headers=_NO_STORE)


async def h_event(request):
    if not _same_origin_ok(request):
        return web.json_response({"ok": False, "error": "origin"}, status=403, headers=_NO_STORE)
    try:
        raw = await request.content.read(_MAX_EVENT_BYTES + 1)
        if len(raw) > _MAX_EVENT_BYTES:
            return web.json_response({"ok": False, "error": "too_big"}, status=413, headers=_NO_STORE)
        d = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return web.json_response({"ok": False, "error": "invalid_json"}, status=400, headers=_NO_STORE)
    if not isinstance(d, dict):
        return web.json_response({"ok": False, "error": "invalid_payload"}, status=400, headers=_NO_STORE)
    kind = "js." + str(d.pop("kind", "event"))[:30]
    fields = {}
    for i, (k, v) in enumerate(d.items()):
        if i >= _MAX_JS_KEYS:
            break
        fields[str(k)[:30]] = v
    log(kind, **fields)
    return web.json_response({"ok": True}, headers=_NO_STORE)


async def h_clear(request):
    if not _same_origin_ok(request):
        return web.json_response({"ok": False, "error": "origin"}, status=403, headers=_NO_STORE)
    DIAG.clear()
    _COUNTS.clear()
    return web.json_response({"ok": True}, headers=_NO_STORE)


def register(app, extra=None):
    app["diag_extra"] = extra
    app.router.add_get("/api/diag/snapshot", h_snapshot)
    app.router.add_post("/api/diag/event", h_event)
    app.router.add_post("/api/diag/clear", h_clear)
