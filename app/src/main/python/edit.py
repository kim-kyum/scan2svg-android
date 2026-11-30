"""재구성한 쪽을 요소 단위로 고친다(글자 한 글자·낱말·줄, 도형, 그림 조각, 수식, 이미지).

- process()가 끝날 때 save_elements()가 요소 목록을 elements.pkl(원본)과 elements.json(앱이 고를 때 쓰는 상자·글자 위치)로 남긴다.
- 앱은 고친 내용을 '작업 목록'(edits)으로 모아 두고, apply_edits()가 원본에 처음부터 차례로 적용해 SVG·PDF를 다시 만든다.
  (되돌리기 = 목록에서 마지막 작업을 빼고 다시 적용)
- 글자 일부(범위)에 대한 작업은 줄을 그 범위에서 나눠 따로 다룬다. 단순 조판(글자 폭을 더해 놓기)이라 나눠도 글자 자리가 그대로다.

작업(op) 형식 — 모두 id는 elements.json의 id
  {"op":"text",   "id":…, "text":"…", "range":[a,b]?}   범위가 있으면 그 부분만 바꾼다
  {"op":"delete", "id":…, "range":[a,b]?}
  {"op":"move",   "id":…, "dx":…, "dy":…, "range":[a,b]?}
  {"op":"color",  "id":…, "color":"#rrggbb", "range":[a,b]?}
  {"op":"font",   "id":…, "family":…, "weight":…, "italic":false, "range":[a,b]?}  또는 {"default":"sans"|"serif"|"auto"}
  {"op":"scale",  "id":…, "factor":…, "range":[a,b]?}
  {"op":"latex",  "id":…, "latex":"…"}
"""
import copy
import json
import math
import os
import pickle

import numpy as np

import scan2svg as S


# ───────────────────────── 저장 ─────────────────────────
def _strip(el):
    """pickle할 수 없는 것·필요 없는 것(줄 맞춤 자료)을 뺀다."""
    el = dict(el)
    el.pop("fit", None)
    if el.get("type") == "group":
        el["items"] = [_strip(e) for e in el["items"]]
    return el


def assign_ids(layers):
    """요소마다 고정 id를 붙인다(편집 작업이 이 id를 가리킨다)."""
    pre = {"text": "t", "math": "m", "images": "i", "rules": "r", "shapes": "s", "illustrations": "g", "unread": "u", "hand": "h"}
    for lid, _, els in layers:
        n = 0
        for el in els:
            n += 1
            p = pre.get(lid, "e") if el["type"] != "text" else "t"
            if el["type"] == "group":
                el["id"] = el.get("id") if lid == "rules" else f"{p}{n}"
                for k, it in enumerate(el["items"]):
                    it["id"] = f"{el['id']}.{k + 1}"
            else:
                el["id"] = f"{p}{n}"


def save_elements(page_dir, W, H, page_mm, layers, review=None, blocks=None):
    page = dict(W=W, H=H, page_mm=page_mm, review=review or [], blocks=blocks or [],
                layers=[(lid, label, [_strip(e) for e in els]) for lid, label, els in layers])
    with open(os.path.join(page_dir, "elements.pkl"), "wb") as f:
        pickle.dump(page, f, protocol=4)
    write_index(page_dir, page)


# ───────────────────────── 앱용 목록 ─────────────────────────
def _hex(bgr):
    return S.to_hex(bgr) if bgr is not None and np.size(bgr) == 3 else None


def char_layout(el):
    """글자 요소의 글자 하나하나 [왼쪽 x, 오른쪽 x](쪽 좌표), 위·아래 y."""
    f = el["face"].pil(el["size"])
    lang, words = el.get("lang"), el["text"].split(" ")
    starts = S.word_starts(f, words, lang)
    wsp = el.get("wsp", 0.0)
    xs = []
    for i, (w, st) in enumerate(zip(words, starts)):
        wx = el["x"] + st + i * wsp
        for k in range(len(w)):
            xs.append([wx + S.t_len(f, w[:k], lang), wx + S.t_len(f, w[:k + 1], lang)])
        if i < len(words) - 1:
            end = wx + S.t_len(f, w, lang)
            nxt = el["x"] + starts[i + 1] + (i + 1) * wsp
            xs.append([end, nxt])
    try:
        asc, desc = f.getmetrics()
    except Exception:
        asc, desc = 0.88 * el["size"], 0.12 * el["size"]
    return xs, el["y"] - asc, el["y"] + desc


