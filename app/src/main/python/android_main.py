"""안드로이드 앱에서 scan2svg를 부르는 진입점.

앱(Kotlin)이 넘겨주는 bridge 객체로 진행 메시지를 보내고, OCR은 기기 내장 엔진(ML Kit)에 맡긴다.
  bridge.log(문자열)            진행 메시지
  bridge.ocr(PNG 경로) -> JSON  {"words": [{text,x,y,w,h,conf}], "chars": [[글자, 왼쪽, 오른쪽], ...]}
"""
import json
import os
import traceback

import cv2

import scan2svg as S


class _DeviceOcr:
    char_y = True  # 글자 상자의 세로 중심도 준다 → 다시 읽기를 줄들을 쌓은 몇 장으로 끝낼 수 있다

    def __init__(self, bridge, tmp_dir):
        self.bridge, self.tmp_dir, self.n = bridge, tmp_dir, 0

    def __call__(self, img, single_line, lang):
        self.n += 1
        path = os.path.join(self.tmp_dir, "ocr_in.png")
        cv2.imwrite(path, img)
        d = json.loads(str(self.bridge.ocr(path)))
        words = [dict(text=w["text"], x=float(w["x"]), y=float(w["y"]), w=float(w["w"]), h=float(w["h"]),
                      conf=float(w["conf"])) for w in d.get("words", []) if w.get("text", "").strip()]
        chars = [(c[0], float(c[1]), float(c[2])) + ((float(c[3]),) if len(c) > 3 else ()) for c in d.get("chars", [])]
        return words, chars


class _DeviceMath:
    """수식 찾기·읽기를 앱의 ONNX Runtime으로(math_ocr.py의 전·후처리 + Kotlin Ort.kt의 실행)."""

    def __init__(self, bridge, model_dir, cache_dir, font_dirs):
        import math_ocr
        runner = math_ocr.DeviceRunner(bridge, os.path.join(cache_dir, "ort"))
        self.finder = math_ocr.MathFinder(runner)
        self.reader = math_ocr.MathReader(runner, model_dir)
        self.font = math_ocr.math_font(list(font_dirs) + [model_dir])

    def find(self, bgr):
        return self.finder.find(bgr)

    def read(self, crop):
        return self.reader.read(crop)


_FAULT = None


def _fault_on(cache_dir):
    """파이썬·네이티브 코드가 멈추면(SIGSEGV 등) 그때의 파이썬 호출 위치를 파일에 남긴다(다음 실행 때 앱이 보여 준다)."""
    global _FAULT
    try:
        import faulthandler
        if _FAULT is None:
            _FAULT = open(os.path.join(str(cache_dir), "py_fault.txt"), "w")
            faulthandler.enable(_FAULT, all_threads=True)
    except Exception:
        pass


def _options(opts):
    """앱 설정(JSON 문자열): {"fallback_font": true, "context_check": true}"""
    try:
        o = json.loads(str(opts)) if opts else {}
    except Exception:
        o = {}
    S.FALLBACK_FONT = bool(o.get("fallback_font", True))
    S.CONTEXT_CHECK = bool(o.get("context_check", True))
    S.PAPER_A4 = bool(o.get("paper_a4", True))
    return o


def _progress(bridge):
    def p(frac, label=""):
        try:
            bridge.progress(float(frac), str(label))
        except Exception:
            pass
    return p


