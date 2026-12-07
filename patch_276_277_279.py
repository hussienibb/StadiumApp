import pathlib, sys

root = pathlib.Path(__file__).parent
srv = root / "app/src/main/assets/srv"
idx = srv / "static/index.html"
idx_orig = srv / "static/index.orig.html"

# --- #277: Buffer + Auto-Referer ---
old_pp = 'const PP={fast:{buf:20,sync:3,cap:0,start:-1},stable:{buf:60,sync:6,cap:0,start:-1},saver:{buf:40,sync:6,cap:480,start:0},saver480:{buf:15,sync:4,cap:480,start:0,hlsMaxBuf:15,backBuf:10}};'
new_pp = 'const PP={fast:{buf:30,sync:3,cap:0,start:-1},stable:{buf:60,sync:6,cap:0,start:-1},saver:{buf:60,sync:6,cap:480,start:0,hlsMaxBuf:60,backBuf:30},saver480:{buf:30,sync:4,cap:480,start:0,hlsMaxBuf:30,backBuf:15}};'
anchor_ref = 'if(!/^https?:\\/\\//i.test(input))return fail("صيغة غير مدعومة (rtmp/udp). استخدم VLC");'

# --- #279: Themes (Replace hardcoded reds) ---
theme_repls = {
    "#e11d2e": "var(--r)",
    "#ff4d5e": "var(--r2)",
    "#8a0c19": "var(--rd)",
    "#ff3347": "var(--r2)",
    "0 0 40px #e11d2e88": "0 0 40px var(--r)",
    "0 4px 14px #e11d2e55": "0 4px 14px var(--r)",
    "0 6px 18px #e11d2e40": "0 6px 18px var(--r)",
    "--art-theme:#e11d2e": "--art-theme:var(--r)",
}

for p in (idx, idx_orig):
    if not p.exists(): continue
    s = p.read_text(encoding="utf-8")
    
    # Apply #277
    if old_pp in s:
        s = s.replace(old_pp, new_pp)
        print(f"✓ {p.name}: Buffer updated")
    
    if 'if((input.includes("livekooravip.com")' not in s and anchor_ref in s:
        inject = anchor_ref + '\n  if((input.includes("livekooravip.com")||input.includes("siiir.online")) && !$("refIn").value.trim()) { $("refIn").value="https://912acsss8af382.sirtv.top/playerv5.php"; toast("تم حقن Referer تلقائياً", "ok"); }'
        s = s.replace(anchor_ref, inject)
        print(f"✓ {p.name}: Auto-Referer injected")

    # Apply #279
    for old, new in theme_repls.items():
        s = s.replace(old, new)
    print(f"✓ {p.name}: Themes variables applied")

    p.write_text(s, encoding="utf-8")

print("✅ Patches 276/277/279 applied successfully.")
