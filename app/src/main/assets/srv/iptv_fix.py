import re, logging, urllib.parse as up
import aiohttp
from aiohttp import web

log = logging.getLogger("iptv")
UA = "VLC/3.0.20 LibVLC/3.0.20"

def parse_m3u(content):
    channels, info, opts = [], {}, {}
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            lg = re.search(r'tvg-logo="([^"]*)"', line)
            gr = re.search(r'group-title="([^"]*)"', line)
            name = line.split(",")[-1].strip() if "," in line else ""
            info = {"name": name or "قناة", "logo": lg.group(1) if lg else "",
                    "group": gr.group(1) if gr else ""}
            opts = {}
        elif line.upper().startswith("#EXTVLCOPT:"):
            k, _, v = line[11:].partition("=")
            k = k.strip().lower()
            if k == "http-user-agent": opts["ua"] = v.strip()
            elif k in ("http-referrer", "http-referer"): opts["ref"] = v.strip()
        elif line.startswith("#"):
            continue
        elif line.startswith(("http://", "https://", "rtsp://", "rtmp://", "ws://", "wss://")):
            url = line
            if "|" in url:                      # نمط Kodi: url|User-Agent=..&Referer=..
                url, _, extra = url.partition("|")
                for kv in extra.split("&"):
                    k, _, v = kv.partition("=")
                    k = k.strip().lower()
                    if k == "user-agent": opts["ua"] = up.unquote(v)
                    elif k in ("referer", "referrer"): opts["ref"] = up.unquote(v)
            ch = info or {"name": url, "logo": "", "group": ""}
            ch.update(url=url, **opts)
            channels.append(ch)
            info, opts = {}, {}
    return channels

async def fetch_with_fallback(url, session):
    try:
        async with session.get(url, headers={"User-Agent": UA},
                               timeout=aiohttp.ClientTimeout(total=25)) as r:
            if r.status == 200:
                return await r.text(errors="ignore")
            log.warning(f"[IPTV] direct status {r.status}")
    except Exception as e:
        log.warning(f"[IPTV] direct failed: {e}")
    try:
        p = f"https://api.allorigins.win/raw?url={up.quote(url)}"
        async with session.get(p, timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 200:
                return await r.text(errors="ignore")
    except Exception as e:
        log.error(f"[IPTV] fallback failed: {e}")
    raise Exception("فشل جلب القائمة.")

async def handle_playlist(request):
    url = request.query.get("url", "").strip()
    if not url.startswith("http"):
        return web.json_response({"error": "الرجاء إدخال رابط كامل"}, status=400)
    try:
        session = request.app["s"]          # لا نغلقها أبداً
        return web.json_response({"channels": parse_m3u(await fetch_with_fallback(url, session))})
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)

# --- SURGICAL_GUARD_IPTV_FIX ---
def _decode_m3u_bytes(data: bytes) -> str:
    if not data:
        return ''
    for enc in ('utf-8-sig', 'utf-8', 'cp1256', 'latin-1'):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode('utf-8', errors='replace')
