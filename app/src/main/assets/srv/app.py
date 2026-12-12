import asyncio
import json
import logging
import os
import re
import shutil
import signal
import ssl
import subprocess
import sys
import time
import urllib.parse as up
from pathlib import Path

import aiohttp
import inproc  # STADIUM-INPROC
from aiohttp import WSMsgType, web

from android_api import register as register_android_api
import diag_bus  # --- DIAG_BUS_273 ---
import vod_engine  # STADIUM-309
from extractor import register as register_extractor
from extractor import safe_url as _safe_url_sync  # STADIUM-300
from iptv_fix import fetch_with_fallback, handle_playlist, parse_m3u
from koora_clean import clean_koora_manifest, describe_playlist, seg_kind
from remux import register as register_remux
from subtitle_auto import close_shared_session as close_subtitle_session, subtitle_auto_handler
from stream_core import FallbackResolver  # STADIUM-284: DoH resolver
from xtream import register as register_xtream

_RESET = getattr(aiohttp, "ClientConnectionResetError", ConnectionResetError)
DISCONNECT = (ConnectionError, _RESET)
NOISE = (
    "Connection lost",
    "Cannot write to closing transport",
    "socket.send() raised exception",
    "Connection reset by peer",
    "Broken pipe",
)


def client_gone(request):
    t = request.transport
    return t is None or t.is_closing()


class QuietDisconnects(logging.Filter):
    def filter(self, record):
        ei = record.exc_info
        exc = ei[1] if ei else None
        while exc is not None:
            if isinstance(exc, DISCONNECT):
                return False
            exc = exc.__cause__ or exc.__context__
        msg = record.getMessage()
        return not any(n in msg for n in NOISE)


_qf = QuietDisconnects()
for name in ("aiohttp.server", "aiohttp.web", "aiohttp.internal", "asyncio"):
    logging.getLogger(name).addFilter(_qf)


def _loop_exc(loop, ctx):
    exc = ctx.get("exception")
    if isinstance(exc, DISCONNECT) or any(n in str(ctx.get("message", "")) for n in NOISE):
        return
    loop.default_exception_handler(ctx)


async def _on_startup(app):
    asyncio.get_running_loop().set_exception_handler(_loop_exc)
    for h in logging.getLogger().handlers:
        h.addFilter(_qf)


logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("termux-server")
BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"

UA = "VLC/3.0.20 LibVLC/3.0.20"
URI_RE = re.compile(r'URI="([^"]+)"')
CORS = {"Access-Control-Allow-Origin": "http://127.0.0.1:8000", "Access-Control-Expose-Headers": "*"}
PASS = ("Content-Type", "Content-Range", "Accept-Ranges")

EXTRACTOR_SCRIPT = str(BASE_DIR / "extractor.py") if (BASE_DIR / "extractor.py").exists() else os.path.expanduser("~/extractor.py")
_deep_busy = False
_RTSP_SEM = None


@web.middleware
async def guard_mw(request, handler):
    try:
        resp = await handler(request)
    except DISCONNECT:
        if client_gone(request):
            return web.Response(status=499)
        raise
    p = request.path
    if not resp.prepared and (p == "/" or p.endswith((".html", ".js", ".css"))):
        resp.headers["Cache-Control"] = "no-store"
    return resp


GZIP_MIME = {"text/html", "application/json", "text/plain", "application/xml", "text/xml", "application/javascript", "text/javascript", "text/css"}


@web.middleware
async def compress_mw(request, handler):
    resp = await handler(request)
    if getattr(resp, "body", None) is not None and resp.content_type in GZIP_MIME and len(resp.body) > 512:
        resp.enable_compression()
    return resp


async def pipe_upstream(request, out, resp, head=b""):
    try:
        if not out.prepared:
            await out.prepare(request)
        if head:
            await out.write(head)
        async for chunk in resp.content.iter_chunked(65536):
            if client_gone(request):
                break
            await out.write(chunk)
        if not client_gone(request):
            await out.write_eof()
    except (DISCONNECT + (aiohttp.ClientError, asyncio.TimeoutError)):
        pass
    finally:
        resp.release()
    return out


async def handle_index(request):
    p = STATIC_DIR / "index.html"
    if not p.exists():
        raise web.HTTPNotFound(text="index.html غير موجود")
    return web.FileResponse(p)


def prox(base, ref, ua, u):
    if u.startswith("data:"):
        return u
    q = {"u": up.urljoin(base, u)}
    if ref:
        q["ref"] = ref
    if ua != UA:
        q["ua"] = ua
    return "/hls?" + up.urlencode(q)


def rewrite(text, base, ref, ua):
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            out.append(line)
        elif s.startswith("#"):
            if 'URI="' in s:
                s = URI_RE.sub(lambda m: f'URI="{prox(base, ref, ua, m.group(1))}"', s)
            out.append(s)
        else:
            out.append(prox(base, ref, ua, s))
    return "\n".join(out) + "\n"


# لقاح #252: كاش UA للنطاق (تجنّب retry متكرر)
_DOMAIN_UA_CACHE = {}
_DOMAIN_UA_TTL = 600

def _cached_ua(url, fallback):
    host = up.urlparse(url).netloc.lower()
    if not host:
        return fallback
    entry = _DOMAIN_UA_CACHE.get(host)
    if entry and (time.time() - entry[0]) < _DOMAIN_UA_TTL:
        return entry[1]
    return fallback

