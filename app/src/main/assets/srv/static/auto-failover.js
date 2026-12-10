/* STADIUM-304 FINAL — auto-failover + live-edge chase */
(function(){
"use strict";
if(window.__stadiumFailover) return; window.__stadiumFailover=true;
var lastSwitch=0, switches=0, stallN=0, waitT0=0;
function cand(){ return window.__stadiumCandidates||[]; }
function cidx(){ return window.__stadiumCandIdx==null?-1:window.__stadiumCandIdx; }
function tryNext(why){
  var L=cand(); if(L.length<2) return false;
  var now=Date.now();
  if(now-lastSwitch<20000 || switches>=2) return false;
  var cur=cidx();
  for(var step=1; step<L.length; step++){
    var j=(cur+step)%L.length, r=L[j];
    if(!r||!r.url||r.kind==="wss") continue;
if(r.verified===false && L.length>2) continue;
    if(cur>=0 && r.url===L[cur].url) continue;
    lastSwitch=now; switches++; window.__stadiumCandIdx=j;
    var inp=document.getElementById("pageUrl"), ua=document.getElementById("uaIn"), rf=document.getElementById("refIn");
    if(inp) inp.value=r.url;
    if(ua) ua.value=r.ua||"";
    if(rf) rf.value=r.ref||"";
    if(window.toast) window.toast("⚠ "+why+" — تبديل تلقائي ("+(j+1)+"/"+L.length+")","ok");
    try{ window.ppCancelPendingSeek&&window.ppCancelPendingSeek(); }catch(e){}
    if(typeof window.loadStream==="function"){
      window.__stadiumAutoSwitch=true;
      window.loadStream();
      return true;
    }
    return false;
  }
  return false;
}
window.__stadiumTryNext=tryNext;
var _ls=window.loadStream;
if(typeof _ls==="function"){
  window.loadStream=function(){
    if(!window.__stadiumAutoSwitch){switches=0;stallN=0;}
    window.__stadiumAutoSwitch=false;
    return _ls.apply(this,arguments);
  };
}
var _fail=window.fail;
if(typeof _fail==="function"){
  window.fail=function(m){
    if(tryNext("فشل البث")) return;
    return _fail.apply(this,arguments);
  };
}
var _rec=window.recover;
if(typeof _rec==="function"){
  window.recover=function(v){
    stallN++;
    if(stallN>=2 && tryNext("تقطيع مستمر")){stallN=0;return;}
    return _rec.apply(this,arguments);
  };
}
setInterval(function(){ if(Date.now()-lastSwitch>60000) switches=0; },30000);
document.addEventListener("waiting",function(e){
  var v=e.target; if(!v||v.tagName!=="VIDEO") return;
  if(!waitT0) waitT0=Date.now();
  setTimeout(function(){
    if(!waitT0) return;
    var d=Date.now()-waitT0, h=window.hls;
    if(d>4000 && h && h.media===v && isFinite(h.liveSyncPosition)){
      var gap=h.liveSyncPosition-v.currentTime;
      if(gap>20){
        try{
          v.currentTime=h.liveSyncPosition;
          if(window.toast) window.toast("⏩ قفز لحافة البث","ok");
        }catch(e){}
      }
    }
    waitT0=0;
  },9000);
},true);
document.addEventListener("playing",function(){ waitT0=0; },true);
})();
