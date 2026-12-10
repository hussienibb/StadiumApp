import asyncio
import gzip
import hashlib
import io
import json
import os
import re
import struct
import time
import urllib.parse
import zipfile
from pathlib import Path

import aiohttp
from aiohttp import web

try:
    import pysubs2
except Exception:
    pysubs2 = None

MAX_SUBTITLE_BYTES = 5 * 1024 * 1024
MAX_CACHE_FILES = 100
OS_API_BASE = "https://api.opensubtitles.com/api/v1"
USER_AGENT = "STADIUM/1.0"
SECRET_FILE = Path.home() / ".stadium" / "secrets.json"
CACHE_DIR = Path.home() / "football-stream" / "data" / "subs"

CACHE_DIR.mkdir(parents=True, exist_ok=True)

_SHARED_SESSION = None
_RATE_LIMIT_UNTIL = 0.0

NOISE_WORDS = {
    "bluray", "blu-ray", "bdrip", "brrip", "web-dl", "webdl", "webrip", "web",
    "hdtv", "hdrip", "dvdrip", "hdcam", "cam", "ts", "telesync", "tc", "scr",
    "1080p", "720p", "480p", "360p", "240p", "2160p", "4k", "uhd", "hdr", "hdr10",
    "dv", "dolby", "vision", "x264", "x265", "h264", "h265", "hevc", "av1",
    "aac", "dts", "dts-hd", "ac3", "ddp", "dd5", "dd5.1", "truehd", "atmos",
    "repack", "proper", "extended", "unrated", "remastered", "director", "cut",
    "multi", "dual", "audio", "arabic", "english", "eng", "ara", "ar",
    "movie", "film", "sub", "subs", "subtitle", "subtitles", "مترجم", "ترجمة", "فيلم"
}

KNOWN_TITLE_NUMBERS = {"2012", "1917", "1984", "2049", "300", "1408", "9"}


def _get_shared_session():
    global _SHARED_SESSION
    if _SHARED_SESSION is None or _SHARED_SESSION.closed:
        _SHARED_SESSION = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30, sock_connect=10, sock_read=20)
        )
    return _SHARED_SESSION


async def close_shared_session():
    global _SHARED_SESSION
    if _SHARED_SESSION is not None and not _SHARED_SESSION.closed:
        await _SHARED_SESSION.close()
    _SHARED_SESSION = None


def _check_rate_limit():
    remaining = int(_RATE_LIMIT_UNTIL - time.time())
    if remaining > 0:
        raise RuntimeError(f"OPENSUBTITLES_RATE_LIMITED (wait {remaining}s)")


def _set_rate_limit_from_response(response):
    global _RATE_LIMIT_UNTIL
    retry_after = (response.headers.get("Retry-After") or "").strip()
    try:
        delay = max(10, min(int(float(retry_after)), 300))
    except (ValueError, TypeError):
        delay = 60
    _RATE_LIMIT_UNTIL = time.time() + delay


def parse_media_query(raw_query: str) -> dict:
    s = str(raw_query or "").strip()
    s = re.sub(r"\[[^\]]*\]", " ", s)
    paren_years = [int(y) for y in re.findall(r"\(\s*((?:19\d{2}|20\d{2}))\s*\)", s)]
    s = re.sub(r"\(\s*(?:19\d{2}|20\d{2})\s*\)", " ", s)
    s = re.sub(r"\([^)]*\)", " ", s)

    season = None
    episode = None
    m_se = re.search(r"\b[sS](\d{1,2})\s*[eE](\d{1,2})\b", s)
    if m_se:
        season = int(m_se.group(1))
        episode = int(m_se.group(2))
        s = s[:m_se.start()] + " " + s[m_se.end():]
    else:
        m_nxn = re.search(r"\b(\d{1,2})x(\d{1,2})\b", s)
        if m_nxn:
            season = int(m_nxn.group(1))
            episode = int(m_nxn.group(2))
            s = s[:m_nxn.start()] + " " + s[m_nxn.end():]

    s_norm = re.sub(r"[._\-]+", " ", s)
    s_norm = re.sub(r"\s+", " ", s_norm).strip()

    tokens = s_norm.split()
    kept = []
    years_found = list(paren_years)
    for idx, tok in enumerate(tokens):
        low = tok.lower()
        if low in NOISE_WORDS:
            continue
        if re.fullmatch(r"(?:19\d{2}|20\d{2})", tok):
            if idx == 0 and tok in KNOWN_TITLE_NUMBERS:
                kept.append(tok)
                continue
            if idx > 0 and tok not in KNOWN_TITLE_NUMBERS:
                years_found.append(int(tok))
                continue
        kept.append(tok)

    title = " ".join(kept).strip() or s_norm or str(raw_query or "").strip()
    year = years_found[-1] if years_found else None
    media_type = "episode" if (season is not None or episode is not None) else "movie"
    return {
        "title": title,
        "year": year,
        "season": season,
        "episode": episode,
        "type": media_type,
    }


def _clean_search_query(raw_query: str) -> str:
    return parse_media_query(raw_query)["title"]


def oshash_from_chunks(head_chunk: bytes, tail_chunk: bytes, file_size: int) -> str:
    if not head_chunk or not tail_chunk or file_size < 0:
        raise ValueError("INVALID_OSHASH_INPUT")
    h = int(file_size) & 0xFFFFFFFFFFFFFFFF
    for blk in (head_chunk[:65536], tail_chunk[-65536:]):
        padded = blk.ljust(65536, b"\x00")
        for i in range(0, 65536, 8):
            val = struct.unpack_from("<Q", padded, i)[0]
            h = (h + val) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def _original_stream_url(raw_url: str) -> str:
    u = str(raw_url or "").strip()
    if not u:
        return ""
    try:
        parsed = urllib.parse.urlparse(u)
        if parsed.path == "/hls":
            qs = urllib.parse.parse_qs(parsed.query)
            inner = (qs.get("u") or [""])[0]
            if inner:
                parsed = urllib.parse.urlparse(inner)
                u = inner
        host = (parsed.hostname or "").lower()
        if not host or host in {"127.0.0.1", "localhost", "0.0.0.0"}:
            return ""
        path_low = (parsed.path or "").lower()
        if path_low.endswith((".m3u8", ".m3u", ".ts", ".flv")):
            return ""
        return u
    except Exception:
        return ""


async def compute_oshash_from_url(stream_url: str) -> str | None:
    target = _original_stream_url(stream_url)
    if not target:
        return None
    session = _get_shared_session()
    try:
        async with session.get(target, headers={"Range": "bytes=0-65535", "User-Agent": USER_AGENT}) as r_head:
            if r_head.status != 206:
                return None
            cr = r_head.headers.get("Content-Range", "")
            m = re.search(r"/(\d+)\s*$", cr)
            if not m:
                return None
            total_size = int(m.group(1))
            if total_size < 131072:
                return None
            head_bytes = await r_head.read()
        start_tail = max(0, total_size - 65536)
        async with session.get(
            target,
            headers={"Range": f"bytes={start_tail}-{total_size - 1}", "User-Agent": USER_AGENT},
        ) as r_tail:
            if r_tail.status != 206:
                return None
            tail_bytes = await r_tail.read()
        if len(head_bytes) < 65536 or len(tail_bytes) < 65536:
            return None
        return oshash_from_chunks(head_bytes[:65536], tail_bytes[-65536:], total_size)
    except Exception:
        return None


def _load_api_key():
    env_key = os.environ.get("OPENSUBTITLES_API_KEY", "").strip()
    if env_key:
        return env_key
    try:
        with SECRET_FILE.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return str(data.get("opensubtitles_api_key", "")).strip()
    except (OSError, ValueError, TypeError):
        return ""


def _canonical_query(params):
    cleaned = {}
    for key, value in params.items():
        if value not in (None, ""):
            cleaned[key] = str(value).lower()
    encoded_parts = []
    for key, value in sorted(cleaned.items()):
        encoded_parts.append("{}={}".format(key, aiohttp.helpers.quote(str(value), safe="")))
    return "&".join(encoded_parts)


def _cache_key(payload, file_id, language):
    moviehash = str(payload.get("moviehash", "")).strip().lower()
    imdb_id = str(payload.get("imdb_id", "")).strip()
    query = str(payload.get("query", "")).strip().lower()
    raw_key = "|".join((moviehash, imdb_id, query, language, str(file_id)))
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _cache_path(cache_key):
    return CACHE_DIR / "{}.json".format(cache_key)


def _read_cache(cache_key):
    path = _cache_path(cache_key)
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if data.get("format") != "srt" or not data.get("content"):
            return None
        return data
    except (OSError, ValueError, TypeError):
        return None


def _write_cache(cache_key, data):
    path = _cache_path(cache_key)
    temp_path = path.with_suffix(".tmp")
    try:
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(temp_path, path)
        _prune_cache()
    except OSError:
        pass


def _prune_cache():
    files = []
    for path in CACHE_DIR.glob("*.json"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    files.sort(reverse=True)
    for _, path in files[MAX_CACHE_FILES:]:
        try:
            path.unlink()
        except OSError:
            pass


def _has_valid_arabic(text: str) -> bool:
    if not text or "\ufffd" in text:
        return False
    arabic_chars = sum(1 for ch in text if "\u0600" <= ch <= "\u06ff")
    return arabic_chars >= 10


def _count_cues_and_span(srt_text: str) -> tuple[int, float]:
    blocks = re.findall(
        r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*\n([\s\S]*?)(?=\n\n|\Z)",
        srt_text.replace("\r\n", "\n"),
    )
    def _to_sec(ts):
        h, m, rest = ts.split(":")
        s, ms = re.split(r"[.,]", rest)
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000.0

    valid_cues = 0
    max_end = 0.0
    for a, b, txt in blocks:
        if txt.strip():
            valid_cues += 1
            end_s = _to_sec(b)
            if end_s > max_end:
                max_end = end_s
    return valid_cues, max_end


def _decode_subtitle_bytes(raw_bytes, filename):
    if len(raw_bytes) > MAX_SUBTITLE_BYTES:
        raise ValueError("SUBTITLE_TOO_LARGE")
    lowered = filename.lower()
    if lowered.endswith(".gz"):
        raw_bytes = gzip.decompress(raw_bytes)
    elif lowered.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
            names = [n for n in archive.namelist() if not n.endswith("/")]
            if not names:
                raise ValueError("EMPTY_ZIP_SUBTITLE")
            chosen_member = next(
                (n for n in names if n.lower().endswith((".srt", ".ass", ".ssa", ".vtt"))),
                names[0],
            )
            info = archive.getinfo(chosen_member)
            if info.file_size > MAX_SUBTITLE_BYTES:
                raise ValueError("SUBTITLE_TOO_LARGE_IN_ARCHIVE")
            raw_bytes = archive.read(chosen_member)
    if len(raw_bytes) > MAX_SUBTITLE_BYTES:
        raise ValueError("SUBTITLE_TOO_LARGE_AFTER_DECOMPRESSION")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("windows-1256", errors="replace")
    if "\x00" in text:
        raise ValueError("UNSUPPORTED_BINARY_SUBTITLE")

    is_ass = lowered.endswith(".ass") or lowered.endswith(".ssa") or "[Script Info]" in text
    if is_ass and pysubs2 is not None and hasattr(pysubs2, "SSAFile"):
        try:
            subtitle_object = pysubs2.SSAFile.from_string(text)
            return subtitle_object.to_string("srt")
        except Exception as error:
            raise ValueError("ASS_CONVERSION_FAILED: {}".format(error))
    return text


async def _query_os_subtitles(params: dict, api_key: str, bearer_token=None):
    _check_rate_limit()
    url = "{}/subtitles?{}".format(OS_API_BASE, _canonical_query(params))
    headers = {"Api-Key": api_key, "User-Agent": USER_AGENT, "Accept": "application/json"}
    if bearer_token:
        headers["Authorization"] = "Bearer {}".format(bearer_token)
    session = _get_shared_session()
    async with session.get(url, headers=headers) as response:
        if response.status == 429:
            _set_rate_limit_from_response(response)
            raise RuntimeError("OPENSUBTITLES_RATE_LIMITED")
        if response.status >= 400:
            raise RuntimeError("OPENSUBTITLES_SEARCH_FAILED: status={}".format(response.status))
        return await response.json(content_type=None)


async def _search_subtitles(payload, language, api_key, bearer_token=None):
    moviehash = str(payload.get("moviehash", "")).strip().lower()
    imdb_id = str(payload.get("imdb_id", "")).strip()
    raw_query = str(payload.get("query", "")).strip()
    parsed = parse_media_query(raw_query) if raw_query else {
        "title": "", "year": None, "season": None, "episode": None, "type": "movie"
    }
    query = parsed["title"]
    if not moviehash and not imdb_id and not query:
        raise ValueError("MISSING_SEARCH_QUERY")

    base_params = {"languages": language, "ai_translated": "exclude"}
    if moviehash:
        base_params["moviehash"] = moviehash
    if imdb_id:
        base_params["imdb_id"] = re.sub(r"\D", "", imdb_id).lstrip("0") or imdb_id
    if query:
        base_params["query"] = query
        base_params["type"] = parsed["type"]
        if parsed["season"] is not None:
            base_params["season_number"] = str(parsed["season"])
        if parsed["episode"] is not None:
            base_params["episode_number"] = str(parsed["episode"])

    first_params = dict(base_params)
    if parsed["year"] and not moviehash and not imdb_id:
        first_params["year"] = str(parsed["year"])

    res = await _query_os_subtitles(first_params, api_key, bearer_token)
    items = (res or {}).get("data") or []
    if not items and "year" in first_params:
        res = await _query_os_subtitles(base_params, api_key, bearer_token)
    return res


async def _open_subtitles_download(file_id, api_key, bearer_token=None):
    _check_rate_limit()
    url = "{}/download".format(OS_API_BASE)
    headers = {
        "Api-Key": api_key,
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if bearer_token:
        headers["Authorization"] = "Bearer {}".format(bearer_token)
    payload = {"file_id": int(file_id), "sub_format": "srt"}
    session = _get_shared_session()
    async with session.post(url, headers=headers, json=payload) as response:
        if response.status == 429:
            _set_rate_limit_from_response(response)
            raise RuntimeError("OPENSUBTITLES_RATE_LIMITED")
        if response.status == 406:
            raise RuntimeError("OPENSUBTITLES_DOWNLOAD_QUOTA_EXCEEDED")
        if response.status >= 400:
            raise RuntimeError("OPENSUBTITLES_DOWNLOAD_REQUEST_FAILED: status={}".format(response.status))
        result = await response.json(content_type=None)
    link = result.get("link")
    if not link:
        raise RuntimeError("OPENSUBTITLES_DID_NOT_RETURN_DOWNLOAD_LINK")
    return link


async def _fetch_subtitle_file(link, filename, max_retries=3):
    session = _get_shared_session()
    last_error = None
    for attempt in range(max_retries):
        try:
            async with session.get(link, headers={"User-Agent": USER_AGENT}) as response:
                if response.status == 429:
                    _set_rate_limit_from_response(response)
                    raise RuntimeError("OPENSUBTITLES_RATE_LIMITED")
                if response.status >= 400:
                    raise RuntimeError(f"HTTP {response.status}")
                cl_hdr = (response.headers.get("Content-Length") or "").strip()
                expected_len = int(cl_hdr) if cl_hdr.isdigit() else 0
                if expected_len > MAX_SUBTITLE_BYTES:
                    raise ValueError("SUBTITLE_TOO_LARGE")
                raw_bytes = await response.read()
                if len(raw_bytes) > MAX_SUBTITLE_BYTES:
                    raise ValueError("SUBTITLE_TOO_LARGE")
                if expected_len > 0 and len(raw_bytes) < expected_len:
                    raise ValueError(f"INCOMPLETE_SUBTITLE_DOWNLOAD ({len(raw_bytes)}/{expected_len})")
                if len(raw_bytes) < 256:
                    raise ValueError("File too small")
                decoded = _decode_subtitle_bytes(raw_bytes, filename)
                if "-->" not in decoded:
                    raise ValueError("INCOMPLETE_OR_INVALID_SRT_CONTENT")
                return decoded
        except Exception as e:
            last_error = e
            err_s = str(e)
            if "HTTP 401" in err_s or "HTTP 403" in err_s or "HTTP 404" in err_s:
                break
            if attempt < max_retries - 1:
                await asyncio.sleep(2 ** attempt)
    raise last_error


def _pick_file(files):
    cd1 = [f for f in files if str(f.get("cd_number", "1")) == "1"]
    pool = cd1 or files
    pool_sorted = sorted(pool, key=lambda f: f.get("file_size", 0) or f.get("size", 0), reverse=True)
    return pool_sorted[0]


def _score_candidate(item, parsed, language, release_hint=""):
    attrs = item.get("attributes") or {}
    fd = attrs.get("feature_details") or {}
    score = 0.0
    reasons = []

    if attrs.get("moviehash_match") is True:
        score += 200
        reasons.append("hash")
    if attrs.get("language") == language:
        score += 40
    if attrs.get("from_trusted") is True:
        score += 25
        reasons.append("trusted")

    try:
        rating = float(attrs.get("ratings", 0) or 0)
        score += rating * 6.0
    except Exception:
        pass

    try:
        dl = int(attrs.get("download_count", 0) or 0)
        score += min(dl, 100000) / 5000.0
    except Exception:
        pass

    title_q = (parsed.get("title") or "").lower().strip()
    movie_name = (fd.get("movie_name") or fd.get("parent_title") or "").lower().strip()
    if title_q and movie_name:
        q_words = set(w for w in re.findall(r"[a-z0-9]+", title_q) if len(w) > 1)
        m_words = set(w for w in re.findall(r"[a-z0-9]+", movie_name) if len(w) > 1)
        if q_words and m_words:
            if q_words == m_words:
                score += 60
                reasons.append("exact-title")
            elif q_words.issubset(m_words) or m_words.issubset(q_words):
                score += 30
                reasons.append("subset-title")
            else:
                overlap = len(q_words & m_words) / max(len(q_words), 1)
                if overlap >= 0.5:
                    score += overlap * 25
                else:
                    score -= 80
                    reasons.append("title-mismatch")

    target_year = parsed.get("year")
    if target_year and fd.get("year"):
        try:
            ry = int(fd.get("year"))
            diff = abs(ry - int(target_year))
            if diff == 0:
                score += 35
                reasons.append("year-match")
            elif diff <= 2:
                score += 10
            else:
                score -= 70
                reasons.append("year-mismatch")
        except Exception:
            pass

    if parsed.get("season") is not None and fd.get("season_number") is not None:
        try:
            if int(fd["season_number"]) == int(parsed["season"]):
                score += 25
            else:
                score -= 60
        except Exception:
            pass
    if parsed.get("episode") is not None and fd.get("episode_number") is not None:
        try:
            if int(fd["episode_number"]) == int(parsed["episode"]):
                score += 25
            else:
                score -= 60
        except Exception:
            pass

    release = str(attrs.get("release") or "").lower()
    if any(k in release for k in ("bluray", "bdrip", "web-dl", "webdl", "webrip", "1080p", "720p")):
        score += 15
        reasons.append("good-rel")
    if any(k in release for k in ("cam", "hdcam", "telesync", "ts")):
        score -= 40
        reasons.append("cam-penalty")

    hint_low = str(release_hint or "").lower()
    if hint_low:
        h_words = set(w for w in re.findall(r"[a-z0-9]+", hint_low) if len(w) > 2 and w not in NOISE_WORDS)
        r_words = set(w for w in re.findall(r"[a-z0-9]+", release))
        if h_words and (h_words & r_words):
            score += 15 * len(h_words & r_words)
            reasons.append("release-hint")

    return round(score, 2), reasons


async def subtitle_auto_handler(request):
    try:
        payload = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": "INVALID_JSON"}, status=400)

    moviehash = str(payload.get("moviehash", "")).strip().lower()
    stream_url = str(payload.get("stream_url", "")).strip()
    imdb_id = str(payload.get("imdb_id", "")).strip()
    query = str(payload.get("query", "")).strip()
    release_hint = str(payload.get("release_hint", "")).strip()
    language = str(payload.get("language", "ar")).strip().lower() or "ar"
    filename = str(payload.get("filename", "subtitle.srt")).strip()
    skip_ids = {int(x) for x in (payload.get("skip") or []) if str(x).isdigit()}
    try:
        duration_sec = float(payload.get("duration") or 0)
    except (ValueError, TypeError):
        duration_sec = 0.0

    if not moviehash and stream_url:
        computed = await compute_oshash_from_url(stream_url) if not re.search(r'/(movie|series|live)/|player_api|:\d+/', stream_url) else None
        if computed:
            moviehash = computed
            payload["moviehash"] = computed

    if not moviehash and not imdb_id and not query:
        return web.json_response({"ok": False, "error": "MISSING_SEARCH_QUERY"}, status=400)

    api_key = _load_api_key()
    if not api_key:
        return web.json_response({"ok": False, "error": "MISSING_OPENSUBTITLES_API_KEY"}, status=400)

    filename = os.path.basename(filename.replace("\\", "/")) or "subtitle.srt"
    if not filename.lower().endswith((".srt", ".vtt", ".ass", ".ssa", ".zip", ".gz")):
        filename = "{}.srt".format(filename)

    try:
        parsed = parse_media_query(query) if query else {
            "title": "", "year": None, "season": None, "episode": None, "type": "movie"
        }
        search_result = await _search_subtitles(payload, language, api_key)
        raw_results = list((search_result or {}).get("data") or [])
        if not raw_results:
            return web.json_response({"ok": False, "error": "NO_SUBTITLE_FOUND"}, status=404)

        filtered = []
        for item in raw_results:
            attrs = item.get("attributes") or {}
            if attrs.get("ai_translated") is True:
                continue
            files = attrs.get("files") or []
            if not files:
                continue
            chosen_file = _pick_file(files)
            fid = chosen_file.get("file_id")
            if fid is not None and int(fid) in skip_ids:
                continue
            filtered.append((item, chosen_file))

        if not filtered:
            return web.json_response({"ok": False, "error": "NO_SUBTITLE_FOUND"}, status=404)

        if imdb_id:
            imdb_num = re.sub(r"\D", "", imdb_id).lstrip("0") or "0"
            by_imdb = []
            for item, cf in filtered:
                fd = ((item.get("attributes") or {}).get("feature_details") or {})
                r_imdb = re.sub(r"\D", "", str(fd.get("imdb_id", ""))).lstrip("0") or "0"
                if r_imdb and r_imdb == imdb_num:
                    by_imdb.append((item, cf))
            if by_imdb:
                filtered = by_imdb

        scored = []
        for item, cf in filtered:
            sc, reasons = _score_candidate(item, parsed, language, release_hint=release_hint)
            scored.append((sc, reasons, item, cf))
        scored.sort(key=lambda x: x[0], reverse=True)

        best_fallback = None
        for idx, (sc, reasons, chosen, chosen_file) in enumerate(scored):
            attrs = chosen.get("attributes") or {}
            fd = attrs.get("feature_details") or {}
            file_id = chosen_file.get("file_id")
            exact_match = bool(attrs.get("moviehash_match", False))
            matched_movie = fd.get("movie_name") or fd.get("parent_title") or ""
            matched_year = fd.get("year") or ""
            low_confidence = (not exact_match) and (sc < 55)

            cache_key = _cache_key(payload, file_id, language)
            cached = _read_cache(cache_key)
            if cached and (language != "ar" or _has_valid_arabic(cached.get("content", ""))):
                subtitle_text = cached.get("content", "")
                was_cached = True
            else:
                download_link = await _open_subtitles_download(file_id, api_key)
                subtitle_text = await _fetch_subtitle_file(
                    download_link, chosen_file.get("file_name") or filename
                )
                was_cached = False
                if language == "ar" and not _has_valid_arabic(subtitle_text):
                    if idx < len(scored) - 1:
                        continue
                    return web.json_response(
                        {
                            "ok": False,
                            "error": "SUBTITLE_NOT_ARABIC_OR_CORRUPTED",
                            "detail": f"تم جلب ملف غير عربي أو تالف الترميز ({matched_movie or attrs.get('release', '')})",
                        },
                        status=422,
                    )

            cue_count, max_end = _count_cues_and_span(subtitle_text)
            if cue_count < 15:
                if idx < len(scored) - 1:
                    continue
                return web.json_response(
                    {
                        "ok": False,
                        "error": "SUBTITLE_PROCESSING_FAILED",
                        "detail": f"TOO_FEW_CUES ({cue_count})",
                    },
                    status=422,
                )

            duration_ok = None
            warning = None
            if duration_sec > 600 and max_end > 0:
                ratio = max_end / duration_sec
                duration_ok = 0.65 <= ratio <= 1.25
                if not duration_ok:
                    warning = "DURATION_MISMATCH"

            if not was_cached:
                _write_cache(
                    cache_key,
                    {
                        "format": "srt",
                        "file_id": file_id,
                        "language": language,
                        "moviehash": moviehash,
                        "imdb_id": imdb_id,
                        "query": query,
                        "release": attrs.get("release", ""),
                        "exact_match": exact_match,
                        "saved_at": time.time(),
                        "content": subtitle_text,
                    },
                )

            response_payload = {
                "ok": True,
                "format": "srt",
                "file_id": file_id,
                "cached": was_cached,
                "exact_match": exact_match,
                "matched_movie": matched_movie,
                "matched_year": matched_year,
                "release": attrs.get("release", ""),
                "score": sc,
                "confidence": "high" if exact_match or sc >= 90 else ("medium" if sc >= 55 else "low"),
                "low_confidence": low_confidence,
                "reasons": reasons,
                "duration_ok": duration_ok,
                "content": subtitle_text,
            }
            if warning:
                response_payload["warning"] = warning

            if duration_ok is False and idx < len(scored) - 1:
                if best_fallback is None:
                    best_fallback = response_payload
                continue

            return web.json_response(response_payload)

        if best_fallback is not None:
            return web.json_response(best_fallback)
        return web.json_response({"ok": False, "error": "NO_SUBTITLE_FOUND"}, status=404)

    except asyncio.CancelledError:
        raise
    except RuntimeError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=502)
    except (ValueError, OSError, zipfile.BadZipFile, gzip.BadGzipFile) as error:
        return web.json_response({"ok": False, "error": "SUBTITLE_PROCESSING_FAILED", "detail": str(error)}, status=500)

# --- SURGICAL_GUARD_SUB_AUTO ---
import re as _re

def _clean_search_query(q: str) -> str:
    s = (q or '').strip()
    s = _re.sub(r'[._]+', ' ', s)
    s = _re.sub(r'\b(1080p|720p|480p|2160p|4k|web-?dl|webrip|bluray|hdrip|x264|x265|hevc|aac)\b', ' ', s, flags=_re.I)
    s = _re.sub(r'\s+', ' ', s).strip()
    return s
