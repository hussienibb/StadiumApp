#!/usr/bin/env python3
"""
STADIUM — تعديلات أندرويد على خادم/واجهة football-stream_v9.

- آمن للتكرار (idempotent): كل تعديل يتحقق من علامته قبل التطبيق.
- يأخذ نسخة احتياطية أصلية مرة واحدة في tools/.backup/ قبل أي تعديل.
- لا يعتمد على مجلد التشغيل: المسارات نسبةً لموقع هذا الملف.

الاستخدام:
    python3 tools/patch_srv.py            # تطبيق
    python3 tools/patch_srv.py --check    # فحص فقط (يرجع 1 إن بقي تعديل غير مطبّق)
    python3 tools/patch_srv.py --restore  # استرجاع الملفات الأصلية من النسخة الاحتياطية
"""
import re, shutil, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRV = ROOT / "app/src/main/assets/srv"
STATIC = SRV / "static"
BAK = pathlib.Path(__file__).resolve().parent / ".backup"
CHECK = "--check" in sys.argv
pending, applied = [], []


def rd(p): return p.read_text(encoding="utf-8")
def wr(p, s): p.write_text(s, encoding="utf-8")


def backup(p: pathlib.Path):
    dst = BAK / p.relative_to(SRV)
    if p.exists() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(p, dst)


def edit(name, path, marker, fn):
    """يطبّق fn(src)->new على الملف إن لم تكن marker موجودة فيه."""
    if not path.exists():
        raise SystemExit(f"✗ ملف مفقود: {path}")
    s = rd(path)
    if marker in s:
        return
    if CHECK:
        pending.append(name); return
    new = fn(s)
    if new == s:
        raise SystemExit(f"✗ لم يُطابق نمط التعديل «{name}» في {path.name} — تغيّر الملف الأصلي؟")
    backup(path); wr(path, new); applied.append(name)


if "--restore" in sys.argv:
    for f in BAK.rglob("*"):
        if f.is_file():
            shutil.copy2(f, SRV / f.relative_to(BAK)); print("restored", f.relative_to(BAK))
    raise SystemExit(0)

# ── 1) extractor.py : yt-dlp داخل العملية + حماية استدعاء node ─────────────
def _ytdlp(s):
    a = s.index("async def via_ytdlp(page, ua):"); b = s.index("async def via_streamlink(page, ua):")
    new = '''def _ytdlp_inproc(page, ua):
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
    except Exception as e: return [], "yt-dlp: " + (str(e).splitlines() or ["فشل"])[-1][:160]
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

'''
    return s[:a] + new + s[b:]
edit("extractor: yt-dlp in-process", SRV / "extractor.py", "_ytdlp_inproc", _ytdlp)

edit("extractor: node guard", SRV / "extractor.py", "# STADIUM-NODE-GUARD",
     lambda s: s.replace('        proc = subprocess.run(["node", "-e", js_runner]',
                         '        if not shutil.which("node"):  # STADIUM-NODE-GUARD: node غير متاح على أندرويد\n            return []\n        proc = subprocess.run(["node", "-e", js_runner]', 1))

# ── 2) app.py : المستخرج داخل العملية، فتح المتصفح، تسجيل واجهات أندرويد ──
def _app(s):
    s = re.sub(r"asyncio\.create_subprocess_exec\(\s*sys\.executable,\s*EXTRACTOR_SCRIPT,",
               "inproc.create_extractor_proc(\n                    sys.executable,\n                    EXTRACTOR_SCRIPT,", s)
    s = s.replace("import aiohttp\n", "import aiohttp\nimport inproc  # STADIUM-INPROC\n", 1)
    s = s.replace('subprocess.Popen(["am", "start", "-a", "android.intent.action.VIEW", "-d", url])\n        return web.json_response({"ok": True, "opened": "browser"})',
                  'return web.json_response({"ok": True, "opened": "client", "url": url})')
    s = s.replace("ffmpeg غير مثبت. نفّذ: pkg install ffmpeg", "التحويل (remux) غير متاح في التطبيق — استخدم المشغّل الأصلي (زر ▶︎)")
    if "android_api" not in s:
        s = s.replace("from extractor import register as register_extractor",
                      "from android_api import register as register_android_api\nfrom extractor import register as register_extractor", 1)
        s = s.replace("    _register_live_capture_routes(app)\n    return app", "    _register_live_capture_routes(app)\n    register_android_api(app)\n    return app", 1)
    return s
edit("app.py: inproc extractor + android api", SRV / "app.py", "STADIUM-INPROC", _app)

# ── 3) remux.py : رسائل واضحة ──────────────────────────────────────────────
def _remux(s):
    return (s.replace("ffmpeg غير مثبت. نفّذ: pkg install ffmpeg", "التحويل (remux) غير متاح في التطبيق — استخدم المشغّل الأصلي (زر ▶︎)")
             .replace("ffprobe غير مثبت. نفّذ: pkg install ffmpeg", "ffprobe غير متاح في التطبيق — استخدم المشغّل الأصلي"))
