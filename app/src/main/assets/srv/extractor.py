# المستخرج الذكي: يفحص الصفحة والإطارات، يفك التشويش، ويجرب yt-dlp/streamlink/playwright
import asyncio, base64, importlib.util, ipaddress, json, logging, os, re, shutil, socket, sys, time, urllib.parse as up
from concurrent.futures import ThreadPoolExecutor
from aiohttp import web

log = logging.getLogger("extractor")
DEFAULT_UA = ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/137.0.0.0 Mobile Safari/537.36")
CHROMIUM_BIN = os.environ.get("CHROMIUM_BIN") or shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
MAX_DEPTH, MAX_PAGES, MAX_BYTES, MAX_FOUND = 3, 10, 2_000_000, 60
SCAN_BUDGET, TOOL_BUDGET, MAX_RESULTS = 35, 45, 12

ABS = re.compile(r"""(?:https?:)?//[\w.-]+(?::\d+)?/[^\s"'<>\)]*?\.(?:m3u8|flv|ts|mp4|webm|m4s|mpd)(?=[?#&"'\s<>\)]|$)[^\s"'<>\)]*""", re.I)
REL = re.compile(r"""["'](/[^"'\s<>\\]+?\.(?:m3u8|flv)(?=[?#&"'\s<>\\]|$)[^"'\s<>\\]*)["']""", re.I)
WSS = re.compile(r"""wss?://[^\s"'<>\)]+""", re.I)
FRAME = re.compile(r"""<i?frame\b[^>]*?\bsrc\s*=\s*\\?["']([^"'\\>]+)""", re.I)
PACKED = re.compile(r"""\}\(\s*'((?:[^'\\]|\\.)*)'\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*'((?:[^'\\]|\\.)*)'\.split\('\|'\)""", re.S)
IMAGE_NOISE = re.compile(r"\.(?:png|jpe?g|webp|gif|svg|ico|woff2?|ttf|css)(?:[?#&]|$)", re.I)
NOISE = re.compile(r"\.js(?=[?#&]|$)|doubleclick|googlesyndication|googletagmanager|google-analytics|adservice|imasdk|recaptcha|facebook\.com/plugins|disqus|histats|clarity\.ms|yandex|pusher|socket\.io|/ads?/", re.I)
WSS_HINT = re.compile(r"push|live|stream|flv|play|video|kc", re.I)
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
KINDS = {"m3u8": "hls", "flv": "flv", "ts": "ts", "mp4": "mp4", "webm": "mp4"}
PRI = {"hls": 0, "flv": 1, "mp4": 2, "ts": 3, "wss": 4}

class Skip(Exception): pass

def info(msg): log.info(msg)
def warn(msg): log.warning(msg)
def err(msg): log.error(msg)
def ok(msg): log.info(msg)

def host(u): return up.urlparse(u).hostname or u[:40]
def kind_of(u):
    m = re.search(r"\.(m3u8|flv|ts|mp4|webm)(?=[?#&]|$)", u, re.I)
    return KINDS.get(m.group(1).lower()) if m else None
def quality_of(u):
    m = re.search(r"(?<![0-9])(2160|1440|1080|720|576|480|360|240)(?:p)?(?![0-9])", u)
    if m: return m.group(1) + "p"
    m = re.search(r"(?<![a-z])(fhd|uhd|hd|sd)(?![a-z])", u.lower())
    return m.group(1).upper() if m else ""
def _qnum(q):
    m = re.match(r"\s*(\d+)", q or "")
    return int(m.group(1)) if m else 0

def safe_url(u):
    p = up.urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname: return False
    # STADIUM-304: DNS fail-open (DoH) BUT reject literal private IPs
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except OSError:
        try:
            _lit = ipaddress.ip_address(p.hostname)
            if (_lit.is_loopback or _lit.is_private or _lit.is_link_local or
                _lit.is_unspecified or _lit.is_multicast or _lit.is_reserved):
                return False
        except ValueError:
            pass  # hostname (not literal IP) → let DoH resolve
        return True
    for i in infos:
        ip = ipaddress.ip_address(i[4][0].split("%")[0])
        if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved: return False
    return True