def _xf_apply(m, pts):
    a, b, c, d, e, f = m
    return [(a * x + c * y + e, b * x + d * y + f) for x, y in pts]


def _mul(A, B):
    a, b, c, d, e, f = A
    A2, B2, C2, D2, E2, F2 = B
    return (a * A2 + c * B2, b * A2 + d * B2, a * C2 + c * D2, b * C2 + d * D2, a * E2 + c * F2 + e, b * E2 + d * F2 + f)


def bbox(el, W, H):
    t = el["type"]
    if t == "text":
        xs, top, bot = char_layout(el)
        x0 = min((c[0] for c in xs), default=el["x"])
        x1 = max((c[1] for c in xs), default=el["x"])
        b = (x0, top, x1, bot)
    elif t == "math":
        P = np.vstack(el["polys"]) * el["s"] + (el["tx"], el["ty"])
        b = (*P.min(0), *P.max(0))
    elif t == "image":
        h, w = el["bgr"].shape[:2]
        b = (el["x"], el["y"], el["x"] + w, el["y"] + h)
    elif t == "group":
        bs = [bbox(e, W, H) for e in el["items"]]
        b = (min(q[0] for q in bs), min(q[1] for q in bs), max(q[2] for q in bs), max(q[3] for q in bs)) if bs else (0, 0, 0, 0)
        if el.get("xf"):
            c = _xf_apply(el["xf"], [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])])
            b = (min(p[0] for p in c), min(p[1] for p in c), max(p[0] for p in c), max(p[1] for p in c))
        return b
    else:
        b = S.el_bbox(dict(el, xf=None), W, H, pad=0)
    if el.get("xf") and t not in ("text", "math"):
        c = _xf_apply(el["xf"], [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])])
        b = (min(p[0] for p in c), min(p[1] for p in c), max(p[0] for p in c), max(p[1] for p in c))
    return tuple(float(v) for v in b)


KIND = {"text": "text", "math": "math", "images": "image", "rules": "rule", "shapes": "shape",
        "illustrations": "drawing", "unread": "unread", "hand": "hand"}


def write_index(page_dir, page):
    W, H = page["W"], page["H"]
    items = []
    for lid, _, els in page["layers"]:
        for el in els:
            if el.get("deleted"):
                continue
            it = dict(id=el["id"], kind=KIND.get(lid, lid), layer=lid, bbox=[round(v, 1) for v in bbox(el, W, H)])
            if el["type"] == "text":
                xs, top, bot = char_layout(el)
                fc = el["face"]
                it.update(text=el["text"], chars=[[round(a, 1), round(b, 1)] for a, b in xs], top=round(top, 1),
                          bottom=round(bot, 1), baseline=round(el["y"], 1), size=round(el["size"], 2),
                          family=fc.family, weight=fc.weight, italic=bool(fc.italic), font=fc.label,
                          color=_hex(el["bgr"]), fallback=bool(el.get("fallback")), score=round(float(el.get("score", 0)), 3),
                          alts=el.get("alts", []),
                          context=[dict(start=a, end=a + len(new or old), was=old, now=new, options=opts)
                                   for a, b, old, new, opts in el.get("ctx", []) if not el.get("edited")])
            elif el["type"] == "math":
                it.update(latex=el["latex"], color=_hex(el["bgr"]))
            elif el["type"] == "group":
                it.update(group=True, color=_hex(el["items"][0].get("bgr")) if el["items"] else None)
                if el.get("ocr") is not None:
                    it["ocr"] = el["ocr"]
                items.append(it)
                for e in el["items"]:
                    if e.get("deleted"):
                        continue
                    b = bbox(e, W, H)
                    if el.get("xf"):
                        c = _xf_apply(el["xf"], [(b[0], b[1]), (b[2], b[3])])
                        b = (c[0][0], c[0][1], c[1][0], c[1][1])
                    items.append(dict(id=e["id"], kind="part", parent=el["id"], layer=lid,
                                      bbox=[round(v, 1) for v in b], color=_hex(e.get("bgr"))))
                continue
            elif el["type"] != "image":
                it.update(color=_hex(el.get("bgr")), shape=el["type"])
            items.append(it)
    blocks = _blocks_index(page.get("blocks") or [], items)
    with open(os.path.join(page_dir, "elements.json"), "w", encoding="utf-8") as f:
        json.dump(dict(W=W, H=H, items=items, blocks=blocks), f, ensure_ascii=False)