def run(image_path, out_dir, font_dirs, cache_dir, bridge, model_dir="", opts=""):
    """사진 한 장을 변환한다. 결과 파일은 out_dir에: result.svg, result_preview.png, result_compare.jpg, result_report.json
    돌려주는 값은 JSON 문자열: {"ok": true, "stats": {...}} 또는 {"ok": false, "error": "...", "trace": "..."}"""
    try:
        image_path, out_dir, cache_dir = str(image_path), str(out_dir), str(cache_dir)
        os.makedirs(out_dir, exist_ok=True)
        os.makedirs(cache_dir, exist_ok=True)
        _fault_on(cache_dir)
        S.LOG_SINK = lambda s: bridge.log(str(s))
        S.PROGRESS = _progress(bridge)
        o = _options(opts)
        rect = not bool(o.get("no_rectify"))  # 불러온 PDF 쪽: 이미 반듯하다
        S.CACHE_DIR = cache_dir
        ocr = _DeviceOcr(bridge, cache_dir)
        S.OCR_BACKEND = ocr
        S.MATH_BACKEND = None
        if model_dir and os.path.exists(os.path.join(str(model_dir), "mfd.onnx")):
            try:
                S.MATH_BACKEND = _DeviceMath(bridge, str(model_dir), cache_dir, [str(d) for d in font_dirs])
            except Exception as e:
                bridge.log(f"    ! 수식 인식을 준비하지 못함({type(e).__name__}: {e})")
        # 1단계: 펴기·보정만 먼저 해서 '스캔'을 내놓는다(앱이 바로 열고 필기할 수 있게)
        import time as _t
        t0 = _t.time()
        prepared = S.prepare(image_path, max_side=2400, do_rectify=rect)
        flat = prepared[0]
        import cv2
        tmp = os.path.join(out_dir, "result_scan.jpg.tmp")
        cv2.imwrite(tmp + ".jpg", flat, [cv2.IMWRITE_JPEG_QUALITY, 90])
        os.replace(tmp + ".jpg", os.path.join(out_dir, "result_scan.jpg"))
        h, w = flat.shape[:2]
        bridge.log(f"[1] 스캔 준비 {w}x{h} ({_t.time() - t0:.1f}s)")
        try:
            bridge.scanReady(int(w), int(h))
        except Exception:
            pass
        # 2단계: 재구성
        stats = S.process(image_path, os.path.join(out_dir, "result.svg"),
                          font_dirs=[str(d) for d in font_dirs], max_side=2400, do_rectify=rect, prepared=prepared)
        stats["ocr_calls"] = ocr.n
        return json.dumps(dict(ok=True, stats=stats), ensure_ascii=False, default=str)
    except BaseException as e:  # process()는 입력이 잘못되면 SystemExit를 던진다
        return json.dumps(dict(ok=False, error=f"{type(e).__name__}: {e}", trace=traceback.format_exc()), ensure_ascii=False)


def warm_edit(page_dir, font_dirs, cache_dir):
    """고치기 준비: result.svg를 임시 PDF로 한 번 만들어 글꼴 자료(svg2pdf의 기억)를 채운다. 첫 고치기가 빨라진다."""
    try:
        import svg2pdf
        svg = os.path.join(str(page_dir), "result.svg")
        if os.path.isfile(svg):
            tmp = os.path.join(str(cache_dir), "warm_edit.pdf")
            svg2pdf.svg_to_pdf(svg, tmp, _faces(font_dirs, cache_dir))
            os.remove(tmp)
        return "ok"
    except BaseException as e:
        return f"{type(e).__name__}: {e}"


_FACES = {}


def _faces(font_dirs, cache_dir):
    """글꼴 목록. 고치기마다 글꼴 폴더 수백 개를 다시 훑지 않게, 폴더의 파일 목록이 그대로면 기억해 둔 것을 쓴다."""
    S.CACHE_DIR = str(cache_dir)
    dirs = [str(d) for d in font_dirs] + S.default_font_dirs()
    sig = []
    for d in dirs:
        try:
            sig.append((d, tuple(sorted(os.listdir(d))), os.path.getmtime(d)))
        except OSError:
            sig.append((d, None, 0))
    sig = tuple(sig)
    got = _FACES.get("sig")
    if got != sig:
        _FACES["faces"] = S.load_fonts(dirs)  # 변환 때와 같은 글꼴 색인 캐시
        _FACES["sig"] = sig
    return _FACES["faces"]


