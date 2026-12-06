import asyncio
import json
import logging
import time
import urllib.parse as up
from collections import OrderedDict

import aiohttp
from aiohttp import web

log = logging.getLogger("xtream")
DEFAULT_UA = "VLC/3.0.20 LibVLC/3.0.20"
TTL, LIMIT = 300, 30000
CACHE = OrderedDict()
CACHE_MAX = 30

KINDS = {
    "live":   ("get_live_categories",   "get_live_streams"),
    "vod":    ("get_vod_categories",    "get_vod_streams"),
    "series": ("get_series_categories", "get_series"),
}

class XtErr(Exception):
    def __init__(self, msg, status=502):
        super().__init__(msg)
        self.status = status

def norm_base(raw):
    raw = (raw or "").strip()
    if not raw: raise XtErr("أدخل عنوان البوابة (Portal URL)", 400)
    if "://" not in raw: raw = "http://" + raw
    p = up.urlparse(raw)
    if p.scheme not in ("http", "https") or not p.netloc: raise XtErr("عنوان البوابة غير صالح", 400)
    path = p.path.rstrip("/")
    for suf in ("/player_api.php", "/get.php", "/panel_api.php", "/c"):
        if path.endswith(suf): path = path[: -len(suf)]
    return f"{p.scheme}://{p.netloc}{path}"

def creds(q):
    base = norm_base(q.get("portal"))
    u, p = q.get("user", "").strip(), q.get("pass", "")
    if not u or not p: raise XtErr("أدخل اسم المستخدم وكلمة المرور", 400)
    return base, u, p, (q.get("ua") or DEFAULT_UA)

async def api(request, action=None, ttl=0, **extra):
    base, u, p, ua = creds(request.query)
    params = {"username": u, "password": p}
    if action: params["action"] = action
    params.update({k: str(v) for k, v in extra.items()})
    key = (base, tuple(sorted(params.items())))
    now = time.time()
    hit = CACHE.get(key)
    if ttl and hit and now - hit[0] < ttl: return hit[1]

    headers = {"User-Agent": ua, "Accept": "*/*", "Origin": base, "Referer": base + "/", "Connection": "keep-alive"}

    # 🛑 لقاح #18: انتظار 1.5s لتحرير اتصال Xtream واحد
    if hasattr(api, "_last_call"):
        elapsed = time.time() - api._last_call
        if elapsed < 1.5:
            await asyncio.sleep(1.5 - elapsed)
    api._last_call = time.time()

    text, status = None, 0
    try:
        async with request.app["s"].get(f"{base}/player_api.php", params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=90, connect=15)) as r:
            status = r.status
            text = await r.text(errors="ignore")
    except asyncio.TimeoutError: raise XtErr("انتهت مهلة المزود")
    except aiohttp.ClientError as e: raise XtErr(f"تعذر الاتصال بالمزود: {e}")

    if status != 200:
        msg = f"المزود رفض الطلب (HTTP {status})"
        if status in (401, 403, 884): msg += " — تأكد من البيانات"
        raise XtErr(msg)

    try:
        data = json.loads(text.lstrip("\ufeff"))
    except (ValueError, TypeError):
        raise XtErr(f"رد المزود ليس JSON (HTTP {status})")

    if ttl:
        CACHE[key] = (now, data)
        CACHE.move_to_end(key)
        while len(CACHE) > CACHE_MAX:
            CACHE.popitem(last=False)
    return data

def safe(fn):
    async def wrapper(request):
        try:
            res = await fn(request)
            if isinstance(res, web.Response): return res
            return web.json_response(res)
        except XtErr as e:
            return web.json_response({"error": str(e)}, status=e.status)
        except Exception as e:
            log.exception("xtream error")
            return web.json_response({"error": f"خطأ داخلي: {e}"}, status=500)
    return wrapper

def kind(q):
    t = q.get("type", "live")
    if t not in KINDS: raise XtErr("نوع غير معروف", 400)
    return t

async def cat_map(request, t):
    cats = await api(request, KINDS[t][0], ttl=TTL)
    if not isinstance(cats, list): return {}
    return {str(c.get("category_id")): str(c.get("category_name", "")) for c in cats if isinstance(c, dict)}