def norm(t):
    t = t.replace("\\/", "/").replace("\\u0026", "&").replace("\\u003d", "=").replace("&amp;", "&")
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), t)
def _enc(n, base):
    if n == 0: return "0"
    s = ""
    while n: s = DIGITS[n % base] + s; n //= base
    return s
def unpack(src):
    out = []
    for m in PACKED.finditer(src):
        try:
            payload, base, count, words = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4).split("|")
            if not 2 <= base <= 62: continue
            table = {_enc(i, base): (words[i] if i < len(words) and words[i] else _enc(i, base)) for i in range(count)}
            out.append(re.sub(r"\b\w+\b", lambda x: table.get(x.group(0), x.group(0)), payload.replace("\\'", "'")))
        except Exception: continue
    return "\n".join(out)
def deobf(text):
    t = norm(text)
    extra = [unpack(t)]
    for m in re.finditer(r"""atob\(\s*['"]([A-Za-z0-9+/=_-]{16,})['"]\s*\)""", t):
        try:
            s = m.group(1).replace("-", "+").replace("_", "/")
            extra.append(base64.b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", "ignore"))
        except Exception: pass
    for m in re.finditer(r"""https?%3A%2F%2F[^\s"'<>&\\]+""", t, re.I):
        extra.append(up.unquote(m.group(0)))
    return t + "\n" + norm("\n".join(extra))

def media_in(blob, base):
    out, scheme = [], (up.urlparse(base).scheme or "https")
    for m in ABS.finditer(blob):
        u = re.split(r"(?=https?://)", m.group(0))[-1]
        if u.startswith("//"): u = scheme + ":" + u
        if IMAGE_NOISE.search(u): continue
        out.append((u, kind_of(u) or "hls"))
    for m in REL.finditer(blob):
        u = up.urljoin(base, m.group(1))
        if IMAGE_NOISE.search(u): continue
        out.append((u, kind_of(m.group(1)) or "hls"))
    for m in WSS.finditer(blob):
        u = m.group(0).rstrip(";,.")
        if WSS_HINT.search(up.urlparse(u).path) and not NOISE.search(u): out.append((u, "wss"))
    return out

def frames_in(soup, blob, base):
    raw = []
    for t in soup.find_all(["iframe", "frame", "embed"]):
        s = t.get("src") or t.get("data-src") or t.get("data-lazy-src")
        if s: raw.append(s)
    raw += FRAME.findall(blob)
    for t in soup.find_all("meta", attrs={"http-equiv": re.compile("refresh", re.I)}):
        m = re.search(r"""url\s*=\s*['"]?([^'";]+)""", t.get("content", ""), re.I)
        if m: raw.append(m.group(1))
    out = []
    for s in raw:
        s = s.strip()
        if not s or s.lower().startswith(("about:", "javascript:", "data:", "#", "blob:")): continue
        u = up.urljoin(base, s)
        if u.startswith(("http://", "https://")) and not NOISE.search(u) and u not in out: out.append(u)
    return out

def add(found, u, kind, ref, depth):
    u = u.strip().rstrip("\\;,.")
    if len(found) >= MAX_FOUND or u in found or NOISE.search(u) or IMAGE_NOISE.search(u): return
    if not u.lower().startswith(("http://", "https://", "ws://", "wss://")): return
    u_low = u.lower()
    if "m3u8" in u_low or "mpd" in u_low or ".m3u8" in u_low or ".mpd" in u_low:
        pass
    elif kind not in ("hls", "flv", "mp4", "ts", "wss", "mp3", "mpd"):
        if "m3u8" not in u_low and "mpd" not in u_low: return
    found[u] = {"url": u, "kind": kind, "quality": quality_of(u), "ref": ref, "depth": depth,
                "source": "html" if depth == 0 else "iframe", "verified": None}

def fetch(sess, url, ref, ua, deadline):
    hdrs = {"User-Agent": ua, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "ar,en;q=0.8"}
    if ref: hdrs["Referer"] = ref
    for _ in range(3):
        if not safe_url(url): raise Skip("رابط غير مسموح أو لا يمكن حلّه")
        r = sess.get(url, headers=hdrs, timeout=(5, 9), allow_redirects=False, stream=True)
        try:
            if r.is_redirect: url = up.urljoin(url, r.headers.get("location", "")); continue
            body = b""
            for chunk in r.iter_content(65536):
                body += chunk
                if len(body) >= MAX_BYTES or time.time() > deadline: break
            text = body.decode("utf-8", "ignore")
            low = {k.lower(): v for k, v in r.headers.items()}
            if r.status_code in (403, 429, 503) and (low.get("cf-mitigated") == "challenge" or "Just a moment" in text[:5000] or "challenge-platform" in text):
                raise Skip("الصفحة محمية بتحدي Cloudflare")
            if r.status_code >= 400: raise Skip(f"رد الموقع HTTP {r.status_code}")
            return text, url
        finally: r.close()
    raise Skip("تحويلات كثيرة جداً")

def probe_all(sess, found, ua):
    n = 0
    for it in found.values():
        if it["kind"] != "hls" or n >= 5: continue
        n += 1
        if not safe_url(it["url"]): continue
        p = up.urlparse(it["ref"])
        h = {"User-Agent": ua, "Accept": "*/*", "Referer": it["ref"], "Origin": f"{p.scheme}://{p.netloc}"}
        try:
            r = sess.get(it["url"], headers=h, timeout=(5, 6), stream=True, allow_redirects=False)
            code = r.status_code
            head = next(r.iter_content(65536), b"") if code == 200 else b""
            r.close()
        except Exception: continue
        if 300 <= code < 400: continue
        if code == 200 and head.lstrip(b"\xef\xbb\xbf \r\n").startswith(b"#EXTM3U"):
            it["verified"] = True
            hs = sorted({int(x) for x in re.findall(rb"RESOLUTION=\d+x(\d+)", head)}, reverse=True)
            if hs and not it["quality"]: it["quality"] = " / ".join(f"{x}p" for x in hs[:3])
        else: it["verified"] = False

ENDED_AR = ("انتهت", "انتهى", "منتهية", "منتهي", "انتهاء البث", "البث انتهى")
ENDED_EN = re.compile(r"\b(ended|finished|full[- ]?time|match over|stream ended)\b", re.I)

def check_ended(html):
    m = re.search(r"<title[^>]*>(.*?)</title>", html[:20000], re.I | re.S)
    title = (m.group(1) if m else "").strip()
    for w in ENDED_AR:
        if w in title: return w
    m2 = ENDED_EN.search(title)
    return m2.group(0) if m2 else None

async def probe_one(r, ua):
    exe = shutil.which("ffprobe")
    if not exe or r["kind"] == "wss": return
    loop = asyncio.get_running_loop()
    if not await loop.run_in_executor(None, safe_url, r["url"]): return
    hdr = f"Referer: {r['ref']}\r\nUser-Agent: {r.get('ua') or ua}\r\n"
    rc, out, _ = await _run([exe, "-v", "error", "-print_format", "json", "-show_streams",
                             "-protocol_whitelist", "http,https,tcp,tls,crypto",
                             "-timeout", "8080000", "-headers", hdr, r["url"]], 16)
    if rc != 0 or not out: return
    try: d = json.loads(out)
    except ValueError: return
    sts = d.get("streams") or []
    v = next((x for x in sts if x.get("codec_type") == "video"), None)
    if not v: return
    r["probe"] = {"codec": v.get("codec_name", "?"), "h": v.get("height"), "n": len(sts)}
    if r.get("verified") is None: r["verified"] = True
    if not r.get("quality") and v.get("height"): r["quality"] = f"{v['height']}p"



import subprocess

KORA_MATCH_RE = re.compile(r"[?&]m=(\d+)", re.I)
KORA_API_RE = re.compile(r"cdn\.kora-api\.org/api/v1/matche/(\d+)", re.I)

def _extract_kora_api_channels(page_url, html_text, ua):
    m = KORA_API_RE.search(html_text) or KORA_MATCH_RE.search(page_url) or KORA_MATCH_RE.search(html_text)
    if not m:
        return []
    mid = m.group(1)
    start = html_text.find("(function(_0x38551c,")
    end_mark = "return _0x3bc0();}"
    end = html_text.find(end_mark, start)
    if start < 0 or end < 0:
        return []
    block = html_text[start : end + len(end_mark)]

    try:
        import requests
        parsed_page = up.urlparse(page_url)
        origin = f"{parsed_page.scheme}://{parsed_page.netloc}" if parsed_page.netloc else "https://robotiva.online"
        ref_hdr = page_url if page_url.startswith("http") else f"{origin}/"
        api_url = f"https://cdn.kora-api.org/api/v1/matche/{mid}?t={int(time.time() * 1000)}"
        r = requests.get(
            api_url,
            headers={"User-Agent": ua, "Referer": ref_hdr, "Origin": origin, "Accept": "*/*"},
            timeout=10,
        )
        raw_payload = (r.text or "").strip()
        if not raw_payload:
            return []

        js_runner = f"""
        const vm = require("vm");
        const sandbox = {{
            crypto: globalThis.crypto, Uint8Array, TextDecoder, TextEncoder,
            atob, btoa, console, Math, JSON, Array, String, Object, Error, parseInt, Date
        }};
        sandbox.window = sandbox;
        sandbox.globalThis = sandbox;
        vm.createContext(sandbox);
        vm.runInContext({json.dumps(block)}, sandbox);
        sandbox.kfDecode({json.dumps(raw_payload)}).then(
            o => console.log(JSON.stringify(o)),
            e => {{ console.error(e); process.exit(1); }}
        );
        """
        if not shutil.which("node"):  # STADIUM-NODE-GUARD: node غير متاح على أندرويد
            print("[engine] node غير متاح على الجهاز — تخطّي فك قنوات Kora API (باقي طرق الاستخراج تعمل)", flush=True)
            return []
        proc = subprocess.run(["node", "-e", js_runner], text=True, capture_output=True, timeout=15)
        if proc.returncode != 0 or not proc.stdout.strip():
            return []

        data = json.loads(proc.stdout)
        match_obj = data.get("match") if isinstance(data, dict) and isinstance(data.get("match"), dict) else data
        if not isinstance(match_obj, dict):
            return []

        channels = match_obj.get("channels") or match_obj.get("streams") or []
        edges = match_obj.get("edges") or ["a11", "a12", "a13"]
        edge_domain = (match_obj.get("edge_domain") or "kora-plus.li").strip().lstrip(".")
        out = []

        for ch in channels:
            if not isinstance(ch, dict):
                continue
            ctype = (ch.get("type") or "").strip().lower()
            link = (ch.get("link") or "").strip()
            ch_code = (ch.get("ch") or "").strip()
            name = (ch.get("server_name") or ch_code or "قناة").strip()

            if link.startswith(("http://", "https://")):
                out.append({
                    "url": link,
                    "kind": kind_of(link) or "iframe",
                    "quality": name,
                    "ref": ref_hdr,
                    "ua": ua,
                    "depth": 0,
                    "source": "kora-api",
                    "verified": None,
                })
            elif ctype == "custom" and ch_code:
                for ed in edges[:2]:
                    ed_s = str(ed).strip()
                    if not ed_s:
                        continue
                    furl = f"https://{ed_s}.{edge_domain}/frame.php?{up.urlencode({'ch': ch_code, 'p': 12})}"
                    out.append({
                        "url": furl,
                        "kind": "iframe",
                        "quality": f"{name} ({ed_s})",
                        "ref": ref_hdr,
                        "ua": ua,
                        "depth": 0,
                        "source": "kora-api-edge",
                        "verified": None,
                    })
        return out
    except Exception as ex:
        warn(f"kora-api error: {ex}")
        return []

def scan(page, ua):
    try:
        import requests
        from bs4 import BeautifulSoup
    except ImportError as e:
        return {"found": [], "notes": [f"مكتبة ناقصة ({e.name}). نفّذ: pip install requests beautifulsoup4"]}
    t_end = time.time() + SCAN_BUDGET
    sess = requests.Session()
    found, notes, seen = {}, [], {page}
    ended = None
    queue, pages = [(page, "", 0)], 0
    while queue and pages < MAX_PAGES and time.time() < t_end:
        url, ref, depth = queue.pop(0)
        pages += 1
        try:
            text, final = fetch(sess, url, ref, ua, t_end)
        except Skip as e:
            notes.append(f"{host(url)}: {e}")
            continue
        except requests.exceptions.SSLError:
            notes.append(f"{host(url)}: شهادة SSL غير صالحة")
            continue
        except requests.RequestException:
            notes.append(f"{host(url)}: تعذر الاتصال أو انتهت المهلة")
            continue
        if depth == 0 and ended is None:
            ended = check_ended(text)
        # لقاح #256: clean_koora_manifest مخصص للـ m3u8، ليس HTML
        # (كان يُستدعى هنا على HTML دون فائدة)
        blob = deobf(text)
        if depth == 0:
            for item in _extract_kora_api_channels(final, text, ua):
                u_item = item["url"]
                if len(found) < MAX_FOUND and u_item not in found and not NOISE.search(u_item):
                    found[u_item] = item

        for u, k in media_in(blob, final): add(found, u, k, final, depth)
        try: soup = BeautifulSoup(text, "html.parser")
        except Exception: continue
        for t in soup.find_all(["video", "source"]):
            s = t.get("src") or t.get("data-src")
            if not s: continue
            u = up.urljoin(final, s.strip())
            k = kind_of(u) or ("hls" if "mpegurl" in (t.get("type") or "").lower() else None)
            if k: add(found, u, k, final, depth)
        if depth < MAX_DEPTH:
            for f in frames_in(soup, blob, final):
                if f not in seen:
                    seen.add(f)
                    queue.append((f, final, depth + 1))
    probe_all(sess, found, ua)

    # STADIUM-285: If BFS found nothing useful, try Playwright fallback
    has_usable = any(v.get("verified") is not False for v in found.values())
    if not has_usable and playwright_available():
        info("BFS found nothing — trying Playwright fallback")
        try:
            pw_results, pw_err = playwright_intercept(page, ua, wait=15)
            if pw_results:
                for r in pw_results:
                    if r["url"] not in found:
                        found[r["url"]] = r
                info(f"Playwright added {len(pw_results)} streams")
            if pw_err:
                notes.append(f"Playwright: {pw_err}")
        except Exception as e:
            notes.append(f"Playwright failed: {type(e).__name__}: {str(e)[:100]}")

    print("===JSON_START===")
    print(json.dumps(list(found.values()), ensure_ascii=False, default=str))
    print("===JSON_END===")

    return {"found": list(found.values()), "notes": notes, "pages": pages, "ended": ended}

async def _run(cmd, timeout):
    try: p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as e: return None, b"", str(e)
    try: out, err_b = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        try: p.kill()
        except ProcessLookupError: pass
        await p.wait()
        return None, b"", "انتهت المهلة"
    return p.returncode, out, err_b.decode("utf-8", "ignore")

def _lastline(s):
    lines = [x.strip() for x in s.splitlines() if x.strip()]
    return lines[-1][:160] if lines else "فشل بلا رسالة"

def _ytdlp_inproc(page, ua):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 10,
            "skip_download": True, "http_headers": {"User-Agent": ua, "Referer": page}}
    with yt_dlp.YoutubeDL(opts) as y:
        return y.sanitize_info(y.extract_info(page, download=False))

