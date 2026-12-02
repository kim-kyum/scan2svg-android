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
  {"op":"para",   "ids":[줄 id…], "text":"문단1\n문단2"}   워드처럼: 그 줄들을 지우고 글을 같은 글꼴·크기·너비로 다시 줄바꿈해 놓는다
                                                            (\n은 문단 나눔). 줄 수가 바뀌면 같은 글상자의 아래 요소를 그만큼 올리고 내린다.

문단: 글상자(blocks) 안의 줄을 들여쓰기·짧게 끝난 줄·문단 사이 빈 줄·글머리(1. ① 가. - •)로 나눈 것.
elements.json의 "paras"에 [{id, block, ids, text, …}]로 적어 앱이 문단째 고치는 데 쓴다.
"""
import copy
import json
import math
import os
import pickle

import cv2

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
    paras = _paras_index(page)
    try:
        idmap = write_idmap(page_dir, page)
    except Exception:
        idmap = None
    with open(os.path.join(page_dir, "elements.json"), "w", encoding="utf-8") as f:
        json.dump(dict(W=W, H=H, items=items, blocks=blocks, paras=paras, idmap=idmap), f, ensure_ascii=False)


# ───────────────────────── 요소 지도(누른 곳·끄는 그림) ─────────────────────────
IDMAP_SIDE = 1200   # 지도의 긴 변(쪽 좌표를 이만큼으로 줄여 저장)


_T4 = np.linspace(0, 1, 5)[1:]
_B4 = np.stack([(1 - _T4) ** 3, 3 * (1 - _T4) ** 2 * _T4, 3 * (1 - _T4) * _T4 ** 2, _T4 ** 3], 1)   # (4 점, 4 조절점)


def _flat_fast(sp):
    """S.flatten_subpath와 같은 모양을 한 번의 행렬 곱으로(직선은 양 끝이 같은 3차 곡선으로 본다)."""
    cur = np.asarray(sp[0], np.float64)
    ctrl = []
    for seg in sp[1:]:
        if seg[0] == "L":
            p = np.asarray(seg[1], np.float64)
            ctrl.append((cur, cur, p, p))
        else:
            ctrl.append((cur, np.asarray(seg[1], np.float64), np.asarray(seg[2], np.float64), np.asarray(seg[3], np.float64)))
        cur = np.asarray(seg[-1], np.float64)
    if not ctrl:
        return np.asarray([sp[0]], np.float64)
    C = np.asarray(ctrl)                       # (k, 4, 2)
    pts = np.einsum("tj,kjd->ktd", _B4, C).reshape(-1, 2)
    return np.vstack([np.asarray(sp[0], np.float64)[None], pts])


def _el_alpha(el, W, H, M=None):
    """요소 하나가 그려지는 자리: (x0, y0, 0..1 알파 배열) — 쪽 좌표. M: 위에 덧붙는 변환(묶음의 xf)."""
    t = el["type"]
    if t == "text":
        b = bbox(el, W, H)
        x0, y0 = max(0, int(b[0]) - 2), max(0, int(b[1]) - 2)
        x1, y1 = min(W, int(math.ceil(b[2])) + 2), min(H, int(math.ceil(b[3])) + 2)
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, S.text_alpha(el, x0, y0, x1, y1)
    if t == "math":
        P = np.vstack(el["polys"]) * el["s"] + (el["tx"], el["ty"])
        x0, y0 = max(0, int(P[:, 0].min()) - 1), max(0, int(P[:, 1].min()) - 1)
        x1, y1 = min(W, int(P[:, 0].max()) + 2), min(H, int(P[:, 1].max()) + 2)
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, S._math_raster(el["polys"], el["s"], el["tx"] - x0, el["ty"] - y0, x1 - x0, y1 - y0)
    if t == "image":
        x0, y0 = int(el["x"]), int(el["y"])
        a = el["alpha"].astype(np.float32) / 255.0
    elif t == "path":
        # 윤곽 조각이 많으므로 곡선을 한꺼번에 펴서 빨리 칠한다(지도에는 부드러운 가장자리가 필요 없다)
        polys = [_flat_fast(sp) for sp in el["subpaths"]]
        polys = [q for q in polys if len(q) >= 3]
        if not polys:
            return None
        P = np.vstack(polys)
        x0, y0 = max(0, int(P[:, 0].min()) - 1), max(0, int(P[:, 1].min()) - 1)
        x1, y1 = min(W, int(P[:, 0].max()) + 2), min(H, int(P[:, 1].max()) + 2)
        if x1 <= x0 or y1 <= y0:
            return None
        m8 = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillPoly(m8, [np.round((q - (x0, y0)) * 4).astype(np.int32) for q in polys], 255, lineType=cv2.LINE_8, shift=2)
        a = m8.astype(np.float32) / 255.0
    else:
        x0, y0, x1, y1 = S.el_bbox(dict(el, xf=None), W, H)
        if x1 <= x0 or y1 <= y0:
            return None
        a = S.shape_mask(el, (y1 - y0, x1 - x0), x0, y0).astype(np.float32) / 255.0
    m = el.get("xf")
    if M is not None:
        m = _mul(M, m) if m else M
    if m and any(abs(v - w) > 1e-6 for v, w in zip(m, (1, 0, 0, 1, 0, 0))):
        h, w = a.shape[:2]
        c = _xf_apply(m, [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)])
        X0, Y0 = max(0, int(min(p[0] for p in c)) - 1), max(0, int(min(p[1] for p in c)) - 1)
        X1, Y1 = min(W, int(max(p[0] for p in c)) + 2), min(H, int(max(p[1] for p in c)) + 2)
        if X1 <= X0 or Y1 <= Y0:
            return None
        a0, b0, c0, d0, e0, f0 = m
        # 조각 좌표(u,v) → 쪽: x = a(u+x0) + c(v+y0) + e - X0
        A = np.float32([[a0, c0, a0 * x0 + c0 * y0 + e0 - X0], [b0, d0, b0 * x0 + d0 * y0 + f0 - Y0]])
        a = cv2.warpAffine(a, A, (X1 - X0, Y1 - Y0), flags=cv2.INTER_LINEAR)
        return X0, Y0, a
    return x0, y0, a


_IDMAP_CACHE = {}


def _sig(el, M, s):
    """요소의 모양을 바꾸는 값들(편집이 바꾸는 것만) — 같으면 지도 조각을 다시 그리지 않는다."""
    fc = el.get("face")
    return (el["id"], el["type"], s, M and tuple(M), el.get("xf") and tuple(el["xf"]),
            tuple(round(float(el[k]), 3) for k in ("x", "y", "cx", "cy", "tx", "ty", "s", "size", "wsp", "w", "h", "rx", "ry")
                  if isinstance(el.get(k), (int, float))),
            el.get("text"), fc.label if fc is not None and hasattr(fc, "label") else None,
            len(el.get("subpaths") or ()), id(el.get("polys")) if el["type"] == "math" else None)


def _small_mask(el, W, H, M, s, w2, h2):
    """요소의 자리를 지도 크기로 줄인 (X0, Y0, bool 배열) 또는 False(그려지는 것이 없음)."""
    r = _el_alpha(el, W, H, M)
    if r is None:
        return False
    x0, y0, a = r
    h, w = a.shape[:2]
    if h == 0 or w == 0:
        return False
    X0, Y0 = int(x0 * s), int(y0 * s)
    X1, Y1 = min(w2, int(math.ceil((x0 + w) * s))), min(h2, int(math.ceil((y0 + h) * s)))
    if X1 <= X0 or Y1 <= Y0:
        return False
    # 줄일 때 가는 선이 사라지지 않게: 칸 안의 최댓값
    small = cv2.resize(cv2.dilate(a, np.ones((3, 3), np.uint8)) if s < 0.75 else a, (X1 - X0, Y1 - Y0),
                       interpolation=cv2.INTER_AREA)
    on = small > 0.25
    if not on.any():
        return False
    return X0, Y0, on


def write_idmap(page_dir, page):
    """쪽의 픽셀마다 '맨 위에 그려진 요소'의 번호를 적은 지도(idmap.bin = zlib(uint16 LE), 줄인 크기).
    앱은 이것으로 ① 누른 곳에 실제로 그려진 요소를 고르고(큰 상자가 작은 요소를 가리지 않게)
    ② 끌 때 고른 요소의 픽셀만 떠서 옮긴다(파란 상자 안의 다른 요소는 그대로)."""
    import zlib
    W, H = page["W"], page["H"]
    s = min(1.0, IDMAP_SIDE / float(max(W, H)))
    w2, h2 = max(1, int(round(W * s))), max(1, int(round(H * s)))
    out = np.zeros((h2, w2), np.uint16)
    ids = []
    cache = _IDMAP_CACHE.setdefault(str(page_dir), {})
    if len(cache) > 6000:
        cache.clear()

    def put(el, M=None):
        if len(ids) >= 65534:
            return
        key = _sig(el, M, s)
        r = cache.get(key)
        if r is None:   # 고친 요소만 새로 그린다(앱의 파이썬은 계속 살아 있으므로 고치기마다 대부분 기억에서)
            r = _small_mask(el, W, H, M, s, w2, h2)
            cache[key] = r
        if r is False:
            return
        X0, Y0, on = r
        ids.append(el["id"])
        out[Y0:Y0 + on.shape[0], X0:X0 + on.shape[1]][on] = len(ids)

    for lid, _, els in page["layers"]:
        for el in els:
            if el.get("deleted"):
                continue
            if el["type"] == "group":
                alive = [it for it in el["items"] if not it.get("deleted")]
                if lid == "unread" and alive and all(it["type"] == "path" and not it.get("xf") for it in alive):
                    # 읽지 못한 글자 윤곽(조각 수백 개)은 묶음 하나로 한 번에 그린다(빠르게). 앱도 묶음째 고른다
                    put(dict(alive[0], id=el["id"], subpaths=[sp for it in alive for sp in it["subpaths"]]), el.get("xf"))
                    continue
                for it in alive:
                    put(it, el.get("xf"))
            else:
                put(el)
    with open(os.path.join(page_dir, "idmap.bin"), "wb") as f:
        f.write(zlib.compress(out.astype("<u2").tobytes(), 6))
    return dict(w=w2, h=h2, s=round(s, 6), ids=ids)


# ───────────────────────── 문단(워드처럼 고치기) ─────────────────────────
import re as _re

_BULLET = _re.compile(r"^\s*(\(?\d{1,3}[.)]|[①-⑳]|[가-하][.)]|[-•·▪◦*]|\(?[a-zA-Z][.)]|[ⅰ-ⅹⅠ-Ⅹ][.)]?)\s")


def _base(id_):
    return str(id_).split(":")[0]


def _right(el):
    xs, _, _ = char_layout(el)
    return xs[-1][1] if xs else el["x"]


def _line_groups(els):
    """글자 요소 → 줄(같은 기준선의 조각들) 목록, 위에서 아래로, 줄 안은 왼쪽부터."""
    lines = []
    for e in sorted(els, key=lambda e: (e["y"], e["x"])):
        if lines and abs(lines[-1][0]["y"] - e["y"]) < 0.35 * max(e["size"], lines[-1][0]["size"]):
            lines[-1].append(e)
        else:
            lines.append([e])
    for L in lines:
        L.sort(key=lambda e: e["x"])
    return lines


def _join_lines(lines):
    out = ""
    for L in lines:
        t = " ".join(e["text"] for e in L).strip()
        if not out:
            out = t
        elif out.endswith("-") and t[:1].islower():   # 영어 낱말이 줄 끝에서 나뉜 것
            out = out[:-1] + t
        else:
            out += " " + t
    return out


def _ended_short(prev, L, right):
    """앞 줄 끝에 다음 줄의 첫 낱말이 들어갈 자리가 남았으면 앞 줄은 문단 끝(워드프로세서가 줄을 바꾸는 규칙의 반대)."""
    e = L[0]
    word = e["text"].split(" ")[0]
    if not word:
        return False
    f = e["face"].pil(e["size"])
    need = S.t_len(f, " " + word, e.get("lang"))
    return right - _right(prev[-1]) > need + 0.3 * e["size"]


def _paragraphs(els, left=None, right=None):
    """글자 요소들 → 문단(줄 목록)들. left/right: 글상자의 왼쪽·오른쪽 끝(없으면 이 줄들로)."""
    lines = _line_groups(els)
    if not lines:
        return []
    left = min(L[0]["x"] for L in lines) if left is None else left
    right = max(_right(L[-1]) for L in lines) if right is None else right
    gaps = [b[0]["y"] - a[0]["y"] for a, b in zip(lines, lines[1:])]
    pitch = float(np.median(gaps)) if gaps else 1.4 * lines[0][0]["size"]
    paras = [[lines[0]]]
    for prev, L in zip(lines, lines[1:]):
        sz, psz = L[0]["size"], prev[0]["size"]
        cur = paras[-1]
        new = (
            # 들여쓴 첫 줄(앞 줄이 문단의 첫 줄이면 '내어쓰기'의 둘째 줄로 본다)
            (L[0]["x"] > prev[0]["x"] + 0.9 * sz and len(cur) > 1)
            or _ended_short(prev, L, right)                      # 앞 줄이 일부러 끝났다(다음 줄 첫 낱말이 들어갈 자리가 남음)
            or L[0]["y"] - prev[0]["y"] > 1.45 * pitch          # 문단 사이 빈 줄
            or abs(sz - psz) > 0.15 * max(sz, psz)              # 글자 크기가 다르다
            or bool(_BULLET.match(" ".join(e["text"] for e in L) + " "))  # 글머리로 시작
        )
        if new:
            paras.append([L])
        else:
            cur.append(L)
    return paras


def _block_text_els(page, bid, alive_only=True):
    B = next((b for b in page.get("blocks") or [] if b["id"] == bid), None)
    if B is None:
        return []
    mem = {_base(m) for m in B["members"]}
    out = []
    for lid, _, els in page["layers"]:
        for e in els:
            if e["type"] == "text" and _base(e["id"]) in mem and not (alive_only and e.get("deleted")):
                out.append(e)
    return out


def _block_of(page, id_):
    b = _base(id_)
    for B in page.get("blocks") or []:
        if b in {_base(m) for m in B["members"]}:
            return B["id"]
    return None


def _paras_index(page):
    out = []
    for B in page.get("blocks") or []:
        els = _block_text_els(page, B["id"])
        if not els:
            continue
        lines = _line_groups(els)
        left = min(L[0]["x"] for L in lines)
        right = max(_right(L[-1]) for L in lines)
        if B.get("cell"):   # 표의 칸: 고치는 글 칸도 칸 너비까지
            right = max(right, B["cell"][2] - max(3.0, 0.35 * lines[0][0]["size"]))
        for k, P in enumerate(_paragraphs(els, left, right)):
            first = P[0][0]
            fc = first["face"]
            gaps = [b[0]["y"] - a[0]["y"] for a, b in zip(P, P[1:])]
            xs = [e for L in P for e in L]
            _, top, _ = char_layout(first)
            _, _, bot = char_layout(P[-1][0])
            out.append(dict(
                id=f"{B['id']}.{k + 1}", block=B["id"], ids=[e["id"] for e in xs], text=_join_lines(P),
                lines=len(P), x_first=round(first["x"], 1), x_rest=round(P[1][0]["x"] if len(P) > 1 else left, 1),
                right=round(right, 1), baseline=round(first["y"], 1),
                pitch=round(float(np.median(gaps)) if gaps else 1.4 * first["size"], 1),
                bbox=[round(min(e["x"] for e in xs), 1), round(top, 1), round(right, 1), round(bot, 1)],
                size=round(first["size"], 2), family=fc.family, weight=fc.weight, italic=bool(fc.italic),
                color=_hex(first["bgr"]), font_path=getattr(fc, "path", None), font_index=int(getattr(fc, "index", 0) or 0),
                font_var=[float(v) for v in (getattr(fc, "var", None) or [])]))
    return out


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

    def para(self, op):
        """워드처럼 문단 고치기: 줄들(ids)을 지우고 새 글을 같은 글꼴·크기로 글상자 너비에 맞춰 다시 줄바꿈해 놓는다.
        \n은 문단 나눔(문단 첫 줄 들여쓰기·문단 사이 간격은 원래 것을 따른다). 줄 수가 바뀌면 같은 글상자의 아래 요소를 옮긴다."""
        els = [self.get(i) for i in op.get("ids", []) if i in self.index]
        els = [e for e in els if e.get("type") == "text" and not e.get("deleted")]
        if not els:
            return False
        bid = _block_of(self.p, els[0]["id"])
        blk = _block_text_els(self.p, bid) if bid else list(els)
        blines = _line_groups(blk)
        left = min(L[0]["x"] for L in blines)
        right = max(_right(L[-1]) for L in blines)
        Bk = next((b for b in self.p.get("blocks") or [] if b["id"] == bid), None) if bid else None
        if Bk is not None and Bk.get("cell"):   # 표의 칸: 칸 너비(안쪽 여백만큼 뺀)까지 쓴다
            right = max(right, Bk["cell"][2] - max(3.0, 0.35 * blines[0][0]["size"]))
        paras = _paragraphs(els, left, right)
        lines = [L for P in paras for L in P]
        first = lines[0][0]
        x_first = first["x"]
        x_rest = paras[0][1][0]["x"] if len(paras[0]) > 1 else left
        in_gaps = [b[0]["y"] - a[0]["y"] for P in paras for a, b in zip(P, P[1:])]
        all_gaps = [b[0]["y"] - a[0]["y"] for a, b in zip(blines, blines[1:])]
        pitch = float(np.median(in_gaps or all_gaps or [1.4 * first["size"]]))
        p_gaps = [b[0][0]["y"] - a[-1][0]["y"] - pitch for a, b in zip(paras, paras[1:])]
        pgap = max(0.0, float(np.median(p_gaps))) if p_gaps else 0.0
        old_last = lines[-1][0]["y"]
        size, lang = first["size"], first.get("lang")
        f = first["face"].pil(size)

        def width(t):
            return S.t_len(f, t, lang)

        def wrap(text, x0, x1):
            """한 문단을 줄로: 낱말(띄어쓰기) 단위, 한 낱말이 줄보다 길면 글자 단위로 끊는다."""
            out, cur = [], ""
            for w in text.split(" "):
                cand = (cur + " " + w) if cur else w
                lim = (x1 - (x0[0] if not out else x0[1]))
                if width(cand) <= lim or not cur and width(w) <= lim:
                    cur = cand
                    continue
                if cur:
                    out.append(cur)
                    cur = ""
                lim = x1 - (x0[0] if not out else x0[1])
                while width(w) > lim and len(w) > 1:   # 너무 긴 낱말
                    k = len(w)
                    while k > 1 and width(w[:k]) > lim:
                        k -= 1
                    out.append(w[:k])
                    w = w[k:]
                    lim = x1 - x0[1]
                cur = w
            if cur or not out:
                out.append(cur)
            return out

        placed = []   # (x, y, text)
        y = first["y"]
        for pi, ptxt in enumerate(op.get("text", "").split("\n")):
            if pi > 0:
                y += pitch + pgap
            xf, xr = x_first, x_rest   # 새 문단도 첫 문단과 같은 들여쓰기·내어쓰기
            rows = wrap(ptxt.strip(), (xf, xr), right + 0.5)
            for ri, row in enumerate(rows):
                if ri > 0:
                    y += pitch
                if row.strip():
                    placed.append((xf if ri == 0 else xr, y, row.strip()))
        new_last = y
        # 옛 줄 지우고 새 줄 넣기(첫 줄 자리에)
        self.gen = getattr(self, "gen", 0) + 1
        li, k0, _ = self.index[first["id"]]
        layer = self.p["layers"][li][2]
        for e in els:
            e["deleted"] = True
        news = []
        for n, (x, yy, t) in enumerate(placed):
            q = dict(first)
            q.update(text=t, x=float(x), y=float(yy), wsp=0.0, id=f"{_base(first['id'])}:p{self.gen}.{n + 1}",
                     edited=True, ctx=[], deleted=False)
            news.append(q)
        layer[k0 + 1:k0 + 1] = news
        # 워드처럼: 줄 수가 바뀐 만큼 같은 단(가로로 겹치는 범위)에서 문단 아래에 있는 것을 모두 밀고 당긴다.
        # 글상자를 둘러싼 테두리 상자는 아래 변만 늘이고 줄인다.
        dy = new_last - old_last
        if abs(dy) > 0.5:
            self.shift_below(els + news, left, right, first, old_last, pitch, dy, bid)
        self._reindex()
        return True

    def shift_below(self, skip, left, right, first, old_last, pitch, dy, bid):
        W, H = self.p["W"], self.p["H"]
        gone = {id(e) for e in skip}
        _, first_top, _ = char_layout(first)
        frame = None
        if bid:
            B = next((b for b in self.p.get("blocks") or [] if b["id"] == bid), None)
            frame = B.get("frame") if B else None
        line_bot = old_last + 0.35 * pitch   # 옛 마지막 줄의 아래
        for lid, _, L in self.p["layers"]:
            for e in L:
                if id(e) in gone or e.get("deleted"):
                    continue
                b = bbox(e, W, H)
                w = max(1.0, b[2] - b[0])
                ov = min(b[2], right + 20) - max(b[0], left - 20)
                if ov < 0.3 * w and not (e.get("id") == frame):
                    continue
                if e.get("id") == frame and b[1] < first_top and b[3] > old_last:
                    # 테두리 상자: 위는 그대로 두고 아래 변만 dy만큼
                    h = max(1.0, b[3] - b[1])
                    sy = max(0.2, (h + dy) / h)
                    e["xf"] = _mul((1, 0, 0, sy, 0, b[1] * (1 - sy)), e.get("xf") or (1, 0, 0, 1, 0, 0))
                    continue
                if e["type"] == "text":
                    if e["y"] > old_last + 0.3 * pitch:
                        e["y"] += dy
                elif b[1] >= line_bot - 0.2 * pitch:
                    if e["type"] == "math":
                        e["ty"] += dy
                    else:
                        e["xf"] = _mul((1, 0, 0, 1, 0, dy), e.get("xf") or (1, 0, 0, 1, 0, 0))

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
        if op.get("op") == "para":
            return self.para(op)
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
