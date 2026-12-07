"""stream_core.py — قلب التشغيل الذكي لمشروع STADIUM."""
import asyncio
import base64
import re
import socket
import time
import urllib.parse as up

VLC_UA = "VLC/3.0.20 LibVLC/3.0.20"
CHROME_UA = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/137.0.0.0 Mobile Safari/537.36"
)
PROFILES = ("ref", "chrome", "root", "bare")


def build_upstream_headers(url, ref="", ua="", profile="ref", range_hdr=None):
    ua = ua or VLC_UA
    if "jackofclubs.vip" in url or "frontcdn.me" in url:
        h = {"User-Agent": "VLC/3.0.20", "Accept": "*/*", "Connection": "keep-alive"}
    else:
        h = {
            "User-Agent": "VLC/3.0.20" if ("/live/" in url and "VLC" in ua) else ua,
            "Accept": "*/*",
            "Connection": "keep-alive" if "/live/" in url else "close",
        }
    if ref:
        p = up.urlparse(ref)
        h["Referer"] = ref
        h["Origin"] = "{}://{}".format(p.scheme, p.netloc)
    elif "site2026.top" in url:
        p = up.urlparse(url)
        h["Origin"] = "{}://{}".format(p.scheme, p.netloc)
        h["Referer"] = "{}://{}/".format(p.scheme, p.netloc)
    if "live--koora.com" in url:
        m = re.search(r"match=(\d+)", ref or "")
        h["Origin"] = "https://912acsss8af382.siiir.online"
        h["Referer"] = (
            "https://912acsss8af382.siiir.online/playerv5.php?match=" + m.group(1)
            if m
            else "https://n2.sirftv.com/"
        )
    if profile == "chrome":
        h["User-Agent"] = CHROME_UA
    elif profile == "root":
        p = up.urlparse(ref or url)
        origin = "{}://{}".format(p.scheme, p.netloc)
        h.update({"User-Agent": CHROME_UA, "Referer": origin + "/", "Origin": origin})
    elif profile == "bare":
        h["User-Agent"] = CHROME_UA
        h.pop("Referer", None)
        h.pop("Origin", None)
    if range_hdr:
        h["Range"] = range_hdr
    return h


class HostMemory:
    def __init__(self, ttl=900):
        self.ttl, self._d = ttl, {}

    def get(self, host):
        e = self._d.get(host)
        return e[1] if e and time.time() - e[0] < self.ttl else None

    def set(self, host, profile):
        self._d[host] = (time.time(), profile)


class UpstreamError(Exception):
    def __init__(self, kind, exc):
        super().__init__("{}: {}".format(kind, exc))
        self.kind, self.exc = kind, exc


def classify_exc(e):
    s = "{} {}".format(type(e).__name__, e).lower()
    if any(
        k in s
        for k in (
            "no address associated",
            "name or service not known",
            "nodename nor servname",
            "temporary failure in name resolution",
            "getaddrinfo",
            "cannot resolve",
        )
    ):
        return "dns"
    if isinstance(e, asyncio.TimeoutError) or "timeout" in s or "timed out" in s:
        return "timeout"
    if "ssl" in s or "certificate" in s:
        return "tls"
    if "refused" in s:
        return "refused"
    if "reset" in s or "disconnected" in s or "closed" in s:
        return "reset"
    return "connect"


ERR_HINT = {
    "dns": "تعذّر حل اسم المضيف — محجوب أو غير موجود",
    "timeout": "انتهت مهلة الاتصال بالمضيف",
    "tls": "فشل اتصال TLS مع المضيف",
    "refused": "المضيف رفض الاتصال",
    "reset": "انقطع الاتصال من المضيف",
    "connect": "تعذّر الاتصال بالمضيف",
}


async def fetch_upstream(
    session, url, ref="", ua="", range_hdr=None, ssl_ctx=None, memory=None, xtream=False, conn_retries=1
):
    host = up.urlparse(url).netloc.lower()
    first = (memory.get(host) if memory else None) or "ref"
    ladder = [first] if xtream else [first] + [p for p in PROFILES if p != first]
    i = attempts = 0
    while i < len(ladder):
        prof = ladder[i]
        hdrs = build_upstream_headers(url, ref, ua, prof, range_hdr)
        try:
            resp = await session.get(url, headers=hdrs, ssl=ssl_ctx)
        except Exception as e:
            kind = classify_exc(e)
            attempts += 1
            if kind != "dns" and attempts <= conn_retries:
                await asyncio.sleep(0.4 * attempts)
                continue
            raise UpstreamError(kind, e)
        retry_codes = (401, 403, 404) if i == 0 else (401, 403)
        if resp.status in retry_codes and i + 1 < len(ladder) and not xtream:
            resp.release()
            i += 1
            continue
        if resp.status in (500, 502, 503, 504) and attempts < conn_retries:
            resp.release()
            attempts += 1
            await asyncio.sleep(0.4 * attempts)
            continue
        if resp.status < 400 and memory is not None and prof != "ref":
            memory.set(host, prof)
        return resp, prof
    raise UpstreamError("connect", "exhausted")