def _save_ua(url, ua):
    host = up.urlparse(url).netloc.lower()
    if host and ua:
        # STADIUM-301: prune cache
        if len(_DOMAIN_UA_CACHE) > 200:
            for _k in list(_DOMAIN_UA_CACHE.keys())[:100]:
                _DOMAIN_UA_CACHE.pop(_k, None)
        _DOMAIN_UA_CACHE[host] = (time.time(), ua)

_HLS_SSL_CTX = ssl.create_default_context()
_HLS_SSL_CTX.check_hostname = False
_HLS_SSL_CTX.verify_mode = ssl.CERT_NONE
try:
    _HLS_SSL_CTX.set_alpn_protocols(["http/1.1"])
except NotImplementedError:
    pass


# --- STADIUM-295 helpers ---
_KA_HOSTS = ("ttvnw.net", "livekooravip.com", "siiir.online", "live--koora.com") + tuple(
    x.strip().lower() for x in os.environ.get("STADIUM_KA_HOSTS", "").split(",") if x.strip()
)
_PL_LOG_T = {}
_EXTINF_RE = re.compile(r"#EXTINF:([0-9.]+)")
_TD_RE = re.compile(r"#EXT-X-TARGETDURATION:(\d+)")


def _is_ka_host(url):
    try:
        host = up.urlparse(url).netloc.lower()
    except Exception:
        return False
    return any(k in host for k in _KA_HOSTS)


def _live_playlist_fix(text, url):
    """قياس نافذة القائمة الحيّة + خفض TARGETDURATION المبالغ فيه."""
    try:
        if "#EXT-X-ENDLIST" in text or "#EXTINF" not in text:
            return text
        durs = [float(x) for x in _EXTINF_RE.findall(text)]
        if not durs:
            return text
        mx, win = max(durs), sum(durs)
        m = _TD_RE.search(text)
        td = int(m.group(1)) if m else 0
        host = up.urlparse(url).netloc.lower()
        now = time.time()
        if now - _PL_LOG_T.get(host, 0) > 15:
            _PL_LOG_T[host] = now
            diag_bus.log("hls_pl", url=url, n=len(durs), win_s=round(win, 1), td=td, max_seg_s=round(mx, 2))
        want = max(1, int(mx + 0.999))
        if m and td >= 2 * want and os.environ.get("STADIUM_NO_TDFIX") != "1":
            text = _TD_RE.sub("#EXT-X-TARGETDURATION:%d" % want, text, count=1)
    except Exception:
        pass
    return text