def _blocks_index(blocks, items):
    """글상자(줄 묶음)와 그 테두리 상자. 줄을 범위 편집으로 나눈 조각(t5:3)·글자로 바꾼 줄(u4:t)도 원래 줄의 글상자에 든다.
    각 요소에 block(글상자 id)을, 테두리 상자에는 frame_of(글상자 id 목록)를 적고, 글상자 목록을 돌려준다."""
    base_of = {}
    for B in blocks:
        for m in B["members"]:
            base_of[m] = B["id"]
    by_id = {it["id"]: it for it in items}
    out = []
    for B in blocks:
        mem = [it for it in items if it["kind"] != "part" and base_of.get(it["id"].split(":")[0]) == B["id"]]
        if not mem:
            continue
        for it in mem:
            it["block"] = B["id"]
        bs = [it["bbox"] for it in mem]
        fr = B.get("frame") if B.get("frame") in by_id else None
        if fr:
            by_id[fr].setdefault("frame_of", []).append(B["id"])
        out.append(dict(id=B["id"], members=[it["id"] for it in mem], frame=fr,
                        bbox=[min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]))
    return out


# ───────────────────────── 편집 적용 ─────────────────────────
class _Page:
    def __init__(self, page, faces):
        self.p, self.faces = page, faces
        self.index = {}
        self._reindex()

    def _reindex(self):
        self.index = {}
        for li, (lid, _, els) in enumerate(self.p["layers"]):
            for k, el in enumerate(els):
                self.index[el["id"]] = (li, k, None)
                if el["type"] == "group":
                    for j, it in enumerate(el["items"]):
                        self.index[it["id"]] = (li, k, j)

    def get(self, id_):
        li, k, j = self.index[id_]
        el = self.p["layers"][li][2][k]
        return el if j is None else el["items"][j]

    def parent(self, id_):
        li, k, j = self.index[id_]
        return self.p["layers"][li][2][k] if j is not None else None

    def split(self, id_, a, b):
        """글자 줄 id_를 [a,b) 범위에서 나눈다. 돌려주는 값: 가운데 조각의 id."""
        el = self.get(id_)
        n = len(el["text"])
        a, b = max(0, min(n, a)), max(0, min(n, b))
        if a == 0 and b == n:
            return id_
        xs, _, _ = char_layout(el)
        li, k, _ = self.index[id_]
        els = self.p["layers"][li][2]
        pieces = []
        for (s_, e_, suf) in ((0, a, ""), (a, b, f":{a}"), (b, n, f":{b}")):
            txt = el["text"][s_:e_]
            lead = len(txt) - len(txt.lstrip(" "))
            core = txt.strip(" ")
            if not core:
                continue
            q = dict(el)
            q["text"] = core
            q["x"] = xs[s_ + lead][0]
            q["id"] = id_ + suf
            pieces.append(q)
        mid_id = id_ + f":{a}"
        els[k:k + 1] = pieces
        self._reindex()
        if mid_id not in self.index:  # 가운데가 공백뿐이었다
            return None
        return mid_id

    def face(self, family, weight=400, italic=False):
        c = [f for f in self.faces if f.family == family and bool(f.italic) == bool(italic)] or \
            [f for f in self.faces if f.family == family]
        return min(c, key=lambda f: abs(f.weight - int(weight))) if c else None

    def to_text(self, id_, op):
        """읽지 못한 글자 묶음(윤곽)을 기본 글꼴의 글자 줄로 바꾼다. op: text(없으면 OCR 추정), kind(sans/serif/mono)"""
        el = self.get(id_)
        if el["type"] != "group" or self.parent(id_) is not None or "box" not in el:
            return False
        txt = (op.get("text") or el.get("ocr") or "").strip()
        face = None
        if op.get("family"):  # 글상자의 다른 줄과 같은 글꼴로
            face = self.face(op["family"], op.get("weight", 400), op.get("italic", False))
        if face is None:
            face = S.default_face(self.faces, None, weight=int(op.get("weight", 400)), kind=op.get("kind", "sans"))
        if not txt or face is None:
            return False
        x0, y0, x1, y1 = el["box"]
        pf = face.pil(100)
        bb = pf.getbbox(txt)
        ink_h = max(1, bb[3] - bb[1])
        size = 100.0 * (y1 - y0) / ink_h
        if op.get("size"):  # 글상자의 다른 줄과 같은 크기로
            size = float(op["size"])
        # 글자 높이만으로 정한 크기가 상자보다 훨씬 넓게 그려지면 줄인다
        wid = S.t_len(face.pil(size), txt, None)
        if wid > 1.12 * (x1 - x0) and not op.get("size"):
            size *= 1.12 * (x1 - x0) / wid
        top = bb[1] * size / 100.0
        bgr = next((it.get("bgr") for it in el["items"] if it.get("bgr") is not None), None)
        new = dict(type="text", text=txt, face=face, size=size, x=float(x0), y=float(y0) - top + face.pil(size).getmetrics()[0],
                   wsp=0.0, bgr=bgr if bgr is not None else S.np.uint8([40, 40, 40]), score=0.0, lang=None,
                   locl=S.KO_LOCL, fallback=True, id=id_ + ":t", ctx=[], alts=[])
        el["deleted"] = True
        layers = self.p["layers"]
        tl = next((L for L in layers if L[0] == "text"), None)
        if tl is None:
            return False
        tl[2].append(new)
        self._reindex()
        return True

    def apply(self, op):
        if op.get("op") == "multi":
            # 글상자·테두리째 고치기: 여러 작업을 한 번에(되돌리기도 한 번에). 하나라도 되면 성공으로 친다
            ok = False
            for sub in op.get("ops", []):
                try:
                    ok = self.apply(sub) or ok
                except Exception:
                    pass
            return ok
        id_ = op.get("id")
        if id_ not in self.index:
            return False
        if "range" in op and self.get(id_)["type"] == "text" and op["op"] not in ("text",):
            id_ = self.split(id_, *op["range"])
            if id_ is None:
                return False
        el = self.get(id_)
        t = el["type"]
        o = op["op"]
        if o == "totext":
            return self.to_text(id_, op)
        if o == "delete":
            el["deleted"] = True
        elif o == "text":
            if t != "text":
                return False
            if "range" in op:
                a, b = op["range"]
                el["text"] = el["text"][:a] + op["text"] + el["text"][b:]
            else:
                el["text"] = op["text"]
            if not el["text"].strip():
                el["deleted"] = True
            el["edited"] = True
        elif o == "color":
            c = op["color"].lstrip("#")
            bgr = np.array([int(c[4:6], 16), int(c[2:4], 16), int(c[0:2], 16)], np.uint8)
            if t == "group":
                for it in el["items"]:
                    it["bgr"] = bgr
            elif t != "image":
                el["bgr"] = bgr
        elif o == "font":
            if t != "text":
                return False
            if op.get("default"):
                kind = op["default"] if op["default"] in ("sans", "serif", "mono") else None
                f = S.default_face(self.faces, el["face"], kind=kind)
            else:
                f = self.face(op["family"], op.get("weight", 400), op.get("italic", False))
            if f is None:
                return False
            el["face"] = f
            el["fallback"] = bool(op.get("default"))
        elif o == "move":
            dx, dy = float(op["dx"]), float(op["dy"])
            if t == "text":
                el["x"] += dx
                el["y"] += dy
            elif t == "math":
                el["tx"] += dx
                el["ty"] += dy
            else:
                el["xf"] = _mul((1, 0, 0, 1, dx, dy), el.get("xf") or (1, 0, 0, 1, 0, 0))
        elif o == "scale":
            k = float(op["factor"])
            x0, y0, x1, y1 = bbox(el, self.p["W"], self.p["H"])
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if "cx" in op and "cy" in op:  # 여러 요소를 함께 키울 때는 묶음 전체의 가운데를 기준으로
                cx, cy = float(op["cx"]), float(op["cy"])
            if t == "text":
                el["size"] *= k
                el["wsp"] = el.get("wsp", 0.0) * k
                el["x"] = cx + (el["x"] - cx) * k
                el["y"] = cy + (el["y"] - cy) * k
            elif t == "math":
                el["s"] *= k
                el["tx"] = cx + (el["tx"] - cx) * k
                el["ty"] = cy + (el["ty"] - cy) * k
            else:
                M = (k, 0, 0, k, cx - k * cx, cy - k * cy)
                el["xf"] = _mul(M, el.get("xf") or (1, 0, 0, 1, 0, 0))
        elif o == "latex":
            if t != "math":
                return False
            import math_ocr
            r = math_ocr.latex_svg(op["latex"], 100, el.get("font"))
            if not r:
                return False
            import re
            inner = re.sub(r"^.*?<svg[^>]*>|</svg>\s*$", "", r[0], flags=re.S).replace(' fill="black"', "")
            polys = S._math_shapes(inner)
            if not polys:
                return False
            old = np.vstack(el["polys"])
            new = np.vstack(polys)
            # 왼쪽 위를 맞춘다
            el["tx"] += (old.min(0)[0] - new.min(0)[0]) * el["s"]
            el["ty"] += (old.min(0)[1] - new.min(0)[1]) * el["s"]
            el.update(latex=op["latex"], inner=inner, polys=polys)
        else:
            return False
        return True


