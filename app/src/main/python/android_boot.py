"""نقطة تشغيل خادم STADIUM داخل التطبيق (Chaquopy). يُستدعى من Kotlin."""
import asyncio, logging, os, sys, threading

_state = {"thread": None, "loop": None, "error": None}
_ready = threading.Event()
PORT = 8000


def start(srv_dir: str, home_dir: str) -> bool:
    """يشغّل الخادم في خيط مستقل. آمن للاستدعاء المتكرر."""
    if _state["thread"] and _state["thread"].is_alive():
        return _ready.is_set()
    os.makedirs(home_dir, exist_ok=True)
    os.environ["HOME"] = home_dir          # subtitle_auto و logs تعتمد على ~/football-stream/...
    os.environ.setdefault("TMPDIR", os.path.join(home_dir, "tmp"))
    os.makedirs(os.environ["TMPDIR"], exist_ok=True)
    _prune(os.environ["TMPDIR"], 24 * 3600)   # بقايا ملفات مؤقتة عالقة من جلسات انقطعت
    if srv_dir not in sys.path:
        sys.path.insert(0, srv_dir)
    os.chdir(srv_dir)
    # ربط مجلد الترجمات المخزّنة بمجلد بيانات التطبيق
    cache = os.path.join(home_dir, "football-stream", "data", "subs")
    os.makedirs(cache, exist_ok=True)
    _ready.clear()
    t = threading.Thread(target=_serve, name="stadium-server", daemon=True)
    _state["thread"] = t
    t.start()
    return _ready.wait(25)


def _prune(d, max_age):
    import shutil, time
    now = time.time()
    try:
        for n in os.listdir(d):
            fp = os.path.join(d, n)
            try:
                if now - os.path.getmtime(fp) > max_age:
                    shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
            except OSError:
                pass
    except OSError:
        pass


def _serve():
    try:
        from aiohttp import web
        import app as stadium
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        _state["loop"] = loop

        async def main():
            runner = web.AppRunner(stadium.create_app(), access_log=None)
            await runner.setup()
            await web.TCPSite(runner, "127.0.0.1", PORT, reuse_address=True).start()
            _ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                await runner.cleanup()

        loop.run_until_complete(main())
    except Exception as e:  # noqa
        _state["error"] = repr(e)
        logging.getLogger("stadium-boot").exception("server failed")
        _ready.set()


def stop():
    """STADIUM-286: Properly stop server + cleanup resources."""
    loop = _state.get("loop")
    if loop and loop.is_running():
        async def _shutdown():
            # Give the runner a chance to cleanup
            await asyncio.sleep(0.1)
            loop.stop()
        try:
            asyncio.run_coroutine_threadsafe(_shutdown(), loop)
        except Exception:
            pass
        try:
            loop.call_soon_threadsafe(loop.stop)
        except Exception:
            pass


def last_error() -> str:
    return _state.get("error") or ""


def clear_cache(home_dir: str) -> int:
    import shutil
    n = 0
    for sub in ("tmp", os.path.join("football-stream", "data", "subs")):
        d = os.path.join(home_dir, sub)
        if os.path.isdir(d):
            for f in os.listdir(d):
                try:
                    fp = os.path.join(d, f)
                    shutil.rmtree(fp) if os.path.isdir(fp) else os.remove(fp)
                    n += 1
                except OSError:
                    pass
    return n