async def handle_hls(request):
    q = request.query
    url = q.get("u", "")
    if not url.startswith(("http://", "https://")):
        return web.Response(status=400, text="bad url", headers=CORS)
    if url.startswith(("http://127.0.0.1:8000/", "http://localhost:8000/")):
        pass  # STADIUM-300: allow self-reference for Live Capture
    else:
        try:
            _ok300 = await asyncio.get_running_loop().run_in_executor(None, _safe_url_sync, url)
        except Exception:
            _ok300 = False
        if not _ok300:
            diag_bus.log("hls_blocked", url=url, reason="ssrf")
            return web.Response(status=403, text="blocked url", headers=CORS)

    ua = q.get("ua", "VLC/3.0.20 LibVLC/3.0.20")
    if not ua:
        ua = "VLC/3.0.20 LibVLC/3.0.20"
    # لقاح #252b: استخدام UA المخزّن للنطاق إن وُجد
    ua = _cached_ua(url, ua)
    ref = q.get("ref", "")

    if "jackofclubs.vip" in url or "frontcdn.me" in url:
        ua = "VLC/3.0.20"
        h = {"User-Agent": ua, "Accept": "*/*", "Connection": "keep-alive"}
    else:
        h = {
            "User-Agent": ("VLC/3.0.20" if "/live/" in url and "VLC" in ua else ua),
            "Accept": "*/*",
            "Connection": "keep-alive" if ("/live/" in url or _is_ka_host(url) or vod_engine.is_vod(url)) else "close",
        }

    if ref:
        p_url = up.urlparse(ref)
        h["Referer"] = ref
        h["Origin"] = f"{p_url.scheme}://{p_url.netloc}"
    elif "site2026.top" in url:
        p_url = up.urlparse(url)
        h["Origin"] = f"{p_url.scheme}://{p_url.netloc}"
        h["Referer"] = f"{p_url.scheme}://{p_url.netloc}/"

    # STADIUM-295: CDN سيري بلا Referer → 403
    if not ref and "livekooravip.com" in url:
        h.setdefault("Referer", "https://912acsss8af382.siiir.online/")
        h.setdefault("Origin", "https://912acsss8af382.siiir.online")

    if "live--koora.com" in url:
        match_id = ""
        if ref:
            m = re.search(r"match=(\d+)", ref)
            if m:
                match_id = m.group(1)
        h["Origin"] = "https://912acsss8af382.siiir.online"
        if match_id:
            h["Referer"] = f"https://912acsss8af382.siiir.online/playerv5.php?match={match_id}"
        else:
            h["Referer"] = "https://n2.sirftv.com/"

    # STADIUM-304: siiir CDN expects player Origin/Referer, not match-page
    if "livekooravip.com" in url or "siiir.online" in url:
        _m304 = re.search(r"(?:match|m)=(\d+)", ref or "")
        _s304 = os.environ.get("STADIUM_SIIIR_ORIGIN", "https://912acsss8af382.siiir.online")
        h["Origin"] = _s304
        h["Referer"] = _s304 + "/playerv5.php" + (("?match=" + _m304.group(1)) if _m304 else "")
    if vod_engine.is_vod(url):
        h["Accept-Encoding"] = "identity"  # STADIUM-309: ملفات الأفلام بلا ضغط
    if "Range" in request.headers:
        h["Range"] = request.headers["Range"]

    if "/live/" in url:
        await vod_engine.release_all()  # STADIUM-314

    # STADIUM-310: VOD Pipe — وصلة واحدة + قراءة مسبقة للأفلام
    if vod_engine.is_movie_file(url):
        try:
            _pipe = await vod_engine.handle(request, url, h, request.app["s_live"], _HLS_SSL_CTX, q.get("pp", "stable"), CORS)
        except DISCONNECT:
            raise
        except Exception as _e310:
            diag_bus.log("vod_pipe_err", url=url, err=type(_e310).__name__)
            _pipe = None
        if _pipe is not None:
            return _pipe
    session = request.app["s_live"] if ("/live/" in url or _is_ka_host(url) or vod_engine.is_vod(url)) else request.app["s"]
    if vod_engine.is_xtream_vod(url):
        await vod_engine.handoff(url)  # STADIUM-309: Xtream max_conn=1 — أغلق البث القديم لنفس الملف فوراً
    hls_ctx = _HLS_SSL_CTX
    _t0 = time.time()  # STADIUM-315
    try:
        try:
            resp = await session.get(url, headers=h, ssl=hls_ctx)
        except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError):
            if not (_is_ka_host(url) or vod_engine.is_vod(url)):
                raise
            resp = await session.get(url, headers=h, ssl=hls_ctx)

        is_xtream = "/movie/" in url or "/series/" in url or "player_api.php" in url
        if resp.status in (401, 403, 404) and not is_xtream:
            # لقاح #252c: Chrome/137 (يطابق ما يرسله المتصفح)
            h["User-Agent"] = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36"
            if _is_ka_host(url) and ref and "siiir.online" in h.get("Origin",""):
                _pr = up.urlparse(ref)
                h["Origin"] = f"{_pr.scheme}://{_pr.netloc}"
                h["Referer"] = ref
            resp.release()
            resp = await session.get(url, headers=h, ssl=hls_ctx)
            # حفظ UA الناجح للنطاق
            if resp.status == 200:
                _save_ua(url, h["User-Agent"])

    except Exception as e:
        diag_bus.log("hls_err", url=url, err=type(e).__name__, has_ref=bool(ref))
        return web.Response(status=502, text=f"upstream: {e}", headers=CORS)

    _ttfb = time.time() - _t0
    if resp.status >= 400 or ".m3u8" in url:
        diag_bus.log("hls", status=resp.status, url=url, has_ref=bool(ref), ref_url=ref,
                     ua=h.get("User-Agent", "")[:24], m3u8=(".m3u8" in url))
    async with resp:
        head = await resp.content.read(2048)
        text = ""
        # STADIUM-282: Block HTML responses for media extensions
        _u_lower = url.lower()
        _is_media_ext = any(x in _u_lower for x in (".ts", ".m4s", ".mp4", ".flv"))
        _is_playlist = head.lstrip(b"\xef\xbb\xbf\r\n ").startswith(b"#EXTM3U")
        _ct = (resp.headers.get("Content-Type") or "").lower()
        if _is_media_ext and not _is_playlist and ("html" in _ct or _ct.startswith("text/")):
            diag_bus.log("hls_html_block", url=url, ct=_ct[:32], status=resp.status)
            return web.Response(status=502, text="upstream returned HTML for media segment", headers=CORS)
        if head.lstrip(b"\xef\xbb\xbf \r\n").startswith(b"#EXTM3U"):
            body = head + await resp.content.read()
            text = body.decode("utf-8", "ignore")

            if "tiktok" in text.lower() or "koora" in str(resp.url).lower():
                if os.environ.get("KOORA_NOCLEAN") != "1":
                    text = clean_koora_manifest(text, str(resp.url).split("?")[0], str(resp.url))

            text = _live_playlist_fix(text, url)
            return web.Response(
                text=rewrite(text, str(resp.url), ref, ua),
                content_type="application/vnd.apple.mpegurl",
                headers={**CORS, "Cache-Control": "no-store"},
            )

        out = web.StreamResponse(status=resp.status, headers=CORS)
        for k in PASS:
            if k in resp.headers:
                out.headers[k] = resp.headers[k]
        if "Content-Length" in resp.headers:
            out.headers["Content-Length"] = resp.headers["Content-Length"]

        if vod_engine.is_vod(url) and resp.status in (200, 206):  # STADIUM-309
            async def _vod_reopen(rng):
                _hh = dict(h)
                _hh["Range"] = rng
                return await session.get(url, headers=_hh, ssl=hls_ctx)
            vod_engine.prep_headers(out, resp, url)
            _r = await vod_engine.serve(request, out, resp, head, url, q.get("pp", "stable"), _vod_reopen)
        else:
            _r = await pipe_upstream(request, out, resp, head)
        diag_bus.log("hls_seg", url=url, status=resp.status, ttfb=round(_ttfb, 2), secs=round(time.time() - _t0, 2),
                     kb=(resp.content_length or 0) // 1024, ka=(session is request.app["s_live"]))
        return _r


async def handle_rtsp_proxy(request):
    rtsp_url = request.query.get("url", "").strip()
    quality = request.query.get("q", "original")
    if not rtsp_url or not rtsp_url.startswith("rtsp://"):
        raise web.HTTPBadRequest(text="رابط غير صالح")
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        raise web.HTTPInternalServerError(text="FFmpeg غير مثبت")
    if _RTSP_SEM is None:
        return web.json_response({"error": "الخادم لم يُهيأ بعد"}, status=503)
    try:
        await _RTSP_SEM.acquire()
    except Exception:
        return web.json_response({"error": "الخدمة مشغولة، حاول بعد لحظات"}, status=429)

    cmd = [
        ffmpeg_path,
        "-rtsp_transport",
        "tcp",
        "-i",
        rtsp_url,
        "-fflags",
        "nobuffer",
        "-flags",
        "low_delay",
        "-loglevel",
        "error",
    ]
    if quality == "original":
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-c:a", "aac"]
    else:
        scale = "720" if quality == "720p" else "480" if quality == "480p" else "360"
        cmd += ["-vf", f"scale=-2:{scale},setsar=1", "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-c:a", "aac"]
    cmd += ["-f", "flv", "pipe:1"]

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )

        async def read_stderr():
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                print(f"[FFmpeg] {line.decode(errors='ignore').strip()}", flush=True)

        asyncio.create_task(read_stderr())
        response = web.StreamResponse(
            status=200, headers={"Content-Type": "video/x-flv", "Access-Control-Allow-Origin": "*"}
        )
        try:
            await response.prepare(request)
            while True:
                data = await proc.stdout.read(4096)
                if not data:
                    break
                await response.write(data)
        except (DISCONNECT + (aiohttp.ClientError,)):
            pass
        finally:
            try:
                proc.terminate()
                await proc.wait()
            except Exception:
                pass
            try:
                _RTSP_SEM.release()
            except Exception:
                pass
        return response
    except Exception as e:
        raise web.HTTPInternalServerError(text=str(e))