if "pkg install ffmpeg" in rd(SRV / "remux.py"):
    edit("remux.py messages", SRV / "remux.py", "\0never", _remux)

# ── 4) subtitle-manager.js : إزاحة التزامن ─────────────────────────────────
edit("subtitle-manager: delay", STATIC / "subtitle-manager.js", "STADIUM_SUB_DELAY",
     lambda s: s.replace("cueAt(cues, time - shift)", "cueAt(cues, time - shift - (window.STADIUM_SUB_DELAY || 0))"))

# ── 5) index.html : مكتبات محلية مع بديل CDN + وحدة الإعدادات ──────────────
LIBS = {
 "https://cdn.jsdelivr.net/npm/artplayer@5.4.0/dist/artplayer.js": ("artplayer.js", "window.Artplayer"),
 "https://cdn.jsdelivr.net/npm/hls.js@1.6.16/dist/hls.min.js": ("hls.min.js", "window.Hls"),
 "https://cdn.jsdelivr.net/npm/mpegts.js@1.7.3/dist/mpegts.js": ("mpegts.js", "window.mpegts"),
}
def _index():
    # المصدر الأصلي المحفوظ؛ وإلا index.html نفسه إن لم يُعدَّل بعد
    orig = STATIC / "index.orig.html"
    src = rd(orig) if orig.exists() else rd(STATIC / "index.html")
    for cdn, (fn, probe) in LIBS.items():
        tag = f'<script src="{cdn}"></script>'
        if tag in src:
            src = src.replace(tag, f'<script src="/static/vendor/{fn}"></script><script>{probe}||document.write(\'<script src="{cdn}"><\\/script>\')</script>')
    if "stadium-settings.js" not in src:
        src = src.replace("</head>", '<link rel="stylesheet" href="/static/stadium-settings.css?v=1"></head>', 1)
        src = src.replace("</body>", '<script src="/static/stadium-settings.js?v=1"></script>\n</body>', 1)
    return src
idx = STATIC / "index.html"
if not idx.exists() or rd(idx) != _index():
    if CHECK: pending.append("index.html")
    else:
        if idx.exists() and not (BAK / "static/index.html").exists():
            (BAK / "static").mkdir(parents=True, exist_ok=True); shutil.copy2(idx, BAK / "static/index.html")
        wr(idx, _index()); applied.append("index.html (vendor + settings)")

# ── 4b) subtitle-manager: parseTime آمن + إبقاء علامة audio-guard عبر التغليف ──
edit("subtitle-manager: parseTime guard", STATIC / "subtitle-manager.js", "STADIUM-PT",
     lambda s: s.replace("  const m = /^(?:(\\d+):)?(\\d{1,2}):(\\d{2})[.,](\\d{1,3})$/.exec(x);\n",
                         "  const m = /^(?:(\\d+):)?(\\d{1,2}):(\\d{2})[.,](\\d{1,3})$/.exec(String(x == null ? \"\" : x).trim());\n  if (!m) return 0; // STADIUM-PT: نمط غير مطابق → 0 بدل TypeError\n", 1))
edit("subtitle-manager: keep __ag flag", STATIC / "subtitle-manager.js", "STADIUM-AGFLAG",
     lambda s: s.replace("    return basePlay.apply(this, arguments);\n  };\n}",
                         "    return basePlay.apply(this, arguments);\n  };\n  window.play.__ag = basePlay.__ag; // STADIUM-AGFLAG\n}", 1))

# ── 4c) extractor: تنبيه اعتماد على محرك خارجي ────────────────────────────
edit("extractor: engine note", SRV / "extractor.py", "[engine] node",
     lambda s: s.replace('        if not shutil.which("node"):  # STADIUM-NODE-GUARD: node غير متاح على أندرويد\n            return []',
                         '        if not shutil.which("node"):  # STADIUM-NODE-GUARD: node غير متاح على أندرويد\n            print("[engine] node غير متاح على الجهاز — تخطّي فك قنوات Kora API (باقي طرق الاستخراج تعمل)", flush=True)\n            return []', 1))

# ── 4d) app.py: نتائج جزئية عند المهلة + ملاحظات المحرك/الأخطاء ───────────
def _app2(s):
    def sub(m):
        i = m.group(1)
        return (f'{i}_pr = inproc.partial_payload(out, page, request.headers.get("User-Agent", ""), t0, parse_extractor_output)\n'
                f'{i}if _pr: return web.json_response(_pr)\n' + m.group(0))
    s = re.sub(r'^([ \t]*)return web\.json_response\(\{"error": "انتهت المهلة[^"]*"\}, status=504\)', sub, s, flags=re.M)
    s = s.replace('"notes": [],', '"notes": list(getattr(proc, "notes", []) or []) + ([proc.error] if getattr(proc, "error", "") and not uniq else []),')
    return s
