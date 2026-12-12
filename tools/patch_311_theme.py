#!/usr/bin/env python3
# STADIUM-311: نظام ثيمات موحّد + إصلاحات صغيرة آمنة.
# الاستعمال:  python3 tools/patch_311_theme.py [--check]   (من جذر المستودع)
# - idempotent (يتخطى ما طُبّق)، ينشئ .bak_TS قبل أي تعديل، ويتحقق count==expected.
import re, sys, shutil, time, os, subprocess
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRV = os.path.join(ROOT, "app/src/main/assets/srv/static")
TS = time.strftime("%Y%m%d_%H%M%S")
MARK = "STADIUM-311"
CHECK = "--check" in sys.argv
errors = []

def rd(p): return open(p, encoding="utf-8").read()
PENDING = {}
def wr(p, s): PENDING[p] = s
def flush():
    for p, s in PENDING.items():
        shutil.copy2(p, p + ".bak_" + TS)
        open(p, "w", encoding="utf-8").write(s)

def rep(s, old, new, count=1, what=""):
    n = s.count(old)
    if n != count:
        errors.append(f"{what or old[:50]!r}: expected {count}, found {n}")
        return s
    return s.replace(old, new)

# ---- الجدول: hex صريح -> متغيّر ثيم ----
TABLE = [
 ("#0a0408ee","var(--nav)"),
 ("#2d1219","var(--ln)"), ("#a38a8e","var(--mut)"), ("#f7eeee","var(--tx)"),
 ("#17080d","var(--panel1)"), ("#1a0910","var(--panel1)"),
 ("#0b0407","var(--panel2)"), ("#0a0408","var(--panel2)"),
 ("#12070b","var(--in)"), ("#12060a","var(--in)"),
 ("#1a0a10","var(--card)"), ("#1c0b11","var(--card2)"), ("#2a0b12","var(--card2)"), ("#2c1119","var(--card2)"),
 ("#ffb3bb","var(--bad-tx)"), ("#3a2a2e","var(--ln)"), ("#6b4a50","var(--mut)"),
 ("#5a0b18","var(--ph1)"), ("#12040a","var(--ph2)"),
 ("#4d0b16","var(--glow1)"), ("#2b060b","var(--glow2)"),
 ("#2a0508","var(--av-dark)"), ("#0a0306","var(--av-dark)"),
 ("#e11d2e","var(--r)"), ("#8a0c19","var(--rd)"),
]
PROT = re.compile(r"(var\((?:[^()]|\([^()]*\))*\))")   # لا نلمس fallback داخل var(...)
def table_apply(seg):
    parts = PROT.split(seg)
    for i in range(0, len(parts), 2):
        t = parts[i]
        t = re.sub(r"#e11d2e([0-9a-fA-F]{2})(?![0-9a-fA-F])",
                   lambda m: "rgba(var(--accent-rgb,225,29,46),%.2f)" % (int(m.group(1), 16) / 255), t)
        for hx, var in TABLE:
            t = re.sub(re.escape(hx) + r"(?![0-9a-fA-F])", var, t, flags=re.I)
        parts[i] = t
    return "".join(parts)

NEWROOT = (":root{--bg:#060307;--card:#1a0a10;--card2:#1c0b11;--in:#12070b;--panel1:#17080d;--panel2:#0b0407;--nav:rgba(10,4,8,.93);"
 "--ln:#2d1219;--r:#e11d2e;--r2:#ff4d5e;--rd:#8a0c19;--accent-rgb:225,29,46;--r-glow:rgba(225,29,46,.53);--r-shadow:rgba(225,29,46,.25);"
 "--ok:#2ee59d;--tx:#f7eeee;--mut:#a38a8e;--gl:rgba(255,255,255,.055);--glow1:#4d0b16;--glow2:#2b060b;--ph1:#5a0b18;--ph2:#12040a;"
 "--av-dark:#2a0508;--sh-lg:0 14px 40px rgba(0,0,0,.8);--sh-sm:0 6px 18px rgba(0,0,0,.6);--bad:#f87171;--bad-tx:#ffb3bb;--warn-tx:#ffb86b}")
