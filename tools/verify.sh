#!/usr/bin/env bash
# فحص سريع قبل البناء: التعديلات مطبّقة؟ بايثون وJS سليمان؟ المكتبات المحلية موجودة؟
set -e
cd "$(dirname "$0")/.."
SRV=app/src/main/assets/srv
python3 tools/patch_srv.py --check
python3 -m py_compile $SRV/*.py && echo "✓ Python"
rm -rf $SRV/__pycache__
command -v node >/dev/null && for f in $SRV/static/*.js; do node --check "$f"; done && echo "✓ JS"
[ -f $SRV/static/vendor/hls.min.js ] && echo "✓ vendor محلي" || echo "! شغّل tools/fetch_vendor.sh (سيعمل بالبديل CDN مع إنترنت فقط)"