async def via_ytdlp(page, ua):
    if not importlib.util.find_spec("yt_dlp"): return [], "yt-dlp غير مثبّت"
    try:
        data = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(None, _ytdlp_inproc, page, ua), TOOL_BUDGET)
    except asyncio.TimeoutError: return [], "yt-dlp: انتهت المهلة"
    except Exception as e: return [], "yt-dlp: " + str(e).splitlines()[-1][:160]
    if data.get("_type") == "playlist": data = (data.get("entries") or [{}])[0] or {}
    fmts = data.get("formats") or ([data] if data.get("url") else [])
    res = []
    for f in fmts[-MAX_RESULTS:]:
        u = f.get("url") or ""
        if not u.startswith(("http://", "https://")): continue
        proto, ext = f.get("protocol", ""), f.get("ext", "")
        kind = "hls" if "m3u8" in proto else ("flv" if ext == "flv" else ("mp4" if ext in ("mp4", "webm") else (kind_of(u) or "hls")))
        hd = f.get("http_headers") or {}
        h = f.get("height")
        res.append({"url": u, "kind": kind, "quality": f"{h}p" if h else (f.get("format_note") or ""),
                    "ref": hd.get("Referer") or page, "ua": hd.get("User-Agent") or ua,
                    "depth": 0, "source": "yt-dlp", "verified": None})
    return res, (None if res else "yt-dlp: لا توجد صيغ قابلة للتشغيل")

