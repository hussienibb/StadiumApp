import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import urllib.parse as up
from aiohttp import web

log = logging.getLogger("remux")
ROOT = os.path.join(tempfile.gettempdir(), "iptv-remux")
MAX_SESSIONS, IDLE_TTL, PROBE_TTL, READY_SEGMENTS = 4, 300, 600, 2
COPY_AUDIO = {"aac", "mp3"}
NAME_RE = re.compile(r"^(index\.m3u8|s\d{5}\.ts)$")
_probe_cache = {}


def _err(m, s=400):
    return web.json_response({"error": m}, status=s)


def _scheme_ok(u):
    return up.urlparse(u).scheme in ("http", "https", "rtsp", "rtsps", "rtmp")


def _net_args(url, probe=False):
    s = up.urlparse(url).scheme
    if s in ("http", "https"):
        a = ["-rw_timeout", "15000000"]
        if not probe:
            a += [
                "-reconnect",
                "1",
                "-reconnect_streamed",
                "1",
                "-reconnect_on_network_error",
                "1",
                "-reconnect_delay_max",
                "5",
            ]
        return a
    if s in ("rtsp", "rtsps"):
        return ["-rtsp_transport", "tcp"]
    return []


async def _run(cmd, timeout):
    try:
        p = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as e:
        return None, b"", str(e)
    try:
        out, err = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            p.kill()
        except ProcessLookupError:
            pass
        await p.wait()
        return None, b"", "انتهت المهلة"
    return p.returncode, out, err.decode("utf-8", "ignore")


async def probe(url):
    now = time.time()
    hit = _probe_cache.get(url)
    if hit and now - hit[0] < PROBE_TTL:
        return hit[1]
    exe = shutil.which("ffprobe")
    if not exe:
        return {"error": "ffprobe غير متاح في التطبيق — استخدم المشغّل الأصلي"}
    rc, out, err = await _run(
        [
            exe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            "-user_agent",
            "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
            "-probesize",
            "1000000",
            "-analyzeduration",
            "2000000",
            *_net_args(url, True),
            url,
        ],
        25,
    )
    if rc != 0 or not out:
        lines = [x for x in (err or "").splitlines() if x.strip()]
        return {"error": "ffprobe: " + (lines[-1][:160] if lines else "فشل")}
    try:
        d = json.loads(out)
    except ValueError:
        return {"error": "ffprobe: رد غير مفهوم"}
    fmt, vids, auds = d.get("format") or {}, [], []
    for st in d.get("streams") or []:
        t, disp = st.get("codec_type"), (st.get("disposition") or {})
        if t == "video" and not disp.get("attached_pic"):
            vids.append({"codec": st.get("codec_name"), "h": st.get("height"), "profile": st.get("profile")})
        elif t == "audio":
            tags = st.get("tags") or {}
            auds.append(
                {
                    "i": len(auds),
                    "codec": st.get("codec_name"),
                    "profile": st.get("profile"),
                    "ch": st.get("channels"),
                    "lang": tags.get("language") or "",
                    "title": tags.get("title") or "",
                    "default": bool(disp.get("default")),
                }
            )
    try:
        dur = float(fmt.get("duration") or 0)
    except ValueError:
        dur = 0.0
    res = {"container": fmt.get("format_name", ""), "duration": dur, "video": vids, "audio": auds, "live": dur <= 0}
    _probe_cache[url] = (now, res)
    if len(_probe_cache) > 200:
        for k in sorted(_probe_cache, key=lambda k: _probe_cache[k][0])[:50]:
            _probe_cache.pop(k, None)
    return res