async def handle_ws_proxy(request):
    target_url = request.query.get("url", "").strip()
    clean_url = re.sub(r"\s+", "", target_url)
    if not clean_url.startswith(("ws://", "wss://")):
        return web.Response(text="Invalid", status=400)

    ws_server = web.WebSocketResponse(heartbeat=30)
    try:
        await ws_server.prepare(request)
    except Exception:
        return ws_server

    headers = {
        "Origin": "https://912acsss8af382.siiir.online",
        "User-Agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36",
        "Accept-Encoding": "gzip, deflate, br",
        "Accept-Language": "ar-YE,ar;q=0.9,en-US;q=0.8,en;q=0.7",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    connector = aiohttp.TCPConnector(ssl=False)
    try:
        async with aiohttp.ClientSession(connector=connector) as session:
            async with session.ws_connect(clean_url, headers=headers, timeout=15, autoping=True) as ws_client:
                async def c2s():
                    async for msg in ws_client:
                        if msg.type == WSMsgType.BINARY:
                            await ws_server.send_bytes(msg.data)
                        elif msg.type == WSMsgType.TEXT:
                            log.info(f"[WS] TEXT: {msg.data[:50]}...")
                        elif msg.type == WSMsgType.ERROR:
                            break

                async def s2c():
                    async for msg in ws_server:
                        if msg.type == WSMsgType.BINARY:
                            await ws_client.send_bytes(msg.data)
                        elif msg.type == WSMsgType.TEXT:
                            await ws_client.send_str(msg.data)
                        elif msg.type == WSMsgType.ERROR:
                            break

                await asyncio.gather(c2s(), s2c())
    except Exception as e:
        log.error(f"[WS] Failed: {e}")
    finally:
        await ws_server.close()
    return ws_server


async def on_start(app):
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
        read_bufsize=2**20,  # STADIUM-309
    )
    global _RTSP_SEM
    _RTSP_SEM = asyncio.Semaphore(2)
    log.info("الخادم يعمل على http://127.0.0.1:8000 (DoH enabled)")