EARLY = ('<script>/*STADIUM-311*/try{var __s=JSON.parse(localStorage.getItem("stadium.settings")||"null"),__t=__s&&__s.theme;'
         'if(/^(sport|night|light|green)$/.test(__t))document.documentElement.setAttribute("data-theme",__t)}catch(e){}</script>')

def patch_index(name):
    p = os.path.join(SRV, name)
    s = rd(p)
    if MARK in s: print("  =", name, "already patched"); return
    m = re.search(r":root\{--bg:#060307;--ln:#2d1219;[^}]*\}", s)
    if not m: errors.append(name + ": :root not found"); return
    head, root, rest = s[:m.start()], m.group(0), s[m.end():]
    # 1) مناطق خاصة قبل الجدول
    rest = rep(rest, "box-shadow:0 14px 40px #000c", "box-shadow:var(--sh-lg)", 1, name + " stage shadow")
    rest = rep(rest, "box-shadow:0 6px 18px #000a", "box-shadow:var(--sh-sm)", 1, name + " fab shadow")
    rest = rep(rest, "border: 3px solid rgba(225,29,46,.25)", "border: 3px solid rgba(var(--accent-rgb),.25)", 1, name + " radar")
    rest = rep(rest, "linear-gradient(90deg,#fff,var(--r2) 60%,var(--r))", "linear-gradient(90deg,var(--tx),var(--r2) 60%,var(--r))", 1, name + " brand")
    # 2) الجدول على كل شيء قبل hookSnippet فقط
    i = rest.find("const hookSnippet")
    if i < 0: errors.append(name + ": hookSnippet not found"); return
    before, after = rest[:i], rest[i:]
    before = table_apply(before)
    # XSS: بيانات المزوّد (النوع/المخرج/الممثلون) كانت تُحقن كـ HTML خام داخل WebView يملك Bridge
    before = rep(before, 'extra.innerHTML = extras.join("<br>");', 'extra.innerHTML = extras.map(esc).join("<br>");', 1, name + " xss extra")
    head = head.replace('<meta name="theme-color" content="#060307">',
                        '<meta name="theme-color" content="#060307">' + EARLY, 1)
    if EARLY not in head: errors.append(name + ": early theme script not inserted")
    out = head + NEWROOT + before + after
    # تحقق: لا hex أحمر باقٍ خارج :root/hookSnippet
    bare = "".join(PROT.split(before)[0::2])
    left = [h for h in ("#e11d2e","#8a0c19","#12070b","#17080d","#1a0a10","#2d1219") if h in bare]
    if left: errors.append(name + " leftover " + ",".join(left))
    if not CHECK: wr(p, out)
    print("  +", name)

def patch_file(name, extra=None, use_table=True):
    p = os.path.join(SRV, name)
    s = rd(p)
    if MARK in s: print("  =", name, "already patched"); return
    if use_table: s = table_apply(s)
    if extra: s = extra(s)
    s = "/* " + MARK + " */\n" + s
    if not CHECK: wr(p, s)
    print("  +", name)

def x_subauto(s):
    s = rep(s, "#2563eb", "var(--r2)", 1, "subauto blue")
    s = rep(s, "#1e3a8a", "var(--rd)", 1, "subauto blue2")
    return s

def x_submgr(s):
    # الحل: subtitle-manager كان يقرأ مفتاحاً غير موجود (stadium_settings_v2)؛ الإعدادات تُحفظ في stadium.settings
    helper = r'''/* STADIUM-311: جسر قراءة الإعدادات الحقيقية (stadium.settings) بصيغة subSize/subBg القديمة */
function __stSet() {
  try {
    const n = JSON.parse(localStorage.getItem("stadium.settings") || "null");
    if (n && n.sub) return JSON.stringify({ subSize: Math.round((Number(n.sub.size) || 20) / 20 * 100), subBg: n.sub.bg !== "none" });
  } catch (e) {}
  return localStorage.getItem("stadium_settings_v2");
}
'''
    s = rep(s, "/* STADIUM-288: independent sync from localStorage.stadium_settings_v2 */",
            helper + "/* STADIUM-288: independent sync from localStorage.stadium_settings_v2 */", 1, "submgr anchor")
    s = rep(s, "localStorage.getItem('stadium_settings_v2')", "__stSet()", 3, "submgr reads")
    return s

