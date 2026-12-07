#!/usr/bin/env python3
"""Patch #289: Animated sports loading screen (radar + stages)."""
import pathlib, shutil, sys, time, subprocess

TS = time.strftime("%Y%m%d_%H%M%S")
BASE = pathlib.Path(__file__).parent
STATIC = BASE / "app/src/main/assets/srv/static"
ORIG = STATIC / "index.orig.html"

bak = ORIG.with_suffix(f".html.bak_{TS}")
shutil.copy2(ORIG, bak)
print(f"💾 {bak.name}")

s = ORIG.read_text(encoding="utf-8")

# ═══ 1) Replace <div class="ov"> markup ═══
old_ov = '<div class="ov" id="ov"><div class="spin"></div><div id="ovT">جاري التحميل…</div><button class="btn g sm" id="ovX">إلغاء</button></div>'

new_ov = '''<div class="ov" id="ov">
   <div class="radar"><div class="radar-ring"></div><div class="radar-ball"></div></div>
   <div id="ovT">جاري التحضير…</div>
   <div class="ov-steps">
    <div class="ov-step" data-stage="0"><span>🔍</span><b>فحص</b></div>
    <div class="ov-step" data-stage="1"><span>🖱️</span><b>تجاوز</b></div>
    <div class="ov-step" data-stage="2"><span>📡</span><b>تحقق</b></div>
   </div>
   <button class="btn g sm" id="ovX">إلغاء</button>
  </div>'''

if old_ov not in s:
    print("❌ .ov markup anchor not found")
    sys.exit(1)
s = s.replace(old_ov, new_ov, 1)
print("   ✓ .ov markup: radar + stages")

# ═══ 2) Add CSS for new loading animation ═══
if "STADIUM-289" not in s:
    css_anchor = "</style></head><body>"
    new_css = """
/* ═══ STADIUM-289: Sports loading screen ═══ */
.radar { width: 80px; height: 80px; position: relative; margin-bottom: 4px; }
.radar-ring { width: 100%; height: 100%; border: 3px solid rgba(225,29,46,.25); border-radius: 50%; animation: radar-pulse 1.5s ease-out infinite; }
.radar-ball { position: absolute; top: 50%; left: 50%; width: 34px; height: 34px; margin: -17px 0 0 -17px; border-radius: 50%; background: linear-gradient(135deg, var(--r,#e11d2e), var(--rd,#8a0c19)); box-shadow: 0 4px 20px var(--r-glow, rgba(225,29,46,.5)); animation: ball-bounce 1.2s ease-in-out infinite; }
@keyframes radar-pulse { 0% { transform: scale(.7); opacity: 1 } 100% { transform: scale(1.4); opacity: 0 } }
@keyframes ball-bounce { 0%,100% { transform: translateY(-6px) scale(1) } 50% { transform: translateY(6px) scale(1.1) } }
.ov-steps { display: flex; gap: 16px; margin: 4px 0 8px; justify-content: center; }
.ov-step { display: flex; flex-direction: column; align-items: center; gap: 2px; opacity: .35; transition: opacity .3s, transform .3s; font-size: 10px; color: #fff; }
.ov-step.active { opacity: 1; transform: scale(1.1); }
.ov-step.done { opacity: .6; }
.ov-step.done span::after { content: " ✓"; color: var(--ok,#2ee59d); }
.ov-step span { font-size: 22px; line-height: 1; }
.ov-step b { font-weight: 700; font-size: 10px; letter-spacing: 0.3px; }
"""
    if css_anchor in s:
        s = s.replace(css_anchor, new_css + css_anchor, 1)
        print("   ✓ CSS: radar + stages animation")

# ═══ 3) Replace showLoad() function ═══
old_show = '''function showLoad(){
 stage.classList.add("run","load");stage.classList.remove("idle");t0=Date.now();ovT.textContent="جاري التحميل…";
 clearInterval(tick);tick=setInterval(()=>{ovT.textContent=`جاري التحميل… ${Math.floor((Date.now()-t0)/1000)} / 60ث`},1000)}'''

new_show = '''function showLoad(){
 stage.classList.add("run","load");stage.classList.remove("idle");t0=Date.now();
 const steps=document.querySelectorAll(".ov-step");
 steps.forEach(s=>s.classList.remove("active","done"));
 if(steps[0])steps[0].classList.add("active");
 ovT.textContent="جاري التحضير…";
 clearInterval(tick);
 tick=setInterval(()=>{
  const sec=Math.floor((Date.now()-t0)/1000);
  let a=0;if(sec>=30)a=2;else if(sec>=10)a=1;
  steps.forEach((s,i)=>{s.classList.toggle("active",i===a);s.classList.toggle("done",i<a)});
  const labels=["جاري فحص الصفحة…","جاري تجاوز الحماية…","جاري التحقق من المصدر…"];
  ovT.textContent=labels[a]+" ("+sec+"ث)";
 },1000)}'''

if old_show not in s:
    print("❌ showLoad() anchor not found")
    sys.exit(1)
s = s.replace(old_show, new_show, 1)
print("   ✓ showLoad(): stages + timing")

ORIG.write_text(s, encoding="utf-8")

# ═══ Regenerate ═══
print("\n🔄 Regenerating index.html...")
r = subprocess.run([sys.executable, "tools/patch_srv.py"], cwd=BASE, capture_output=True, text=True)
if r.returncode != 0:
    print(f"❌ {r.stderr}")
    sys.exit(1)

print("\n✅ patch #289 complete!")
print(f"💾 backup: {bak.name}")
print("\n📋 Test (after build):")
print("   1. Tap a channel to load")
print("   2. See radar animation + 3 stage indicators")
print("   3. Stage 0 (فحص) highlights 0-10s")
print("   4. Stage 1 (تجاوز) 10-30s, Stage 2 (تحقق) 30s+")
print("   5. After load: ✓ checks appear on completed stages")