async def via_streamlink(page, ua):
    if shutil.which("streamlink"): base = [shutil.which("streamlink")]
    elif importlib.util.find_spec("streamlink_cli"): base = [sys.executable, "-m", "streamlink_cli"]
    else: return [], "streamlink غير مثبّت"
    rc, out, err_s = await _run(base + ["--json", "--http-header", f"User-Agent={ua}",
                                        "--http-header", f"Referer={page}", page], TOOL_BUDGET)
    if not out: return [], "streamlink: " + _lastline(err_s)
    try: data = json.loads(out)
    except ValueError: return [], "streamlink: رد غير مفهوم"
    if data.get("error"): return [], "streamlink: " + str(data["error"])[:160]
    res = []
    for name, s in (data.get("streams") or {}).items():
        s = s or {}
        u = s.get("url") or ""
        if name in ("best", "worst") or not u.startswith(("http://", "https://")): continue
        hd = s.get("headers") or {}
        res.append({"url": u, "kind": kind_of(u) or ("hls" if s.get("type") == "hls" else "mp4"),
                    "quality": name, "ref": hd.get("Referer") or page, "ua": hd.get("User-Agent") or ua,
                    "depth": 0, "source": "streamlink", "verified": None})
    return res, (None if res else "streamlink: لا توجد بثوث")

