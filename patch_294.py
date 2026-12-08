#!/usr/bin/env python3
"""Patch #294: Unified Extraction Bridge (Termux script ↔ App)."""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
SRV = BASE / "app/src/main/assets/srv"
STATIC = SRV / "static"
APP = SRV / "app.py"
EXT = STATIC / "extractor.js"
SCRIPT = pathlib.Path.home() / "extract_all.py"

baks = []
def backup(p):
    if p.exists():
        b = p.with_suffix(p.suffix + f".bak_{TS}")
        shutil.copy2(p, b)
        baks.append((p, b))
        print(f"💾 {b.name}")

def die(msg):
    print(f"❌ {msg}")
    for orig, bak in baks:
        if bak.exists(): shutil.copy2(bak, orig)
    print("   ↩ rollback")
    sys.exit(1)

# ═══════════════════════════════════════════════════════════════
# 1) app.py — add 3 endpoints
# ═══════════════════════════════════════════════════════════════
backup(APP)
s = APP.read_text(encoding="utf-8")

if "/api/extract/imported" in s:
    print("   ⊘ app.py already has import endpoints")
else:
    # Storage + endpoints block (inserted before _diag_extra)
    BLOCK = '''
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

'''
    # Insert before def _diag_extra()
    anchor = "def _diag_extra():"
    if anchor not in s:
        die("app.py: _diag_extra anchor not found")
    s = s.replace(anchor, BLOCK + anchor, 1)

    # Register routes
    route_anchor = "    _register_live_capture_routes(app)"
    if route_anchor not in s:
        die("app.py: route anchor not found")
    routes = '''    _register_live_capture_routes(app)
    app.router.add_post("/api/extract/import", handle_extract_import)
    app.router.add_get("/api/extract/imported", handle_extract_imported)
    app.router.add_post("/api/extract/imported/clear", handle_extract_imported_clear)
'''
    s = s.replace(route_anchor, routes.rstrip(), 1)

    APP.write_text(s, encoding="utf-8")
    print("   ✓ app.py: 3 endpoints added")

# ═══════════════════════════════════════════════════════════════
# 2) extractor.js — add "📥 جلب من Termux" button + display
# ═══════════════════════════════════════════════════════════════
backup(EXT)
s = EXT.read_text(encoding="utf-8")

if "STADIUM-294" in s:
    print("   ⊘ extractor.js already has STADIUM-294")
