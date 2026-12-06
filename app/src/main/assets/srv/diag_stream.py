import asyncio
import json
import re
import sys
import time
import urllib.parse as up
import aiohttp

TARGET = sys.argv[1] if len(sys.argv) > 1 else "https://alwanlive.stream/?channel=3&server=1"
PROXY = "http://127.0.0.1:8000"
UA_MOB = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/137.0.0.0 Mobile Safari/537.36"
)


async def check_url(session, label, url, headers, read_limit=400):
    t0 = time.time()
    try:
        async with session.get(url, headers=headers, ssl=False, allow_redirects=True) as r:
            ms = int((time.time() - t0) * 1000)
            ct = r.headers.get("Content-Type", "")
            loc = str(r.url)
            body = await r.content.read(read_limit)
            snippet = body.decode("utf-8", "replace").replace("\n", " | ")[:220]
            print(f"  [{label}] HTTP {r.status} ({ms}ms) ct={ct!r} final={loc}")
            if snippet.strip():
                print(f"      body: {snippet}")
            return r.status, body.decode("utf-8", "ignore"), loc
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        print(f"  [{label}] EXC ({ms}ms) {type(e).__name__}: {e}")
        return None, "", url


async def main():
    print(f"=== DIAGNOSIS FOR: {TARGET} ===\n")
    timeout = aiohttp.ClientTimeout(total=15, connect=8, sock_read=10)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        # 1) فحص الخادم المحلي وحالة الالتقاط الحي
        print("1) Local STADIUM status:")
        await check_url(s, "live-capture", f"{PROXY}/api/live-capture/status", {"User-Agent": UA_MOB})

        # 2) جلب صفحة المصدر وتحليل الإطارات والروابط الظاهرة
        p = up.urlparse(TARGET)
        origin = f"{p.scheme}://{p.netloc}"
        page_hdrs = {
            "User-Agent": UA_MOB,
            "Referer": TARGET,
            "Origin": origin,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        print("\n2) Fetching target page:")
        st, html, final_page = await check_url(s, "page", TARGET, page_hdrs, read_limit=350_000)
        if not html:
            return

        iframes = re.findall(r"""<i?frame\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", html, re.I)
        m3u8s = re.findall(r"""https?://[^\s"'<>\\]+?\.m3u8[^\s"'<>\\]*""", html, re.I)
        workers = re.findall(r"""https?://[a-zA-Z0-9.-]*workers\.dev[^\s"'<>\\]*""", html, re.I)

        print(f"\n3) Extracted from HTML: iframes={len(iframes)}, m3u8={len(m3u8s)}, workers={len(workers)}")
        for f in iframes[:6]:
            print(f"   - iframe: {up.urljoin(final_page, f)}")
        for u in list(dict.fromkeys(m3u8s + workers))[:6]:
            print(f"   - media/worker: {u}")

        # 3) اختبار الإطارات إن وجدت
        for idx, f in enumerate(iframes[:3], 1):
            furl = up.urljoin(final_page, f)
            print(f"\n4.{idx}) Probing iframe: {furl}")
            _, fhtml, ffinal = await check_url(
                s,
                f"iframe-{idx}",
                furl,
                {"User-Agent": UA_MOB, "Referer": final_page, "Origin": origin},
                read_limit=120_000,
            )
            fm3u8 = re.findall(r"""https?://[^\s"'<>\\]+?\.m3u8[^\s"'<>\\]*""", fhtml, re.I)
            for u in list(dict.fromkeys(fm3u8))[:4]:
                print(f"   - inside iframe m3u8: {u}")

        # 4) اختبار رابط m3u8 مستخرج أو ممرر كوسيط إضافي
        extra_urls = sys.argv[2:] or [
            "https://koflixstreamtv.site/memfs/d89f513b-1eb6-45f5-81c8-b35f4e9859ec_output_0.m3u8"
        ]
        for u in extra_urls:
            print(f"\n5) Testing stream candidate: {u}")
            await check_url(
                s,
                "direct+ref",
                u,
                {"User-Agent": UA_MOB, "Referer": TARGET, "Origin": origin, "Accept": "*/*"},
            )
            await check_url(
                s,
                "direct+root",
                u,
                {"User-Agent": UA_MOB, "Referer": origin + "/", "Origin": origin, "Accept": "*/*"},
            )
            prox_u = (
                f"{PROXY}/hls?u={up.quote(u, safe='')}"
                f"&ref={up.quote(TARGET, safe='')}&ua={up.quote(UA_MOB, safe='')}"
            )
            await check_url(s, "via-/hls", prox_u, {"User-Agent": UA_MOB})


if __name__ == "__main__":
    asyncio.run(main())
