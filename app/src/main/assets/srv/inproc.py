"""تشغيل المستخرج (extractor.scan) داخل العملية بدل subprocess.

على أندرويد (Chaquopy) قيمة sys.executable ليست مفسّر بايثون صالحًا، فتفشل أوامر
`sys.executable extractor.py ...` في app.py. هذا الكائن يحاكي واجهة asyncio.subprocess.Process
بالقدر الذي يستخدمه app.py: communicate / kill / pid / returncode / wait.

الضمانات:
- لا حالة عامة تتسرّب بين الطلبات: المخرجات تُلتقط في مخزن خاص بكل خيط عبر موجِّه stdout/stderr
  يُثبَّت مرة واحدة؛ الخيوط الأخرى (وسجلات الخادم) تكتب إلى المخرج الأصلي دون مساس.
- المهلة: kill() لا يوقف الخيط (غير ممكن)، لكن communicate() بعده يعيد فورًا ما التُقط حتى الآن
  (نتائج جزئية) ويمكن تحويلها بـ partial_payload().
- الأخطاء: أي استثناء يُسجَّل كسطر «[inproc] ...» ويُعرض في proc.error؛ ونُدرج أسطر «[engine] ...»
  (اعتماد على محرك خارجي غير متاح مثل node) في proc.notes.
"""
import asyncio, io, sys, threading, time

FAKE_PID = 0x7FFFFFFE             # pid غير موجود: os.killpg عليه يفشل بأمان (لا يمسّ مجموعتنا)
_SEM = threading.BoundedSemaphore(2)
_TL = threading.local()
_install_lock = threading.Lock()


class _Router:
    """يوجّه كتابة الخيط المسجَّل إلى مخزنه، وغيره إلى المخرج الأصلي."""
    def __init__(self, orig): self._orig = orig
    def write(self, s):
        b = getattr(_TL, "buf", None)
        return (b if b is not None else self._orig).write(s)
    def flush(self):
        b = getattr(_TL, "buf", None)
        if b is None:
            try: self._orig.flush()
            except Exception: pass
    def __getattr__(self, k): return getattr(self._orig, k)


def _install():
    with _install_lock:
        if not isinstance(sys.stdout, _Router): sys.stdout = _Router(sys.stdout)
        if not isinstance(sys.stderr, _Router): sys.stderr = _Router(sys.stderr)


def _page_and_ua(args):
    page, ua, i = "", None, 0
    while i < len(args):
        a = str(args[i])
        if a == "--ua" and i + 1 < len(args):
            ua = str(args[i + 1]); i += 2; continue
        if a.startswith(("http://", "https://")):
            page = a
        i += 1
    return page, ua


def _run(page, ua, buf):
    import extractor
    _install()
    with _SEM:
        _TL.buf = buf
        try:
            extractor.scan(page, ua or getattr(extractor, "DEFAULT_UA", "Mozilla/5.0"))
        except SystemExit:
            pass
        except BaseException as e:  # noqa
            print(f"[inproc] {type(e).__name__}: {str(e)[:200]}")
        finally:
            _TL.buf = None


class InProcProc:
    pid = FAKE_PID
    returncode = None

    def __init__(self, args):
        self._page, self._ua = _page_and_ua(args)
        self._buf = io.StringIO()
        self._fut = None
        self._killed = False

    def _text(self): return self._buf.getvalue()

    @property
    def notes(self):
        return [l[8:].strip() for l in self._text().splitlines() if l.startswith("[engine]")]

    @property
    def error(self):
        for l in self._text().splitlines():
            if l.startswith("[inproc]"): return l[8:].strip()
        return ""

    async def communicate(self):
        loop = asyncio.get_running_loop()
        if self._fut is None:
            self._fut = loop.run_in_executor(None, _run, self._page, self._ua, self._buf)
        if not self._killed:
            await asyncio.shield(self._fut)
        self.returncode = -9 if self._killed else 0
        return self._text().encode("utf-8", "ignore"), b""

    async def wait(self):
        await self.communicate()
        return self.returncode

    def kill(self):
        self._killed = True
        self.returncode = -9
    terminate = kill


async def create_extractor_proc(*args, **kwargs):
    """بديل asyncio.create_subprocess_exec للمستخرج فقط."""
    return InProcProc(list(args))


def partial_payload(out_bytes, page, ua, t0, parse_fn):
    """بعد انتهاء المهلة: إن وُجدت نتائج جزئية تُعاد بنفس شكل الاستجابة العادية (page, results, notes, took)."""
    try:
        res = parse_fn((out_bytes or b"").decode("utf-8", "ignore"), page, ua)
    except Exception:
        return None
    uniq = {}
    for r in res or []:
        uniq.setdefault(r["url"], r)
    if not uniq:
        return None
    return {"page": page, "results": list(uniq.values())[:15],
            "notes": ["نتائج جزئية: انتهت المهلة قبل اكتمال الفحص"], "took": round(time.time() - t0, 1)}