else:
    JS_ADDITION = '''
// ═══ STADIUM-294: Import from Termux ═══
(function () {
    "use strict";
    try {
        if (typeof E !== "function" || typeof modal === "undefined" || !modal) return;
        const row2 = modal.querySelector(".exin-row2");
        if (!row2) return;

        const importBtn = document.createElement("button");
        importBtn.id = "exImport";
        importBtn.className = "btn";
        importBtn.style.cssText = "background:linear-gradient(135deg,#10b981,#065f46);color:#fff;border:0;margin-top:6px;width:100%;";
        importBtn.innerHTML = "📥 جلب من Termux <span id='exImportBadge' style='display:none;background:#fff;color:#065f46;border-radius:99px;padding:1px 7px;font-size:11px;margin-inline-start:6px;font-weight:800;'>0</span>";
        row2.after(importBtn);

        // Update badge on modal open
        async function refreshBadge() {
            try {
                const r = await fetch("/api/extract/imported", { cache: "no-store" });
                const d = await r.json();
                const badge = E("exImportBadge");
                if (badge) {
                    if (d && d.count > 0) {
                        badge.textContent = d.count;
                        badge.style.display = "inline-block";
                    } else {
                        badge.style.display = "none";
                    }
                }
            } catch (e) {}
        }
        refreshBadge();
        // Refresh on open
        const _origOpen = openM;
        window.__exRefreshBadge = refreshBadge;

        // Poll badge every 5s while modal open
        setInterval(() => {
            if (modal.classList.contains("on")) refreshBadge();
        }, 5000);

        importBtn.onclick = async function () {
            try {
                const r = await fetch("/api/extract/imported", { cache: "no-store" });
                const d = await r.json();
                if (!d || !d.ok) throw new Error("رد غير صالح");
                const items = d.items || [];
                if (!items.length) {
                    show('<div class="exn">لا توجد نتائج مستوردة بعد.</div><div class="exn" style="text-align:right;font-size:12px;line-height:1.9;">' +
                        '📋 <b>الخطوات:</b><br>' +
                        '1. اذهب إلى Termux<br>' +
                        '2. شغّل: <code style="background:#000;padding:2px 6px;border-radius:4px;">~/extract_all.py</code><br>' +
                        '3. الصق رابط الصفحة عند الطلب<br>' +
                        '4. انتظر 60-120 ثانية<br>' +
                        '5. ارجع هنا واضغط "📥" مرة أخرى' +
                        '</div>');
                    return;
                }
                // Convert to results format
                results = items.map(function (s) {
                    return {
                        url: s.url,
                        kind: s.kind || "hls",
                        quality: s.quality || "",
                        source: s.source || "termux",
                        verified: s.verified,
                        ref: s.ref || "",
                        ua: s.ua || navigator.userAgent,
                        found_at: s.found_at || (Date.now() / 1000 | 0),
                        expires_in: s.expires_in || 3600,
                        depth: 0
                    };
                });
                const ago = d.age_sec != null ? ` (قبل ${Math.round(d.age_sec)}ث)` : "";
                const host = (function(){ try { return new URL(d.page).hostname; } catch(e) { return d.page || "?"; } })();
                const header = '<div class="exl" style="background:linear-gradient(135deg,#065f46,#10b981);color:#fff;padding:8px 12px;border-radius:10px;font-weight:800;">' +
                    '✅ ' + results.length + ' رابط من Termux' + ago +
                    '<div style="font-size:11px;opacity:.9;margin-top:2px;">من: ' + X(host) + ' · نوع: ' + X(d.kind || "auto") + '</div>' +
                    '</div>';
                show(header + results.map(card).join(""));
                if (typeof toast === "function") toast("تم جلب " + results.length + " رابط", "ok");
            } catch (e) {
                show('<div class="exn err">تعذر الجلب: ' + X(e.message || e) + '</div>' +
                     '<div class="exn" style="font-size:12px;">تأكد أن خادم التطبيق يعمل (الشاشة الرئيسية).</div>');
            }
        };
    } catch (e) {
        console.warn("[STADIUM-294] import button setup failed:", e);
    }
})();
'''
    idx = s.rfind("})();")
    if idx < 0:
        die("extractor.js: closing IIFE not found")
    s = s[:idx] + JS_ADDITION + "\n" + s[idx:]
    EXT.write_text(s, encoding="utf-8")
    print("   ✓ extractor.js: 📥 button added")