@safe
async def login(request):
    d = await api(request)
    ui = d.get("user_info") if isinstance(d, dict) else None
    if not isinstance(ui, dict) or str(ui.get("auth")) != "1": raise XtErr("فشل الدخول", 401)
    return {"status": ui.get("status"), "exp_date": ui.get("exp_date"), "max_connections": ui.get("max_connections"), "active_cons": ui.get("active_cons"), "formats": ui.get("allowed_output_formats") or []}

@safe
async def categories(request):
    t = kind(request.query)
    m = await cat_map(request, t)
    return {"categories": [{"id": k, "name": v} for k, v in m.items()]}

@safe
async def streams(request):
    q = request.query
    t, cat = kind(q), q.get("cat", "").strip()
    base, u, p, ua = creds(q)
    fmt = "ts" if q.get("fmt") == "ts" else "m3u8"
    data = await api(request, KINDS[t][1], ttl=TTL, **({"category_id": cat} if cat else {}))
    names = await cat_map(request, t)
    if not isinstance(data, list): data = []
    qu, qp = up.quote(u, safe=""), up.quote(p, safe="")
    out = []
    for it in data[:LIMIT]:
        if not isinstance(it, dict): continue
        item = {"name": str(it.get("name") or "بدون اسم"), "group": names.get(str(it.get("category_id") or ""), ""), "ua": ua, "ref": base}
        if t == "series":
            if it.get("series_id") is None: continue
            item["logo"] = it.get("cover") or ""
            item["series_id"] = it["series_id"]
        else:
            sid = it.get("stream_id")
            if sid is None: continue
            item["logo"] = it.get("stream_icon") or ""
            item["stream_id"] = sid
            if t == "live": item["url"] = f"{base}/live/{qu}/{qp}/{sid}.{fmt}"
            else:
                ext = it.get("container_extension") or "mp4"
                item["url"] = f"{base}/movie/{qu}/{qp}/{sid}.{ext}"
        out.append(item)
    return {"channels": out, "total": len(data), "truncated": len(data) > LIMIT}

@safe
async def series_info(request):
    q = request.query
    sid = q.get("series_id", "").strip()
    if not sid: raise XtErr("series_id مفقود", 400)
    base, u, p, ua = creds(q)
    d = await api(request, "get_series_info", ttl=TTL, series_id=sid)
    if not isinstance(d, dict): raise XtErr("لا توجد معلومات")
    cover = (d.get("info") or {}).get("cover") or ""
    eps = d.get("episodes") or {}
    if isinstance(eps, list): eps = {str(i + 1): v for i, v in enumerate(eps)}
    qu, qp = up.quote(u, safe=""), up.quote(p, safe="")
    out = []
    for season in sorted(eps, key=lambda s: int(s) if str(s).isdigit() else 0):
        for e in eps[season] or []:
            if not isinstance(e, dict) or e.get("id") is None: continue
            ext = e.get("container_extension") or "mp4"
            title = e.get("title") or ""
            out.append({"name": f"S{season}E{e.get('episode_num', '')} · {title}".strip(" ·"), "group": f"الموسم {season}", "logo": (e.get("info") or {}).get("movie_image") or cover, "url": f"{base}/series/{qu}/{qp}/{e['id']}.{ext}", "ua": ua, "ref": base})
    return {"channels": out}

@safe
async def vod_info(request):
    q = request.query
    vod_id = q.get("vod_id", "").strip()
    if not vod_id: raise XtErr("vod_id مفقود", 400)
    d = await api(request, "get_vod_info", ttl=TTL, vod_id=vod_id)
    if not isinstance(d, dict): return {"info": {}, "movie_data": {}}
    info = d.get("info") if isinstance(d.get("info"), dict) else {}
    movie_data = d.get("movie_data") if isinstance(d.get("movie_data"), dict) else {}
    return {"info": info, "movie_data": movie_data}

def register(app):
    r = app.router
    r.add_get("/api/xtream/login", login)
    r.add_get("/api/xtream/categories", categories)
    r.add_get("/api/xtream/streams", streams)
    r.add_get("/api/xtream/series", series_info)
    r.add_get("/api/xtream/vod_info", vod_info)

# --- SURGICAL_GUARD_XTREAM ---
from urllib.parse import urlparse as _urlparse

def _normalize_xtream_host(raw_url: str) -> str:
    s = (raw_url or '').strip()
    if not s:
        return ''
    if not s.startswith(('http://', 'https://')):
        s = 'http://' + s
    p = _urlparse(s)
    if not p.netloc:
        return ''
    return f'{p.scheme}://{p.netloc}'.rstrip('/')