async def on_stop(app):
    # STADIUM-284: close DoH resolver
    resolver = app.get("_doh_resolver")
    if resolver is not None:
        try:
            await resolver.close()
        except Exception:
            pass
    for key in ("s", "s_live"):
        s = app.get(key)
        if s and not s.closed:
            try:
                await s.close()
            except Exception:
                pass
    try:
        await close_subtitle_session()
    except Exception:
        pass
    try:
        subprocess.Popen(
            ["pkill", "-f", "chromium"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log.info("[SHUTDOWN] Killed orphaned Chromium processes")
    except Exception as e:
        log.warning(f"[SHUTDOWN] pkill failed: {e}")


async def handle_browser_play(request):
    url = request.query.get("url", "").strip()
    if not re.match(r"^(https?|wss?)://\S+$", url, re.I):
        return web.json_response({"error": "رابط غير صحيح"}, status=400)
    try:
        return web.json_response({"ok": True, "opened": "client", "url": url})
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


def parse_extractor_output(text, page_url, user_agent):
    results = []
    json_start = text.find("===JSON_START===")
    json_end = text.find("===JSON_END===")

    if json_start != -1 and json_end != -1:
        try:
            raw_json = text[json_start + len("===JSON_START==="):json_end].strip()
            parsed = json.loads(raw_json)
            for item in parsed:
                u = item["url"]
                kind = item.get("kind", "hls")
                final_ref = page_url if item.get("source") == "yt-dlp" else (item.get("ref") or page_url)
                results.append(
                    {
                        "url": u,
                        "kind": kind,
                        "quality": item.get("quality", ""),
                        "source": item.get("source", "smart-scan"),
                        "verified": item.get("verified"),
                        "ref": final_ref,
                        "ua": item.get("ua") or user_agent,
                        "depth": item.get("depth", 0),
                        "found_at": int(time.time()),
                        "expires_in": 60 if kind == "wss" else 300,
                    }
                )
            log.info(f"[EXTRACT] Parsed {len(results)} streams from JSON")
            return results
        except Exception as e:
            log.error(f"[EXTRACT] JSON parse error: {e}")

    urls = re.findall(r"(https?://[^\s\x1b]+|wss://[^\s\x1b]+)", text)
    for u in urls:
        u = u.strip().rstrip(".,;)")
        is_real_koora = "live--koora.com/kooora" in u
        is_fake = "siiir.online" in u or "kcpush" in u or "playerv5" in u
        if (
            not u
            or is_fake
            or ("m3u8" not in u and "flv" not in u and "wss" not in u and "mp4" not in u and not is_real_koora)
        ):
            continue
        if any(x in u for x in ["google", "doubleclick", "facebook", ".js", ".css", ".png", "tiktok"]):
            continue
        kind = "wss" if u.startswith("wss") else ("hls" if ".m3u8" in u else "mp4")
        results.append(
            {
                "url": u,
                "kind": kind,
                "quality": "",
                "source": "smart-scan",
                "verified": None,
                "ref": page_url,
                "ua": user_agent,
                "depth": 0,
                "found_at": int(time.time()),
                "expires_in": 60 if kind == "wss" else 300,
            }
        )
    return results


async def handle_extract_smart(request):
    global _deep_busy
    page = request.query.get("url", "").strip()
    if not re.match(r"^https?://\S+$", page, re.I):
        return web.json_response({"error": "رابط غير صحيح"}, status=400)
    if not os.path.exists(EXTRACTOR_SCRIPT):
        return web.json_response({"error": "سكريبت المستخرج غير موجود"}, status=500)

    if _deep_busy:
        return web.json_response({"error": "فحص آخر قيد التنفيذ، انتظر لحظات"}, status=429)

    _deep_busy = True
    try:
        log_dir = os.path.expanduser("~/football-stream/data/logs")
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, "smart.log")

        t0 = time.time()
        text = ""
        with open(log_path, "w", encoding="utf-8") as lf:
            lf.write(f"--- START SMART SCAN ---\nURL: {page}\n")
            try:
                proc = await inproc.create_extractor_proc(
                    sys.executable,
                    EXTRACTOR_SCRIPT,
                    "--no-launch",
                    "--skip-selenium",
                    "--verbose",
                    "--no-root-fix",
                    page,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    start_new_session=True,
                    env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
                )
                try:
                    out, _ = await asyncio.wait_for(proc.communicate(), timeout=160)
                    text = out.decode("utf-8", "ignore")
                    lf.write(text)
                    print("\n=== EXTRACTOR OUTPUT ===")
                    print(text[-3000:])
                    print("========================\n", flush=True)
                except asyncio.TimeoutError:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except Exception:
                        proc.kill()
                    try:
                        out, _ = await asyncio.wait_for(proc.communicate(), 5)
                    except Exception:
                        out = b""
                    _pr = inproc.partial_payload(out, page, request.headers.get("User-Agent", ""), t0, parse_extractor_output)
                    if _pr: return web.json_response(_pr)
                    return web.json_response({"error": "انتهت المهلة (160 ثانية)"}, status=504)
            except Exception as e:
                return web.json_response({"error": str(e)}, status=500)

        ua_header = request.headers.get("User-Agent", "")
        results = parse_extractor_output(text, page, ua_header)

        uniq = {}
        for r in results:
            uniq.setdefault(r["url"], r)
        return web.json_response(
            {
                "page": page,
                "results": list(uniq.values())[:15],
                "notes": list(getattr(proc, "notes", []) or []) + ([proc.error] if getattr(proc, "error", "") and not uniq else []),
                "took": round(time.time() - t0, 1),
            }
        )
    finally:
        _deep_busy = False


async def handle_extract_deep(request):
    global _deep_busy
    if _deep_busy:
        return web.json_response({"error": "فحص عميق آخر قيد التنفيذ"}, status=429)
    _deep_busy = True
    try:
        return await _handle_extract_deep(request)
    finally:
        _deep_busy = False


async def _handle_extract_deep(request):
    page = request.query.get("url", "").strip()
    if not re.match(r"^https?://\S+$", page, re.I):
        return web.json_response({"error": "رابط غير صحيح"}, status=400)
    if not os.path.exists(EXTRACTOR_SCRIPT):
        return web.json_response({"error": "سكريبت المستخرج غير موجود"}, status=500)

    t0 = time.time()
    log_dir = os.path.expanduser("~/football-stream/data/logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "deep.log")

    text = ""
    with open(log_path, "w", encoding="utf-8") as lf:
        lf.write(f"--- START DEEP SCAN ---\nURL: {page}\n")
        try:
            proc = await inproc.create_extractor_proc(
                    sys.executable,
                    EXTRACTOR_SCRIPT,
                "--no-launch",
                "--skip-selenium",
                "--verbose",
                "--no-root-fix",
                page,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
                env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
            )
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=75)
                text = out.decode("utf-8", "ignore")
                lf.write("\n--- OUTPUT ---\n" + text)
            except asyncio.TimeoutError:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    proc.kill()
                try:
                    out, _ = await asyncio.wait_for(proc.communicate(), 5)
                except asyncio.TimeoutError:
                    out = b""
                _pr = inproc.partial_payload(out, page, request.headers.get("User-Agent", ""), t0, parse_extractor_output)
                if _pr: return web.json_response(_pr)
                return web.json_response({"error": "انتهت المهلة"}, status=504)
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)

    ua_header = request.headers.get("User-Agent", "")
    results = parse_extractor_output(text, page, ua_header)

    uniq = {}
    for r in results:
        uniq.setdefault(r["url"], r)
    return web.json_response(
        {
            "page": page,
            "results": list(uniq.values())[:15],
            "notes": list(getattr(proc, "notes", []) or []) + ([proc.error] if getattr(proc, "error", "") and not uniq else []),
            "took": round(time.time() - t0, 1),
        }
    )



