"""STADIUM-310: VOD Pipe — وكيل قراءة-مسبقة بوصلة واحدة للأفلام (ملفات mp4/mkv...).

الفكرة: وصلة upstream واحدة متصلة بالمزوّد تملأ مخزناً متحركاً، والمتصفح (Chrome/WebView)
يقرأ منه بأي عدد من طلبات Range دون أن يتسبب في قطع الوصلة أو إعادة الاتصال.
هذا يلائم حسابات Xtream ذات max_connections=1 ويزيل التقطيع الدوري.
"""
import asyncio
import re
import time
from bisect import bisect_right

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
            except Exception:
                pass
            del ACTIVE_STREAMS[url]
            await asyncio.sleep(0.4)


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


MOVIE_EXT = (".mp4", ".mkv", ".avi", ".webm", ".mov", ".m4v")
CH = 131072
FWD = 2 << 20
SIDE_MAX = 24 << 20
PROFILES = {
    "fast":     {"lead": 20 << 20, "back": 6 << 20},
    "stable":   {"lead": 32 << 20, "back": 8 << 20},
    "saver":    {"lead": 12 << 20, "back": 4 << 20},
    "saver480": {"lead": 12 << 20, "back": 4 << 20},
}
SESS = {}
_REAPER = {"task": None}


def is_movie_file(url):
    u = url.lower().split("?")[0]
    return u.endswith(MOVIE_EXT) and "/live/" not in u