try:
    from aiohttp.abc import AbstractResolver as _ResolverBase
except Exception:
    class _ResolverBase:
        pass

DOH_ENDPOINTS = ("https://1.1.1.1/dns-query", "https://8.8.8.8/resolve")


class FallbackResolver(_ResolverBase):
    def __init__(self, system=None, fetch_json=None):
        self._system, self._fetch_json = system, fetch_json
        self._cache, self._session = {}, None

    def _sys(self):
        if self._system is None:
            from aiohttp.resolver import ThreadedResolver
            self._system = ThreadedResolver()
        return self._system

    async def _default_fetch_json(self, url, params):
        import aiohttp
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6))
        async with self._session.get(url, params=params, headers={"accept": "application/dns-json"}) as r:
            return await r.json(content_type=None)

    async def doh(self, host):
        now = time.time()
        hit = self._cache.get(host)
        if hit and hit[0] > now:
            return hit[1]
        fetch = self._fetch_json or self._default_fetch_json
        for ep in DOH_ENDPOINTS:
            try:
                data = await fetch(ep, {"name": host, "type": "A"})
            except Exception:
                continue
            ans = [a for a in (data or {}).get("Answer", []) if a.get("type") == 1 and a.get("data")]
            if ans:
                ttl = max(60, min(min(int(a.get("TTL", 300)) for a in ans), 900))
                ips = [a["data"] for a in ans]
                self._cache[host] = (now + ttl, ips)
                return ips
        self._cache[host] = (now + 20, [])
        return []

    async def resolve(self, host, port=0, family=socket.AF_INET):
        try:
            return await self._sys().resolve(host, port, family)
        except OSError:
            if re.match(r"^[\d.]+$", host) or ":" in host:
                raise
            ips = await self.doh(host)
            if not ips:
                raise
            return [
                {
                    "hostname": host,
                    "host": ip,
                    "port": port,
                    "family": socket.AF_INET,
                    "proto": 0,
                    "flags": socket.AI_NUMERICHOST | getattr(socket, "AI_NUMERICSERV", 0),
                }
                for ip in ips
            ]

    async def close(self):
        try:
            if self._session and not self._session.closed:
                await self._session.close()
        finally:
            if self._system is not None and hasattr(self._system, "close"):
                await self._system.close()


_B64_LIT = re.compile(r"""["']([A-Za-z0-9+/_-]{16,}={0,2})["']""")
_M3U8_ABS = re.compile(r"""https?:\\?/\\?/(?:[^\s"'<>\\)]|\\/)+?\.m3u8(?:[^\s"'<>\\)]|\\/)*""", re.I)
_STREAM_KEY = re.compile(
    r"""\b(?:streamUrl|stream_url|streamURL|hlsUrl|hls|playlist|source|file|src)\s*[:=]\s*["']([^"']{3,500})["']""",
    re.I,
)
_TOKEN = re.compile(r"""\btoken\s*[:=]\s*["']([^"']{8,400})["']""", re.I)
_TOKEN_EXP = re.compile(r"""\btokenExp\s*[:=]\s*["']?(\d{9,})""", re.I)


def b64_text(s):
    try:
        t = s.replace("-", "+").replace("_", "/")
        t += "=" * (-len(t) % 4)
        txt = base64.b64decode(t, validate=True).decode("utf-8")
    except Exception:
        return None
    return txt if 6 <= len(txt) <= 600 and all(32 <= ord(c) < 127 for c in txt) else None


def _unesc(s):
    return s.replace("\\/", "/").replace("\\u0026", "&").replace("&amp;", "&")


def mine_frame_config(html, frame_url=""):
    out = {"urls": [], "bases": [], "stream_urls": [], "token": None, "token_exp": None, "b64": []}
    text = html or ""
    for m in _M3U8_ABS.finditer(text):
        u = _unesc(m.group(0)).rstrip("\\;,.")
        if u not in out["urls"]:
            out["urls"].append(u)
    for m in _B64_LIT.finditer(text):
        dec = b64_text(m.group(1))
        if dec and re.match(r"^https?://[\w.-]+(:\d+)?(/\S*)?$", dec):
            out["b64"].append(dec)
            (out["urls"] if ".m3u8" in dec else out["bases"]).append(
                dec.rstrip("/") if ".m3u8" not in dec else dec
            )
    for m in _STREAM_KEY.finditer(text):
        v = _unesc(m.group(1)).strip()
        if v and not v.startswith(("data:", "#")) and (
            ".m3u8" in v or re.search(r"m3u8|playlist|manifest|/stream", v, re.I)
        ):
            if v not in out["stream_urls"]:
                out["stream_urls"].append(v)
    tm = _TOKEN.search(text)
    if tm:
        out["token"] = tm.group(1)
    em = _TOKEN_EXP.search(text)
    if em:
        out["token_exp"] = int(em.group(1))
    out["bases"] = list(dict.fromkeys(out["bases"]))
    return out