def apply_edits(page_dir, edits, faces=None):
    """원본 요소에 작업 목록을 차례로 적용해 result.svg·page.pdf·elements.json을 다시 만든다.
    돌려주는 값: {"applied": n, "failed": [작업 번호…]}"""
    with open(os.path.join(page_dir, "elements.pkl"), "rb") as f:
        page = pickle.load(f)
    pg = _Page(page, faces or [])
    failed = []
    for i, op in enumerate(edits or []):
        try:
            if not pg.apply(op):
                failed.append(i)
        except Exception:
            failed.append(i)
    layers = [(lid, label, [e for e in els if not e.get("deleted")]) for lid, label, els in page["layers"]]
    for _, _, els in layers:
        for e in els:
            if e["type"] == "group":
                e["items"] = [x for x in e["items"] if not x.get("deleted")]
    svg = os.path.join(page_dir, "result.svg")
    S.write_svg(svg, page["W"], page["H"], page["page_mm"], layers, None, page.get("review"))
    write_index(page_dir, dict(page, layers=layers))
    import svg2pdf
    svg2pdf.svg_to_pdf(svg, os.path.join(page_dir, "page.pdf"), faces or [])
    return {"applied": len(edits or []) - len(failed), "failed": failed}


def text_of(page_dir):
    """쪽의 글자 줄을 위에서 아래로 (id, 글) 목록으로."""
    with open(os.path.join(page_dir, "elements.json"), encoding="utf-8") as f:
        d = json.load(f)
    lines = [it for it in d["items"] if it["kind"] == "text"]
    lines.sort(key=lambda it: (round(it["baseline"] / max(8.0, it["size"] * 0.6)), it["bbox"][0]))
    return [(it["id"], it["text"]) for it in lines]