# ═══════════════════════════════════════════════════════════════
# 3) extract_all.py — unified Termux script
# ═══════════════════════════════════════════════════════════════
UNIFIED = r'''#!/usr/bin/env python3
"""
extract_all.py — STADIUM Unified Extractor (v3.0)
=================================================
Auto-detects site type (siiir / robotiva / generic).
Extracts HLS streams using Playwright + Chromium.
Pushes results directly to StadiumApp server.

Usage:
    ~/extract_all.py                          # interactive prompt
    ~/extract_all.py "https://..."            # direct URL
    ~/extract_all.py --clear                  # clear server state only
    ~/extract_all.py --list                   # show current imports
"""
import os, sys, re, json, time, shutil, socket
import urllib.request, urllib.parse as up

# ═══════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════
SERVER = "http://127.0.0.1:8000"
ENDPOINT_CLEAR = SERVER + "/api/extract/imported/clear"
ENDPOINT_IMPORT = SERVER + "/api/extract/import"
ENDPOINT_LIST = SERVER + "/api/extract/imported"

os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH",
                      shutil.which("node") or "/data/data/com.termux/files/usr/bin/node")
_bp = os.path.expanduser("~/.cache/ms-playwright"); os.makedirs(_bp, exist_ok=True)
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", _bp)
os.environ.setdefault("PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", "1")

CHROMIUM = (os.environ.get("CHROMIUM_BIN")
            or shutil.which("chromium")
            or shutil.which("chromium-browser")
            or shutil.which("google-chrome"))

UA = ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36")

DIAG = os.path.expanduser("~/extract_all_diag")
os.makedirs(DIAG, exist_ok=True)
BACKUP_JSON = "/sdcard/Download/stadium_links_backup.json"

# ═══════════════════════════════════════════════════════════════
# COLORS
# ═══════════════════════════════════════════════════════════════
class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"

def banner():
    print()
    print(f"{C.CYAN}╔═══════════════════════════════════════════════════════════════╗{C.RESET}")
    print(f"{C.CYAN}║{C.BOLD}{C.WHITE}      🏟️  STADIUM UNIFIED EXTRACTOR v3.0                    {C.RESET}{C.CYAN}║{C.RESET}")
    print(f"{C.CYAN}║{C.DIM}      Auto-detects: siiir / robotiva / generic HLS          {C.RESET}{C.CYAN}║{C.RESET}")
    print(f"{C.CYAN}╚═══════════════════════════════════════════════════════════════╝{C.RESET}")
    print()

def log(msg, level="info"):
    t = f"{time.time()-T0:6.1f}s"
    if level == "ok":
        print(f"{C.GREEN}[{t}] ✓ {msg}{C.RESET}", flush=True)
    elif level == "err":
        print(f"{C.RED}[{t}] ✗ {msg}{C.RESET}", flush=True)
    elif level == "warn":
        print(f"{C.YELLOW}[{t}] ⚠ {msg}{C.RESET}", flush=True)
    elif level == "step":
        print(f"{C.BOLD}{C.CYAN}[{t}] ▶ {msg}{C.RESET}", flush=True)
    elif level == "url":
        print(f"{C.GREEN}[{t}]   ✓ {msg}{C.RESET}", flush=True)
    else:
        print(f"{C.DIM}[{t}]{C.RESET} {msg}", flush=True)

T0 = time.time()

# ═══════════════════════════════════════════════════════════════
# SERVER COMMUNICATION
# ═══════════════════════════════════════════════════════════════
def server_alive():
    try:
        req = urllib.request.Request(SERVER + "/api/health", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False

def clear_server():
    if not server_alive():
        return False
    try:
        req = urllib.request.Request(ENDPOINT_CLEAR, data=b"{}", method="POST",
                                      headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status == 200
    except Exception as e:
        log(f"clear_server error: {e}", "warn")
        return False

def post_to_server(payload):
    if not server_alive():
        return False, "server not running"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(ENDPOINT_IMPORT, data=body, method="POST",
                                  headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                resp = json.loads(r.read().decode())
                return True, resp
        except Exception as e:
            if attempt < 2:
                time.sleep(2)
            else:
                return False, str(e)
    return False, "unknown"

def list_server():
    try:
        req = urllib.request.Request(ENDPOINT_LIST, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        return {"ok": False, "error": str(e)}

# ═══════════════════════════════════════════════════════════════
# SITE DETECTION
# ═══════════════════════════════════════════════════════════════
def detect_site(url):
    low = url.lower()
    if "sirtv" in low or "siiir" in low:
        return "siiir"
    if "robotiva" in low or "golygoals" in low or "kora-plus" in low:
        return "robotiva"
    return "generic"

# ═══════════════════════════════════════════════════════════════
# EXTRACTION — COMMON
# ═══════════════════════════════════════════════════════════════
MEDIA_RE = re.compile(
    r"""["']?(https?://[^\s"'<>\\]+?(?:\.m3u8|\.mpd|\.mp4|\.flv|\.ts|/v1/segment/|_hlv)[^\s"'<>\\]*)["']?""",
    re.I)

def kind_of(u):
    ul = u.lower()
    if ".m3u8" in ul or "_hlv" in ul: return "hls"
    if ".mpd" in ul: return "mpd"
    if ".flv" in ul: return "flv"
    if ".mp4" in ul: return "mp4"
    if ".ts" in ul or "/v1/segment/" in ul: return "ts"
    return "hls"

def quality_of(u):
    m = re.search(r"(?<![0-9])(2160|1440|1080|720|576|480|360|240)(?:p)?(?![0-9])", u)
    if m: return m.group(1) + "p"
    for tag, q in [("_uhd", "4K"), ("_fhd", "1080p"), ("_hd", "720p"), ("_sd", "480p")]:
        if tag in u.lower(): return q
    return ""

class Results:
    def __init__(self):
        self.items = {}
        self.iframes = []

    def add(self, url, ref="", source="unknown", page_url=""):
        if not url: return
        url = url.strip().rstrip(".,;)'\"")
        if not url.startswith(("http://", "https://", "ws://", "wss://")): return
        if url in self.items: return
        self.items[url] = {
            "url": url,
            "kind": kind_of(url),
            "quality": quality_of(url),
            "ref": ref or page_url,
            "ua": UA,
            "source": source,
            "verified": None,
            "expires_in": 3500,
            "found_at": time.time(),
        }
        log(url[:100], "url")

    def add_iframe(self, url):
        if url and url not in self.iframes:
            self.iframes.append(url)

# ═══════════════════════════════════════════════════════════════
# EXTRACTION — PLAYWRIGHT
# ═══════════════════════════════════════════════════════════════
def build_browser(p):
    return p.chromium.launch(
        executable_path=CHROMIUM, headless=True,
        args=[
            "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
            "--disable-setuid-sandbox", "--disable-web-security",
            "--ignore-certificate-errors", "--incognito", "--mute-audio",
            "--headless=old", "--single-process", "--no-zygote",
            "--js-flags=--max-old-space-size=256",
            "--renderer-process-limit=1",
            "--disable-features=site-per-process,IsolateOrigins,Translate",
            "--disable-extensions", "--disable-sync",
            "--disable-background-networking",
            "--no-first-run", "--no-default-browser-check",
        ]
    )

def click_play_all_frames(pg):
    sels = [
        'button[class*="play"]', 'a[class*="play"]', '#play-button',
        '.vjs-big-play-button', '.jw-icon-playback', '.plyr__control--play',
        '[aria-label*="play"]', '[title*="play"]', '.play-btn',
        'button:has-text("Play")', 'button:has-text("تشغيل")',
        'video', '[role="button"]',
    ]
    clicked = []
    for frame in pg.frames:
        for sel in sels:
            try:
                for el in frame.query_selector_all(sel)[:2]:
                    if el.is_visible():
                        try:
                            el.click(force=True, timeout=1500)
                            clicked.append(sel)
                            time.sleep(1.2)
                        except Exception:
                            pass
                        break
            except Exception:
                pass
    return clicked

def scan_html_for_streams(results, html, ref_url, label=""):
    for m in MEDIA_RE.finditer(html):
        u = m.group(1)
        results.add(u, ref=ref_url, source=f"html-{label}", page_url=ref_url)

def extract_with_playwright(url, site_type, results):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log("Playwright غير مثبت", "err")
        return False

    if not CHROMIUM:
        log("Chromium غير موجود", "err")
        return False

    captured = set()
    def on_response(resp):
        try:
            u = resp.url
            ct = (resp.headers.get("content-type") or "").lower()
            if MEDIA_RE.search(u) or "mpegurl" in ct:
                if u not in captured:
                    captured.add(u)
                    results.add(u, ref=PAGE_URL, source="pw-network", page_url=PAGE_URL)
        except Exception:
            pass

    with sync_playwright() as p:
        browser = build_browser(p)
        ctx = browser.new_context(
            user_agent=UA, viewport={"width": 412, "height": 915},
            ignore_https_errors=True,
            extra_http_headers={"Referer": PAGE_URL},
        )
        pg = ctx.new_page()
        pg.on("response", on_response)

        log("تحميل الصفحة الرئيسية…", "step")
        try:
            pg.goto(PAGE_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(6)
        except Exception as e:
            log(f"تحميل فشل: {e}", "err")

        # Site-specific strategy
        if site_type == "siiir":
            extract_siiir_logic(pg, results)
        elif site_type == "robotiva":
            extract_robotiva_logic(pg, results)
        else:
            extract_generic_logic(pg, results)

        # Visit all iframes
        log(f"زيارة {len(results.iframes)} iframe…", "step")
        for i, ifr in enumerate(results.iframes):
            try:
                pg.goto(ifr, wait_until="domcontentloaded", timeout=30000)
                time.sleep(5)
                scan_html_for_streams(results, pg.content(), ifr, f"iframe{i+1}")
                click_play_all_frames(pg)
                time.sleep(5)
                scan_html_for_streams(results, pg.content(), ifr, f"iframe{i+1}-after")
            except Exception as e:
                log(f"iframe #{i+1}: {str(e)[:80]}", "warn")

        browser.close()
    return True

def extract_siiir_logic(pg, results):
    """siiir.online/playerv5.php — extract iframe, visit it."""
    log("استراتيجية siiir…", "step")
    try:
        ifr = pg.evaluate("""() => {
            const e = document.querySelector('iframe[src*="playerv5"], iframe[src*="player"], iframe');
            return e ? e.src : null;
        }""")
        if ifr:
            results.add_iframe(ifr)
            log(f"iframe: {ifr[:100]}", "ok")
    except Exception as e:
        log(f"iframe extract: {e}", "warn")
    scan_html_for_streams(results, pg.content(), PAGE_URL, "main-html")
    click_play_all_frames(pg)
    time.sleep(15)

def extract_robotiva_logic(pg, results):
    """robotiva.online — iframe from DOM + server buttons + click each."""
    log("استراتيجية robotiva…", "step")
    # Initial iframe
    try:
        ifr = pg.evaluate("""() => {
            const e = document.querySelector('#playerContainer iframe, .player-iframe');
            return e ? e.src : null;
        }""")
        if ifr: results.add_iframe(ifr)
    except Exception: pass

    # Buttons
    try:
        buttons = pg.evaluate("""() => {
            return Array.from(document.querySelectorAll('.btn-server'))
                .map((b, i) => ({i, text: b.textContent.trim(), idx: b.dataset.index}));
        }""") or []
        log(f"اكتشاف {len(buttons)} سيرفر: {[b['text'] for b in buttons]}", "info")
        for btn in buttons:
            try:
                pg.click(f'.btn-server[data-index="{btn["idx"]}"]', timeout=3000)
                time.sleep(4)
                new_ifr = pg.evaluate("""() => {
                    const e = document.querySelector('#playerContainer iframe');
                    return e ? e.src : null;
                }""")
                if new_ifr: results.add_iframe(new_ifr)
            except Exception: pass
    except Exception: pass

def extract_generic_logic(pg, results):
    """Generic — scan DOM + iframes + video elements."""
    log("استراتيجية عامة…", "step")
    scan_html_for_streams(results, pg.content(), PAGE_URL, "main")
    try:
        iframes = pg.evaluate("""() => {
            return Array.from(document.querySelectorAll('iframe'))
                .map(f => f.src).filter(s => s && /^https?:/i.test(s));
        }""") or []
        for i in iframes[:10]:
            results.add_iframe(i)
    except Exception: pass
    try:
        videos = pg.evaluate("""() => {
            return Array.from(document.querySelectorAll('video, source'))
                .map(v => v.currentSrc || v.src).filter(s => s && /^https?:/i.test(s));
        }""") or []
        for v in videos:
            results.add(v, ref=PAGE_URL, source="video-el", page_url=PAGE_URL)
    except Exception: pass
    click_play_all_frames(pg)
    time.sleep(8)

# ═══════════════════════════════════════════════════════════════
# VERIFY
# ═══════════════════════════════════════════════════════════════
def verify_all(results):
    try:
        import requests
    except ImportError:
        return
    log("التحقق من الروابط…", "step")
    for u, info in list(results.items.items()):
        try:
            h = {"User-Agent": info["ua"], "Referer": info["ref"], "Accept": "*/*"}
            r = requests.get(u, headers=h, timeout=10, stream=True)
            head = next(r.iter_content(2048), b"") if r.status_code == 200 else b""
            r.close()
            if head.startswith(b"#EXTM3U"):
                info["verified"] = True
                log(f"✓ HLS: {u[:80]}", "ok")
            elif head[4:8] == b"ftyp" or head[:1] == b"\x47":
                info["verified"] = True
                log(f"✓ MP4/TS: {u[:80]}", "ok")
            else:
                info["verified"] = False
                log(f"✗ {u[:60]} (status={r.status_code}, head={head[:8].hex() if head else 'empty'})", "warn")
        except Exception as e:
            info["verified"] = False
            log(f"✗ {u[:60]}: {str(e)[:50]}", "warn")

# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════
def main():
    banner()

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]

    # --list mode
    if "--list" in flags:
        d = list_server()
        if not d.get("ok"):
            log(f"تعذر الاتصال: {d.get('error')}", "err")
            return
        items = d.get("items", [])
        if not items:
            log("لا توجد روابط مستوردة حالياً.", "warn")
            return
        print()
        print(f"{C.BOLD}📋 الروابط الحالية ({len(items)}):{C.RESET}")
        for i, it in enumerate(items, 1):
            v = "✓" if it.get("verified") else "✗" if it.get("verified") is False else "?"
            print(f"  [{v}] [{it.get('kind','?'):<4}] {it.get('url','')[:90]}")
        print()
        return

    # --clear mode
    if "--clear" in flags:
        if clear_server():
            log("تم مسح بيانات البث السابقة", "ok")
        else:
            log("تعذر المسح (الخادم غير متاح)", "err")
        return

    # Interactive prompt
    if args:
        global PAGE_URL
        PAGE_URL = args[0].strip()
    else:
        print(f"{C.YELLOW}🔗 أدخل رابط الصفحة:{C.RESET}")
        print(f"{C.DIM}   (siiir.online | robotiva.online | أي موقع HLS){C.RESET}")
        try:
            PAGE_URL = input(f"{C.CYAN}   > {C.RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return

    if not PAGE_URL.startswith(("http://", "https://")):
        log("رابط غير صالح (يجب أن يبدأ بـ http:// أو https://)", "err")
        return

    # Detect site
    site_type = detect_site(PAGE_URL)
    print()
    log(f"الرابط: {PAGE_URL}", "info")
    log(f"نوع الموقع: {site_type}", "info")
    print()

    # Check server
    if server_alive():
        log("الخادم متاح ✓", "ok")
        if clear_server():
            log("تم مسح البيانات السابقة", "ok")
    else:
        log("⚠ التطبيق غير مفتوح — النتائج ستُحفظ محلياً فقط", "warn")
        print()

    # Extract
    results = Results()
    ok = extract_with_playwright(PAGE_URL, site_type, results)

    if not ok:
        log("فشل الاستخراج", "err")
        return

    # Verify
    verify_all(results)

    # Summary
    print()
    print(f"{C.BOLD}{C.CYAN}═══════════════════════════════════════════════════════════════{C.RESET}")
    print(f"{C.BOLD}{C.GREEN}✅ الاستخراج اكتمل — {len(results.items)} رابط{C.RESET}")
    print(f"{C.BOLD}{C.CYAN}═══════════════════════════════════════════════════════════════{C.RESET}")
    print()
    for u, info in results.items.items():
        v = "✓" if info["verified"] else "✗" if info["verified"] is False else "?"
        color = C.GREEN if info["verified"] else C.YELLOW if info["verified"] is None else C.RED
        print(f"  {color}[{v}]{C.RESET} [{info['kind']:<4}] {u[:100]}")

    # Save backup
    backup = {
        "page": PAGE_URL,
        "kind": site_type,
        "results": list(results.items.values()),
        "iframes": results.iframes,
        "extracted_at": time.time(),
    }
    try:
        with open(BACKUP_JSON, "w", encoding="utf-8") as f:
            json.dump(backup, f, ensure_ascii=False, indent=2)
        log(f"💾 نسخة احتياطية: {BACKUP_JSON}", "info")
    except Exception as e:
        log(f"backup save: {e}", "warn")

    # POST to server
    print()
    if not server_alive():
        log("التطبيق غير مفتوح — افتح StadiumApp وأعد التشغيل", "warn")
        log("أو استخدم: /sdcard/Download/stadium_links_backup.json", "info")
        return

    payload = {
        "page": PAGE_URL,
        "kind": site_type,
        "results": list(results.items.values()),
    }
    success, resp = post_to_server(payload)
    if success:
        log(f"✅ تم الإرسال للتطبيق ({resp.get('count', '?')} رابط)", "ok")
        print()
        print(f"{C.BOLD}{C.GREEN}╔═══════════════════════════════════════════════════════════════╗{C.RESET}")
        print(f"{C.BOLD}{C.GREEN}║  📱 افتح التطبيق → '🔍 استخراج من صفحة' → '📥 جلب من Termux'    ║{C.RESET}")
        print(f"{C.BOLD}{C.GREEN}║     ثم اختر البطاقة واضغط '▶ تشغيل'                          ║{C.RESET}")
        print(f"{C.BOLD}{C.GREEN}╚═══════════════════════════════════════════════════════════════╝{C.RESET}")
        print()
    else:
        log(f"فشل الإرسال: {resp}", "err")

PAGE_URL = ""

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
        log("أُلغي بواسطة المستخدم", "warn")
    except Exception as e:
        log(f"خطأ غير متوقع: {e}", "err")
        import traceback
        traceback.print_exc()
'''

