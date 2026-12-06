"""واجهات إضافية خاصة بتطبيق الأندرويد: مفتاح OpenSubtitles، مصادر الترجمة المخصصة، فحص الصحة."""
import json, logging, time, urllib.parse as up
import aiohttp
from aiohttp import web

import subtitle_auto as sa

log = logging.getLogger("android-api")
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124 Mobile Safari/537.36"
MAX_BYTES = 3 * 1024 * 1024


def _looks_like_subs(t: str) -> bool:
    h = t.lstrip("\ufeff \r\n\t")[:2000]
    return "-->" in h or h.startswith("WEBVTT") or "[Script Info]" in h


async def h_health(_):
    return web.json_response({"ok": True, "ts": time.time()})


async def h_key_get(_):
    return web.json_response({"has_key": bool(sa._load_api_key())})


async def h_key_set(request):
    try:
        key = str((await request.json()).get("key", "")).strip()
    except Exception:
        return web.json_response({"ok": False, "error": "INVALID_JSON"}, status=400)
    sf = sa.SECRET_FILE
    sf.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
    except Exception:
        pass
    data["opensubtitles_api_key"] = key
    sf.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return web.json_response({"ok": True, "has_key": bool(key)})


async def h_custom_subs(request):
    """يجرّب مصادر الترجمة المخصصة بالترتيب. القالب: {q} الاستعلام، {lang} اللغة."""
    try:
        p = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "INVALID_JSON"}, status=400)
    q = str(p.get("query", "")).strip()
    lang = str(p.get("language", "ar")).strip() or "ar"
    srcs = [s for s in (p.get("sources") or []) if isinstance(s, dict) and s.get("url")][:8]
    if not q or not srcs:
        return web.json_response({"ok": False, "error": "MISSING_QUERY_OR_SOURCES"}, status=400)
    tried = []
    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as s:
        for src in srcs:
            url = str(src["url"]).replace("{q}", up.quote(q)).replace("{lang}", up.quote(lang))
            if not url.startswith(("http://", "https://")):
                tried.append({"name": src.get("name", ""), "error": "bad-url"}); continue
            try:
                async with s.get(url, allow_redirects=True) as r:
                    if r.status != 200:
                        tried.append({"name": src.get("name", ""), "error": f"HTTP {r.status}"}); continue
                    raw = await r.content.read(MAX_BYTES)
                text = sa._decode_subtitle_bytes(raw, url.split("?")[0].rsplit("/", 1)[-1] or "sub.srt")
                if isinstance(text, tuple):
                    text = text[0]
                if text and _looks_like_subs(text):
                    return web.json_response({"ok": True, "source": src.get("name", url), "text": text, "tried": tried})
                tried.append({"name": src.get("name", ""), "error": "not-subtitle"})
            except Exception as e:
                tried.append({"name": src.get("name", ""), "error": type(e).__name__})
    return web.json_response({"ok": False, "error": "NO_RESULT", "tried": tried}, status=404)


def register(app):
    app.router.add_get("/api/health", h_health)
    app.router.add_get("/api/settings/os-key", h_key_get)
    app.router.add_post("/api/settings/os-key", h_key_set)
    app.router.add_post("/api/subtitle/custom", h_custom_subs)