# --- LIVE_CAPTURE_BRIDGE_START ---
from collections import deque

_LIVE_CAPTURE_LOCK = asyncio.Lock()
_LIVE_CAPTURE_SEGS = deque(maxlen=40)
_LIVE_CAPTURE_META = {
    "origin": "",
    "referer": "",
    "ua": "",
    "stream_key": "",
    "updated_at": 0.0,
    "media_seq": 0,
}
_LIVE_SEGMENT_TTL = 180.0
_LIVE_PLAYLIST_TTL = 600.0


def _stream_fingerprint(u: str) -> str:
    """STADIUM-282: Stable fingerprint — host + first 2 path segments only.
    Ignores unique segment IDs (e.g., /v1/segment/<uuid>) that change per segment."""
    try:
        p = up.urlparse(u)
        parts = [x for x in (p.path or "").split("/") if x]
        # Use only first 2 path parts, drop UUIDs/hashes
        prefix = "/".join(parts[:2]) if parts else ""
        return f"{p.netloc.lower()}|{prefix}"
    except Exception:
        return u[:60]


def _purge_expired_segments(now: float):
    while _LIVE_CAPTURE_SEGS and (now - _LIVE_CAPTURE_SEGS[0]["ts"]) > _LIVE_SEGMENT_TTL:
        _LIVE_CAPTURE_SEGS.popleft()


def _build_dynamic_m3u8(request) -> str:
    now = time.time()
    _purge_expired_segments(now)
    segs = list(_LIVE_CAPTURE_SEGS)
    if not segs:
        return "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:0\n"

    ref = _LIVE_CAPTURE_META.get("referer") or _LIVE_CAPTURE_META.get("origin") or ""
    ua = _LIVE_CAPTURE_META.get("ua") or ""
    base_seq = max(0, int(_LIVE_CAPTURE_META.get("media_seq", 0)) - len(segs))
    max_dur = max(4, int(round(max(float(x.get("dur") or 4.0) for x in segs))))

    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{max_dur}",
        f"#EXT-X-MEDIA-SEQUENCE:{base_seq}",
    ]
    for item in segs:
        dur = float(item.get("dur") or 4.0)
        q = {"u": item["url"]}
        if ref:
            q["ref"] = ref
        if ua:
            q["ua"] = ua
        lines.append(f"#EXTINF:{dur:.3f},")
        lines.append("/hls?" + up.urlencode(q))
    return "\n".join(lines) + "\n"


async def handle_live_capture_options(request):
    req_origin = request.headers.get("Origin", "*")
    return web.Response(
        status=204,
        headers={
            "Access-Control-Allow-Origin": req_origin if req_origin else "*",
            "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Max-Age": "86400",
        },
    )


async def handle_live_capture_push(request):
    req_origin = request.headers.get("Origin", "*")
    hdrs = {
        "Access-Control-Allow-Origin": req_origin if req_origin else "*",
        "Access-Control-Expose-Headers": "*",
    }
    try:
        data = await request.json()
    except Exception:
        diag_bus.log("push_bad", why="invalid_json", origin=req_origin)
        return web.json_response({"ok": False, "error": "invalid_json"}, status=400, headers=hdrs)

    if not isinstance(data, dict):
        return web.json_response({"ok": False, "error": "invalid_payload"}, status=400, headers=hdrs)

    seg_url = str(data.get("url") or "").strip()
    if not seg_url.startswith(("http://", "https://")):
        diag_bus.log("push_bad", why="invalid_url", origin=req_origin, url=seg_url)
        return web.json_response({"ok": False, "error": "invalid_url"}, status=400, headers=hdrs)

    # STADIUM-295: m3u8 المُلتقَط هو مصدر البث الحقيقي — لا يصح اعتباره مقطعاً
    _kind = str(data.get("kind") or "").lower()
    if _kind == "playlist" or re.search(r"\.m3u8(?:[?#]|$)", seg_url, re.I):
        _pn = time.time()
        async with _LIVE_CAPTURE_LOCK:
            _pl = _LIVE_CAPTURE_META.get("playlist") or {}
            if _pl.get("url") != seg_url:
                _LIVE_CAPTURE_SEGS.clear()
                _LIVE_CAPTURE_META["media_seq"] = 0
            _LIVE_CAPTURE_META["playlist"] = {"url": seg_url, "ts": _pn}
            for _src in ("origin", "referer", "ua"):
                _v = str(data.get(_src) or "").strip()
                if _v and (_src == "ua" or _v.startswith(("http://", "https://"))):
                    _LIVE_CAPTURE_META[_src] = _v
            _LIVE_CAPTURE_META["updated_at"] = _pn
        diag_bus.log("push", mode="playlist", url=seg_url, origin=req_origin, has_ref=bool(data.get("referer")))
        return web.json_response(
            {"ok": True, "mode": "playlist", "playlist_url": "/api/live-capture/live.m3u8"},
            headers=hdrs,
        )

    # STADIUM-295: المدة من زمن وصول المقاطع (لا 4s ثابتة) إلا إن أرسل العميل dur_exact
    _t = time.time()
    _last = float(_LIVE_CAPTURE_META.get("last_seg_ts") or 0.0)
    _ema = float(_LIVE_CAPTURE_META.get("dur_ema") or 0.0)
    dur = 0.0
    if data.get("dur_exact"):
        try:
            dur = float(data.get("dur") or 0.0)
        except Exception:
            dur = 0.0
    if not (0.2 <= dur <= 30.0):
        _gap = _t - _last if _last else 0.0
        dur = _gap if 0.4 <= _gap <= 10.0 else (_ema or 2.0)
        if _ema:
            dur = 0.7 * _ema + 0.3 * dur
    dur = round(dur, 3)

    now = time.time()
    fp = _stream_fingerprint(seg_url)
    rotated = False

    async with _LIVE_CAPTURE_LOCK:
        _purge_expired_segments(now)
        prev_fp = _LIVE_CAPTURE_META.get("stream_key") or ""
        if prev_fp and fp and prev_fp != fp:
            _LIVE_CAPTURE_SEGS.clear()
            _LIVE_CAPTURE_META["media_seq"] = 0
            rotated = True

        if any(x["url"] == seg_url for x in _LIVE_CAPTURE_SEGS):
            return web.json_response(
                {
                    "ok": True,
                    "dedup": True,
                    "rotated": rotated,
                    "count": len(_LIVE_CAPTURE_SEGS),
                    "playlist_url": "/api/live-capture/live.m3u8",
                },
                headers=hdrs,
            )

        _LIVE_CAPTURE_SEGS.append({"url": seg_url, "dur": dur, "ts": now})
        _LIVE_CAPTURE_META["stream_key"] = fp
        _LIVE_CAPTURE_META["media_seq"] = int(_LIVE_CAPTURE_META.get("media_seq", 0)) + 1
        _LIVE_CAPTURE_META["updated_at"] = now
        _LIVE_CAPTURE_META["last_seg_ts"] = now
        _LIVE_CAPTURE_META["dur_ema"] = dur

        origin = str(data.get("origin") or "").strip()
        referer = str(data.get("referer") or "").strip()
        ua = str(data.get("ua") or "").strip()
        if origin.startswith(("http://", "https://")):
            _LIVE_CAPTURE_META["origin"] = origin
        if referer.startswith(("http://", "https://")):
            _LIVE_CAPTURE_META["referer"] = referer
        if ua:
            _LIVE_CAPTURE_META["ua"] = ua

        cnt = len(_LIVE_CAPTURE_SEGS)
        diag_bus.log("push", url=seg_url, origin=req_origin, has_ref=bool(referer), rotated=rotated, count=cnt)

    return web.json_response(
        {
            "ok": True,
            "rotated": rotated,
            "count": cnt,
            "playlist_url": "/api/live-capture/live.m3u8",
        },
        headers=hdrs,
    )