def compose_candidates(mined, frame_url, limit=8):
    c = []
    for u in mined["urls"]:
        c.append(up.urljoin(frame_url, u) if not u.startswith("http") else u)
    for s in mined["stream_urls"]:
        if s.startswith(("http://", "https://")):
            c.append(s)
            continue
        for b in mined["bases"]:
            c.append(up.urljoin(b + "/", s.lstrip("/")))
        c.append(up.urljoin(frame_url, s))
    return list(dict.fromkeys(c))[:limit]


async def _read_text(resp, limit=300_000):
    body = b""
    async for chunk in resp.content.iter_chunked(32768):
        body += chunk
        if len(body) >= limit:
            break
    return body.decode("utf-8", "ignore")


async def verify_hls(session, url, ref="", ua="", ssl_ctx=None, memory=None, timeout=8.0):
    t0 = time.time()

    async def _go():
        resp, _ = await fetch_upstream(session, url, ref, ua, None, ssl_ctx, memory, conn_retries=0)
        async with resp:
            if resp.status >= 400:
                return {"ok": False, "reason": "http_{}".format(resp.status)}
            text = (await _read_text(resp)).lstrip("\ufeff \r\n")
            base = str(resp.url)
        if not text.startswith("#EXTM3U"):
            return {"ok": False, "reason": "not_m3u8"}
        variant = None
        if "#EXT-X-STREAM-INF" in text:
            lines = [l.strip() for l in text.splitlines()]
            idx = next((i for i, l in enumerate(lines) if l.startswith("#EXT-X-STREAM-INF")), None)
            nxt = (
                next((l for l in lines[idx + 1 :] if l and not l.startswith("#")), None)
                if idx is not None
                else None
            )
            if not nxt:
                return {"ok": False, "reason": "no_variant"}
            variant = up.urljoin(base, nxt)
            resp2, _ = await fetch_upstream(session, variant, ref, ua, None, ssl_ctx, memory, conn_retries=0)
            async with resp2:
                if resp2.status >= 400:
                    return {"ok": False, "reason": "variant_http_{}".format(resp2.status), "variant": variant}
                text = (await _read_text(resp2)).lstrip("\ufeff \r\n")
                base = str(resp2.url)
        segs = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]
        if not segs:
            return {"ok": False, "reason": "no_segments", "variant": variant}
        seg = up.urljoin(base, segs[0])
        resp3, _ = await fetch_upstream(session, seg, ref, ua, "bytes=0-1023", ssl_ctx, memory, conn_retries=0)
        async with resp3:
            if resp3.status >= 400:
                return {"ok": False, "reason": "segment_http_{}".format(resp3.status), "variant": variant}
            await resp3.content.read(1024)
        return {"ok": True, "reason": "ok", "variant": variant}

    try:
        r = await asyncio.wait_for(_go(), timeout)
    except UpstreamError as e:
        r = {"ok": False, "reason": e.kind}
    except asyncio.TimeoutError:
        r = {"ok": False, "reason": "timeout"}
    except Exception as e:
        r = {"ok": False, "reason": classify_exc(e)}
    r["ms"] = int((time.time() - t0) * 1000)
    return r


async def resolve_frame(session, frame_url, ref="", ua="", ssl_ctx=None, memory=None, sem=None):
    info = {"frame": frame_url, "candidates": 0, "reason": ""}
    try:
        resp, _ = await fetch_upstream(session, frame_url, ref, ua, None, ssl_ctx, memory, conn_retries=1)
        async with resp:
            if resp.status >= 400:
                info["reason"] = "frame_http_{}".format(resp.status)
                return [], info
            html = await _read_text(resp, 700_000)
            final = str(resp.url)
    except UpstreamError as e:
        info["reason"] = e.kind
        return [], info
    mined = mine_frame_config(html, final)
    cands = compose_candidates(mined, final)
    info.update({"candidates": len(cands), "bases": mined["bases"], "token_exp": mined["token_exp"]})
    if not cands:
        info["reason"] = "no_config"
        return [], info
    sem = sem or asyncio.Semaphore(4)

    async def one(u):
        async with sem:
            return u, await verify_hls(session, u, final, ua, ssl_ctx, memory)

    out = []
    for u, v in await asyncio.gather(*[one(u) for u in cands]):
        if v["ok"]:
            out.append({"url": u, "kind": "hls", "ref": final, "ua": ua, "ms": v["ms"], "frame": frame_url})
    info["reason"] = "ok" if out else "none_verified"
    return out, info


_PRI = {"hls": 0, "flv": 1, "mp4": 2, "ts": 3, "wss": 4, "iframe": 9}


def _qnum(q):
    m = re.match(r"\s*(\d+)", str(q or ""))
    return int(m.group(1)) if m else 0


def rank_streams(results):
    def key(r):
        v = r.get("verified")
        return (
            r.get("kind") == "iframe",
            0 if v is True else 1 if v is None else 2,
            _PRI.get(r.get("kind"), 8),
            r.get("ms") or 99999,
            -_qnum(r.get("quality")),
        )

    return sorted(results, key=key)
