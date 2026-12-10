"""STADIUM-309: Smart VOD Engine to handle max_connections=1."""
import asyncio
from aiohttp import web

ACTIVE_STREAMS = {}
LOCK = asyncio.Lock()

def is_vod(url):
    return any(url.lower().split('?')[0].endswith(x) for x in ('.mp4', '.mkv', '.ts', '.avi', '.webm', '.flv'))

def is_xtream_vod(url):
    return any(x in url for x in ('/movie/', '/series/', 'player_api.php'))

async def handoff(url):
    async with LOCK:
        if url in ACTIVE_STREAMS:
            old_resp = ACTIVE_STREAMS[url]
            try:
                old_resp.close()
            except:
                pass
            del ACTIVE_STREAMS[url]
            await asyncio.sleep(0.4) # Give Xtream CDN time to free the connection slot

def prep_headers(out, resp, url):
    for k in ("Content-Type", "Content-Range", "Accept-Ranges", "Content-Length"):
        if k in resp.headers:
            out.headers[k] = resp.headers[k]
    if "Accept-Ranges" not in out.headers:
        out.headers["Accept-Ranges"] = "bytes"
    out.headers["Cache-Control"] = "no-store"

async def serve(request, out, resp, head, url, pp, reopen_func):
    async with LOCK:
        ACTIVE_STREAMS[url] = resp
        
    try:
        if not out.prepared:
            await out.prepare(request)
        if head:
            await out.write(head)
        async for chunk in resp.content.iter_chunked(65536):
            if request.transport is None or request.transport.is_closing():
                break
            await out.write(chunk)
        if request.transport is not None and not request.transport.is_closing():
            await out.write_eof()
    except Exception:
        pass
    finally:
        resp.release()
        async with LOCK:
            if ACTIVE_STREAMS.get(url) == resp:
                del ACTIVE_STREAMS[url]
    return out

def register(app):
    async def h_stats(request):
        async with LOCK:
            return web.json_response({"active": list(ACTIVE_STREAMS.keys())})
    app.router.add_get("/api/vod/stats", h_stats)