edit("app.py: partial results + notes", SRV / "app.py", "inproc.partial_payload", _app2)

# ── 4e) index.html: إزالة تكرار hlsMaxBuf داخل startHls ───────────────────
def _dedupe_hls(s):
    L = s.split("\n"); out = []; i = 0
    while i < len(L):
        l = L[i]
        if "hlsMaxBuf" in l and out and out[-1].lstrip().startswith("//") and len(out) >= 2 and out[-2].strip() == l.strip():
            out.pop(); i += 1; continue          # الكتلة المكررة (تعليق + سطر) تُحذف
        out.append(l); i += 1
    return "\n".join(out)
orig = STATIC / "index.orig.html"
if orig.exists():
    edit("index: dedupe hlsMaxBuf", orig, "\0never-marker", lambda s: _dedupe_hls(s)) if rd(orig).count("p&&p.hlsMaxBuf") > 1 else None

# ── 4f) audio-guard.js: تغليف مقاوم لإعادة التعريف + مسار يدوي بمهل وتنظيف ─
AG_HELPERS = '''let cur = null, wdT = null, manualBtn = null;
// STADIUM-AG: epoch يُلغي أي تحويل جارٍ إن غيّر المستخدم القناة أو أوقف البث
let epoch = 0, selfPlay = false, internalStop = false;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const withTimeout = (p, ms, msg) => { let t; return Promise.race([p, new Promise((_, rej) => { t = setTimeout(() => rej(new Error(msg)), ms); })]).finally(() => clearTimeout(t)); };
function openNative(st) {   // على أندرويد لا يوجد ffmpeg: المشغّل الأصلي (Media3) بديل التحويل
  try {
    const t = ((document.getElementById("tTitle") || {}).textContent || "STADIUM").trim();
    window.StadiumNative.playNative(abs(st.url), "", "", t, "");
    internalStop = true;
    try { if (typeof window.stopAll === "function") window.stopAll(); } finally { internalStop = false; }
  } catch (e) { if (window.toast) window.toast("تعذر فتح المشغّل الأصلي", "error"); }
}'''
AG_CLICK = '''manualBtn.onclick = async () => {
    removeButton();
    if (window.StadiumNative) return openNative(st);
    const myEpoch = ++epoch, alive = () => epoch === myEpoch;
    const inp = document.getElementById("pageUrl"), uaIn = document.getElementById("uaIn"), refIn = document.getElementById("refIn");
    const prev = { u: inp ? inp.value : "", ua: uaIn ? uaIn.value : "", ref: refIn ? refIn.value : "" };
    const stageEl = document.getElementById("stage");
    const unload = () => { if (stageEl) stageEl.classList.remove("load"); };
    const v_ = vid(), pos = v_ ? v_.currentTime : 0;
    const fmt = s => { s = Math.floor(s || 0); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
    // عند أي فشل نعيد البث الأصلي بدل ترك الواجهة عالقة على شاشة التحميل
    const restore = async why => {
      unload();
      if (window.toast) window.toast("تعذر التحويل: " + why, "error");
      if (!alive() || !inp) return;
      inp.value = prev.u; if (uaIn) uaIn.value = prev.ua; if (refIn) refIn.value = prev.ref;
      selfPlay = true;
      try { if (typeof loadStream === "function") await withTimeout(loadStream(), 45000, "timeout"); }
      catch (e) { unload(); } finally { selfPlay = false; }
    };
    try {
      if (window.toast) window.toast("جاري التحويل إلى AAC...", "ok");
      internalStop = true;   // أوقف المشغّل أولاً لتحرير اتصال Xtream
      try { if (typeof window.stopAll === "function") window.stopAll("🔄 جاري تحويل الصوت... سيستأنف من " + fmt(pos)); }
      finally { internalStop = false; }
      if (stageEl) stageEl.classList.add("load");
      for (let i = 0; i < 30 && alive(); i++) await sleep(200);   // 6s، وتُقطع فورًا إن تدخّل المستخدم
      if (!alive()) return unload();
      const q = new URLSearchParams({ url: abs(st.url), a: "0", live: "0", enc: "1" });
      const ctl = new AbortController(), tm = setTimeout(() => ctl.abort(), 25000);
      let j;
      try { j = await (await fetch("/api/remux/start?" + q, { signal: ctl.signal })).json(); }
      finally { clearTimeout(tm); }
      if (!alive()) return unload();
      if (!j || j.error || !j.src) throw new Error((j && j.error) || "فشل التحويل");
      if (inp) inp.value = j.src;
      if (uaIn) uaIn.value = "";
      if (refIn) refIn.value = "";
      window.ppForceVod = !j.live;
      selfPlay = true;
      try {
        if (typeof loadStream !== "function") throw new Error("loadStream غير متاح");
        await withTimeout(loadStream(), 45000, "انتهت مهلة بدء البث");
      } finally { selfPlay = false; window.ppForceVod = false; }
      const mySeq = seqNow();
      if (pos > 3) {
        const _trySeek = n => {
          if (!alive() || seqNow() !== mySeq) return;   // تغيّر البث → لا نقفز داخل بث آخر
          const vv = vid();
          if (!vv || n > 10) return;
          if (vv.readyState >= 2) { try { vv.currentTime = pos; } catch (e) {} return; }
          setTimeout(() => _trySeek(n + 1), 500);
        };
        setTimeout(() => _trySeek(0), 1000);
      }
      if (window.toast) window.toast("تم التحويل — يستأنف من " + Math.round(pos) + "s", "ok");
    } catch (e) {
      console.error("[AG] manual failed", e);
      await restore(e && e.name === "AbortError" ? "انتهت مهلة الخادم" : ((e && e.message) || "خطأ"));
    }
  };'''