class _Sess:
    def __init__(self, url, hdrs, session, ssl_ctx):
        self.url, self.h, self.session, self.ssl = url, dict(hdrs), session, ssl_ctx
        self.size = None
        self.ctype = ""
        self.norange = False
        self.offs, self.chunks = [], []
        self.base = self.end = 0
        self.side = {}
        self.readers = {}
        self.seen = {}  # STADIUM-314
        self._rid = 0
        self._w = []
        self.gen = 0
        self.task = None
        self.up_done = False
        self.up_err = None
        self.ready = asyncio.Event()
        self.lock = asyncio.Lock()
        self.last = time.time()
        self.lastpos = 0
        self.lead = PROFILES["stable"]["lead"]
        self.back = PROFILES["stable"]["back"]

    def set_profile(self, pp):
        p = PROFILES.get(pp) or PROFILES["stable"]
        self.lead, self.back = p["lead"], p["back"]

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    def _notify(self):
        for f in self._w:
            if not f.done():
                f.set_result(None)
        self._w.clear()

    async def _wait(self, timeout):
        f = asyncio.get_running_loop().create_future()
        self._w.append(f)
        try:
            await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError:
            pass

    def _minpos(self):
        now = time.time()
        live = [p for r, p in self.readers.items()
                if self.base <= p <= self.end + FWD and now - self.seen.get(r, 0) < 6]
        return min(live) if live else self.lastpos

    def _full(self):
        return self.end - self._minpos() >= self.lead

    def _append(self, chunk):
        self.offs.append(self.end)
        self.chunks.append(chunk)
        self.end += len(chunk)
        keep_from = self._minpos() - self.back
        while len(self.chunks) > 1 and self.offs[0] + len(self.chunks[0]) <= keep_from:
            self.offs.pop(0)
            self.chunks.pop(0)
        self.base = self.offs[0]

    def free(self):
        self.offs, self.chunks, self.side = [], [], {}
        self.base = self.end = 0

    def in_window(self, p):
        return self.base <= p <= self.end + FWD

    def in_side(self, p):
        for st, d in self.side.items():
            if st <= p < st + len(d):
                return True
        return False

    def _side_get(self, pos, last):
        for st, d in self.side.items():
            if st <= pos < st + len(d):
                n = min(st + len(d) - pos, last - pos + 1, 262144)
                return d[pos - st:pos - st + n]
        return None

    def _start(self, at):
        self.gen += 1
        self.up_done = False
        self.up_err = None
        self.task = asyncio.ensure_future(self._pump(self.gen, at))

    async def stop(self):
        self.gen += 1
        t, self.task = self.task, None
        if t is not None and not t.done():
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)
        self._notify()

    async def restart(self, at):
        async with self.lock:
            await self.stop()
            await asyncio.sleep(0.35)
            self.offs, self.chunks = [], []
            self.base = self.end = self.lastpos = at
            self._start(at)

    async def _pump(self, gen, at):
        tries = 0
        while gen == self.gen:
            resp = None
            done = False
            try:
                hd = dict(self.h)
                hd["Range"] = "bytes=%d-" % at
                resp = await self.session.get(self.url, headers=hd, ssl=self.ssl)
                st = resp.status
                if st == 416 and self.size is not None and at >= self.size:
                    self.up_done = done = True
                    self._notify()
                    return
                if st in (403, 408, 429, 458, 500, 502, 503, 509):
                    raise ConnectionError("busy %d" % st)
                if st not in (200, 206):
                    self.up_err = st
                    self.ready.set()
                    self._notify()
                    return
                if st == 200 and at > 0:
                    self.up_err = "norange"
                    self.ready.set()
                    self._notify()
                    return
                if self.size is None:
                    total = None
                    m = re.search(r"/(\d+)\s*$", resp.headers.get("Content-Range", ""))
                    if st == 206 and m:
                        total = int(m.group(1))
                    elif st == 200:
                        cl = resp.headers.get("Content-Length", "")
                        total = int(cl) if cl.isdigit() else None
                        self.norange = True
                    self.size = total
                    self.ctype = resp.headers.get("Content-Type", "")
                self.ready.set()
                if self.size is None:
                    self.up_err = "nosize"
                    self._notify()
                    return
                async for chunk in resp.content.iter_chunked(CH):
                    while gen == self.gen and self._full():
                        await self._wait(2.0)
                    if gen != self.gen:
                        return
                    self._append(chunk)
                    at = self.end
                    tries = 0
                    self._notify()
                if gen != self.gen:
                    return
                if self.end >= self.size:
                    self.up_done = done = True
                    self._notify()
                    return
                raise ConnectionError("short body")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if gen != self.gen:
                    return
                tries += 1
                if tries > 8:
                    self.up_err = e
                    self.ready.set()
                    self._notify()
                    return
                await asyncio.sleep(0.5 * tries)
                at = self.end
            finally:
                if resp is not None:
                    try:
                        resp.release() if done else resp.close()
                    except Exception:
                        pass

    async def oneshot(self, s):
        async with self.lock:
            return await self._oneshot(s)

    async def _oneshot(self, s):
        await self.stop()
        resp = None
        try:
            hd = dict(self.h)
            hd["Range"] = "bytes=%d-" % s
            resp = await self.session.get(self.url, headers=hd, ssl=self.ssl)
            if resp.status != 206:
                return False
            cl = resp.headers.get("Content-Length", "")
            if not cl.isdigit() or int(cl) > SIDE_MAX:
                return False
            data = await asyncio.wait_for(resp.content.read(), 40)
            if len(data) != int(cl):
                return False
            self.side[s] = data
            while sum(len(d) for d in self.side.values()) > SIDE_MAX * 1.5 and len(self.side) > 1:
                self.side.pop(next(iter(self.side)))
            return True
        except asyncio.CancelledError:
            raise
        except Exception:
            return False
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
            self._notify()

    async def locate(self, s):
        if self.in_window(s) or self.in_side(s):
            if self.up_err is not None and not self.running and s >= self.end:
                await self.restart(self.end)
            return True
        if self.norange:
            return False
        busy = bool(self.readers) or self.running
        if busy and s > self.end + FWD and self.size - s <= SIDE_MAX:
            if await self.oneshot(s):
                return True
        await self.restart(s)
        return True

    async def read(self, request, rid, pos, last):
        t0 = time.time()
        while True:
            self.seen[rid] = time.time()
            if self.base <= pos < self.end:
                i = bisect_right(self.offs, pos) - 1
                c = self.chunks[i]
                o = pos - self.offs[i]
                n = min(len(c) - o, last - pos + 1)
                data = c if (o == 0 and n == len(c)) else c[o:o + n]
                self.readers[rid] = pos + n
                self.lastpos = pos + n
                self.last = time.time()
                self._notify()
                return data
            d = self._side_get(pos, last)
            if d is not None:
                self.readers[rid] = pos + len(d)
                self.last = time.time()
                return d
            if self.size is None or pos >= self.size or pos < self.base:
                return None
            if not self.running and not self.up_done:
                if self.up_err is not None:
                    return None
                if not self.lock.locked():
                    self._start(self.end)
            if request.transport is None or request.transport.is_closing():
                return None
            if time.time() - t0 > 45:
                return None
            await self._wait(1.0)


