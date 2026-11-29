#!/bin/bash
# 로컬 회귀 시험: 합성 사진 2장을 변환하고 정답과 견준다(text exact / font ok).
# 쓰는 법: bash dev/regress.sh   (저장소 맨 위에서. 파이썬 3.10+, opencv-python, numpy, pillow, pytesseract+Tesseract(kor), playwright(chromium) 필요)
set -u
R=$(cd "$(dirname "$0")/.." && pwd)
PY=$R/app/src/main/python
T=$R/dev/tests
OUT=${OUT:-$R/dev/out}
mkdir -p "$OUT"
for f in test_photo test2_photo; do
  for mode in normal basic; do
    d=$OUT/${f}_$mode; mkdir -p "$d"
    cp "$R/dev/testdata/$f.jpg" "$R/dev/testdata/${f}_truth.json" "$d/"
    if [ $mode = basic ]; then export SCAN2SVG_BASIC_LAYOUT=1; else unset SCAN2SVG_BASIC_LAYOUT; fi
    python3 "$PY/scan2svg.py" "$d/$f.jpg" -o "$d/result.svg" 2>&1 | grep -E "Error|Trace|총" || true
    python3 "$T/check.py" "$d" > "$d/check.txt" 2>&1
    echo "== $f ($mode): $(grep -E 'text exact' "$d/check.txt" | cut -c1-200)"
  done
done