AG_WRAP = '''// ═══════ تغليف دوال window (يُعاد تثبيته إن أُعيد تعريفها لاحقًا) ═══════
function wrapPlay(base) {
  const w = function (url, type, my) {
    const st = { url, type, my, remux: isRemux(url) };
    cur = st; if (!selfPlay) epoch++;
    clearWatcher(); removeButton();
    const r = base.apply(this, arguments);
    armWatch(st);
    return r;
  };
  w.__ag = true; return w;
}
function wrapRaw(base) {
  const w = function (src, type, my) {
    const st = { url: src, type, my, remux: false };
    cur = st; if (!selfPlay) epoch++;
    clearWatcher(); removeButton();
    const r = base.apply(this, arguments);
    armWatch(st);
    return r;
  };
  w.__ag = true; return w;
}
function wrapStop(base) {
  const w = function () {
    clearWatcher(); removeButton(); cur = null;
    if (!internalStop) epoch++;       // إيقاف المستخدم يُلغي أي تحويل جارٍ
    return base.apply(this, arguments);
  };
  w.__ag = true; return w;
}
function ensureWrapped() {
  if (typeof window.play === "function" && !window.play.__ag) window.play = wrapPlay(window.play);
  if (typeof window.playRaw === "function" && !window.playRaw.__ag) window.playRaw = wrapRaw(window.playRaw);
  if (typeof window.stopAll === "function" && !window.stopAll.__ag) window.stopAll = wrapStop(window.stopAll);
}
ensureWrapped();
window.addEventListener("load", ensureWrapped);
setTimeout(ensureWrapped, 1500); setTimeout(ensureWrapped, 5000);

'''
def _ag(s):
    s = s.replace("let cur = null, wdT = null, manualBtn = null;", AG_HELPERS, 1)
    s = s.replace('manualBtn.textContent = "🔄 تحويل الصوت" + (codecHint ? " (" + codecHint + ")" : "");',
                  'manualBtn.textContent = (window.StadiumNative ? "▶︎ تشغيل بالمشغّل الأصلي" : "🔄 تحويل الصوت") + (codecHint ? " (" + codecHint + ")" : "");', 1)
    a = s.index("  manualBtn.onclick = async () => {"); b = s.index("  document.body.appendChild(manualBtn);")
    s = s[:a] + "  " + AG_CLICK + "\n\n" + s[b:]
    a = s.index("// ═══════ تغليف دوال window"); b = s.index("// ═══════ API لـ startHls")
    return s[:a] + AG_WRAP + s[b:]
edit("audio-guard: robust wrapping + manual flow", STATIC / "audio-guard.js", "STADIUM-AG", _ag)

# ── 4g) عزل xtream.js القديم (غير مُحقَن في index.html ويعتمد متغيرات CSS غير موجودة) ──
_x = STATIC / "xtream.js"
_idx_src = rd(STATIC / "index.orig.html") if (STATIC / "index.orig.html").exists() else rd(STATIC / "index.html")
if _x.exists() and "xtream.js" not in _idx_src:
    if CHECK: pending.append("isolate xtream.js")
    else:
        backup(_x); (STATIC / "_legacy").mkdir(exist_ok=True); shutil.move(str(_x), str(STATIC / "_legacy/xtream.js")); applied.append("xtream.js → static/_legacy/")

# ── 6) فحص نهائي ───────────────────────────────────────────────────────────
import ast
for f in SRV.glob("*.py"):
    ast.parse(rd(f))
if CHECK:
    print("غير مطبّق:", pending or "لا شيء"); raise SystemExit(1 if pending else 0)
print("طُبّق:", applied or "لا جديد (كل شيء مطبّق مسبقًا)")
