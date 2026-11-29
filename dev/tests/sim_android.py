"""안드로이드 앱의 파이썬 진입점(android_main.run)을 PC에서 흉내 내어 돌려 본다.
- 조판: Raqm 없이(단순 조판)   - OCR: 콜백 경유(여기서는 Tesseract가 ML Kit 자리를 대신한다)
- 글꼴: --fonts 로 준 폴더(+시스템)   사용: python tests/sim_android.py 사진 출력폴더"""
import json
import os
import sys

os.environ["SCAN2SVG_BASIC_LAYOUT"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "app", "src", "main", "python"))
import android_main  # noqa: E402
import scan2svg as S  # noqa: E402


if os.environ.get("SIM_OLD_PILLOW"):  # Pillow 10 이전 흉내: 정수 글자 크기만, 소수 좌표 없음
    from PIL import ImageFont
    _tt = ImageFont.truetype

    def _old(font=None, size=10, index=0, encoding="", layout_engine=None):
        if isinstance(size, float):
            raise TypeError("'float' object cannot be interpreted as an integer")
        return _tt(font, size, index, encoding, layout_engine)
    ImageFont.truetype = _old
    S._SUBPIXEL_TEXT = False

if os.environ.get("SIM_FONTS"):  # 기기 글꼴 흉내: 이 폴더의 글꼴만 쓴다
    S.default_font_dirs = lambda: [os.environ["SIM_FONTS"]]


class Bridge:
    def log(self, s):
        print(s, flush=True)

    def ocr(self, path):
        import cv2
        img = cv2.imread(path, 0)
        ws, chars = S._tess(img, "kor+eng", 7 if img.shape[0] < 140 else 6)
        out = []
        for c in chars:  # 기기 OCR처럼 글자의 세로 중심을 붙인다(그 글자를 품은 단어의 세로 중심)
            cx = (c[1] + c[2]) / 2
            w = min(ws, key=lambda w: 0 if w["x"] <= cx <= w["x"] + w["w"] else min(abs(cx - w["x"]), abs(cx - w["x"] - w["w"])), default=None)
            out.append(list(c) + ([w["y"] + w["h"] / 2] if w else []))
        return json.dumps(dict(words=ws, chars=out), ensure_ascii=False)


if __name__ == "__main__":
    out = json.loads(android_main.run(sys.argv[1], sys.argv[2], sys.argv[3:], sys.argv[2] + "/cache", Bridge()))
    print("ok" if out["ok"] else out["error"] + "\n" + out.get("trace", ""))
    if out["ok"]:
        print({k: out["stats"].get(k) for k in ("raqm", "counts", "pixels_off", "total_sec", "ocr_calls", "reread_lines", "reread_changed")})
    print(android_main.versions())