async def handle_live_capture_playlist(request):
    # STADIUM-295: إن التُقط m3u8 → مرّره عبر /hls
    _pl = _LIVE_CAPTURE_META.get("playlist") or {}
    if _pl.get("url") and (time.time() - float(_pl.get("ts") or 0)) < _LIVE_PLAYLIST_TTL:
        _q = {"u": _pl["url"]}
        _ref = _LIVE_CAPTURE_META.get("referer") or _LIVE_CAPTURE_META.get("origin") or ""
        _ua = _LIVE_CAPTURE_META.get("ua") or ""
        if _ref:
            _q["ref"] = _ref
        if _ua:
            _q["ua"] = _ua
        raise web.HTTPFound("/hls?" + up.urlencode(_q))
    body = _build_dynamic_m3u8(request)
    return web.Response(
        text=body,
        content_type="application/vnd.apple.mpegurl",
        headers={**CORS, "Cache-Control": "no-store, no-cache, must-revalidate"},
    )


async def handle_live_capture_status(request):
    now = time.time()
    async with _LIVE_CAPTURE_LOCK:
        _purge_expired_segments(now)
        age = round(now - _LIVE_CAPTURE_META["updated_at"], 1) if _LIVE_CAPTURE_META["updated_at"] else None
        return web.json_response(
            {
                "ok": True,
                "segments": len(_LIVE_CAPTURE_SEGS),
                "last_update_sec_ago": age,
                "has_origin": bool(_LIVE_CAPTURE_META.get("origin")),
                "stream_key": _LIVE_CAPTURE_META.get("stream_key") or "",
                "mode": "playlist" if (_LIVE_CAPTURE_META.get("playlist") or {}).get("url") else "segments",
                "playlist_url": "/api/live-capture/live.m3u8",
            },
            headers=CORS,
        )


async def handle_live_capture_clear(request):
    async with _LIVE_CAPTURE_LOCK:
        _LIVE_CAPTURE_SEGS.clear()
        _LIVE_CAPTURE_META["media_seq"] = 0
        _LIVE_CAPTURE_META["updated_at"] = 0.0
        _LIVE_CAPTURE_META["playlist"] = None
        _LIVE_CAPTURE_META["last_seg_ts"] = 0.0
        _LIVE_CAPTURE_META["dur_ema"] = 0.0
    return web.json_response({"ok": True, "cleared": True}, headers=CORS)


def _register_live_capture_routes(app):
    app.router.add_options("/api/live-capture/push", handle_live_capture_options)
    app.router.add_post("/api/live-capture/push", handle_live_capture_push)
    app.router.add_get("/api/live-capture/live.m3u8", handle_live_capture_playlist)
    app.router.add_get("/api/live-capture/status", handle_live_capture_status)
    app.router.add_post("/api/live-capture/clear", handle_live_capture_clear)
# --- LIVE_CAPTURE_BRIDGE_END ---


# ═══════════════════════════════════════════════════════════════
# STADIUM-294: Extraction Bridge (Termux ↔ App)
# ═══════════════════════════════════════════════════════════════
_IMPORTED_EXTRACTS = {
    "page": "",
    "kind": "",
    "items": [],
    "created_at": 0.0,
    "imported_at": 0.0,
}