def run_page(image_path, page_dir, font_dirs, cache_dir, bridge, model_dir="", opts=""):
    """문서함의 한 쪽을 변환한다. page_dir에 result.svg, result_scan.jpg(펴고 보정한 원본), page.pdf(화면 표시·내보내기용),
    result_report.json을 남긴다. 돌려주는 값은 run()과 같은 JSON."""
    import time
    r = json.loads(run(image_path, page_dir, font_dirs, cache_dir, bridge, model_dir, opts))
    if not r.get("ok"):
        return json.dumps(r, ensure_ascii=False)
    try:
        import svg2pdf
        t = time.time()
        page_dir = str(page_dir)
        info = svg2pdf.svg_to_pdf(os.path.join(page_dir, "result.svg"), os.path.join(page_dir, "page.pdf"),
                                  _faces(font_dirs, cache_dir))
        r["stats"]["pdf_sec"] = round(time.time() - t, 2)
        r["stats"]["pdf"] = info
        bridge.log(f"[7] PDF 쪽 만들기 ({r['stats']['pdf_sec']}s)")
    except BaseException as e:
        r["stats"]["pdf_error"] = f"{type(e).__name__}: {e}"
        r["pdf_trace"] = traceback.format_exc()
    return json.dumps(r, ensure_ascii=False, default=str)


def apply_edits(page_dir, edits_json, font_dirs, cache_dir):
    """편집 작업 목록(JSON 배열)을 원본 요소에 처음부터 적용해 result.svg·page.pdf·elements.json을 다시 만든다.
    돌려주는 값: {"ok": true, "applied": n, "failed": [...]} 또는 {"ok": false, "error": ...}"""
    try:
        import edit
        _fault_on(cache_dir)
        edits = json.loads(str(edits_json)) if edits_json else []
        r = edit.apply_edits(str(page_dir), edits, _faces(font_dirs, cache_dir))
        return json.dumps(dict(ok=True, **r), ensure_ascii=False)
    except BaseException as e:
        return json.dumps(dict(ok=False, error=f"{type(e).__name__}: {e}", trace=traceback.format_exc()), ensure_ascii=False)


def font_families(font_dirs, cache_dir):
    """글꼴 모음 이름과 굵기들 [[이름, [굵기…], 고정폭?, 명조?], …] (이름순)"""
    try:
        fam = {}
        for f in _faces(font_dirs, cache_dir):
            if f.italic:
                continue
            fam.setdefault(f.family, set()).add(int(f.weight))
            fam.setdefault("__mono__" + f.family, S.is_mono(f))
            fam.setdefault("__serif__" + f.family, S.is_serif(f))
        out = [[k, sorted(v), fam["__mono__" + k], fam["__serif__" + k]] for k, v in fam.items() if not k.startswith("__")]
        out.sort(key=lambda x: x[0].lower())
        return json.dumps(out, ensure_ascii=False)
    except BaseException:
        return "[]"


def page_text(page_dir):
    """쪽의 글자 줄 [[id, 글], ...] (위에서 아래로)"""
    try:
        import edit
        return json.dumps(edit.text_of(str(page_dir)), ensure_ascii=False)
    except BaseException:
        return "[]"


def export_pdf(spec_json, out_pdf, font_dirs, cache_dir):
    """여러 쪽을 PDF 하나로 묶는다(필기 포함).
    spec_json: {"title": "...", "pages": [{"svg": 경로, "ink": 경로|null, "scan": 경로|null}, ...]}"""
    try:
        import svg2pdf
        spec = json.loads(str(spec_json))
        info = svg2pdf.pages_to_pdf(spec["pages"], str(out_pdf), _faces(font_dirs, cache_dir), spec.get("title"))
        return json.dumps(dict(ok=True, info=info), ensure_ascii=False)
    except BaseException as e:
        return json.dumps(dict(ok=False, error=f"{type(e).__name__}: {e}", trace=traceback.format_exc()), ensure_ascii=False)