def x_pp(s):
    return s  # player-pro: الجدول يكفي (ph radial)

def x_settings_js(s):
    s = rep(s, '  try { localStorage.setItem("pp", JSON.stringify(map[S.net.perf] || "stable"));',
            '  if (window.__sdmPerf !== S.net.perf) try { window.__sdmPerf = S.net.perf; localStorage.setItem("pp", JSON.stringify(map[S.net.perf] || "stable"));',
            1, "perf guard")
    s = rep(s, "NATIVE.setOrientation(S.screen.orient); } catch (e) {} }\n}",
            "NATIVE.setOrientation(S.screen.orient); } catch (e) {} }\n  try { window.dispatchEvent(new Event(\"stadium:settings-changed\")); } catch (e) {}\n}",
            1, "settings event")
    old_exp = '  const txt = JSON.stringify(dump, null, 1), name'
    new_exp = r'''  /* STADIUM-311: لا تُصدِّر كلمات المرور إلا بموافقة صريحة (النسخة تحتوي بيانات اشتراكات) */
  let keep = true;
  try { if (/"pass"/.test(dump.ls.profiles || "")) keep = confirm("تضمين كلمات مرور الحسابات في النسخة الاحتياطية؟\nاختر «إلغاء» لإخفائها (ستُدخلها يدويًا بعد الاستعادة)."); } catch (e) {}
  if (!keep) {
    try { const P = JSON.parse(dump.ls.profiles); P.forEach(x => { if (x && x.pass) x.pass = ""; }); dump.ls.profiles = JSON.stringify(P); } catch (e) {}
    ["recents", "favs"].forEach(k => { if (dump.ls[k]) dump.ls[k] = dump.ls[k].replace(/\/(movie|series|live)\/[^\/"]+\/[^\/"]+\//g, (m, t) => "/" + t + "/***/***/"); });
  }
  const txt = JSON.stringify(dump, null, 1), name'''
    s = rep(s, old_exp, new_exp, 1, "export redact")
    s = rep(s, "Object.entries(d.ls || {}).forEach(([k, v]) => { try { localStorage.setItem(k, v); } catch (e) {} });",
            "Object.entries(d.ls || {}).forEach(([k, v]) => { if (!/^[\\w.\\-]{1,64}$/.test(k) || typeof v !== \"string\" || v.length > 3e6) return; try { localStorage.setItem(k, v); } catch (e) {} });",
            1, "import whitelist")
    return s

def patch_gradle():
    p = os.path.join(ROOT, "app/build.gradle.kts"); s = rd(p)
    if 'versionName = "1.0.3"' in s: print("  = gradle already"); return
    s = rep(s, "versionCode = 4", "versionCode = 5", 1, "versionCode")
    s = rep(s, 'versionName = "1.0.2"', 'versionName = "1.0.3"', 1, "versionName")
    if not CHECK: wr(p, s)
    print("  + build.gradle.kts (5 / 1.0.3)")

def main():
    print("== STADIUM-311 ==")
    for n in ("index.orig.html", "index.html"): patch_index(n)
    patch_file("subtitle-auto-patch.js", x_subauto)
    patch_file("subtitle-manager.js", x_submgr)
    patch_file("extractor.js")
    patch_file("player-pro.js")
    p = os.path.join(SRV, "stadium-settings.js"); s = rd(p)
    if "__sdmPerf" in s: print("  = stadium-settings.js already")
    else:
        s = x_settings_js(s)
        wr(p, s)
        print("  + stadium-settings.js")
    patch_gradle()
    if errors:
        print("\nFAILED:"); [print(" -", e) for e in errors]; sys.exit(1)
    if not CHECK: flush()
    # فحص صياغة
    bad = 0
    for f in os.listdir(SRV):
        if f.endswith(".js") and subprocess.call(["node", "--check", os.path.join(SRV, f)]) != 0: bad += 1
    print("JS syntax:", "OK" if not bad else f"{bad} FAILED")
    print("OK" if not bad else "CHECK FAILURES"); sys.exit(1 if bad else 0)
main()