async def handle_extract_import(request):
    """POST from extract_all.py in Termux. Stores in memory."""
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "invalid_json"}, status=400)
    if not isinstance(data, dict):
        return web.json_response({"ok": False, "error": "invalid_payload"}, status=400)

    items = data.get("results") or data.get("items") or []
    if not isinstance(items, list):
        return web.json_response({"ok": False, "error": "invalid_items"}, status=400)

    # Sanitize items
    clean = []
    for it in items[:50]:
        if not isinstance(it, dict): continue
        u = str(it.get("url") or "").strip()
        if not u.startswith(("http://", "https://", "ws://", "wss://")): continue
        clean.append({
            "url": u,
            "kind": str(it.get("kind") or "hls")[:10],
            "quality": str(it.get("quality") or "")[:30],
            "source": str(it.get("source") or "termux")[:30],
            "ref": str(it.get("ref") or "")[:500],
            "ua": str(it.get("ua") or "")[:500],
            "verified": it.get("verified") if isinstance(it.get("verified"), bool) else None,
            "expires_in": int(it.get("expires_in") or 3600),
            "found_at": float(it.get("found_at") or time.time()),
        })

    async with _LIVE_CAPTURE_LOCK:
        _IMPORTED_EXTRACTS["page"] = str(data.get("page") or "")[:500]
        _IMPORTED_EXTRACTS["kind"] = str(data.get("kind") or "auto")[:20]
        _IMPORTED_EXTRACTS["items"] = clean
        _IMPORTED_EXTRACTS["imported_at"] = time.time()

    diag_bus.log("import_extract", page=_IMPORTED_EXTRACTS["page"], count=len(clean), kind=_IMPORTED_EXTRACTS["kind"])
    return web.json_response({"ok": True, "count": len(clean), "page": _IMPORTED_EXTRACTS["page"]})

async def handle_extract_imported(request):
    """GET from app — returns current imported extraction."""
    age = round(time.time() - _IMPORTED_EXTRACTS["imported_at"], 1) if _IMPORTED_EXTRACTS["imported_at"] else None
    return web.json_response({
        "ok": True,
        "page": _IMPORTED_EXTRACTS["page"],
        "kind": _IMPORTED_EXTRACTS["kind"],
        "count": len(_IMPORTED_EXTRACTS["items"]),
        "age_sec": age,
        "items": _IMPORTED_EXTRACTS["items"],
    }, headers={"Cache-Control": "no-store"})

async def handle_extract_imported_clear(request):
    """POST from script — clears previous state before new extraction."""
    async with _LIVE_CAPTURE_LOCK:
        _IMPORTED_EXTRACTS["page"] = ""
        _IMPORTED_EXTRACTS["kind"] = ""
        _IMPORTED_EXTRACTS["items"] = []
        _IMPORTED_EXTRACTS["created_at"] = time.time()
        _IMPORTED_EXTRACTS["imported_at"] = 0.0
    return web.json_response({"ok": True, "cleared": True})

def _diag_extra():  # --- DIAG_BUS_273 ---
    age = round(time.time() - _LIVE_CAPTURE_META['updated_at'], 1) if _LIVE_CAPTURE_META.get('updated_at') else None
    return {
        'live_capture': {
            'segs': len(_LIVE_CAPTURE_SEGS),
            'last_push_age_s': age,
            'referer_set': bool(_LIVE_CAPTURE_META.get('referer')),
            'ua_set': bool(_LIVE_CAPTURE_META.get('ua')),
        }
    }


def create_app():
    app = web.Application(middlewares=[guard_mw, compress_mw], client_max_size=2**32)
    app.on_startup.append(_on_startup)
    app.on_startup.append(on_start)
    app.on_cleanup.append(on_stop)
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/playlist", handle_playlist)
    app.router.add_get("/hls", handle_hls)
    app.router.add_get("/api/browser-play", handle_browser_play)
    app.router.add_get("/api/extract/deep", handle_extract_deep)
    app.router.add_get("/api/extract/smart", handle_extract_smart)
    app.router.add_get("/rtsp_proxy", handle_rtsp_proxy)
    app.router.add_get("/ws_proxy", handle_ws_proxy)
    register_xtream(app)
    register_extractor(app)
    register_remux(app)
    app.router.add_static("/static/", STATIC_DIR)
    app.router.add_post("/api/subtitle/auto", subtitle_auto_handler)
    _register_live_capture_routes(app)
    app.router.add_post("/api/extract/import", handle_extract_import)
    app.router.add_get("/api/extract/imported", handle_extract_imported)
    app.router.add_post("/api/extract/imported/clear", handle_extract_imported_clear)
    register_android_api(app)
    diag_bus.register(app, extra=_diag_extra)  # --- DIAG_BUS_273 ---
    vod_engine.register(app)  # STADIUM-309
    return app


if __name__ == "__main__":
    app = create_app()

    async def start_server():
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(
            runner,
            host="127.0.0.1",
            port=8000,
            reuse_address=True,
            reuse_port=True,
        )
        await site.start()
        print("\n✅ الخادم يعمل على http://127.0.0.1:8000 (reuse_address=True)")

        try:
            while True:
                await asyncio.sleep(3600)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            await runner.cleanup()
            print("\n✅ تم إيقاف الخادم بنجاح")

    try:
        asyncio.run(start_server())
    except KeyboardInterrupt:
        print("\n✅ تم إيقاف الخادم بنجاح")

# --- SURGICAL_GUARD_APP ---
def _terminate_proc(proc, grace: float = 1.5):
    if not proc:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=grace)
    except Exception:
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass
