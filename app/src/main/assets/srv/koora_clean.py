import re, time
import urllib.parse as up
# لقاح #250: تمييز CDN الصور (p16/p19) عن CDN الفيديو (v16/v19)
AD_HOST_RE = re.compile(r"p(?:16|19)-common-sign|byteimg|ibytedtos|bytedance|musical\.ly", re.I)
IMG_EXT_RE = re.compile(r"\.(?:jpe?g|png|webp|gif)(?:[?#]|$)", re.I)
HEAD_TAGS = {"#EXTM3U", "#EXT-X-VERSION", "#EXT-X-TARGETDURATION", "#EXT-X-PLAYLIST-TYPE", "#EXT-X-INDEPENDENT-SEGMENTS", "#EXT-X-ALLOW-CACHE", "#EXT-X-START"}
STICKY = ("#EXT-X-KEY", "#EXT-X-MAP")
_STATE = {}

def _is_ad(uri, base):
    full = up.urljoin(base, uri) if base else uri
    if AD_HOST_RE.search(full): return True
    bh = (up.urlparse(base).hostname or "") if base else ""
    return bool(IMG_EXT_RE.search(full) and bh and (up.urlparse(full).hostname or "") != bh)

def _int(s, d=0):
    try: return int(s.split(":", 1)[1])
    except Exception: return d

def clean_koora_manifest(text, key="", base=""):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines or lines[0] != "#EXTM3U" or any(l.startswith(("#EXT-X-STREAM-INF", "#EXT-X-MEDIA:")) for l in lines): return text
    head, blocks, pending, ms, ds, ended = [], [], [], 0, 0, False
    for s in lines:
        n = s.split(":", 1)[0]
        if n == "#EXT-X-MEDIA-SEQUENCE": ms = _int(s)
        elif n == "#EXT-X-DISCONTINUITY-SEQUENCE": ds = _int(s)
        elif n == "#EXT-X-ENDLIST": ended = True
        elif s.startswith("#"):
            if n in HEAD_TAGS and not blocks and not pending: head.append(s)
            else: pending.append(s)
        else:
            blocks.append((pending, s)); pending = []
    now = time.time()
    st = _STATE.get(key)
    if st is None or ms < st["last_ms"]:
        st = _STATE[key] = {"sn": {}, "cc": {}, "df": {}, "next": None, "last_cc": ds, "last_kept": None, "pend_removed": False, "last_ms": ms, "t": now}
    st["last_ms"], st["t"] = ms, now
    carry, kept = {}, []
    for i, (tags, uri) in enumerate(blocks):
        o = ms + i
        ad = _is_ad(uri, base)
        own = {t.split(":", 1)[0]: t for t in tags if t.split(":", 1)[0] in STICKY}
        if ad:
            carry.update(own)
            if st["last_kept"] is None or o > st["last_kept"]: st["pend_removed"] = True
            continue
        if o not in st["sn"]:
            need = any(t == "#EXT-X-DISCONTINUITY" for t in tags) or (st["pend_removed"] and st["last_kept"] is not None)
            st["next"] = o if st["next"] is None else st["next"] + 1
            st["sn"][o] = st["next"]; st["last_cc"] += 1 if need else 0
            st["cc"][o], st["df"][o] = st["last_cc"], need
            st["pend_removed"], st["last_kept"] = False, o
        extra = [carry[k] for k in carry if k not in own]; carry = {}
        body = [t for t in tags if t != "#EXT-X-DISCONTINUITY"]
        kept.append((o, extra + body, uri))
    for k in [k for k in st["sn"] if k < ms - 4]:
        st["sn"].pop(k, None); st["cc"].pop(k, None); st["df"].pop(k, None)
    for k in [k for k, v in _STATE.items() if now - v["t"] > 900]: _STATE.pop(k, None)
    while len(_STATE) > 8: _STATE.pop(min(_STATE, key=lambda k: _STATE[k]["t"]), None)
    
    # 🛑 لقاح #240: لا نُعيد PNG (Steganography) — قائمة فارغة بدل الصور
    if not kept:
        return "#EXTM3U\n#EXT-X-VERSION:3\n"
        
    out = list(head)
    first = kept[0][0] if kept else None
    out.append("#EXT-X-MEDIA-SEQUENCE:%d" % (st["sn"][first] if first is not None else (st["next"] + 1 if st["next"] is not None else ms)))
    if first is not None:
        dseq = st["cc"][first] - (1 if st["df"][first] else 0)
        if dseq > 0: out.append("#EXT-X-DISCONTINUITY-SEQUENCE:%d" % dseq)
    for o, tags, uri in kept:
        if st["df"][o]: out.append("#EXT-X-DISCONTINUITY")
        out += tags; out.append(uri)
    if ended: out.append("#EXT-X-ENDLIST")
    return "\n".join(out) + "\n"

def seg_kind(head: bytes) -> str:
    for p in range(0, min(len(head) - 189, 1500)):
        if head[p] == 0x47 and head[p + 188] == 0x47 and (p + 376 >= len(head) or head[p + 376] == 0x47):
            return "TS" if p == 0 else f"TS+prefix({p}B)"
    if head[:4] == b"\x89PNG": return "PNG-image"
    if head[:3] == b"\xff\xd8\xff": return "JPEG-image"
    if head.lstrip()[:1] == b"<": return "HTML"
    return "unknown:" + head[:6].hex()

def describe_playlist(text, base=""):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if any(l.startswith("#EXT-X-STREAM-INF") for l in lines):
        return "master variants=%d" % len([l for l in lines if not l.startswith("#")])
    uris = [l for l in lines if not l.startswith("#")]
    ads = [u for u in uris if _is_ad(u, base)]
    kept = len(uris) - len(ads)
    
    # إضافة عينة من الروابط لنفهم لماذا يتم اعتبارها إعلانات
    sample = []
    if ads:
        sample = [up.urlparse(u).hostname or u[-20:] for u in ads[:2]]
    
    return "media entries=%d ads=%d kept=%d ad_domains=%s" % (len(uris), len(ads), kept, sample)

# --- SURGICAL_GUARD_KOORA ---
def ensure_valid_m3u8(text: str) -> str:
    s = (text or '').lstrip('\ufeff').strip()
    if not s or '#EXTM3U' not in s:
        return '#EXTM3U\n'
    return s if s.endswith('\n') else s + '\n'