def _pl_info(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            t = f.read()
    except OSError:
        return 0, False, 0.0
    durs = [float(x) for x in re.findall(r"#EXTINF:([\d.]+)", t)]
    return len(durs), "#EXT-X-ENDLIST" in t, sum(durs)


class Session:
    def __init__(self, sid, url, aidx, live, acopy):
        self.sid, self.url, self.aidx, self.live, self.acopy = sid, url, aidx, live, acopy
        self.dir = os.path.join(ROOT, sid)
        self.playlist = os.path.join(self.dir, "index.m3u8")
        self.proc, self.last, self.log = None, time.time(), []

    def running(self):
        return self.proc is not None and self.proc.returncode is None

    def done_ok(self):
        return self.proc is not None and self.proc.returncode == 0 and not self.live


def _ffmpeg_cmd(s):
    if s.acopy:
        acodec = ["-c:a", "copy"]
    else:
        downmix = "pan=stereo|FL<FL+0.707*FC+0.707*BL|FR<FR+0.707*FC+0.707*BR"
        acodec = ["-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "48000", "-af", downmix + ",aresample=async=1"]
    cmd = [
        shutil.which("ffmpeg"),
        "-hide_banner",
        "-loglevel",
        "warning",
        "-nostdin",
        "-user_agent",
        "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "-probesize",
        "500000",
        "-analyzeduration",
        "1000000",
        "-fflags",
        "+genpts+discardcorrupt+ignidx",
        "-avoid_negative_ts",
        "make_zero",
        *_net_args(s.url),
        "-i",
        s.url,
        "-map",
        "0:V:0?",
        "-map",
        f"0:a:{s.aidx}?",
        "-sn",
        "-dn",
        "-c:v",
        "copy",
        *acodec,
        "-max_muxing_queue_size",
        "4096",
        "-f",
        "hls",
        "-hls_time",
        "6",
        "-hls_segment_type",
        "mpegts",
        "-hls_segment_filename",
        os.path.join(s.dir, "s%05d.ts"),
    ]
    if s.live:
        cmd += ["-hls_list_size", "10", "-hls_flags", "delete_segments+independent_segments+omit_endlist+temp_file"]
    else:
        cmd += ["-hls_playlist_type", "event", "-hls_list_size", "0", "-hls_flags", "independent_segments+temp_file"]
    return cmd + [s.playlist]


class Manager:
    def __init__(self):
        self.sessions, self.lock, self.reaper = {}, asyncio.Lock(), None

    async def get_or_start(self, url, aidx, live, acopy):
        sid = hashlib.sha1(f"{url}|{aidx}|{int(live)}|{int(acopy)}".encode()).hexdigest()[:16]
        async with self.lock:
            s = self.sessions.get(sid)
            if s and (s.running() or s.done_ok()):
                s.last = time.time()
                return s
            if s:
                await self._kill(s)
            while len(self.sessions) >= MAX_SESSIONS:
                await self._kill(min(self.sessions.values(), key=lambda x: x.last))
            s = Session(sid, url, aidx, live, acopy)
            shutil.rmtree(s.dir, ignore_errors=True)
            os.makedirs(s.dir, exist_ok=True)
            s.proc = await asyncio.create_subprocess_exec(
                *_ffmpeg_cmd(s),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            asyncio.ensure_future(self._drain(s))
            self.sessions[sid] = s
            log.info("remux %s live=%s acopy=%s a=%s", sid, live, acopy, aidx)
            return s

    async def _drain(self, s):
        try:
            while True:
                line = await s.proc.stderr.readline()
                if not line:
                    break
                t = line.decode("utf-8", "ignore").strip()
                if t:
                    s.log.append(t)
                    del s.log[:-15]
        except Exception:
            pass

    async def wait_ready(self, s, timeout=90):
        end = time.time() + timeout
        t0 = time.time()
        last_log = 0
        while time.time() < end:
            n, ended, _ = _pl_info(s.playlist)
            if n >= READY_SEGMENTS or (n > 0 and ended):
                log.info("remux %s ready: %d segments in %.1fs", s.sid, n, time.time() - t0)
                return True
            if s.proc.returncode is not None:
                log.warning("remux %s died: %s, segs=%d", s.sid, s.proc.returncode, n)
                if s.log:
                    for line in s.log[-6:]:
                        log.warning("  [ffmpeg] %s", line)
                return n > 0
            elapsed = int(time.time() - t0)
            if elapsed - last_log >= 5:
                last_log = elapsed
                log.info(
                    "remux %s waiting: %ds, segs=%d, ffmpeg=%s",
                    s.sid,
                    elapsed,
                    n,
                    "running" if s.running() else "dead",
                )
            await asyncio.sleep(0.4)
        log.warning("remux %s timeout after %ds", s.sid, timeout)
        return False

    async def _kill(self, s):
        self.sessions.pop(s.sid, None)
        if s.running():
            try:
                s.proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(s.proc.wait(), 3)
            except asyncio.TimeoutError:
                try:
                    s.proc.kill()
                except ProcessLookupError:
                    pass
                await s.proc.wait()
        shutil.rmtree(s.dir, ignore_errors=True)

    async def reap_loop(self):
        while True:
            await asyncio.sleep(15)
            try:
                now = time.time()
                for s in list(self.sessions.values()):
                    if now - s.last > IDLE_TTL:
                        async with self.lock:
                            await self._kill(s)
            except Exception:
                log.exception("reaper")

    async def close_all(self):
        for s in list(self.sessions.values()):
            await self._kill(s)


MGR = Manager()


async def h_probe(request):
    url = request.query.get("url", "").strip()
    if not _scheme_ok(url):
        return _err("رابط غير صالح")
    return web.json_response(await probe(url))


async def h_start(request):
    q = request.query
    url = q.get("url", "").strip()
    if not _scheme_ok(url):
        return _err("رابط غير صالح")
    if not shutil.which("ffmpeg"):
        return _err("التحويل (remux) غير متاح في التطبيق — استخدم المشغّل الأصلي (زر ▶ الأصلي)", 500)
    try:
        aidx = max(0, int(q.get("a", "0")))
    except ValueError:
        aidx = 0
    live = q.get("live", "0") == "1"
    info = await probe(url)
    auds = [] if info.get("error") else (info.get("audio") or [])
    if not info.get("error") and info.get("live"):
        live = True
    if auds and aidx >= len(auds):
        aidx = 0
    acopy = bool(auds) and q.get("enc") != "1" and auds[aidx].get("codec") in COPY_AUDIO

    # لقاح #251: النوم فقط لـ Xtream (max_conn=1) — ليس للمواقع العادية
    _inner = up.unquote(url)
    _is_xtream = ("/movie/" in _inner or "/series/" in _inner 
                  or "/live/" in _inner or "player_api.php" in _inner)
    if _is_xtream:
        await asyncio.sleep(3.5)

    s = await MGR.get_or_start(url, aidx, live, acopy)
    _ready = await MGR.wait_ready(s, timeout=20)
    if not _ready and s.proc and s.proc.returncode is not None:
        log.warning("[RETRY] ffmpeg died fast (code=%s); retrying in 3s...", s.proc.returncode)
        if s.log:
            for _l in s.log[-5:]:
                log.warning("  [ffmpeg-1] %s", _l)
        async with MGR.lock:
            await MGR._kill(s)
        await asyncio.sleep(3.0)
        s = await MGR.get_or_start(url, aidx, live, acopy)
        _ready = await MGR.wait_ready(s, timeout=60)
        if s.log:
            for _l in s.log[-5:]:
                log.warning("  [ffmpeg-2] %s", _l)
    if not _ready:
        raw = s.log[-1] if s.log else ""
        if (
            "is not in allowed_segment_extensions" in raw
            or "Empty segment" in raw
            or "does not contain any stream" in raw
        ):
            friendly = "هذا البث محمي (PNG Steganography) — استخدم زر المتصفح"
        elif "Invalid data found" in raw or "Server returned 4" in raw:
            friendly = "المزود رفض الاتصال — أوقف الفيديو مؤقتاً وانتظر 3 ثوانٍ"
        elif "Connection refused" in raw or "timed out" in raw.lower():
            friendly = "انتهت مهلة الاتصال — جرّب جودة أقل"
        elif "401" in raw or "403" in raw:
            friendly = "المزود رفض المصادقة — تحقق من الحساب"
        else:
            friendly = "تعذّر تحويل الصوت — حاول مرة أخرى"
        async with MGR.lock:
            await MGR._kill(s)
        return _err(friendly, 502)
    return web.json_response(
        {
            "id": s.sid,
            "src": f"/remux/{s.sid}/index.m3u8" + ("" if s.live else "?vod=1"),
            "live": s.live,
            "audio_copy": acopy,
            "audio": auds[aidx] if auds else None,
            "duration": info.get("duration", 0),
        }
    )


async def h_file(request):
    sid, name = request.match_info["sid"], request.match_info["name"]
    s = MGR.sessions.get(sid)
    if not s or not NAME_RE.match(name):
        raise web.HTTPNotFound()
    s.last = time.time()
    path = os.path.join(s.dir, name)
    if not os.path.isfile(path):
        raise web.HTTPNotFound()
    if name.endswith(".m3u8"):
        with open(path, "rb") as f:
            body = f.read()
        return web.Response(body=body, content_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
    return web.FileResponse(path, headers={"Content-Type": "video/mp2t", "Cache-Control": "no-cache"})


async def h_status(request):
    s = MGR.sessions.get(request.query.get("id", ""))
    if not s:
        return _err("لا توجد جلسة", 404)
    s.last = time.time()
    n, ended, secs = _pl_info(s.playlist)
    return web.json_response(
        {"segments": n, "ready_sec": round(secs, 1), "done": ended, "running": s.running(), "log": s.log[-3:]}
    )


async def h_stop(request):
    s = MGR.sessions.get(request.query.get("id", ""))
    if s:
        async with MGR.lock:
            await MGR._kill(s)
    return web.json_response({"ok": True})


async def h_list(request):
    out = []
    for s in MGR.sessions.values():
        n, ended, secs = _pl_info(s.playlist)
        out.append(
            {
                "sid": s.sid,
                "live": s.live,
                "acopy": s.acopy,
                "a": s.aidx,
                "segments": n,
                "ready_sec": round(secs, 1),
                "done": ended,
                "running": s.running(),
                "idle_sec": round(time.time() - s.last, 1),
                "log_tail": s.log[-2:],
            }
        )
    return web.json_response({"sessions": out})


def register(app):
    async def _startup(app):
        shutil.rmtree(ROOT, ignore_errors=True)
        os.makedirs(ROOT, exist_ok=True)
        MGR.reaper = asyncio.ensure_future(MGR.reap_loop())

    async def _cleanup(app):
        if MGR.reaper:
            MGR.reaper.cancel()
        await MGR.close_all()

    app.on_startup.append(_startup)
    app.on_cleanup.append(_cleanup)
    app.router.add_get("/api/probe", h_probe)
    app.router.add_get("/api/remux/start", h_start)
    app.router.add_get("/api/remux/status", h_status)
    app.router.add_get("/api/remux/stop", h_stop)
    app.router.add_get(r"/remux/{sid:[0-9a-f]{16}}/{name}", h_file)
    app.router.add_get("/api/remux/list", h_list)

# --- SURGICAL_GUARD_REMUX ---
import shutil as _sh

def _safe_rmtree(path_str: str):
    if not path_str:
        return
    try:
        _sh.rmtree(path_str, ignore_errors=True)
    except Exception:
        pass