def find_quad_nv21(data, w, h):
    """스캔 카메라용: 작은 미리보기 한 장(NV21 바이트)에서 엔진과 같은 방법으로 종이 네 모서리를 찾는다.
    돌려주는 값: "x0,y0,x1,y1,x2,y2,x3,y3"(0..1, TL TR BR BL) 또는 ""(못 찾음)."""
    try:
        import numpy as np
        w, h = int(w), int(h)
        a = np.frombuffer(bytes(data), np.uint8)
        img = cv2.cvtColor(a[:w * h * 3 // 2].reshape(h * 3 // 2, w), cv2.COLOR_YUV2BGR_NV21)
        q = S.find_page_quad(img, side=max(w, h), refine=False)
        if q is None:
            return ""
        return ",".join(f"{v / (w if i % 2 == 0 else h):.5f}" for i, v in enumerate(q.ravel().tolist()))
    except BaseException:
        return ""


def versions():
    """앱 정보 화면·테스트용: 들어 있는 라이브러리 버전과 조판 방식."""
    import numpy
    import PIL
    from PIL import features
    return json.dumps(dict(opencv=cv2.__version__, numpy=numpy.__version__, pillow=PIL.__version__,
                           raqm=bool(features.check("raqm")), freetype=features.version("freetype2")))


def font_probe(out_dir, font_dirs, text="요일 과학 동아리 Abc 2026"):
    """검사용: 글꼴이 이 기기에서 제대로 그려지는지 눈으로 볼 표본 그림(font_probe.png)을 만든다.
    font_dirs의 글꼴 전부와, 기기 글꼴 가운데 몇 가지를 한 줄씩 그리고 글자 폭도 적어 돌려준다."""
    from PIL import Image, ImageDraw
    out_dir = str(out_dir)
    rows, notes = [], []
    picked = []
    for d in [str(x) for x in font_dirs]:
        for root, _, files in os.walk(d):
            for fn in sorted(files):
                if fn.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
                    try:
                        picked += [S.Face(f) for f in S._scan_font_file(os.path.join(root, fn))]
                    except Exception as e:
                        notes.append(f"{fn}: 읽지 못함 {type(e).__name__}: {e}")
    system = S.load_fonts(S.default_font_dirs(), cache_path=os.path.join(out_dir, "probe_fonts.json"))
    picked += [f for f in system if f.family in ("Noto Sans CJK KR", "Noto Serif CJK KR", "Roboto") and f.weight in (400, 700)
               and not f.italic][:8]
    for f in picked:
        label = f"{f.family} / {f.style} / {f.weight} / {os.path.basename(f.path)}" + (f" var={f.var}" if f.var else "")
        im = Image.new("L", (1100, 96), 255)
        d = ImageDraw.Draw(im)
        d.text((8, 2), label.encode("ascii", "replace").decode(), fill=0)
        try:
            font = f.pil(48.0)
            S.t_draw(d, (12, 76), text, font, fill=0)
            note = f"{label}: 폭 {S.t_len(font, text):.1f}px, 요={f.adv('요'):.3f} A={f.adv('A'):.3f} 먹 {int((255 - __import__('numpy').asarray(im)[18:]).sum() // 255)}"
            try:
                note += f" axes={[(a['minimum'], a['default'], a['maximum']) for a in font.get_variation_axes()]}"
            except Exception:
                pass
        except Exception as e:
            note = f"{label}: 그리지 못함 {type(e).__name__}: {e}"
        notes.append(note)
        rows.append(im)
    if rows:
        sheet = Image.new("L", (1100, 96 * len(rows)), 255)
        for i, im in enumerate(rows):
            sheet.paste(im, (0, 96 * i))
        sheet.save(os.path.join(out_dir, "font_probe.png"))
    return "\n".join(notes)