# Save unified script
SCRIPT.write_text(UNIFIED, encoding="utf-8")
os_chmod = subprocess.run(["chmod", "+x", str(SCRIPT)], capture_output=True)
print(f"   ✓ extract_all.py created at {SCRIPT}")

# ═══════════════════════════════════════════════════════════════
# 4) Regenerate index.html
# ═══════════════════════════════════════════════════════════════
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    die(f"patch_srv.py: {r.stderr[:300]}")

# ═══════════════════════════════════════════════════════════════
# 5) VERIFICATION
# ═══════════════════════════════════════════════════════════════
print("\n═══ Verification ═══")

# Python syntax
for py_file in [APP, SCRIPT]:
    r = subprocess.run([sys.executable, "-m", "py_compile", str(py_file)], capture_output=True)
    if r.returncode != 0:
        die(f"syntax error in {py_file.name}: {r.stderr[:200]}")
    print(f"   ✓ {py_file.name}: syntax OK")

# JS syntax
r = subprocess.run(["node", "--check", str(EXT)], capture_output=True, text=True)
if r.returncode != 0:
    die(f"extractor.js syntax: {r.stderr[:400]}")
print("   ✓ extractor.js: syntax OK")

# Feature checks
s = APP.read_text(encoding="utf-8")
for feat in ["/api/extract/import", "/api/extract/imported", "handle_extract_import"]:
    if feat not in s: die(f"app.py missing: {feat}")
    print(f"   ✓ app.py has {feat}")

s = EXT.read_text(encoding="utf-8")
for feat in ["exImport", "📥 جلب من Termux", "STADIUM-294"]:
    if feat not in s: die(f"extractor.js missing: {feat}")
    print(f"   ✓ extractor.js has {feat}")

print("\n✅ Patch #294 complete!")
print(f"💾 backups: .bak_{TS}")
print(f"📜 Script: {SCRIPT}")
print()
print("🚀 Next steps:")
print("   1. git add -A && git commit -m 'patch #294: unified extraction bridge'")
print("   2. git push origin main")
print("   3. Watch GitHub Actions (Run #16)")
print("   4. Install APK")
print("   5. Test:")
print("      a) In Termux:  ~/extract_all.py 'https://robotiva.online/kora.html?m=1530'")
print("      b) In app: 🔍 استخراج من صفحة → 📥 جلب من Termux")