def _jerr(msg, status=400): return web.json_response({"error": msg}, status=status)

async def handle_extract(request):
    page = request.query.get("url", "").strip()
    if not re.match(r"^https?://\S+$", page, re.I): return _jerr("أدخل رابط صفحة صحيحاً")
    tools = request.query.get("tools", "1") != "0"
    ua = request.headers.get("User-Agent") or DEFAULT_UA
    loop, t0 = asyncio.get_running_loop(), time.time()
    async with request.app["ex_sem"]:
        try:
            res = await asyncio.wait_for(loop.run_in_executor(request.app["ex_pool"], scan, page, ua), SCAN_BUDGET + 15)
        except asyncio.TimeoutError: res = {"found": [], "notes": ["انتهت مهلة فحص الصفحة"]}
        except Exception as e: res = {"found": [], "notes": [f"خطأ داخلي: {e}"]}
        found, notes = list(res["found"]), list(res["notes"])
        if tools and not any(r["kind"] != "wss" for r in found):
            outs = await asyncio.gather(via_ytdlp(page, ua), via_streamlink(page, ua), return_exceptions=True)
            for o in outs:
                if isinstance(o, Exception): notes.append(f"أداة: {o}")
                else:
                    items, note = o
                    found += items
                    if note: notes.append(note)
    uniq = {}
    for r in found: uniq.setdefault(r["url"], r)
    out = sorted(uniq.values(), key=lambda r: (r["verified"] is False, PRI.get(r["kind"], 9), -_qnum(r["quality"]), r["depth"]))[:MAX_RESULTS]
    for r in out: r.setdefault("ua", ua)

    if request.query.get("deep", "1") != "0" and shutil.which("ffprobe"):
        await asyncio.gather(*[probe_one(r, ua) for r in out[:4]], return_exceptions=True)
        out.sort(key=lambda r: (r["verified"] is False, PRI.get(r["kind"], 9), -_qnum(r["quality"]), r["depth"]))

    return web.json_response({"page": page, "results": out, "notes": notes[:8],
                              "took": round(time.time() - t0, 1), "ended": res.get("ended")})

