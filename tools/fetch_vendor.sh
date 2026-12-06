#!/usr/bin/env bash
# يحمّل مكتبات المشغّل للعمل دون إنترنت (شغّله مرة واحدة قبل البناء)
set -e
D="$(dirname "$0")/../app/src/main/assets/srv/static/vendor"; mkdir -p "$D"
curl -fL https://cdn.jsdelivr.net/npm/artplayer@5.4.0/dist/artplayer.js -o "$D/artplayer.js"
curl -fL https://cdn.jsdelivr.net/npm/hls.js@1.6.16/dist/hls.min.js -o "$D/hls.min.js"
curl -fL https://cdn.jsdelivr.net/npm/mpegts.js@1.7.3/dist/mpegts.js -o "$D/mpegts.js"
echo "done"