def _parse_range(h):
    m = re.match(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*$", h or "")
    if not m or (m.group(1) == "" and m.group(2) == ""):
        return None
    a = int(m.group(1)) if m.group(1) else None
    b = int(m.group(2)) if m.group(2) else None
    return a, b


async def _evict_others(key):
    settled = False
    for k, s in list(SESS.items()):
        if k == key:
            continue
        if s.running:
            await s.stop()
            settled = True
        s.free()
        SESS.pop(k, None)
    if settled:
        await asyncio.sleep(0.3)


async def release_all():
    if SESS:
        await _evict_others(None)


async def handle(request, url, hdrs, session, ssl_ctx, pp, cors):
    if request.method not in ("GET", "HEAD"):
        return None
    _ensure_reaper()
    rng = _parse_range(request.headers.get("Range"))
    h = {k: v for k, v in hdrs.items() if k.lower() != "range"}
    sess = SESS.get(url)
    if sess is not None and sess.up_err is not None and not sess.running and sess.size is None:
        SESS.pop(url, None)
        sess.free()
        sess = None
    if sess is None:
        await _evict_others(url)
        sess = _Sess(url, h, session, ssl_ctx)
        SESS[url] = sess
        sess.set_profile(pp)
        sess.lastpos = (rng[0] if rng and rng[0] else 0)
        sess.base = sess.end = sess.lastpos
        sess._start(sess.lastpos)
    else:
        sess.h = dict(h)
        sess.set_profile(pp)
    sess.last = time.time()
    try:
        await asyncio.wait_for(sess.ready.wait(), 25)
    except asyncio.TimeoutError:
        pass
    if sess.size is None or (sess.up_err is not None and sess.end == sess.base and not sess.side):
        await sess.stop()
        sess.free()
        SESS.pop(url, None)
        return None
    size = sess.size
    if rng is None:
        s, e = 0, size - 1
    elif rng[0] is None:
        s, e = max(0, size - rng[1]), size - 1
    else:
        s, e = rng[0], min(rng[1] if rng[1] is not None else size - 1, size - 1)
    hd = dict(cors or {})
    hd["Accept-Ranges"] = "bytes"
    hd["Cache-Control"] = "no-store"
    ct = sess.ctype or ""
    if not ct or "octet-stream" in ct.lower() or ct.lower().startswith("text/"):
        ct = "video/webm" if url.lower().split("?")[0].endswith(".webm") else "video/mp4"
    hd["Content-Type"] = ct
    if s >= size or s > e:
        hd["Content-Range"] = "bytes */%d" % size
        return web.Response(status=416, headers=hd)
    if rng is not None:
        hd["Content-Range"] = "bytes %d-%d/%d" % (s, e, size)
    out = web.StreamResponse(status=206 if rng is not None else 200, headers=hd)
    out.content_length = e - s + 1
    if request.method == "HEAD":
        await out.prepare(request)
        return out
    if not await sess.locate(s):
        return None
    sess._rid += 1
    rid = sess._rid
    sess.readers[rid] = s
    pos = s
    try:
        await out.prepare(request)
        while pos <= e:
            data = await sess.read(request, rid, pos, e)
            if data is None:
                break
            await out.write(data)
            pos += len(data)
        if pos > e:
            await out.write_eof()
    except (ConnectionError, asyncio.TimeoutError):
        pass
    except asyncio.CancelledError:
        raise
    except Exception:
        pass
    finally:
        sess.readers.pop(rid, None)
        sess.seen.pop(rid, None)
        sess.last = time.time()
        sess._notify()
    return out


async def _reap_loop():
    while True:
        await asyncio.sleep(4)
        now = time.time()
        for k, s in list(SESS.items()):
            if s.readers:
                continue
            idle = now - s.last
            if idle > 20 and s.running:
                await s.stop()
            if idle > 240:
                s.free()
                SESS.pop(k, None)


def _ensure_reaper():
    t = _REAPER["task"]
    if t is None or t.done():
        _REAPER["task"] = asyncio.ensure_future(_reap_loop())


async def _on_cleanup(app):
    t = _REAPER["task"]
    if t is not None:
        t.cancel()
    for s in list(SESS.values()):
        try:
            await s.stop()
        except Exception:
            pass
    SESS.clear()


def register(app):
    async def h_stats(request):
        async with LOCK:
            act = list(ACTIVE_STREAMS.keys())
        info = []
        for k, s in SESS.items():
            if s.running or s.readers:
                act.append(k)
            info.append({
                "url": k[:80], "size": s.size, "buffered_mb": round((s.end - s.base) / 1048576, 1),
                "ahead_mb": round(max(0, s.end - s._minpos()) / 1048576, 1),
                "lead_mb": s.lead >> 20, "readers": len(s.readers), "running": s.running,
            })
        return web.json_response({"active": act, "sessions": info})
    app.router.add_get("/api/vod/stats", h_stats)
    app.on_cleanup.append(_on_cleanup)