async def _startup(app):
    app["ex_sem"] = asyncio.Semaphore(2)
    app["ex_pool"] = ThreadPoolExecutor(max_workers=3, thread_name_prefix="extract")

async def _cleanup(app):
    app["ex_pool"].shutdown(wait=False, cancel_futures=True)

def register(app):
    app.on_startup.append(_startup)
    app.on_cleanup.append(_cleanup)
    app.router.add_get("/api/extract", handle_extract)

def playwright_available():
    return bool(CHROMIUM_BIN and importlib.util.find_spec("playwright"))

def playwright_intercept(page_url, ua, wait=25):
    if not playwright_available():
        warn("Playwright غير مثبت أو Chromium غير موجود — تخطي")
        return [], "not installed"

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        return [], str(e)

    info(f"Playwright (wait={wait}s, Smart AI Intercept)...")
    captured, seen = [], set()

    def add_pw(url, tag, kind=None, quality=""):
        if not url or url in seen or NOISE.search(url) or IMAGE_NOISE.search(url): return
        url = url.strip().rstrip(".,;)'\"")
        if not url.lower().startswith(("http://", "https://", "ws://", "wss://")): return
        k = kind or kind_of(url) or ("hls" if ".m3u8" in url.lower() else ("wss" if url.startswith(("ws://", "wss://")) else ("mp4" if ".mp4" in url.lower() else None)))
        if not k: return
        seen.add(url)
        captured.append({"url": url, "kind": k, "quality": quality, "ref": page_url,
                         "ua": ua, "depth": 0, "source": tag, "verified": None})

    def extract_urls_from_text(text):
        urls = []
        for m in re.finditer(r'(?:https?:)?//[^\s"\'\\<>]+?\.(?:m3u8|mpd|m4s|ts|mp4|webm|flv)(?:[^\s"\'\\<>]*)', text, re.I):
            urls.append(m.group(0))
        for m in re.finditer(r'[?&](?:url|src|stream|hls|dash|manifest|playlist|video|source|file|path)=([^&\s"\'<>]+)', text, re.I):
            u = up.unquote(m.group(1))
            if u.startswith(('http://', 'https://')): urls.append(u)
        for m in re.finditer(r'["\'](?:url|src|hls|dash|manifest|playlist|stream|video|file|path)["\']\s*:\s*["\']([^"\']+)["\']', text, re.I):
            u = m.group(1).replace('\\/', '/')
            if u.startswith(('http://', 'https://')): urls.append(u)
        return urls

    def _extract_recursive(obj):
        urls = []
        if isinstance(obj, dict):
            for v in obj.values(): urls.extend(_extract_recursive(v))
        elif isinstance(obj, list):
            for item in obj: urls.extend(_extract_recursive(item))
        elif isinstance(obj, str) and obj.startswith(("http://", "https://")):
            if any(x in obj.lower() for x in [".m3u8", ".mpd", ".m4s", ".ts", ".mp4", ".webm", ".flv", "manifest", "playlist", "stream", "video", "hls", "dash"]):
                urls.append(obj)
        return urls

    def process_response(resp):
        try:
            url = resp.url
            if not url: return
            add_pw(url, "pw-req")
            ct = ""
            try: ct = (resp.headers.get("content-type") or "").lower()
            except Exception: pass
            if any(x in url.lower() for x in [".m3u8", ".mpd", ".m4s", ".ts", ".mp4", ".flv", "manifest", "playlist", "stream"]):
                add_pw(url, "pw-req")
            if "mpegurl" in ct or "vnd.apple.mpegurl" in ct:
                add_pw(url, "pw-manifest", "hls")
                return
            try:
                body = resp.body()
                text = body.decode("utf-8", "ignore")
                if text:
                    for u in extract_urls_from_text(text):
                        add_pw(u, "pw-body")
                    if "json" in ct or text.lstrip().startswith(("{", "[")):
                        try:
                            parsed = json.loads(text)
                            for u in _extract_recursive(parsed):
                                add_pw(u, "pw-json-deep")
                        except Exception: pass
            except Exception: pass
        except Exception: pass

    def try_click_tabs(pg):
        try:
            for frame in pg.frames:
                if frame == pg.main_frame: continue
                try:
                    play_selectors = [
                        'button[class*="play"]', 'button[aria-label*="play"]',
                        '.vjs-big-play-button', '.jw-icon-playback', '.jw-icon-play',
                        '.plyr__control--play', 'button:has-text("Play")', 'button:has-text("PLAY")',
                        '.play-button', '#play-btn', '[data-play]', '.play-icon',
                    ]
                    for sel in play_selectors:
                        try:
                            el = frame.query_selector(sel)
                            if el and el.is_visible():
                                el.click(force=True, timeout=2000)
                                time.sleep(2)
                                return True
                        except Exception: pass
                except Exception: pass
        except Exception: pass

        selectors = [
            'button[class*="play"]', 'a[class*="play"]', '#play-button',
            '.vjs-big-play-button', '[aria-label*="play"]', '[title*="play"]',
            '.play-btn', '#player', 'button:has-text("Play")', 'button:has-text("PLAY")',
        ]
        for sel in selectors:
            try:
                els = pg.query_selector_all(sel)
                for el in els[:3]:
                    try:
                        if el.is_visible():
                            el.click(force=True, timeout=2000)
                            time.sleep(1.5)
                            return True
                    except Exception: pass
            except Exception: pass
        return False

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=CHROMIUM_BIN, headless=True,
                args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
                      "--disable-setuid-sandbox", "--disable-web-security",
                      "--ignore-certificate-errors", "--incognito", "--mute-audio",
                      "--headless=old", "--single-process", "--no-zygote",
                      "--js-flags=--max-old-space-size=256",
                      "--renderer-process-limit=1",
                      "--disable-features=site-per-process,IsolateOrigins,Translate,BackForwardCache",
                      "--disable-extensions", "--disable-component-update", "--disable-sync",
                      "--disable-background-networking", "--disable-default-apps", "--disable-breakpad",
                      "--no-first-run", "--no-default-browser-check"]
            )
            ctx = browser.new_context(user_agent=ua, viewport={"width": 412, "height": 915},
                                       ignore_https_errors=True,
                                       extra_http_headers={"Referer": page_url})
            pg = ctx.new_page()
            pg.on("request", lambda r: add_pw(r.url, "pw-req"))
            pg.on("response", lambda r: process_response(r))
            pg.on("websocket", lambda ws: add_pw(ws.url, "pw-ws", "wss"))

            pg.goto(page_url, wait_until="domcontentloaded", timeout=60000)
            time.sleep(5)
            for _ in range(3):
                try_click_tabs(pg)
                time.sleep(5)
            time.sleep(min(10, max(1, wait)))
            browser.close()

        ok(f"playwright: captured {len(captured)} unique streams")
        return captured, None
    except Exception as e:
        err(f"playwright: {type(e).__name__}: {str(e)[:200]}")
        return [], str(e)


if __name__ == "__main__":
    args = sys.argv[1:]
    page_arg = ""
    ua_arg = DEFAULT_UA
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--ua" and i + 1 < len(args):
            ua_arg = args[i + 1]
            i += 2
            continue
        if not a.startswith("-") and a.startswith(("http://", "https://")):
            page_arg = a
        i += 1
    if page_arg:
        scan(page_arg, ua_arg)

# --- SURGICAL_GUARD_EXTRACTOR ---
import subprocess as _sp

def _dedupe_urls(urls):
    seen = set()
    out = []
    for u in (urls or []):
        s = (u or '').strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out

def _safe_node_vm_run(js_code: str, timeout: float = 4.0, max_chars: int = 65536):
    if not js_code or len(js_code) > max_chars:
        return ''
    try:
        res = _sp.run(
            ['node', '-e', js_code],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return (res.stdout or '').strip()
    except Exception:
        return ''
