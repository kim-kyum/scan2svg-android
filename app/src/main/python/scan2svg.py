#!/usr/bin/env python3
"""scan2svg — 문서 사진을 '편집 가능한' SVG로 재구성하는 프로토타입.

글자는 <text>(글꼴·크기·색이 붙은 진짜 글자), 상자·선·원은 <rect>/<line>/<ellipse>, 손그림 같은 나머지는 베지어 <path>,
사진처럼 벡터로 바꿀 수 없는 부분만 잘라낸 <image>로 남긴다. Inkscape·Illustrator·Figma 등에서 열어 고칠 수 있다.

원리는 전부 "가설을 세우고 → 그려 보고 → 원본과 겹쳐 본다"다.
  1. 용지를 찾아 원근을 펴고, 그림자·색온도를 걷어낸다.
  2. 색 면(팔레트)으로 분할한다. 사진처럼 평탄하지 않은 영역은 이미지 조각으로 남긴다.
  3. 글자를 줄 단위로 쪼개 OCR로 읽고, 줄마다 후보 글꼴로 같은 글을 그려 원본과 겹쳐 본 뒤
     가장 잘 맞는 글꼴·굵기·크기·위치·띄어쓰기를 고른다.
       - 먼저 작게 그려 전체 글꼴을 훑고(1차), 상위 몇 개만 제 크기로 정밀 비교한다(2차)
       - 크기·종류가 비슷한 줄은 묶어서, 대표 줄에서 찾은 글꼴을 나머지 줄에 먼저 대입한다
       - OCR이 미심쩍은 줄은 설정을 바꿔 다시 읽고, 읽은 결과들 중 '그렸을 때 가장 잘 겹치는 것'을 채택한다
       - 겹침이 나쁜 줄은 글자로 바꾸지 않고 원래 모양(경로)으로 둔다. 애매한 곳은 '검토' 레이어에 표시한다
  4. 나머지 연결 요소는 사각형/둥근 사각형/타원/선/격자 가설을 그려 보고
     맞으면 기본 도형으로, 아니면 베지어 곡선 경로로 바꾼다.
  5. 결과를 다시 그려 원본과 비교한다(result_compare.jpg, result_report.json).

필요한 것: Python 3.9+, opencv-python, numpy, pillow, fonttools, pytesseract
          + Tesseract 본체와 언어 데이터(kor, eng). 문서에 쓰인 글꼴이 이 컴퓨터에 깔려 있어야 그 글꼴을 찾는다.
          (Pillow가 Raqm 조판을 지원하면 더 정확하다: python -c "from PIL import features; print(features.check('raqm'))")

사용법:  python scan2svg.py photo.jpg -o result.svg [--fonts 글꼴폴더] [--lang kor+eng] [--debug 폴더]
출력:    result.svg  result_preview.png  result_compare.jpg(원본|재구성|차이)  result_report.json(줄별 글꼴·점수)
SVG 레이어: 종이 / 원본 스캔(숨김, 대조용) / 이미지 조각 / 도형 / 일러스트 / 글자 / 검토 필요(숨김)
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import os
import re
import platform
import sys
import time
from collections import defaultdict
from xml.sax.saxutils import escape, quoteattr

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, features

os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # Tesseract: 작은 그림은 단일 스레드가 더 빠르고, 여러 개를 동시에 돌리기 좋다
VERBOSE = True
REF = 64  # 글꼴 비교용 기준 렌더 크기(px)
REF_S = 32  # 1차(저해상도) 비교용 렌더 크기. 어차피 26px 높이로 줄여 견주므로 작게 그리는 편이 몇 배 빠르다
try:
    import PIL as _PIL
    _SUBPIXEL_TEXT = tuple(int(v) for v in _PIL.__version__.split(".")[:2]) >= (10, 0)
except Exception:
    _SUBPIXEL_TEXT = False
RAQM = features.check("raqm") and not os.environ.get("SCAN2SVG_BASIC_LAYOUT")
# ↑ Pillow가 HarfBuzz 조판(브라우저·Inkscape와 같은 방식)을 쓸 수 있는가. 없으면(윈도우용 Pillow 기본 설치 등) 글자를 하나씩
#   나란히 놓는 단순 조판만 되므로, SVG에도 '커닝·합자·한국어용 대체를 끄라'고 적어서 화면이 우리가 맞춰 본 모양과 같게 한다


# 다른 프로그램(안드로이드 앱 등)에 넣어 쓸 때 바꿔 끼우는 것들
PROGRESS = None  # fn(0..1, 단계 이름): 진행 막대용
FALLBACK_FONT = False  # True: 맞는 글꼴이 없는 줄도 기본 글꼴(Noto Sans/Serif KR)로 글자를 만든다


def progress(frac, label=""):
    if PROGRESS is not None:
        try:
            PROGRESS(float(min(1.0, max(0.0, frac))), label)
        except Exception:
            pass


REREAD_BUDGET = 12.0  # 다시 읽기에 쓸 최대 시간(초)
MATH_BACKEND = None  # 수식: find(bgr) -> [(x1,y1,x2,y2,점수,종류)], read(bgr 조각) -> LaTeX, font = 수식 글꼴 경로
LOG_SINK = None     # 진행 메시지를 받을 함수(문자열 하나). 없으면 stderr로 찍는다
CACHE_DIR = None    # 글꼴 색인 캐시를 둘 폴더. 없으면 ~/.cache/scan2svg
OCR_BACKEND = None  # OCR 엔진. 없으면 Tesseract(pytesseract)를 쓴다.
#   OCR_BACKEND(회색조 uint8 그림, 한_줄인가, lang) -> (단어들, 글자들)
#     단어들: [dict(text, x, y, w, h, conf)]  conf는 0~100
#     글자들: [(글자, 왼쪽 x, 오른쪽 x)]  — 없으면 빈 목록


def log(*a):
    if LOG_SINK is not None:
        LOG_SINK(" ".join(str(x) for x in a))
    elif VERBOSE:
        print(*a, file=sys.stderr, flush=True)


# ─────────────────────────────────────────────────────────────────────────────
# 1. 용지 검출 · 원근 보정 · 조명 평탄화
# ─────────────────────────────────────────────────────────────────────────────
def _order_quad(pts):
    pts = np.asarray(pts, np.float32)
    s, d = pts.sum(1), pts[:, 1] - pts[:, 0]
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], np.float32)


def _intersect(l1, l2):
    (p, d), (q, e) = l1, l2
    A = np.array([[d[0], -e[0]], [d[1], -e[1]]], np.float64)
    t = np.linalg.solve(A, np.asarray(q, np.float64) - np.asarray(p, np.float64))
    return np.asarray(p, np.float64) + t[0] * np.asarray(d, np.float64)


def find_page_quad(img, side=900.0, refine=True):
    """용지의 네 꼭짓점 [TL, TR, BR, BL]. 못 찾으면 None.
    후보를 여러 방법으로 만들고(밝기 이진화, 색 없음(종이는 무채색) 이진화, 긴 직선 조합), 네 변이 실제 경계(밝기가
    바뀌는 곳)를 따라가는 정도와 넓이로 점수를 매겨 고른다. 배경이 밝거나 그림자가 져도 버티게 하려는 것."""
    h, w = img.shape[:2]
    k = float(side) / max(h, w)
    small = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if abs(k - 1) > 1e-3 else img
    sh, sw = small.shape[:2]
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    L = cv2.GaussianBlur(lab[..., 0], (0, 0), 2)
    chroma = cv2.GaussianBlur(np.hypot(lab[..., 1].astype(np.float32) - 128, lab[..., 2].astype(np.float32) - 128), (0, 0), 3)
    edges = cv2.Canny(L, 10, 30)
    gx = cv2.Sobel(L.astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)

    cands = []
    # 1) 밝기 이진화(오츠)  2) 무채색 이진화: 종이는 색이 거의 없고 책상·바닥은 대개 색이 있다
    masks = []
    _, th = cv2.threshold(L, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.append(th)
    if chroma.max() - chroma.min() > 4:
        c8 = cv2.normalize(chroma, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
        _, tc = cv2.threshold(c8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        masks.append(tc)
        masks.append(cv2.bitwise_and(th, tc))
    otsu_q = None
    for j, m in enumerate(masks):
        q = _mask_quad(m)
        if q is not None:
            if j == 0:
                otsu_q = q
            cands.append(q)
    # 3) 긴 직선 넷의 조합
    cands += _line_quads(edges, sw, sh, chan=L)
    # 4) '종이다움'(밝고 색이 없음) 그림: 밝기가 비슷한 연한 색 책상(하늘색 등) 위의 흰 종이도 경계가 또렷해진다.
    #    가운데(대개 종이)의 색을 기준으로 비슷한 곳을 이어, 가운데에 닿은 덩어리를 종이로 본다
    P = _paperness(lab)
    n_old = len(cands)
    blob = _center_blob(P, sw, sh)
    if blob is not None:
        for q in (_mask_quad(blob, min_frac=0.06), _ransac_quad(blob)):
            if q is not None:
                cands.append(q)
    eP = cv2.Canny(P, 10, 30)
    cands += _line_quads(eP, sw, sh, chan=P)
    gxP = cv2.Sobel(P.astype(np.float32), cv2.CV_32F, 1, 0, ksize=3)
    gyP = cv2.Sobel(P.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)

    # 점수: 밝기 경계와 '종이다움' 경계 가운데 더 잘 맞는 쪽 × (안쪽이 종이다운 비율)²
    #  — 넓다는 이유로 책상 끝까지 잡은 사각형이 이기지 않게(안에 책상이 들면 깎인다)
    # 거의 같은 후보(긴 직선 조합에서 많이 나온다)는 한 번만 점수를 매긴다
    first = {}   # 같은 꼴 → 처음 나온 후보 번호
    rep = []
    for i, q in enumerate(cands):
        key = tuple(np.round(np.asarray(q, np.float64) / 3.0).astype(np.int64).ravel())
        rep.append(first.setdefault(key, i))
    # 모든 후보를 배열로 한꺼번에 점수 매기기(하나씩 하면 후보가 수천 개라 몇 초씩 걸렸다)
    ids = sorted(set(rep))
    QS = np.array([np.asarray(cands[i], np.float64) for i in ids]).reshape(-1, 4, 2)
    sc = np.zeros(len(ids))
    for s0 in range(0, len(ids), 256):  # 메모리를 아끼려고 256개씩
        sl = slice(s0, s0 + 256)
        sc[sl] = np.maximum(_quad_scores(QS[sl], gx, gy, L, sw, sh), _quad_scores(QS[sl], gxP, gyP, P, sw, sh))
    raw = dict(zip(ids, sc.tolist()))
    scores = [raw[rep[i]] for i in range(len(cands))]
    inside_ok = _paper_inside_fn(P, sw, sh)
    if inside_ok is not None:
        # 안쪽 비율(≤1)을 곱하므로, 점수가 높은 것부터 보며 '지금 최고'보다 낮은 원점수는 볼 필요가 없다(결과는 같고 빠르다)
        order = sorted(range(len(cands)), key=lambda i: -scores[i])
        fin = [0.0] * len(cands)
        top = 0.0
        for i in order:
            s = scores[i]
            if s <= 0 or s <= top:
                fin[i] = s if s <= 0 else 0.0
                continue
            fin[i] = s * inside_ok(cands[i]) ** 2
            top = max(top, fin[i])
        if otsu_q is not None and scores[0] > 0 and fin[0] == 0.0:  # 아래 '밝기 이진화 우선' 비교에 쓰인다
            fin[0] = scores[0] * inside_ok(cands[0]) ** 2
        scores = fin
    global _QUAD_DEBUG
    _QUAD_DEBUG = dict(cands=cands, scores=scores, raw=[raw[rep[i]] for i in range(len(cands))], bi=-1, k=k, n_old=n_old)
    if not scores or max(scores) < 0.25:
        return None
    bi = int(np.argmax(scores))
    best = cands[bi]
    # 밝기 이진화(예전 방식)가 거의 같은 점수면 그것을 쓴다 — 잘 되던 사진에서 결과가 흔들리지 않게
    if otsu_q is not None and scores[0] >= 0.9 * max(scores):
        best, bi = otsu_q, 0
    _QUAD_DEBUG["bi"] = bi
    if not refine:  # 카메라 미리보기: 빠르게(작은 그림 좌표 그대로)
        return best.astype(np.float32) / k
    return _refine_quad(img, best.astype(np.float32) / k, use_paperness=bi >= n_old)


def _paper_inside_fn(P, sw, sh):
    """사각형 안쪽 가운데 '가운데 종이와 비슷한' 곳의 비율을 재는 함수(글자는 메운 그림으로). 근거가 없으면 None."""
    cy0, cy1, cx0, cx1 = int(sh * 0.35), int(sh * 0.65), int(sw * 0.35), int(sw * 0.65)
    Pc = cv2.morphologyEx(P, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    ref = float(np.percentile(Pc[cy0:cy1, cx0:cx1], 60))
    if ref < 60:
        return None
    pl = (Pc > ref - max(18.0, 0.12 * ref)).astype(np.uint8)
    # 바깥 검사: 종이 테두리라면 변 바로 바깥은 종이가 아니어야 한다(책상). 종이 안의 글자 줄·인쇄된 선을 변으로
    # 잘못 잡은 사각형은 그 변 바깥이 여전히 종이라 걸러진다. 흰 책상처럼 사진 대부분이 '종이 같음'이면 쓰지 않는다
    use_out = float(pl.mean()) < 0.6
    ts = np.linspace(0.1, 0.9, 40)
    offs = np.array([5.0, 9.0, 13.0])

    def outside_factor(q):
        q = np.asarray(q, np.float64)
        ctr = q.mean(0)
        worst = 0.0
        for i in range(4):
            a, b = q[i], q[(i + 1) % 4]
            d = b - a
            L = np.hypot(*d)
            if L < 1:
                continue
            nrm = np.array([-d[1], d[0]]) / L
            if (ctr - a) @ nrm > 0:
                nrm = -nrm  # 바깥쪽
            p = a[None, None] + ts[:, None, None] * d[None, None] + offs[None, :, None] * nrm[None, None]
            x, y = np.round(p[..., 0]).astype(int), np.round(p[..., 1]).astype(int)
            ok = (x >= 0) & (x < sw) & (y >= 0) & (y < sh)
            if ok.mean() < 0.5:
                continue  # 사진 밖 — 종이가 화면을 넘친 변
            worst = max(worst, float(pl[y[ok], x[ok]].mean()))
        return 1.0 - min(0.8, max(0.0, (worst - 0.35) / 0.5))

    def f(q):
        m = np.zeros((sh, sw), np.uint8)
        cv2.fillConvexPoly(m, np.round(q).astype(np.int32), 1)
        a = int(m.sum())
        r = float((pl & m).sum()) / a if a else 0.0
        if use_out:
            r *= math.sqrt(outside_factor(q))  # f()²으로 쓰이므로 바깥 몫은 한 번만 곱해지게
        return r
    return f


def _ransac_quad(mask, iters=200, tol=2.5):
    """덩어리 윤곽에서 네 변을 '가장 많은 윤곽점이 올라앉은 직선'으로 찾는다(RANSAC).
    반사광·옆 물건이 덩어리에 붙어 튀어나와도, 종이의 길고 곧은 변이 이긴다."""
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea).reshape(-1, 2).astype(np.float64)
    n = len(c)
    if n < 80:
        return None
    # 윤곽점마다 접선 방향(앞뒤 6점)
    t = c[(np.arange(n) + 6) % n] - c[(np.arange(n) - 6) % n]
    ang = np.degrees(np.arctan2(t[:, 1], t[:, 0])) % 180
    (_, _), (_, _), ra = cv2.minAreaRect(c.astype(np.float32))
    base = ra % 90
    rel = (ang - base) % 180
    horiz = (rel < 25) | (rel > 155)
    vert = np.abs(rel - 90) < 25
    ctr = c.mean(0)
    rng = np.random.default_rng(7)
    lines = []
    for sel_dir, side_fn in ((horiz, lambda p: p[:, 1] < ctr[1]), (vert, lambda p: p[:, 0] > ctr[0]),
                             (horiz, lambda p: p[:, 1] >= ctr[1]), (vert, lambda p: p[:, 0] <= ctr[0])):
        pts = c[sel_dir]
        pts = pts[side_fn(pts)]
        if len(pts) < 20:
            return None
        best, bi = None, 0
        for _ in range(iters):
            a, b = pts[rng.integers(len(pts))], pts[rng.integers(len(pts))]
            d = b - a
            L = np.hypot(*d)
            if L < 10:
                continue
            nrm = np.array([-d[1], d[0]]) / L
            inl = np.abs((pts - a) @ nrm) < tol
            if inl.sum() > bi:
                bi, best = int(inl.sum()), inl
        if best is None or bi < 15:
            return None
        vx, vy, x0, y0 = cv2.fitLine(pts[best].astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        lines.append((np.array([x0, y0]), np.array([vx, vy])))
    # 순서: 위, 오른쪽, 아래, 왼쪽 → 꼭짓점 TL(왼∩위), TR(위∩오른), BR, BL
    try:
        q = np.array([_intersect(lines[3], lines[0]), _intersect(lines[0], lines[1]),
                      _intersect(lines[1], lines[2]), _intersect(lines[2], lines[3])], np.float32)
    except Exception:
        return None
    return q if np.all(np.isfinite(q)) else None


def _paperness(lab):
    """종이다움(0..255): 밝을수록, 색이 없을수록 크다. 흰 종이와 연한 색 책상(하늘색·베이지)을 가른다."""
    L = lab[..., 0].astype(np.float32)
    ch = np.hypot(lab[..., 1].astype(np.float32) - 128, lab[..., 2].astype(np.float32) - 128)
    return cv2.GaussianBlur(np.clip(L - 3.0 * ch, 0, 255), (0, 0), 2).astype(np.uint8)


def _center_blob(P, sw, sh):
    """가운데 둘레(종이가 있을 법한 곳)의 종이다움을 기준으로, 그와 비슷한(글자는 메워서) 이어진 덩어리."""
    cy0, cy1, cx0, cx1 = int(sh * 0.35), int(sh * 0.65), int(sw * 0.35), int(sw * 0.65)
    ref = float(np.percentile(P[cy0:cy1, cx0:cx1], 75))
    if ref < 80:
        return None
    m = (P > ref - max(18.0, 0.12 * ref)).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))  # 글자 메우기
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))    # 가는 다리(반사·옷) 끊기
    n, cc, st, cen = cv2.connectedComponentsWithStats(m, 4)
    if n < 2:
        return None
    # 가운데 칸에 가장 많이 걸친 덩어리
    win = cc[cy0:cy1, cx0:cx1]
    ids, cnt = np.unique(win[win > 0], return_counts=True)
    if not len(ids):
        return None
    j = int(ids[cnt.argmax()])
    if st[j, cv2.CC_STAT_AREA] < 0.06 * sw * sh:
        return None
    return (cc == j).astype(np.uint8) * 255


def _mask_quad(th, min_frac=0.2):
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((21, 21), np.uint8))
    th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((11, 11), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < min_frac * th.size:
        return None
    hull = cv2.convexHull(c)
    peri = cv2.arcLength(hull, True)
    quad = None
    for eps in (0.01, 0.02, 0.03, 0.05):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4:
            quad = _order_quad(ap.reshape(4, 2))
            break
    if quad is None:
        return None
    # 각 변을 윤곽 점들로 다시 직선 적합해서 꼭짓점을 부화소 정밀도로 구한다
    pts = c.reshape(-1, 2).astype(np.float32)
    lines = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        d = b - a
        n = float(np.linalg.norm(d))
        d = d / n
        rel = pts - a
        t = rel @ d
        dist = np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0])
        sel = pts[(t > 0.08 * n) & (t < 0.92 * n) & (dist < 6)]
        if len(sel) >= 20:
            vx, vy, x0, y0 = cv2.fitLine(sel, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
            lines.append((np.array([x0, y0]), np.array([vx, vy])))
        else:
            lines.append((a, d))
    return np.array([_intersect(lines[i - 1], lines[i]) for i in range(4)], np.float32)


def _line_quads(edges, sw, sh, per_side=6, chan=None):
    """허프 변환으로 찾은 긴 직선 가운데 위·아래·왼쪽·오른쪽 후보를 몇 개씩 골라 네 변의 조합을 만든다.
    chan(그 경계를 찾은 밝기/종이다움 그림)을 주면, 양쪽 밝기가 같은 직선(종이 안의 글자 줄·인쇄된 선)은 뺀다
    — 긴 글자 줄이 '가장 긴 직선' 자리를 차지해 진짜 종이 테두리가 후보에서 빠지곤 했다."""
    segs = cv2.HoughLinesP(edges, 1, np.pi / 360, threshold=50, minLineLength=int(0.2 * min(sw, sh)), maxLineGap=25)
    if segs is None:
        return []
    side = {"t": [], "b": [], "l": [], "r": []}
    tt = np.linspace(0.05, 0.95, 24)
    for x1, y1, x2, y2 in segs.reshape(-1, 4).astype(np.float32):
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy)
        ang = abs(math.degrees(math.atan2(dy, dx))) % 180
        p, d = np.array([x1, y1]), np.array([dx, dy]) / ln
        if chan is not None:
            nv = np.array([-d[1], d[0]])
            pts = p[None] + (tt * ln)[:, None] * d[None]
            sa = pts + 6 * nv
            sb = pts - 6 * nv
            ia = np.clip(np.round(sa).astype(int), 0, [sw - 1, sh - 1])
            ib = np.clip(np.round(sb).astype(int), 0, [sw - 1, sh - 1])
            diff = np.abs(chan[ia[:, 1], ia[:, 0]].astype(np.float32) - chan[ib[:, 1], ib[:, 0]].astype(np.float32))
            if float(np.median(diff)) < 5:
                continue
        if ang < 30 or ang > 150:
            side["t" if (y1 + y2) / 2 < sh / 2 else "b"].append((ln, p, d))
        elif 60 < ang < 120:
            side["l" if (x1 + x2) / 2 < sw / 2 else "r"].append((ln, p, d))
    # 같은 직선의 조각은 하나로: 길이순으로 고르되 서로 가까운 것은 건너뛴다
    pick = {}
    for k_, arr in side.items():
        arr.sort(key=lambda t: -t[0])
        chosen = []
        for ln, p, d in arr:
            c = p + d * ln / 2
            if all(abs((c - q[1]) @ np.array([-q[2][1], q[2][0]])) > 8 for q in chosen):
                chosen.append((ln, p, d))
            if len(chosen) >= per_side:
                break
        pick[k_] = chosen
    if not all(pick.values()):
        return []
    out = []
    for t in pick["t"]:
        for r in pick["r"]:
            for b in pick["b"]:
                for l_ in pick["l"]:
                    L4 = [(t[1], t[2]), (r[1], r[2]), (b[1], b[2]), (l_[1], l_[2])]
                    try:
                        q = np.array([_intersect(L4[i - 1], L4[i]) for i in range(4)], np.float32)
                    except Exception:
                        continue
                    if np.all(np.isfinite(q)):
                        out.append(q)  # 순서: TL(=왼쪽∩위), TR, BR, BL
    return out


def _quad_scores(qs, gx, gy, L, sw, sh, n=50):
    """_quad_score를 여러 사각형에 한꺼번에(배열 계산). 결과는 같다. qs: (Q,4,2)"""
    qs = np.asarray(qs, np.float64).reshape(-1, 4, 2)
    Q = len(qs)
    if Q == 0:
        return np.zeros(0)
    nxt = np.roll(qs, -1, axis=1)
    prv = np.roll(qs, 1, axis=1)
    e1 = qs - prv
    e2 = nxt - qs
    cr = e1[..., 0] * e2[..., 1] - e1[..., 1] * e2[..., 0]
    convex = np.all(cr > 0, 1) | np.all(cr < 0, 1)
    x, y = qs[..., 0], qs[..., 1]
    area = 0.5 * np.abs((x * np.roll(y, -1, 1) - y * np.roll(x, -1, 1)).sum(1)) / (sw * sh)
    u, v = prv - qs, nxt - qs
    cosang = (u * v).sum(-1) / (np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1) + 1e-6)
    okang = np.all(np.abs(cosang) <= 0.5, 1)
    inb = ~(np.any(x < -0.05 * sw, 1) | np.any(x > 1.05 * sw, 1) | np.any(y < -0.05 * sh, 1) | np.any(y > 1.05 * sh, 1))
    valid = convex & (area >= 0.06) & (area <= 1.02) & okang & inb
    ctr = qs.mean(1)
    a, b = qs, nxt                                                   # (Q,4,2) 변 i: a→b
    dvec = b - a
    d = dvec / (np.linalg.norm(dvec, axis=-1, keepdims=True) + 1e-6)
    nrm = np.stack([-d[..., 1], d[..., 0]], -1)
    flip = ((ctr[:, None] - a) * nrm).sum(-1) < 0
    nrm = np.where(flip[..., None], -nrm, nrm)
    ts = np.linspace(0.05, 0.95, n, dtype=np.float32).astype(np.float64)
    pts = a[:, :, None] + ts[None, None, :, None] * dvec[:, :, None]  # (Q,4,n,2)
    px, py = pts[..., 0], pts[..., 1]
    inside = (px > 2) & (px < sw - 3) & (py > 2) & (py < sh - 3)
    nin = inside.sum(-1)
    border_side = inside.mean(-1) < 0.5
    offs = np.arange(-2, 3, dtype=np.float64)
    nx, ny = nrm[..., 0][:, :, None, None], nrm[..., 1][:, :, None, None]
    xx = np.round(px[..., None] + offs * nx).astype(np.int64)
    yy = np.round(py[..., None] + offs * ny).astype(np.int64)
    okp = (xx >= 0) & (xx < sw) & (yy >= 0) & (yy < sh)
    xc, yc = np.clip(xx, 0, sw - 1), np.clip(yy, 0, sh - 1)
    g = gx[yc, xc] * nx + gy[yc, xc] * ny
    best = np.maximum(np.where(okp, g, 0.0).max(-1), 0.0)
    strong = best > 6.0
    n0, n1 = nrm[..., 0][:, :, None], nrm[..., 1][:, :, None]
    xi = np.round(px + 6 * n0).astype(np.int64); yi = np.round(py + 6 * n1).astype(np.int64)
    xo = np.round(px - 6 * n0).astype(np.int64); yo = np.round(py - 6 * n1).astype(np.int64)
    both = (xo >= 0) & (xo < sw) & (yo >= 0) & (yo < sh) & (xi >= 0) & (xi < sw) & (yi >= 0) & (yi < sh)
    Li = L[np.clip(yi, 0, sh - 1), np.clip(xi, 0, sw - 1)].astype(np.int64)
    Lo = L[np.clip(yo, 0, sh - 1), np.clip(xo, 0, sw - 1)].astype(np.int64)
    val = np.where(both, np.where(Li - Lo > 3, 1.0, 0.5), 1.0)
    hit = (val * strong * inside).sum(-1)
    sup = np.where(border_side, 0.5, hit / np.maximum(1, nin))
    nb = border_side.sum(1)
    score = (0.5 * sup.min(1) + 0.5 * sup.mean(1)) * np.sqrt(np.clip(area, 0, None))
    score = np.where(valid & (nb < 3), score, 0.0)
    return score


def _quad_score(q, gx, gy, L, sw, sh, n=50):
    """네 변이 '안쪽이 밝은 경계'를 따라가는 비율(가장 약한 변 쪽에 무게) × 넓이 비율의 제곱근. 모양이 이상하면 0."""
    q = np.asarray(q, np.float32)
    if not cv2.isContourConvex(q.reshape(-1, 1, 2).astype(np.float32)):
        return 0.0
    area = cv2.contourArea(q) / (sw * sh)
    if area < 0.06 or area > 1.02:  # 멀리서 찍어 종이가 작게 나온 사진도(넓이 6%부터)
        return 0.0
    for i in range(4):
        a, b, c = q[i - 1], q[i], q[(i + 1) % 4]
        u, v = a - b, c - b
        cosang = float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-6))
        if abs(cosang) > 0.5:  # 꼭짓점 각이 60~120도를 벗어남
            return 0.0
    # 화면 밖으로 크게 나간 꼭짓점
    if np.any(q[:, 0] < -0.05 * sw) or np.any(q[:, 0] > 1.05 * sw) or np.any(q[:, 1] < -0.05 * sh) or np.any(q[:, 1] > 1.05 * sh):
        return 0.0
    ctr = q.mean(0)
    sup, border = [], 0
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        d = (b - a) / (np.linalg.norm(b - a) + 1e-6)
        nrm = np.array([-d[1], d[0]], np.float32)
        if (ctr - a) @ nrm < 0:
            nrm = -nrm
        ts = np.linspace(0.05, 0.95, n, dtype=np.float32)
        pts = a[None] + ts[:, None] * (b - a)[None]
        inside = (pts[:, 0] > 2) & (pts[:, 0] < sw - 3) & (pts[:, 1] > 2) & (pts[:, 1] < sh - 3)
        if inside.mean() < 0.5:  # 변이 사진 가장자리에 걸침(용지가 화면을 넘침) — 경계 대신 화면 끝으로 본다
            sup.append(0.5)
            border += 1
            continue
        # (한 점씩 돌던 것을 배열로 한꺼번에 — 결과는 같다)
        P_ = pts[inside].astype(np.float64)
        offs = np.arange(-2, 3, dtype=np.float64)
        xx = np.round(P_[:, 0:1] + offs[None] * nrm[0]).astype(np.int64)
        yy = np.round(P_[:, 1:2] + offs[None] * nrm[1]).astype(np.int64)
        okp = (xx >= 0) & (xx < sw) & (yy >= 0) & (yy < sh)
        xc, yc = np.clip(xx, 0, sw - 1), np.clip(yy, 0, sh - 1)
        g = gx[yc, xc] * nrm[0] + gy[yc, xc] * nrm[1]  # 안쪽으로 밝아지면 +
        best = np.where(okp, g, 0.0).max(1)
        best = np.maximum(best, 0.0)
        strong = best > 6.0
        # 선(양쪽 밝기가 같음)이 아니라 경계(안쪽이 더 밝음)인지: 몇 픽셀 안팎의 밝기를 견준다
        xi = np.round(P_[:, 0] + 6 * nrm[0]).astype(np.int64)
        yi = np.round(P_[:, 1] + 6 * nrm[1]).astype(np.int64)
        xo = np.round(P_[:, 0] - 6 * nrm[0]).astype(np.int64)
        yo = np.round(P_[:, 1] - 6 * nrm[1]).astype(np.int64)
        both = (xo >= 0) & (xo < sw) & (yo >= 0) & (yo < sh) & (xi >= 0) & (xi < sw) & (yi >= 0) & (yi < sh)
        Li = L[np.clip(yi, 0, sh - 1), np.clip(xi, 0, sw - 1)].astype(np.int64)
        Lo = L[np.clip(yo, 0, sh - 1), np.clip(xo, 0, sw - 1)].astype(np.int64)
        val = np.where(both, np.where(Li - Lo > 3, 1.0, 0.5), 1.0)  # 밝기 차가 없으면 인쇄된 선일 수도 있어 반만
        hit = float((val * strong).sum())
        sup.append(hit / max(1, inside.sum()))
    if border >= 3:  # 사진 테두리 자체 — 용지를 찾은 것이 아니다
        return 0.0
    sup = np.array(sup)
    return float((0.5 * sup.min() + 0.5 * sup.mean()) * math.sqrt(area))


def _refine_quad(img, quad, use_paperness=False):
    """원본 해상도에서 각 변에 수직인 밝기 단면을 떠 '어두움→밝음' 경계를 찾아 직선을 다시 맞춘다.
    use_paperness: 밝기 대신 '종이다움'(밝고 색 없음)으로(연한 색 책상 위의 종이)."""
    if use_paperness:
        gray = cv2.GaussianBlur(_paperness(cv2.cvtColor(img, cv2.COLOR_BGR2LAB)).astype(np.float32), (0, 0), 1.5)
    else:
        gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), 1.5).astype(np.float32)
    ctr = quad.mean(0)
    R = max(12, int(0.012 * max(img.shape[:2])))
    ts = np.arange(-R, R + 1, dtype=np.float32)
    lines = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        d = (b - a) / np.linalg.norm(b - a)
        nrm = np.array([-d[1], d[0]], np.float32)
        if (ctr - a) @ nrm < 0:
            nrm = -nrm  # 안쪽을 향하게
        base = a[None] + np.linspace(0.08, 0.92, 60, dtype=np.float32)[:, None] * (b - a)[None]
        gx = base[:, None, 0] + ts[None] * nrm[0]
        gy = base[:, None, 1] + ts[None] * nrm[1]
        prof = cv2.remap(gray, gx, gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        g = prof[:, 2:] - prof[:, :-2]
        j = g.argmax(1)
        ok = g[np.arange(len(j)), j] > 12
        pts = (base + (ts[j + 1])[:, None] * nrm[None])[ok]
        if len(pts) >= 15:
            vx, vy, x0, y0 = cv2.fitLine(pts.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
            lines.append((np.array([x0, y0]), np.array([vx, vy])))
        else:
            lines.append((a, d))
    return np.array([_intersect(lines[i - 1], lines[i]) for i in range(4)], np.float32)


def true_aspect(quad, shape, f=None):
    """찍힌 사각형의 실제 세로/가로 비율(Zhang·He의 화이트보드 방법). 사진 가운데를 광축으로 본다.
    f(px)가 없으면 사각형에서 어림하고, 믿을 만하지 않으면 None."""
    try:
        h, w = shape[:2]
        c = np.array(PRINCIPAL if PRINCIPAL is not None else (w / 2.0, h / 2.0))   # 잘라 낸 원본이면 원래 사진의 가운데
        tl, tr, br, bl = [np.r_[np.asarray(p, np.float64) - c, 1.0] for p in quad]
        m1, m2, m3, m4 = tl, tr, bl, br
        k2 = np.dot(np.cross(m1, m4), m3) / np.dot(np.cross(m2, m4), m3)
        k3 = np.dot(np.cross(m1, m4), m2) / np.dot(np.cross(m3, m4), m2)
        n2 = k2 * m2 - m1
        n3 = k3 * m3 - m1
        L = max(h, w)
        if f is None or not (0.3 * L < f < 5 * L):
            if abs(n2[2] * n3[2]) < 1e-9:
                return None  # 거의 정면: 비율은 변 길이 평균으로 충분
            f2 = -(n2[0] * n3[0] + n2[1] * n3[1]) / (n2[2] * n3[2])
            if not (f2 > (0.4 * L) ** 2 and f2 < (3.0 * L) ** 2):
                return None
            f = math.sqrt(f2)
        wv = (n2[0] ** 2 + n2[1] ** 2) / f ** 2 + n2[2] ** 2
        hv = (n3[0] ** 2 + n3[1] ** 2) / f ** 2 + n3[2] ** 2
        if wv <= 0 or hv <= 0:
            return None
        r = math.sqrt(hv / wv)
        return r if 0.2 < r < 5 else None
    except Exception:
        return None


def rectify(img, quad, max_side=2400):
    """네 꼭짓점을 직사각형으로 편다. A4 비율에 가까우면 A4로 맞춘다."""
    tl, tr, br, bl = quad
    wA = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    hA = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    ratio, page_mm = hA / wA, None
    r3 = true_aspect(quad, img.shape, FOCAL_HINT)  # 비스듬히 찍으면 변 길이 평균은 비율이 틀린다 → 카메라 모형으로
    if r3 is not None:
        ratio = r3
    if abs(ratio / math.sqrt(2) - 1) < 0.08:
        ratio, page_mm = math.sqrt(2), (210.0, 297.0)
    elif abs(ratio * math.sqrt(2) - 1) < 0.08:
        ratio, page_mm = 1 / math.sqrt(2), (297.0, 210.0)
    W = wA
    if max(W, W * ratio) > max_side:
        W = max_side / max(1.0, ratio)
    W, H = int(round(W)), int(round(W * ratio))
    M = cv2.getPerspectiveTransform(np.float32([tl, tr, br, bl]), np.float32([[0, 0], [W, 0], [W, H], [0, H]]))
    shrink = W < wA * 0.9
    return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_AREA if shrink else cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE), page_mm


# ── 내용으로 펴기: 용지 테두리가 사진 밖으로 나갔거나 잘못 잡혔을 때 ─────────────────────────────
# 글자 줄과 인쇄된 긴 선(상자 테두리, 단 나눔 선)은 원래 가로·세로이므로, 사진에서 그것들이 모이는 점(소실점)
# 두 개를 찾으면 원근과 기울기를 되돌릴 수 있다. 용지 네 꼭짓점이 없어도 된다.
def _ink_segments(img, side=1200, tracks=False):
    """글자 줄·긴 선의 방향 조각. 돌려주는 값: (조각 배열 [x1,y1,x2,y2,무게,직선인가] (원본 좌표), 잉크 그림, 축소 비율).
    tracks=True면 대신 (가로 줄 점 목록들, 세로 선 점 목록들)을 돌려준다 — 휜 종이 펴기(dewarp)에 쓴다."""
    h, w = img.shape[:2]
    k = min(1.0, side / max(h, w))
    g = cv2.cvtColor(cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img, cv2.COLOR_BGR2GRAY)
    sh, sw = g.shape
    # 바탕(종이·그늘)을 크게 닫아서 구하고, 그보다 어두운 곳을 잉크로 본다
    bg = cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    dark = cv2.subtract(bg, g)
    ink = (dark > max(18, int(np.percentile(dark, 99) * 0.25))).astype(np.uint8)
    # 종이 위인지: 바탕 밝기가 종이 밝기에 가까운 곳만(바닥 무늬·책상 모서리 같은 선을 빼려고)
    paper = float(np.percentile(bg, 95))
    on_paper = cv2.erode((bg > 0.8 * paper).astype(np.uint8), np.ones((9, 9), np.uint8))

    def paper_frac(x1, y1, x2, y2):
        t = np.linspace(0, 1, 9)
        xs = np.clip((x1 + t * (x2 - x1)).astype(int), 0, sw - 1)
        ys = np.clip((y1 + t * (y2 - y1)).astype(int), 0, sh - 1)
        return on_paper[ys, xs].mean()

    segs = []
    htr, vtr = [], []
    ends_l, ends_r = [], []
    # 1) 긴 직선(상자·표·단 나눔 선)
    hl = cv2.HoughLinesP(ink * 255, 1, np.pi / 360, threshold=60, minLineLength=int(0.07 * max(sh, sw)), maxLineGap=3)
    if hl is not None:
        for x1, y1, x2, y2 in hl.reshape(-1, 4).astype(np.float32):
            if paper_frac(x1, y1, x2, y2) >= 0.7:
                segs.append((x1, y1, x2, y2, math.hypot(x2 - x1, y2 - y1), 1.0))  # 끝 열: 1=인쇄된 직선, 0=글자 줄
                if tracks:
                    a = abs(math.degrees(math.atan2(y2 - y1, x2 - x1))) % 180
                    t_ = np.linspace(0, 1, 6)[:, None]
                    pts_ = np.array([x1, y1]) + t_ * np.array([x2 - x1, y2 - y1])
                    if a < 15 or a > 165:
                        htr.append(pts_ / k)
                    elif 75 < a < 105:
                        vtr.append(pts_ / k)
    # 2) 글자 줄: 가로로 이어 붙인 덩어리의 긴 축
    xh = max(3, int(0.006 * max(sh, sw)))  # 대략 글자 사이 틈
    blob = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3 * xh, 1)))
    blob = cv2.morphologyEx(blob, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(blob, 8)
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        if bw < 0.05 * sw or bh > 0.05 * max(sh, sw) or bw < 6 * bh:
            continue
        ys, xs = np.nonzero(lab[y:y + bh, x:x + bw] == i)
        if len(xs) < 50:
            continue
        pts = np.stack([xs + x, ys + y], 1).astype(np.float32)
        vx, vy, x0, y0 = cv2.fitLine(pts, cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        t = (pts - [x0, y0]) @ np.array([vx, vy], np.float32)
        if paper_frac(x0 + t.min() * vx, y0 + t.min() * vy, x0 + t.max() * vx, y0 + t.max() * vy) < 0.7:
            continue
        if tracks:
            # 줄을 짧은 토막으로 나눠 토막마다 가운데 높이(휘어짐을 따라가게)
            cwid = max(10, int(0.02 * sw))
            xs_, ys_ = xs + x, ys + y
            tp = []
            for c0 in range(int(xs_.min()), int(xs_.max()) + 1, cwid):
                sel = (xs_ >= c0) & (xs_ < c0 + cwid)
                if sel.sum() >= 8:
                    tp.append((c0 + cwid / 2, float(np.median(ys_[sel]))))
            if len(tp) >= 3:
                htr.append(np.array(tp, np.float64) / k)
                # 줄의 왼쪽·오른쪽 끝(같은 단의 줄들은 같은 x에서 시작·끝난다 → 세로 실마리)
                lsel = xs_ < xs_.min() + cwid
                rsel = xs_ > xs_.max() - cwid
                ends_l.append((float(xs_.min()), float(np.median(ys_[lsel])), float(bh)))
                ends_r.append((float(xs_.max()), float(np.median(ys_[rsel])), float(bh)))
        segs.append((x0 + t.min() * vx, y0 + t.min() * vy, x0 + t.max() * vx, y0 + t.max() * vy, 0.7 * (t.max() - t.min()), 0.0))
    if tracks:
        # 글자도 세로 실마리가 된다: 여러 줄이 같은 왼쪽 끝(들여쓰기 단계)에서 시작하면 그 시작점들은 종이 위 한 세로선.
        # (오른쪽 끝은 양쪽 정렬일 때만 쓸모 있어 더 엄격하게)
        for ends, need_n, tolk in ((ends_l, 4, 0.012), (ends_r, 6, 0.006)):
            if len(ends) < need_n:
                continue
            E = sorted(ends)
            tol = max(3.0, tolk * sw)
            groups, cur = [], [E[0]]
            for p in E[1:]:
                if p[0] - np.mean([q[0] for q in cur]) <= tol:
                    cur.append(p)
                else:
                    groups.append(cur); cur = [p]
            groups.append(cur)
            for g in groups:
                g = sorted(g, key=lambda p: p[1])
                # 세로로 너무 띄엄띄엄하면(다른 단·다른 글상자) 끊는다
                runs, rc = [], [g[0]]
                for p in g[1:]:
                    if p[1] - rc[-1][1] <= max(0.12 * sh, 6 * p[2]):
                        rc.append(p)
                    else:
                        runs.append(rc); rc = [p]
                runs.append(rc)
                for rc in runs:
                    if len(rc) >= need_n and rc[-1][1] - rc[0][1] >= 0.15 * sh:
                        vtr.append(np.array([(p[0], p[1]) for p in rc], np.float64) / k)
        return htr, vtr
    if not segs:
        return np.zeros((0, 6), np.float32), ink, k
    S = np.array(segs, np.float32)
    S[:, :4] /= k
    return S, ink, k


def _vp_fit(S, ref_ang, tol=20.0, iters=300, inl_deg=1.0, rng=None, min_dist=1.2):
    """방향이 ref_ang(도) ±tol 인 조각들이 모이는 소실점(동차 좌표, 이미 정규화된 좌표계). 못 찾으면 (None, 0, 무게합)."""
    if len(S) == 0:
        return None, 0.0, 0.0
    d = S[:, 2:4] - S[:, 0:2]
    ang = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
    dif = (ang - ref_ang + 90) % 180 - 90
    S = S[np.abs(dif) < tol]
    if len(S) < 3:
        return None, 0.0, float(S[:, 4].sum()) if len(S) else 0.0
    p1 = np.c_[S[:, 0:2], np.ones(len(S))]
    p2 = np.c_[S[:, 2:4], np.ones(len(S))]
    Ls = np.cross(p1, p2)
    Ls /= np.linalg.norm(Ls[:, :2], axis=1, keepdims=True) + 1e-12
    mid = (S[:, 0:2] + S[:, 2:4]) / 2
    dirs = S[:, 2:4] - S[:, 0:2]
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True) + 1e-12
    wts = S[:, 4].astype(np.float64)

    def angerr(v):
        # 조각 방향과 '조각 가운데→소실점' 방향 사이 각(도)
        if abs(v[2]) < 1e-9:
            to = np.broadcast_to(v[:2], mid.shape)
        else:
            to = v[:2] / v[2] - mid
        to = to / (np.linalg.norm(to, axis=1, keepdims=True) + 1e-12)
        c = np.abs(np.sum(to * dirs, 1)).clip(0, 1)
        return np.degrees(np.arccos(c))

    rng = rng or np.random.default_rng(1)
    best, best_w = None, -1.0
    pr = wts / wts.sum()
    for _ in range(iters):
        i, j = rng.choice(len(S), 2, replace=False, p=pr)
        v = np.cross(Ls[i], Ls[j])
        if not np.all(np.isfinite(v)) or np.linalg.norm(v) < 1e-12:
            continue
        v = v / np.linalg.norm(v)
        if abs(v[2]) > 1e-9 and np.linalg.norm(v[:2] / v[2]) < min_dist:
            continue  # 사진 가까이에 모이는 점은 문서 사진에서 나오기 어렵다(잘못 짝지은 것)
        wsum = wts[angerr(v) < inl_deg].sum()
        if wsum > best_w:
            best, best_w = v, wsum
    if best is None:
        return None, 0.0, float(wts.sum())
    v = best
    for _ in range(3):  # 받아들인 조각으로 다시 맞춤(가중 최소제곱)
        inl = angerr(v) < inl_deg
        if inl.sum() < 3:
            break
        A = Ls[inl] * np.sqrt(wts[inl])[:, None]
        v2 = np.linalg.svd(A)[2][-1]
        if abs(v2[2]) > 1e-9 and np.linalg.norm(v2[:2] / v2[2]) < min_dist:
            break
        v = v2
    return v, float(wts[angerr(v) < inl_deg].sum()), float(wts.sum())


def content_vps(img, region=None):
    """글자 줄·긴 선으로 가로·세로 소실점을 구한다. 돌려주는 값: dict 또는 None(근거가 부족함).
    좌표는 (x - cx) / s 로 정규화된 것(cx = 사진 가운데, s = 긴 변).
    region(네 꼭짓점)을 주면 그 안(조금 안쪽)의 조각만 쓴다 — 옆에 놓인 다른 종이·펜에 끌려가지 않게."""
    S, ink, k = _ink_segments(img)
    h, w = img.shape[:2]
    if region is not None and len(S):
        q = np.asarray(region, np.float32)
        q = (q - q.mean(0)) * 0.97 + q.mean(0)
        c = q.reshape(-1, 1, 2)
        keep = [cv2.pointPolygonTest(c, (float(s_[0]), float(s_[1])), False) > 0 and
                cv2.pointPolygonTest(c, (float(s_[2]), float(s_[3])), False) > 0 for s_ in S]
        S = S[np.array(keep, bool)]
    if len(S) < 8:
        return None
    s = float(max(h, w))
    N = S.copy()
    N[:, [0, 2]] = (N[:, [0, 2]] - w / 2) / s
    N[:, [1, 3]] = (N[:, [1, 3]] - h / 2) / s
    N[:, 4] /= s * k  # 무게도 정규화(축소 그림 기준 길이 → 긴 변 비율)
    # 가로 방향의 대표 각: 가장 무거운 각(±45도 안)
    d = N[:, 2:4] - N[:, 0:2]
    ang = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
    a = (ang + 90) % 180 - 90
    hist, edges_ = np.histogram(a, bins=90, range=(-45, 45), weights=N[:, 4])
    href = float(edges_[hist.argmax()] + 1.0)
    vh, wh, _ = _vp_fit(N, href)
    if vh is None or wh < 1.5:  # 가로 근거가 긴 변의 1.5배 길이는 되어야
        return None
    vv, wv, _ = _vp_fit(N, href + 90)
    if vv is None or wv < 0.5:
        vv = None  # 세로 근거가 약하면 가로에 수직(무한원점)이라고 본다
    return dict(vh=vh, vv=vv, wh=wh, wv=wv, s=s, cx=w / 2, cy=h / 2, segs=N)


def _content_H(vp):
    """정규화 좌표에서, 두 소실점을 무한원점(가로=(1,0), 세로=(0,1))으로 보내고 가운데 둘레의 크기는 지키는 3×3 행렬."""
    vh = vp["vh"] / np.linalg.norm(vp["vh"])
    if vp["vv"] is not None:
        vv = vp["vv"] / np.linalg.norm(vp["vv"])
    else:
        dh = vh[:2] if abs(vh[2]) < 1e-9 else vh[:2] / vh[2]  # 가운데→가로 소실점 방향
        vv = np.array([-dh[1], dh[0], 0.0])
    line = np.cross(vh, vv)
    if abs(line[2]) < 1e-9:
        return None
    line = line / line[2]
    Hp = np.array([[1, 0, 0], [0, 1, 0], [line[0], line[1], 1.0]])
    dh = (Hp @ vh)[:2]
    dv = (Hp @ vv)[:2]
    if np.linalg.norm(dh) < 1e-12 or np.linalg.norm(dv) < 1e-12:
        return None
    dh, dv = dh / np.linalg.norm(dh), dv / np.linalg.norm(dv)
    if dh[0] < 0:
        dh = -dh
    if dv[1] < 0:
        dv = -dv
    C = np.c_[dh, dv]
    if abs(np.linalg.det(C)) < 0.5:  # 가로·세로가 60도보다 덜 벌어짐 — 믿기 어려움
        return None
    A = np.eye(3)
    A[:2, :2] = np.linalg.inv(C)
    return A @ Hp


def _H_full(vp):
    """원본 픽셀 좌표 → 편 좌표(가운데 기준, 원본 크기 단위) 행렬. 못 만들면 None."""
    Hn = _content_H(vp)
    if Hn is None:
        return None
    s, cx, cy = vp["s"], vp["cx"], vp["cy"]
    Nm = np.array([[1 / s, 0, -cx / s], [0, 1 / s, -cy / s], [0, 0, 1]])
    return np.linalg.inv(np.diag([1 / s, 1 / s, 1.0])) @ Hn @ Nm


def _warp_pts(H, pts):
    p = np.c_[np.asarray(pts, np.float64), np.ones(len(pts))] @ H.T
    return p[:, :2] / p[:, 2:3], p[:, 2]


def quad_on_border(quad, img_shape):
    """용지 사각형의 어느 변이 사진 가장자리에 붙었나(용지가 화면을 넘침)."""
    h, w = img_shape[:2]
    m = 0.012 * max(h, w)
    for i in range(4):
        mid = (np.asarray(quad[i], np.float64) + np.asarray(quad[(i + 1) % 4], np.float64)) / 2
        if i in (0, 2) and (mid[1] < m or mid[1] > h - m):
            return True
        if i in (1, 3) and (mid[0] < m or mid[0] > w - m):
            return True
    return False


def quad_agrees(quad, vp, img_shape, tol_deg=2.5):
    """용지 사각형의 네 변이 글자·선의 방향(소실점)과 맞는지. 사진 가장자리에 붙은 변(용지가 화면을 넘침)이 있으면 False."""
    h, w = img_shape[:2]
    s, cx, cy = vp["s"], vp["cx"], vp["cy"]
    q = (np.asarray(quad, np.float64) - [cx, cy]) / s
    m = 0.012 * max(h, w)
    for i in range(4):
        a, b = np.asarray(quad[i], np.float64), np.asarray(quad[(i + 1) % 4], np.float64)
        mid = (a + b) / 2
        horiz_edge = i in (0, 2)
        # 사진 가장자리에 붙은 변
        if horiz_edge and (mid[1] < m or mid[1] > h - m):
            return False
        if not horiz_edge and (mid[0] < m or mid[0] > w - m):
            return False
        v = vp["vh"] if horiz_edge else vp["vv"]
        if v is None:
            continue
        qa, qb = q[i], q[(i + 1) % 4]
        dq = (qb - qa) / (np.linalg.norm(qb - qa) + 1e-12)
        qm = (qa + qb) / 2
        to = v[:2] if abs(v[2]) < 1e-9 else v[:2] / v[2] - qm
        to = to / (np.linalg.norm(to) + 1e-12)
        if math.degrees(math.acos(min(1.0, abs(float(dq @ to))))) > tol_deg:
            return False
    return True


def rectify_by_content(img, vp, max_side=2400):
    """소실점으로 편다. 자를 범위는 방향이 맞는 글자 줄·선이 있는 곳(+여백). 돌려주는 값: 편 그림 또는 None."""
    H = _H_full(vp)
    if H is None:
        return None
    h, w = img.shape[:2]
    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float64)
    cw, wz = _warp_pts(H, corners)
    if np.any(wz <= 0):  # 사진 안에 소실선이 지나감 — 너무 심한 원근(잘못 찾은 것)
        return None
    # 내용 범위: 두 소실점 중 하나에 맞는 조각들의 끝점
    N = vp["segs"]
    s, cx, cy = vp["s"], vp["cx"], vp["cy"]
    P = np.r_[N[:, 0:2], N[:, 2:4]] * s + [cx, cy]
    inl = np.zeros(len(N), bool)
    for v in (vp["vh"], vp["vv"]):
        if v is None:
            continue
        mid = (N[:, 0:2] + N[:, 2:4]) / 2
        dirs = N[:, 2:4] - N[:, 0:2]
        dirs = dirs / (np.linalg.norm(dirs, axis=1, keepdims=True) + 1e-12)
        to = np.broadcast_to(v[:2], mid.shape) if abs(v[2]) < 1e-9 else v[:2] / v[2] - mid
        to = to / (np.linalg.norm(to, axis=1, keepdims=True) + 1e-12)
        inl |= np.degrees(np.arccos(np.abs(np.sum(to * dirs, 1)).clip(0, 1))) < 1.5
    if inl.sum() < 6:
        return None
    Pw, _ = _warp_pts(H, P[np.r_[inl, inl]])
    x0, y0 = Pw.min(0)
    x1, y1 = Pw.max(0)
    mgn = 0.05 * max(x1 - x0, y1 - y0)
    # 원본 사진이 덮는 범위 밖으로는 나가지 않게(기울어 생기는 작은 쐐기는 종이색으로 채운다)
    cxw, cyw = cw[:, 0], cw[:, 1]
    x0 = max(x0 - mgn, cxw[[0, 3]].min())
    x1 = min(x1 + mgn, cxw[[1, 2]].max())
    y0 = max(y0 - mgn, cyw[[0, 1]].min())
    y1 = min(y1 + mgn, cyw[[2, 3]].max())
    if x1 - x0 < 0.3 * w or y1 - y0 < 0.3 * h:
        return None
    sc = min(1.0, max_side / max(x1 - x0, y1 - y0))
    W, Ht = int(round((x1 - x0) * sc)), int(round((y1 - y0) * sc))
    T = np.array([[sc, 0, -x0 * sc], [0, sc, -y0 * sc], [0, 0, 1]])
    M = T @ H
    sm = cv2.resize(img, (200, int(200 * h / w)), interpolation=cv2.INTER_AREA).reshape(-1, 3)
    gs = sm.mean(1)
    paper = np.median(sm[gs >= np.percentile(gs, 80)], 0)
    return cv2.warpPerspective(img, M, (W, Ht), flags=cv2.INTER_AREA if sc < 0.9 else cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=tuple(float(c) for c in paper))


def axis_dev(page):
    """인쇄된 긴 직선들이 가로·세로에서 벗어난 정도(도, 길이 가중 평균). 직선이 적으면 None.
    보정이 실제로 도움이 됐는지 가리는 데 쓴다(글자 줄은 들쭉날쭉해서 빼고 직선만 본다)."""
    S = _ink_segments(page)[0]
    if len(S) == 0:
        return None
    S = S[S[:, 5] > 0.5]
    if len(S) < 4:
        return None
    a = np.degrees(np.arctan2(S[:, 3] - S[:, 1], S[:, 2] - S[:, 0]))
    dev = np.abs((a + 45) % 90 - 45)
    keep = dev < 10
    if keep.sum() < 4:
        return None
    return float(np.average(dev[keep], weights=S[keep, 4]))


def straighten(page, max_tilt=4.0):
    """이미 편 쪽에 남은 작은 기울기·원근(대개 0.2~3도)을 글자 줄·선으로 마저 바로잡는다. 크기는 그대로.
    상자·선이 정확히 가로·세로여야 도형으로 알아보기 쉬워서 한다. 근거가 약하거나 기울기가 크면 그대로 둔다."""
    vp = content_vps(page)
    if vp is None:
        return page, 0.0
    H = _H_full(vp)
    if H is None:
        return page, 0.0
    h, w = page.shape[:2]
    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float64)
    cw, wz = _warp_pts(H, corners)
    if np.any(wz <= 0):
        return page, 0.0
    # 네 모서리가 얼마나 움직이는지로 '작은 보정'인지 본다(가운데는 제자리)
    cw = cw + [w / 2, h / 2]
    move = np.linalg.norm(cw - corners, axis=1).max()
    tilt = math.degrees(math.atan2(move, max(w, h) / 2))
    if tilt < 0.25 or tilt > max_tilt:
        return page, 0.0
    T = np.array([[1, 0, w / 2], [0, 1, h / 2], [0, 0, 1]])
    out = cv2.warpPerspective(page, T @ H, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out, tilt


# 휜 종이: 가로 줄은 곧고 가로로, 세로 선은 곧고 세로로 되게 하는 부드러운 변위(3차 다항식)를 최소제곱으로 맞춘다.
#   y' = y + P(x, y),  x' = x + Q(x, y)   (P에는 y만의 항, Q에는 x만의 항이 없다 — 그런 항은 줄을 곧게 하는 데 상관없음)
_DW_P = ((1, 0), (2, 0), (1, 1), (3, 0), (2, 1), (1, 2))  # P의 (x 차수, y 차수)
_DW_Q = ((0, 1), (0, 2), (1, 1), (0, 3), (1, 2), (2, 1))


def _dw_phi(u, v, terms):
    return np.stack([u ** a * v ** b for a, b in terms], -1)


def _dw_fit(tracks, coord, terms, s, cx, cy, lam=1e-4):
    """트랙마다 coord(가로 줄이면 y, 세로 선이면 x)가 일정해지게 하는 다항식 계수. 근거가 적으면 None."""
    rows, rhs, wts = [], [], []
    for tr in tracks:
        u = (tr[:, 0] - cx) / s
        v = (tr[:, 1] - cy) / s
        c = v if coord == 1 else u
        ph = _dw_phi(u, v, terms)
        L = float(np.hypot(*(tr[-1] - tr[0]))) / s
        wt = math.sqrt(max(L, 1e-3)) / math.sqrt(len(tr))
        rows.append(ph - ph.mean(0))
        rhs.append(-(c - c.mean()))
        wts.append(np.full(len(tr), wt))
    if len(rows) < 6:
        return None
    A, b, wv = np.vstack(rows), np.concatenate(rhs), np.concatenate(wts)
    keep = np.ones(len(b), bool)
    coef = np.zeros(len(terms))
    for _ in range(3):  # 크게 벗어난 점(잘못 이은 줄 등)을 빼며 다시
        Aw = A[keep] * wv[keep, None]
        bw = b[keep] * wv[keep]
        coef = np.linalg.solve(Aw.T @ Aw + lam * np.eye(len(terms)), Aw.T @ bw)
        r = np.abs(A @ coef - b)
        med = np.median(r[keep]) + 1e-6
        keep = r < max(4 * med, 1.0 / s)
    return coef


def dewarp(page, max_frac=0.03):
    """글자 줄·선의 휘어짐으로 종이를 마저 편다. 돌려주는 값: (그림, 가장 크게 옮긴 거리 px). 근거가 약하면 그대로."""
    htr, vtr = _ink_segments(page, tracks=True)
    h, w = page.shape[:2]
    s, cx, cy = float(max(h, w)), w / 2, h / 2
    cp = _dw_fit(htr, 1, _DW_P, s, cx, cy)
    if cp is None:
        return page, 0.0
    cq = _dw_fit(vtr, 0, _DW_Q, s, cx, cy) if len(vtr) >= 6 else None
    if cq is None:
        cq = np.zeros(len(_DW_Q))
    # 성긴 격자에서 거꾸로 사상(출력 → 입력)을 구해 부드럽게 늘린다
    st = 16
    gx, gy = np.meshgrid(np.arange(0, w + st, st, dtype=np.float64), np.arange(0, h + st, st, dtype=np.float64))
    u0, v0 = (gx - cx) / s, (gy - cy) / s
    u, v = u0.copy(), v0.copy()
    for _ in range(4):  # x = x' - Q(x), y = y' - P(x) 를 몇 번 되풀이
        P = _dw_phi(u, v, _DW_P) @ cp
        Q = _dw_phi(u, v, _DW_Q) @ cq
        u, v = u0 - Q, v0 - P
    du, dv = (u - u0) * s, (v - v0) * s
    move = float(np.sqrt(du ** 2 + dv ** 2).max())
    # 남은 변위가 아주 작으면 할 필요 없음, 너무 크면 잘못 맞춘 것
    if move < 3.0 or move > max_frac * s:
        return page, move if move <= max_frac * s else 0.0
    # 성긴 격자 지도를 픽셀마다로 늘린다(격자 칸 = st px)
    xs = np.arange(w, dtype=np.float32) / st
    ys = np.arange(h, dtype=np.float32) / st
    X, Y = np.meshgrid(xs, ys)
    mx = cv2.remap((u * s + cx).astype(np.float32), X, Y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    my = cv2.remap((v * s + cy).astype(np.float32), X, Y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    out = cv2.remap(page, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out, move


# ── 입체 펴기: 종이를 한 방향으로 휜 판(원통형 면)으로 보고 편다 ─────────────────────────────
# 반듯하게 편(원근을 없앤) 쪽에서, 종이가 가로 위치 x에 따라 카메라 쪽으로 z(x)만큼 떠 있으면
#   찍힌 높이  y = v + (v − cy)·h(x),   찍힌 가로 위치  x = X + (X − cx)·h(x)     (h = z / 초점거리)
# 이다(v = 펴진 종이에서 그 줄의 높이). 줄마다 v가 다르고 h는 모든 줄이 함께 쓰므로, 여러 줄의 휜 모양에서 h를 푼다.
# 위·아래 줄이 반대로 휘고 가운데 줄은 곧은 '책 펼친 모양'이 이렇게 설명된다. 펼 때는 휜 면을 따라 잰 길이(호의 길이)로
# 가로를 다시 놓아, 휘어 좁게 찍힌 글자 폭도 되살린다. 세로로 휜 종이는 세로 선들로 같은 방법을 한 번 더 쓴다.
def _curl_fit(tracks, cx, cy, s, deg=4, iters=6):
    """줄 트랙들(각 [x, y] 점들)로 h(u) = Σ a_i u^i (i=1..deg, u=(x-cx)/s)를 푼다. 돌려주는 값: (계수, 줄 높이들, 남은 오차 px, 처음 오차 px) 또는 None."""
    trs = [t for t in tracks if len(t) >= 3 and (t[:, 0].max() - t[:, 0].min()) > 0.12 * s]
    if len(trs) < 4:
        return None
    U = [(t[:, 0] - cx) / s for t in trs]
    Y = [t[:, 1] for t in trs]
    v = np.array([float(np.median(y)) for y in Y])
    r0 = float(np.sqrt(np.mean(np.concatenate([(y - y.mean()) ** 2 for y in Y]))))
    if np.ptp(v) < 0.2 * s:  # 줄들이 쪽의 좁은 띠에만 있으면 h를 가를 수 없다
        return None
    a = np.zeros(deg)
    wt = [np.ones(len(y)) for y in Y]
    for _ in range(iters):
        # a를 고정하고 줄마다 v
        for j, (u, y) in enumerate(zip(U, Y)):
            hh = sum(a[i] * u ** (i + 1) for i in range(deg))
            v[j] = float(np.average((y + cy * hh) / (1 + hh), weights=wt[j]))
        # v를 고정하고 a (선형 최소제곱)
        rows, rhs, ww = [], [], []
        for j, (u, y) in enumerate(zip(U, Y)):
            rows.append(np.stack([(v[j] - cy) * u ** (i + 1) for i in range(deg)], 1))
            rhs.append(y - v[j])
            ww.append(wt[j])
        A, b, w_ = np.vstack(rows), np.concatenate(rhs), np.concatenate(ww)
        Aw = A * w_[:, None]
        a = np.linalg.solve(Aw.T @ A + 1e-3 * s * np.eye(deg), Aw.T @ b)
        # 크게 벗어난 점(잘못 이은 줄)은 가볍게
        res = [y - (v[j] + (v[j] - cy) * sum(a[i] * u ** (i + 1) for i in range(deg))) for j, (u, y) in enumerate(zip(U, Y))]
        med = float(np.median(np.abs(np.concatenate(res)))) + 0.3
        wt = [1.0 / (1.0 + (np.abs(r) / (3 * med)) ** 2) for r in res]
    res = np.concatenate(res)
    return a, v, float(np.sqrt(np.mean(res ** 2))), r0


def _curl_maps(a, n_out, n_cross, c0, c1, s, F):
    """h 계수 a로, 출력 좌표(펴진 종이) → 입력 좌표(찍힌 쪽) 사상의 1차원 표. 돌려주는 값: (출력 길이, 가로 표 함수)."""
    deg = len(a)
    xs = np.linspace(-0.2 * n_out, 1.2 * n_out, 4 * n_out + 1)  # 찍힌 가로 위치(넉넉히)
    u = (xs - c0) / s
    hh = sum(a[i] * u ** (i + 1) for i in range(deg))
    Xg = c0 + (xs - c0) / (1 + hh)                     # 바닥(종이 면을 내려다본) 가로 위치
    z = F * hh                                          # 높이(px)
    dX = np.diff(Xg)
    dz = np.diff(z)
    seg = np.sqrt(dX ** 2 + dz ** 2) * np.sign(dX)
    Uarc = np.concatenate([[0.0], np.cumsum(seg)])      # 휜 면을 따라 잰 길이
    # 가운데(c0)는 제자리에 두고, 쪽의 0~n_out 이 펴진 뒤 어디로 가는지
    Uc = float(np.interp(c0, xs, Uarc))
    Uarc = Uarc - Uc + c0
    lo, hi = float(np.interp(0, xs, Uarc)), float(np.interp(n_out, xs, Uarc))
    return xs, Uarc, hh, lo, hi


def curl_flatten(page, max_frac=0.10):
    """글자 줄(과 세로 선)의 휜 모양으로 종이의 높낮이를 구해 편다. 돌려주는 값: (그림, 가장 크게 옮긴 거리 px).
    휘어짐이 작거나(2px 미만) 맞춘 모델이 줄을 별로 곧게 하지 못하면(오차가 30% 넘게 안 줄면) 그대로 둔다."""
    htr, vtr = _ink_segments(page, tracks=True)
    h, w = page.shape[:2]
    s, cx, cy = float(max(h, w)), w / 2.0, h / 2.0
    F = 1.1 * math.hypot(w, h)  # 초점거리 어림(px). 호의 길이 보정에만 쓰여 조금 틀려도 영향이 작다
    fx = _curl_fit(htr, cx, cy, s)
    fy = _curl_fit([t[:, ::-1] for t in vtr], cy, cx, s) if len(vtr) >= 4 else None
    # 받아들임: 줄이 눈에 띄게 곧아질 때(오차가 0.7px 넘게, 15% 넘게 줄어듦). 글자 줄 자체의 들쭉날쭉(바닥 오차)이 있어
    # 비율만으로는 작은 휨(종이 끝만 말림)을 놓친다
    def good(f):
        return f is not None and f[3] - f[2] > 0.7 and f[2] < 0.85 * f[3]
    use_x, use_y = good(fx), good(fy)
    if fx is not None:
        log(f"    (입체 펴기 가로 모델: 오차 {fx[3]:.2f}→{fx[2]:.2f}px)")
    if not use_x and not use_y:
        return page, 0.0
    # 가로 방향(가로 줄이 휨): 출력 (X, Y) → 입력 x = Xinv(X), y = cy + (Y − cy)(1 + h(x))
    if use_x:
        xs, Ua, hh, lo, hi = _curl_maps(fx[0], w, h, cx, cx, s, F)
        Wn = int(round(hi - lo))
    else:
        Wn = w
    if use_y:
        ys_, Va, gg, lo_y, hi_y = _curl_maps(fy[0], h, w, cy, cy, s, F)
        Hn = int(round(hi_y - lo_y))
    else:
        Hn = h
    if Wn < 0.5 * w or Wn > 1.5 * w or Hn < 0.5 * h or Hn > 1.5 * h:
        return page, 0.0
    st = 8
    gxo = np.arange(0, Wn + st, st, dtype=np.float64)
    gyo = np.arange(0, Hn + st, st, dtype=np.float64)
    if use_x:
        xin = np.interp(gxo + lo, Ua, xs)               # 펴진 가로 → 찍힌 가로
        hx = np.interp(xin, xs, hh)
    else:
        xin, hx = gxo.copy(), np.zeros_like(gxo)
    if use_y:
        yin = np.interp(gyo + lo_y, Va, ys_)
        gy_ = np.interp(yin, ys_, gg)
    else:
        yin, gy_ = gyo.copy(), np.zeros_like(gyo)
    # 펴진 세로 위치는 v. 찍힌 y = cy + (v − cy)(1 + h(x)), 찍힌 x = cx + (u − cx)(1 + g(y))
    Yv = (yin[:, None] if use_y else gyo[:, None] + (cy - (Hn / 2.0)) * 0)  # 세로가 펴진 경우 yin이 이미 찍힌 세로
    MX = np.repeat(xin[None, :], len(gyo), 0)
    MY = np.repeat(Yv, len(gxo), 1).astype(np.float64)
    if use_x:
        MY = cy + (MY - cy) * (1 + hx[None, :])
    if use_y:
        MX = cx + (MX - cx) * (1 + gy_[:, None])
    # 옮김 크기(같은 자리 기준)
    base_x = np.repeat(gxo[None, :] * w / max(1, Wn), len(gyo), 0)
    base_y = np.repeat(gyo[:, None] * h / max(1, Hn), len(gxo), 1)
    move = float(np.max(np.hypot(MX - base_x, MY - base_y)))
    if move < 2.0 or move > max_frac * s:
        return page, 0.0 if move > max_frac * s else move
    X, Yg = np.meshgrid(np.arange(Wn, dtype=np.float32) / st, np.arange(Hn, dtype=np.float32) / st)
    mx = cv2.remap(MX.astype(np.float32), X, Yg, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    my = cv2.remap(MY.astype(np.float32), X, Yg, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    out = cv2.remap(page, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    log(f"    입체 펴기: 줄 휨 오차 " + (f"가로 {fx[3]:.1f}→{fx[2]:.1f}px " if use_x else "") +
        (f"세로 {fy[3]:.1f}→{fy[2]:.1f}px " if use_y else "") + f"(최대 {move:.0f}px 옮김, {w}x{h}→{Wn}x{Hn})")
    return out, move


def _runs(on, maxgap):
    """참인 구간들 [(시작, 끝)] — maxgap 이하의 틈은 이어 본다."""
    idx = np.flatnonzero(on)
    if len(idx) == 0:
        return []
    br = np.flatnonzero(np.diff(idx) > maxgap + 1)
    starts = np.r_[idx[0], idx[br + 1]]
    ends = np.r_[idx[br], idx[-1]] + 1
    return list(zip(starts.tolist(), ends.tolist()))


def extract_rules(flat, u):
    """곧은 가로·세로 선(상자 테두리, 표 괘선, 밑줄, 단 나눔 선, 모눈)을 먼저 찾아 도형으로 만들고 그림에서 지운다.
    - 옅은 선은 사진에서 흐려져 종이색과 섞이므로 색 면 분할로는 점선 조각·작은 점이 되어 버린다.
    - 진한 선도 같은 방법으로 찾는다: 같은 상자의 변이 진하기에 따라 서로 다른 길로 가면 상자가 조각나기 때문.
    - 네 변의 끝이 서로 만나면 <rect> 하나로 합친다. 짧은 변(점수 칸 등)은 위·아래 선의 끝을 이어 찾아 낸다.
    돌려주는 값: (선·상자 목록, 선을 지운 그림). 상자와 진한 선에는 shape=True(도형 층으로 간다)."""
    H, W = flat.shape[:2]
    gray = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY).astype(np.float32)
    paper_g = float(np.percentile(gray, 90))
    dark = np.clip(paper_g - gray, 0, 255)
    Lmin = int(max(60, 0.045 * W))
    maxw = max(3.0, 5.5 * u)
    tol = max(4.0, 4 * u)
    found = []  # dict(h=가로인가, c=중심 좌표, a, b=시작·끝, tw, sw, g, col)

    def along(horiz, ci, a0, b0):
        """선 중심(정수 ci) ±2 픽셀 중 가장 어두운 값을 선 방향으로 — 1픽셀 남짓 기운 선도 끊기지 않게."""
        if horiz:
            return gray[max(0, ci - 2):min(H, ci + 3), a0:b0].min(0)
        return gray[a0:b0, max(0, ci - 2):min(W, ci + 3)].min(1)

    def line_color(horiz, ci, a, b, mn):
        cpx = flat[ci, a:b] if horiz else flat[a:b, ci]
        sel = cpx[mn <= np.percentile(mn, 30)]
        return np.median(sel, axis=0) if len(sel) else np.array([mn.min()] * 3, np.float32)

    for horiz in (True, False):
        # 가는 선만 남기기(두꺼운 면·글자 덩어리 제거) → 선 방향으로 흐리게 해 잡음·끊김을 메움 → 이진화 → 긴 것만
        tk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, int(3 * maxw) | 1) if horiz else (int(3 * maxw) | 1, 1))
        th = cv2.morphologyEx(dark, cv2.MORPH_TOPHAT, tk)
        sm = cv2.blur(th, (15, 1) if horiz else (1, 15))
        bw = (sm > 7).astype(np.uint8)
        bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 1) if horiz else (1, 9)))
        bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (Lmin, 1) if horiz else (1, Lmin)))
        n, lab_, st, _ = cv2.connectedComponentsWithStats(bw, 8)
        for i in range(1, n):
            x, y, w, h, area = st[i]
            length, thick = (w, h) if horiz else (h, w)
            if length < Lmin or thick > 3 * maxw:
                continue
            # 선의 위치·굵기: 선을 가로지르는 평균 단면에서
            pad = int(maxw) + 2
            if horiz:
                y0, y1 = max(0, y - pad), min(H, y + h + pad)
                prof = dark[y0:y1, x:x + w].mean(1)
            else:
                y0, y1 = max(0, x - pad), min(W, x + w + pad)
                prof = dark[y:y + h, y0:y1].mean(0)
            pk = int(prof.argmax())
            peak = float(prof[pk])
            if peak < 6:
                continue
            half = prof > peak / 2
            lo = pk
            while lo > 0 and half[lo - 1]:
                lo -= 1
            hi = pk
            while hi < len(prof) - 1 and half[hi + 1]:
                hi += 1
            tw = hi - lo + 1
            if tw > maxw:
                continue
            band = prof[max(0, lo - 1):hi + 2]
            ctr = y0 + float((np.arange(max(0, lo - 1), max(0, lo - 1) + len(band)) * band).sum() / max(band.sum(), 1e-6)) + 0.5
            ci = int(min(max(ctr, 0), (H if horiz else W) - 1))
            # 선 방향으로 실제 잉크가 이어진 구간만(끝을 정확히, 틈에서 나눔). 흐림 때문에 덩어리가 조금 길어졌을 수 있다
            s0, s1 = (x, x + w) if horiz else (y, y + h)
            a0, b0 = max(0, s0 - 12), min(W if horiz else H, s1 + 12)
            mn = along(horiz, ci, a0, b0)
            g_all = float(np.percentile(mn[s0 - a0:s1 - a0], 20))
            on = (paper_g - mn) > max(6.0, 0.4 * (paper_g - g_all))
            for ra, rb in _runs(on, 3):
                if rb - ra < 0.9 * Lmin or on[ra:rb].mean() < 0.9:
                    continue
                seg_mn = mn[ra:rb]
                g = float(np.percentile(seg_mn, 20))
                col = line_color(horiz, ci, a0 + ra, a0 + rb, seg_mn)
                if float(col.max() - col.min()) > 24:  # 색 있는 선(빨간 밑줄, 초록 상자 테두리)은 기존 방식으로
                    continue
                sw = float(np.clip(float(band.sum()) / max(paper_g - g, 1.0), 0.8, max(1.0, tw)))
                found.append(dict(h=horiz, c=ctr, a=float(a0 + ra), b=float(a0 + rb), tw=tw, sw=sw, g=g, col=col))

    hs = [f for f in found if f["h"]]
    vs = [f for f in found if not f["h"]]

    def ov(a1, b1, a2, b2):
        return max(0.0, min(b1, b2) - max(a1, a2))

    def cover(m_, thr):
        """가장 길게 이어진 잉크 구간(3px 이하 틈은 이어 봄)이 차지하는 비율."""
        rs = _runs((paper_g - m_) > thr, 3)
        if not rs:
            return 0.0
        return max(rb - ra for ra, rb in rs) / max(1, len(m_))

    ext = 3 * tol  # 모서리 잉크가 조금 빠져 선 끝이 안쪽에서 끝나도 같은 모서리로 본다

    # 짧은 변 채우기: 끝이 맞는 두 평행선 사이에 수직으로 잉크가 이어져 있으면 그 변을 더한다(점수 칸처럼 Lmin보다 짧은 변)
    def complete(par, perp, horiz_par):
        add = []
        par = sorted(par, key=lambda f: f["c"])
        for i, t in enumerate(par):
            for bt in par[i + 1:]:
                gap = bt["c"] - t["c"]
                if gap < 8 * u:
                    continue
                if gap > 0.6 * (H if horiz_par else W):
                    break
                for end in ("a", "b"):
                    if abs(t[end] - bt[end]) > ext:
                        continue
                    q0, q1 = min(t[end], bt[end]) - tol, max(t[end], bt[end]) + tol
                    if any(q0 - tol <= p["c"] <= q1 + tol and ov(p["a"], p["b"], t["c"], bt["c"]) >= 0.85 * gap
                           for p in perp + add):
                        continue
                    lo_, hi_ = int(t["c"] + 1), int(bt["c"])
                    thr = max(6.0, 0.4 * (paper_g - max(t["g"], bt["g"])))
                    best = None
                    for q in range(int(q0), int(q1) + 1):
                        if not (1 <= q < (W if horiz_par else H) - 1):
                            continue
                        m_ = along(not horiz_par, q, lo_, hi_)
                        fr = cover(m_, thr) if len(m_) else 0.0
                        if best is None or fr > best[0]:
                            best = (fr, q, m_)
                    if best and best[0] >= 0.9:
                        col = line_color(not horiz_par, best[1], lo_, hi_, best[2])
                        if float(col.max() - col.min()) > 24:
                            continue
                        add.append(dict(h=not horiz_par, c=best[1] + 0.5, a=t["c"], b=bt["c"], tw=t["tw"],
                                        sw=(t["sw"] + bt["sw"]) / 2, g=float(np.percentile(best[2], 20)), col=col))
        return add

    vs += complete(hs, vs, True)
    hs += complete(vs, hs, False)

    # 상자 만들기: 위·아래 선과, 그 양 끝 가까이에서 위부터 아래까지 이어진 세로 선 둘이 있으면 <rect>
    rects, used, sides = [], set(), []
    hs_sorted = sorted(range(len(hs)), key=lambda k: hs[k]["c"])
    for ii, ti in enumerate(hs_sorted):
        t = hs[ti]
        for bi in hs_sorted[ii + 1:]:
            bt = hs[bi]
            gap = bt["c"] - t["c"]
            if gap < 8 * u:
                continue
            if gap > 0.6 * H:
                break
            if ov(t["a"], t["b"], bt["a"], bt["b"]) < 0.85 * max(t["b"] - t["a"], bt["b"] - bt["a"]):
                continue

            def side(ends):
                cs = [k for k, v in enumerate(vs) if min(abs(v["c"] - e) for e in ends) <= ext
                      and ov(v["a"], v["b"], t["c"], bt["c"]) >= 0.85 * gap]
                return min(cs, key=lambda k: min(abs(vs[k]["c"] - e) for e in ends)) if cs else None
            li, ri = side((t["a"], bt["a"])), side((t["b"], bt["b"]))
            if li is None or ri is None or li == ri:
                continue
            l_, r_ = vs[li], vs[ri]
            wd = r_["c"] - l_["c"]
            if wd < 8 * u or ov(t["a"], t["b"], l_["c"], r_["c"]) < 0.85 * wd or ov(bt["a"], bt["b"], l_["c"], r_["c"]) < 0.85 * wd:
                continue
            four = (t, bt, l_, r_)
            sw = float(np.mean([f["sw"] for f in four]))
            col = np.mean([f["col"] for f in four], axis=0)
            rects.append(dict(type="rect", x=l_["c"], y=t["c"], w=wd, h=gap, rx=0.0,
                              sw=round(sw, 2), bgr=np.clip(col, 0, 255).astype(np.uint8), stroke=1, rule=True,
                              shape=True))
            # 지울 곳: 상자 네 변 전체(모서리에 빠진 잉크 조각까지)
            sides += [dict(t, a=l_["c"], b=r_["c"]), dict(bt, a=l_["c"], b=r_["c"]),
                      dict(l_, a=t["c"], b=bt["c"]), dict(r_, a=t["c"], b=bt["c"])]
            box = (l_["c"] - ext, t["c"] - ext, r_["c"] + ext, bt["c"] + ext)
            for kind, k_, f in (("h", ti, t), ("h", bi, bt), ("v", li, l_), ("v", ri, r_)):
                # 상자 밖으로 이어지는 선(표의 괘선, 단 나눔 선)은 선으로도 남긴다
                if f["h"] and f["a"] >= box[0] and f["b"] <= box[2] or not f["h"] and f["a"] >= box[1] and f["b"] <= box[3]:
                    used.add((kind, k_))
            break  # 위 선 하나에 가장 가까운 아래 선 하나만(표의 칸은 칸마다 상자)

    out, kill = [], np.zeros((H, W), np.uint8)

    def erase(f):
        c, a, b = f["c"], max(0, int(f["a"]) - 2), int(f["b"]) + 3
        lo_, hi_ = int(c - f["tw"] / 2 - 1.5), int(c + f["tw"] / 2 + 2.5)
        if f["h"]:
            reg = gray[max(0, lo_):hi_, a:b]
            kill[max(0, lo_):hi_, a:b] |= (reg > f["g"] - 30).astype(np.uint8)
        else:
            reg = gray[a:b, max(0, lo_):hi_]
            kill[a:b, max(0, lo_):hi_] |= (reg > f["g"] - 30).astype(np.uint8)

    for f in sides:
        erase(f)
    for kind, arr in (("h", hs), ("v", vs)):
        for k_, f in enumerate(arr):
            c, a, b = f["c"], f["a"], f["b"]
            if (c < 4 or c > (H if f["h"] else W) - 4):  # 용지 가장자리
                continue
            erase(f)
            if (kind, k_) in used:
                continue
            seg = dict(type="line", x1=a, y1=c, x2=b, y2=c) if f["h"] else dict(type="line", x1=c, y1=a, x2=c, y2=b)
            seg.update(sw=round(f["sw"], 2), bgr=np.clip(f["col"], 0, 255).astype(np.uint8), stroke=True, rule=True,
                       shape=f["g"] < 95)
            out.append(seg)
    out = rects + out
    if not out:
        return [], flat
    cleaned = flat.copy()
    paper = np.percentile(flat.reshape(-1, 3), 90, axis=0).astype(np.uint8)
    cleaned[kill > 0] = paper
    return out, cleaned


def flatten_illumination(img):
    """그림자·색온도 제거. 타일별 '종이 밝기'를 구해 부드러운 면으로 만들고 나눈다.
    색이 있는 타일(연노랑 상자 등)과 너무 어두운 타일은 종이가 아니라고 보고 건너뛰므로 색 면은 보존된다."""
    h, w = img.shape[:2]
    t = max(12, int(round(w / 80)))
    gh, gw = h // t, w // t
    small = cv2.resize(img[:gh * t, :gw * t], (gw * 6, gh * 6), interpolation=cv2.INTER_AREA)
    tiles = np.percentile(small.reshape(gh, 6, gw, 6, 3).astype(np.float32), 85, axis=(1, 3))
    lum = tiles.mean(2)
    yy, xx = np.mgrid[0:gh, 0:gw].astype(np.float32)
    x, y = xx.ravel() / gw * 2 - 1, yy.ravel() / gh * 2 - 1
    A = np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], 1)
    v, wgt = lum.ravel(), np.ones(gh * gw, np.float32)
    for _ in range(8):  # 위쪽 포락선(=종이)을 향해 가는 강건 적합
        coef, *_ = np.linalg.lstsq(A * wgt[:, None], v * wgt, rcond=None)
        r = v - A @ coef
        s = 1.4826 * np.median(np.abs(r[wgt > 0.5])) + 0.5
        wgt = (r > -2.5 * s).astype(np.float32)
    S0 = (A @ coef).reshape(gh, gw)
    chroma = tiles / np.maximum(lum, 1)[..., None]
    pch = np.median(chroma.reshape(-1, 3)[wgt > 0.5], axis=0)
    dev = np.abs(chroma - pch).max(2)
    paper = ((lum > 0.6 * S0) & (dev < 0.05)).astype(np.float32)
    num = cv2.GaussianBlur(tiles * paper[..., None], (0, 0), 2.5)
    den = cv2.GaussianBlur(paper, (0, 0), 2.5)
    a = np.clip(den / 0.2, 0, 1)[..., None]
    bg = num / np.maximum(den, 1e-3)[..., None] * a + (S0[..., None] * pch) * (1 - a)
    bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_CUBIC)
    out = img.astype(np.float32) / np.maximum(bg, 1) * 255 * 1.03
    return np.clip(out, 0, 255).astype(np.uint8)


# ─────────────────────────────────────────────────────────────────────────────
# 2. 색 면 분할
# ─────────────────────────────────────────────────────────────────────────────
def to_lab(bgr):
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab[..., 0] *= 100.0 / 255.0
    lab[..., 1:] -= 128.0
    return lab


def lab_to_bgr(c):
    px = np.array([[[c[0] * 255 / 100, c[1] + 128, c[2] + 128]]], np.float32)
    return cv2.cvtColor(np.clip(px, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)[0, 0]


def to_hex(bgr):
    return "#%02x%02x%02x" % (int(bgr[2]), int(bgr[1]), int(bgr[0]))


WHITE = np.array([100.0, 0.0, 0.0], np.float32)


def _find_palette(px, min_count, r_in=6.0, r_out=13.0, sharp=0.5, kmax=24):
    """평탄 픽셀들의 Lab 분포에서 '뾰족한' 봉우리만 팔레트로 뽑는다.
    단색 면은 좁게 뭉치고, 사진·그라디언트는 넓게 퍼지므로 후자는 걸러진다."""
    if len(px) == 0:
        return []
    BIN = 4.0
    dims = (27, 66, 66)
    q = np.floor((px + np.float32([0, 128, 128])) / BIN).astype(np.int64)
    q = np.clip(q, 0, np.array(dims) - 1)
    idx = np.ravel_multi_index(q.T, dims)
    rem = np.ones(len(px), bool)
    pal = []
    for _ in range(80):
        hist = np.bincount(idx[rem], minlength=int(np.prod(dims))).astype(np.float32).reshape(dims)
        for ax in range(3):  # [1,2,1] 평활
            hist = (2 * hist + np.roll(hist, 1, ax) + np.roll(hist, -1, ax)) / 4
        if hist.max() * 3 < min_count:
            break
        c = (np.array(np.unravel_index(hist.argmax(), dims), np.float32) + 0.5) * BIN - np.float32([0, 128, 128])
        for _ in range(3):
            d = np.linalg.norm(px - c, axis=1)
            m = rem & (d < r_in)
            if m.sum() == 0:
                break
            c = px[m].mean(0)
        d = np.linalg.norm(px - c, axis=1)
        n_in, n_out = int((rem & (d < r_in)).sum()), int((rem & (d < r_out)).sum())
        if n_in >= min_count and n_in / max(1, n_out) >= sharp and len(pal) < kmax:
            pal.append(c)
        rem &= d >= r_out
        if rem.sum() < min_count:
            break
    return pal


def segment(flat, u):
    """페이지를 라벨 맵으로 분할. 0=종이, k≥1=팔레트 색. 사진 같은 영역은 별도 마스크로 떼어 낸다.

    두꺼운 면과 가는 획을 따로 다룬다. 면은 안쪽의 균일한 픽셀(씨앗)에서 색을 얻고,
    획은 흐림 때문에 제 색이 안 나오므로 요소마다 '가장 진한 쪽'을 잉크색으로 본다.
    경계의 혼합색 픽셀은 마지막에 양쪽 색 중 가까운 쪽(=50% 경계)으로 보낸다.
    """
    den = cv2.medianBlur(flat, 3)
    lab = to_lab(den)
    dW = np.linalg.norm(lab - WHITE, axis=2)
    fg = dW > 9
    b = max(4, int(round(10 * u)))
    fg[:b] = fg[-b:] = False
    fg[:, :b] = fg[:, -b:] = False
    H, W = fg.shape
    k5 = np.ones((5, 5), np.uint8)
    ke = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    min_count = max(60, int(120 * u * u))

    # (a) 두꺼운 면의 안쪽(씨앗): 5x5 이웃이 균일한 픽셀
    rng = (cv2.dilate(den, k5).astype(np.int16) - cv2.erode(den, k5)).max(2)
    seeds = fg & (rng < 30)

    def palette_of(mask):
        spx = lab[mask]
        sub = spx[:: max(1, len(spx) // 400000)]
        pal = _find_palette(sub, max(20, int(min_count * len(sub) / max(1, len(spx)))))
        lbl = np.zeros((H, W), np.int32)
        unexp = np.zeros((H, W), bool)
        ys, xs = np.nonzero(mask)
        if len(ys) and pal:
            D = np.stack([np.linalg.norm(spx - c, axis=1) for c in pal], 1)
            ok = D.min(1) < 16
            lbl[ys[ok], xs[ok]] = D.argmin(1)[ok] + 1
            unexp[ys[~ok], xs[~ok]] = True
        elif len(ys):
            unexp[ys, xs] = True
        return pal, lbl, unexp

    # (b) 사진 영역: 평탄한데 어느 '뾰족한' 색으로도 설명되지 않는 픽셀이 넓게 뭉친 곳
    _, _, unexplained = palette_of(seeds)
    photo = np.zeros((H, W), np.uint8)
    n, cc, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(unexplained.astype(np.uint8), cv2.MORPH_CLOSE, ke), 8)
    for i in range(1, n):
        if st[i][4] >= (40 * u) ** 2:
            photo[cc == i] = 1
    photos = []
    if photo.any():  # 사진이 꽤(15%↑) 섞인 덩어리는 통째로 사진으로 본다. 단색 그림은 거의 100% 팔레트로 설명되므로
        # 이만큼 설명이 안 되면 사진·그라디언트다(사진 안의 밋밋한 부분이 색 면으로 잘못 떨어져 나가는 것을 막는다)
        n, cc, st, _ = cv2.connectedComponentsWithStats((fg | (photo > 0)).astype(np.uint8), 8)
        for i in np.unique(cc[photo > 0]):
            x, y, w, h, area = st[i]
            m = cc[y:y + h, x:x + w] == i
            if i == 0 or (photo[y:y + h, x:x + w][m] > 0).mean() < 0.15:
                m = m & (photo[y:y + h, x:x + w] > 0)
            photo[y:y + h, x:x + w][m] = 1
        cn, _ = cv2.findContours(photo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(photo, cn, -1, 1, cv2.FILLED)
        photo = cv2.dilate(photo, np.ones((3, 3), np.uint8))
        photos = [cv2.boundingRect(c) for c in cn if cv2.contourArea(c) >= (40 * u) ** 2]
        photos = [(max(0, x - 1), max(0, y - 1), min(W, x + w + 1) - max(0, x - 1), min(H, y + h + 1) - max(0, y - 1))
                  for x, y, w, h in photos]
    pm = photo.astype(bool)
    fg &= ~pm

    # (a') 사진을 뺀 나머지로 팔레트를 다시 뽑는다(사진 속 색이 팔레트를 오염시키지 않게)
    pal, labels, unexplained = palette_of(seeds & ~pm)
    n_thick = len(pal)  # 여기까지는 두꺼운 면에서 얻은 색, 이후 추가분은 가는 획에서 추정한 색
    local = np.zeros((H, W, 3), np.float32)  # 라벨이 붙은 픽셀의 '그 자리 색'
    if pal:
        sm = labels > 0
        local[sm] = np.array(pal, np.float32)[labels[sm] - 1]

    def neighbors(ry, rx, r=7):
        """(ry, rx) 픽셀마다 r x r 안에 있는 라벨 k와 그 라벨의 그 자리 평균색을 차례로 내준다."""
        for k in range(1, len(pal) + 1):
            mk = (labels == k).astype(np.float32)
            if not mk.any():
                continue
            cnt = cv2.boxFilter(mk, -1, (r, r), normalize=False)[ry, rx]
            idx = np.nonzero(cnt > 0.5)[0]
            if len(idx):
                col = cv2.boxFilter(local * mk[..., None], -1, (r, r), normalize=False)[ry[idx], rx[idx]]
                yield k, idx, col / cnt[idx, None]

    # (c) 면 가장자리의 번짐: '이웃 면의 색과 종이색을 섞은 색'으로 설명되는 픽셀은 섞인 비율 50%를 기준으로 면/종이에 붙인다.
    #     그렇게 설명되지 않는 픽셀(노란 면 옆의 검은 외곽선 등)만 다음 단계의 '획' 후보로 남는다.
    fringe = np.zeros((H, W), bool)
    it = 0
    while pal and it < 4:  # 7x7로 세 번까지, 마지막 한 번은 넓게(굵은 흰 글자 속 좁은 틈처럼 면에서 조금 떨어진 번짐까지)
        r = 7 if it < 3 else 17
        ry, rx = np.nonzero(fg & (labels == 0) & ~unexplained & ~fringe)
        if not len(ry):
            break
        px = lab[ry, rx] - WHITE
        best_r = np.full(len(ry), 12.0, np.float32)
        best_k, best_t = np.zeros(len(ry), np.int32), np.zeros(len(ry), np.float32)
        for k, idx, col in neighbors(ry, rx, r):
            v = col - WHITE
            t = (px[idx] * v).sum(1) / np.maximum((v * v).sum(1), 1e-6)
            resid = np.linalg.norm(px[idx] - np.clip(t, 0, 1)[:, None] * v, axis=1)
            upd = resid < best_r[idx]
            best_r[idx[upd]], best_k[idx[upd]], best_t[idx[upd]] = resid[upd], k, t[upd]
        on, off = (best_k > 0) & (best_t >= 0.5), (best_k > 0) & (best_t < 0.5)
        changed = bool(on.any() or off.any())
        if changed:
            labels[ry[on], rx[on]] = best_k[on]
            local[ry[on], rx[on]] = np.array(pal, np.float32)[best_k[on] - 1]
            fringe[ry[off], rx[off]] = True
        it = it + 1 if changed else (4 if r == 17 else 3)  # 더 바뀔 게 없으면 바로 넓은 반경으로
    fg &= ~fringe

    # (d) 가는 구조(글자 획·선): 요소마다 '바탕에서 가장 먼 색'을 잉크색으로 본다.
    #     바탕은 요소를 둘러싼 것 — 보통은 종이지만, 색 면 위에 놓인 글자(남색 띠 위의 노란 글자)는 그 면이 바탕이다
    thin = fg & (labels == 0) & ~unexplained
    n, cc, st, _ = cv2.connectedComponentsWithStats(thin.astype(np.uint8), 8)
    comp_ink, comp_w = np.zeros((n, 3), np.float32), np.zeros(n, np.float32)
    comp_bg, comp_kb = np.tile(WHITE, (n, 1)), np.zeros(n, np.int32)
    pal_arr = np.array(pal, np.float32).reshape(-1, 3)
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area < 4:
            continue
        X0, Y0, X1, Y1 = max(0, x - 2), max(0, y - 2), min(W, x + w + 2), min(H, y + h + 2)
        m = (cc[Y0:Y1, X0:X1] == i).astype(np.uint8)
        ring = labels[Y0:Y1, X0:X1][cv2.dilate(m, k5) > m]
        if len(ring) and len(pal_arr):
            kb = int(np.bincount(ring, minlength=len(pal_arr) + 1).argmax())
            if kb > 0 and (ring == kb).mean() > 0.6:
                comp_bg[i], comp_kb[i] = pal_arr[kb - 1], kb
        px = lab[Y0:Y1, X0:X1][m > 0]
        d = np.linalg.norm(px - comp_bg[i], axis=1)
        comp_ink[i] = np.median(px[d >= np.percentile(d, 70)], axis=0)
        comp_w[i] = area

    def cdist(a, c, bg, wa=0.6):
        """색 차이. 단, '잉크 c가 바탕 bg 쪽으로 섞이는 방향'의 차이는 wa배로 덜 센다(가는 획은 흐려져 그 방향으로 끌려간다).
        흰 종이 위의 검은 글자라면 그 방향이 곧 밝기 축이다."""
        v = c - bg
        uhat = v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6)
        d = a - c
        along = (d * uhat).sum(-1, keepdims=True)
        return np.sqrt((wa * along[..., 0]) ** 2 + ((d - along * uhat) ** 2).sum(-1))

    comp_label = np.zeros(n, np.int32)
    todo = comp_w > 0
    far = np.linalg.norm(comp_ink - comp_bg, axis=1)  # 바탕에서 얼마나 먼가(=얼마나 진한가)

    noise = todo & (comp_kb > 0) & (far < 25)  # 색 면 안의, 면과 거의 같은 색 조각 = 압축 잡음·얼룩 → 면의 일부
    comp_label[noise] = comp_kb[noise]
    todo &= ~noise
    if pal:
        # 같은 잉크라면 팔레트 색이 관측색보다 바탕에서 더(적어도 비슷하게) 멀어야 한다. 이 조건이 없으면
        # 회색 글자가 근처의 더 옅은 분홍 면과 같은 색으로 묶인다. 후보가 여럿이면 '섞이는 방향에서 벗어난 정도'가
        # 작은 쪽을 고른다(흐려진 검은 글자는 무채색 그대로다 → 남색 면이 아니라 검정)
        P = np.array(pal, np.float32)
        ok = np.stack([(np.linalg.norm(c - comp_bg, axis=1) >= far - 6) & (cdist(comp_ink, c, comp_bg) < 24) for c in P], 1)
        rank = np.where(ok, np.stack([cdist(comp_ink, c, comp_bg, 0.25) for c in P], 1), 1e9)
        hit = todo & ok.any(1)
        comp_label[hit] = rank.argmin(1)[hit] + 1
        todo &= ~hit
    while todo.any():
        i = int(np.argmax(np.where(todo, comp_w, 0)))
        if comp_w[todo].sum() < 0.5 * min_count and pal:
            D = np.stack([cdist(comp_ink, c, comp_bg) for c in np.array(pal, np.float32)], 1)
            comp_label[todo] = D.argmin(1)[todo] + 1
            break
        near = todo & (cdist(comp_ink, comp_ink[i], comp_bg) < 24)
        # 흐려진 가는 획보다 실제 잉크가 더 진하다: 군집에서 진한(바탕에서 먼) 쪽 대표값
        dark = near & (far >= (far[near] * comp_w[near]).sum() / comp_w[near].sum())
        c = (comp_ink[dark] * comp_w[dark, None]).sum(0) / comp_w[dark].sum()
        pal.append(c)
        comp_label[near] = len(pal)
        todo &= ~near
    ty, tx = np.nonzero(thin)
    ci = cc[ty, tx]
    ink, px = comp_ink[ci], lab[ty, tx]
    core = (comp_label[ci] > 0) & (np.linalg.norm(px - ink, axis=1) < 0.6 * np.linalg.norm(px - comp_bg[ci], axis=1))
    labels[ty[core], tx[core]] = comp_label[ci][core]  # 확실한 잉크(약 60% 이상)만 먼저, 나머지는 (e)에서
    local[ty[core], tx[core]] = ink[core]

    # (e) 남은 혼합색 픽셀: 7x7 안에 있는 라벨들의 '그 자리 색'과 종이 중 가장 가까운 쪽으로(=50% 경계).
    #     몇 번 반복해 좁은 틈(별 꼭지 안쪽 등)까지 이웃 색이 번져 들어가게 한다
    for _ in range(3 if pal else 0):
        ry, rx = np.nonzero(fg & (labels == 0))
        if not len(ry):
            break
        px = lab[ry, rx]
        best_d = np.linalg.norm(px - WHITE, axis=1)
        best = np.zeros(len(ry), np.int32)
        for k, idx, col in neighbors(ry, rx):
            d = np.linalg.norm(px[idx] - col, axis=1)
            upd = d < best_d[idx]
            best[idx[upd]], best_d[idx[upd]] = k, d[upd]
        got = best > 0
        if not got.any():
            break
        labels[ry[got], rx[got]] = best[got]
        local[ry[got], rx[got]] = np.array(pal, np.float32)[best[got] - 1]
    # 최종 색이 같은 항목(예: 두꺼운 검정과, 가는 획에서 추정한 '거의 검정')은 한 라벨로 합친다
    palette = np.array(pal, np.float32).reshape(-1, 3)
    bgr = [snap_color(c, i >= n_thick) for i, c in enumerate(palette)]
    remap, keep = np.zeros(len(pal) + 1, np.int32), []
    for i, c in enumerate(bgr):
        j = next((jj for jj, kk in enumerate(keep) if np.abs(bgr[kk].astype(int) - c.astype(int)).max() <= 6), None)
        if j is None:
            keep.append(i)
            j = len(keep) - 1
        remap[i + 1] = j + 1
    labels = remap[labels]
    thick = np.array([k < n_thick for k in keep], bool)
    return labels, palette[keep], [bgr[k] for k in keep], thick, photos, photo, lab


def estimate_blur(lab, labels, palette):
    """스캔의 흐림 정도(가우시안 σ, px)를 두꺼운 색 면의 가장자리에서 잰다.
    흐려진 계단 경계의 최대 기울기는 (색 차이)/(σ·√2π) 이므로 기울기를 재면 σ가 나온다. 잴 곳이 없으면 None."""
    dW = np.linalg.norm(lab - WHITE, axis=2)
    gx, gy = cv2.Sobel(dW, cv2.CV_32F, 1, 0, ksize=1) / 2, cv2.Sobel(dW, cv2.CV_32F, 0, 1, ksize=1) / 2
    g = cv2.dilate(np.hypot(gx, gy), np.ones((3, 3), np.uint8))
    k7, k3, est = np.ones((7, 7), np.uint8), np.ones((3, 3), np.uint8), []
    for k, c in enumerate(palette, 1):
        delta = float(np.linalg.norm(c - WHITE))
        if delta < 40:
            continue
        R = (labels == k).astype(np.uint8)
        T = cv2.dilate(cv2.erode(R, k7), k7) & R  # 폭 7px 이상인 부분만
        edge = (T > 0) & (cv2.dilate((labels == 0).astype(np.uint8), k3) > 0)  # 종이와 맞닿은 경계
        edge &= cv2.dilate(((labels != 0) & (labels != k)).astype(np.uint8), k7) == 0  # 다른 색이 근처에 없는 곳
        v = g[edge]
        if len(v) >= 200:
            est.append((len(v), delta / (np.median(v) * 2.5066)))
    if not est:
        return None
    w = np.array([e[0] for e in est], np.float64)
    return float(np.clip((np.array([e[1] for e in est]) * w).sum() / w.sum(), 0.3, 3.0))


def mark_reversed(labels, n_pal, u):
    """색 면 안에 갇힌 종이색 조각을 별도 라벨(n_pal+1, '흰 잉크')로 바꾼다 → 어두운 바탕의 흰 글자·무늬를 요소로 다룰 수 있다.
    조각을 둘러싼 색 덩어리가 조각보다 훨씬 넓고 두꺼운 '면'일 때만 해당한다(넓은 면 위의 흰 글자).
    테두리만 있는 상자의 안쪽이나 글자 속 빈 곳('ㅇ'의 속)은 둘러싼 것이 가는 획이므로 그대로 종이다."""
    H, W = labels.shape
    n, cc, st, _ = cv2.connectedComponentsWithStats((labels == 0).astype(np.uint8), 4)
    k3, hit, planes = np.ones((3, 3), np.uint8), False, {}
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area < 6 * u * u or h > 0.09 * H or w > 0.3 * W or x < 2 or y < 2 or x + w > W - 2 or y + h > H - 2:
            continue
        X0, Y0, X1, Y1 = x - 2, y - 2, x + w + 2, y + h + 2
        reg = labels[Y0:Y1, X0:X1]
        isl = (cc[Y0:Y1, X0:X1] == i).astype(np.uint8)
        rm = cv2.dilate(isl, k3) > isl
        ring = reg[rm]
        k = int(np.bincount(ring, minlength=n_pal + 2)[:n_pal + 1].argmax())
        if k == 0 or (ring == k).mean() < 0.8:
            continue
        if k not in planes:
            planes[k] = (*cv2.connectedComponentsWithStats((labels == k).astype(np.uint8), 8)[1:3], {})
        pcc, pst, thick = planes[k]
        j = int(np.bincount(pcc[Y0:Y1, X0:X1][rm & (reg == k)]).argmax())
        if pst[j][4] < max(6 * area, (40 * u) ** 2):
            continue
        if j not in thick:  # 둘러싼 덩어리가 '면'인가(획이 아니라): 안쪽으로 12u 이상 들어갈 수 있어야 한다
            jx, jy, jw, jh = pst[j][:4]
            pm_ = cv2.copyMakeBorder((pcc[jy:jy + jh, jx:jx + jw] == j).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT)
            thick[j] = float(cv2.distanceTransform(pm_, cv2.DIST_L2, 3).max()) >= 12 * u
        if not thick[j]:
            continue
        reg[isl > 0] = n_pal + 1
        hit = True
    return hit


def snap_color(c, thin=False):
    """거의 검정이면 순수 검정으로. 가는 획은 흐려져 바탕색이 섞이므로 기준을 넓게 잡는다."""
    if c[0] < (34 if thin else 30) and math.hypot(c[1], c[2]) < (24 if thin else 12):
        return np.array([0, 0, 0], np.uint8)
    return lab_to_bgr(c)


def label_components(labels, n_labels, min_area):
    """라벨별 연결 요소. 전역 id 맵과 (label, x, y, w, h, area) 표를 돌려준다."""
    cmap = np.zeros(labels.shape, np.int32)
    rows = [(0, 0, 0, 0, 0, 0)]
    for k in range(1, n_labels + 1):
        n, cc, st, _ = cv2.connectedComponentsWithStats((labels == k).astype(np.uint8), 8)
        base = len(rows) - 1
        keep = st[:, 4] >= min_area
        keep[0] = False
        remap = np.zeros(n, np.int32)
        ids = np.nonzero(keep)[0]
        remap[ids] = base + 1 + np.arange(len(ids))
        m = cc > 0
        cmap[m] = remap[cc[m]]
        for i in ids:
            rows.append((k, *st[i][:5]))
    return cmap, np.array(rows, np.int64)


# ─────────────────────────────────────────────────────────────────────────────
# 3. 글꼴 목록
# ─────────────────────────────────────────────────────────────────────────────
class Face:
    def __init__(self, d):
        self.__dict__.update(d)
        self._cache, self._cmap, self._adv, self._gs = {}, None, {}, None

    def __getstate__(self):  # 편집용 저장(pickle): 글꼴 파일에서 다시 열 수 있는 것만
        d = {k: v for k, v in self.__dict__.items() if k not in ("_cache", "_cmap", "_gs")}
        return d

    def __setstate__(self, d):
        self.__dict__.update(d)
        self._cache, self._cmap, self._gs = {}, None, None
        self.__dict__.setdefault("_adv", {})

    def adv(self, ch):
        """글자 하나의 폭(em 단위, 반올림 없는 값). 아주 크게 놓고 재서 픽셀 반올림 오차를 없앤다."""
        a = self._adv.get(ch)
        if a is None:
            a = self._var_adv(ch) if self.var else None
            if a is None:
                a = self.pil(1000.0).getlength(ch) / 1000.0
            self._adv[ch] = a
        return a

    def _var_adv(self, ch):
        """가변 글꼴의 글자 폭은 글꼴 파일의 표에서 직접 계산한다.
        옛 FreeType(안드로이드용 Pillow의 2.9.1)은 일부 가변 글꼴의 폭을 0에 가깝게 돌려줘서 글자가 한자리에 겹친다."""
        if self._gs is None:
            try:
                from fontTools.ttLib import TTFont
                tt = TTFont(self.path, fontNumber=self.index, lazy=True)
                axes = [a.axisTag for a in tt["fvar"].axes]
                self._gs = (tt.getGlyphSet(location=dict(zip(axes, self.var))), tt.getBestCmap(), float(tt["head"].unitsPerEm), tt)
            except Exception:
                self._gs = False
        if not self._gs:
            return None
        try:
            name = self._gs[1].get(ord(ch))
            return float(self._gs[0][name].width) / self._gs[2] if name else None
        except Exception:
            return None

    def supports(self, ch):
        """이 글꼴에 그 글자가 들어 있는가."""
        if self._cmap is None:
            from fontTools.ttLib import TTFont
            try:
                tt = TTFont(self.path, fontNumber=self.index, lazy=True)
                try:
                    self._cmap = set(tt.getBestCmap())
                finally:
                    tt.close()
            except Exception:
                self._cmap = set()
        return ord(ch) in self._cmap

    def pil(self, size=REF):
        key = round(float(size), 2)
        f = self._cache.get(key)
        if f is None:
            lay = getattr(ImageFont, "Layout", None)  # Pillow 9.1 이전에는 상수 이름이 달랐다
            eng = (lay.RAQM if RAQM else lay.BASIC) if lay else (ImageFont.LAYOUT_RAQM if RAQM else ImageFont.LAYOUT_BASIC)
            try:
                f = ImageFont.truetype(self.path, key, index=self.index, layout_engine=eng)
            except TypeError:  # Pillow 10.1 이전에는 글자 크기가 정수여야 했다 → 가장 가까운 정수 크기로 그린다
                f = ImageFont.truetype(self.path, max(1, int(round(key))), index=self.index, layout_engine=eng)
            if self.var:
                try:
                    f.set_variation_by_axes(self.var)
                except Exception:  # 가변 글꼴을 못 다루는 FreeType: 기본 굵기로 그려진다
                    pass
            f.face, f.px = self, key  # px: 조판에 쓰는 크기(소수 포함)
            if len(self._cache) > 9:
                self._cache.pop(next(k for k in self._cache if k not in (float(REF), float(REF_S), 1000.0)))
            self._cache[key] = f
        return f

    @property
    def label(self):
        return f"{self.family} {self.style}".strip()


def default_font_dirs():
    home = os.path.expanduser("~")
    s = platform.system()
    if s == "Windows":
        return [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    if s == "Darwin":
        return ["/System/Library/Fonts", "/Library/Fonts", home + "/Library/Fonts"]
    return ["/usr/share/fonts", "/usr/local/share/fonts", home + "/.fonts", home + "/.local/share/fonts",
            "/usr/share/texmf/fonts/opentype", "/system/fonts", "/product/fonts", "/system_ext/fonts"]  # 뒤 셋은 안드로이드


def _name(tt, ids):
    nm = tt["name"]
    for i in ids:
        for plat, enc, lang in ((3, 1, 0x409), (1, 0, 0), (3, 10, 0x409)):
            r = nm.getName(i, plat, enc, lang)
            if r:
                return str(r)
    for i in ids:
        r = nm.getDebugName(i)
        if r:
            return r
    return ""


def _scan_font_file(path):
    from fontTools.ttLib import TTCollection, TTFont
    out = []
    n = 1
    if path.lower().endswith((".ttc", ".otc")):
        col = TTCollection(path, lazy=True)
        n = len(col.fonts)
        col.close()
    for i in range(n):
        tt = TTFont(path, fontNumber=i, lazy=True)
        try:
            out += _scan_face(tt, path, i)
        finally:
            tt.close()
    return out


def _scan_face(tt, path, i):
    out = []
    cmap = tt.getBestCmap() or {}
    # 한글 확인 글자는 자주 쓰는 2350자 안에서 고른다: 앱 글꼴 대부분은 크기를 줄이려고 2350자만 남겼다
    # (예전에 '힣'(2350자 밖)으로 확인해서, 그런 글꼴 30여 개가 한글 줄에 한 번도 쓰이지 못했다)
    scripts = [s for s, probe in (("latin", "AaZz09"), ("hangul", "가한글"), ("kana", "あア"), ("han", "漢字"))
               if all(ord(ch) in cmap for ch in probe)]
    if not scripts:
        return out
    os2 = tt["OS/2"] if "OS/2" in tt else None
    base = dict(path=path, index=i, family=_name(tt, (16, 1)), style=_name(tt, (17, 2)),
                weight=int(os2.usWeightClass) if os2 else 400,
                italic=bool(os2 and os2.fsSelection & 1) or bool(tt["post"].italicAngle),
                psname=_name(tt, (6,)), scripts=scripts, var=None,
                hangul_full=sum(1 for c in cmap if 0xAC00 <= c <= 0xD7A3) >= 11000)
    if "fvar" in tt:  # 가변 글꼴: 이름 붙은 인스턴스마다 후보로
        axes = [a.axisTag for a in tt["fvar"].axes]
        for inst in tt["fvar"].instances:
            d = dict(base)
            d["style"] = tt["name"].getDebugName(inst.subfamilyNameID) or base["style"]
            d["var"] = [float(inst.coordinates[a]) for a in axes]
            if "wght" in inst.coordinates:
                d["weight"] = int(round(inst.coordinates["wght"]))
            out.append(d)
    else:
        out.append(base)
    return out


def load_fonts(dirs, cache_path=None):
    """글꼴 폴더를 훑어 후보 목록을 만든다(글꼴 파일별 결과는 캐시)."""
    # 이름의 v2: 한글 확인 방법을 바꿔서 예전 색인은 버리고 새로 훑는다
    cache_path = cache_path or os.path.join(CACHE_DIR or os.path.join(os.path.expanduser("~"), ".cache", "scan2svg"), "fonts_v2.json")
    try:
        with open(cache_path, encoding="utf-8") as fh:
            cache = json.load(fh)
    except Exception:
        cache = {}
    faces, dirty = [], False
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in sorted(files):
                if not fn.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
                    continue
                p = os.path.join(root, fn)
                key = f"{p}|{os.path.getmtime(p):.0f}|{os.path.getsize(p)}"
                if key not in cache:
                    try:
                        cache[key] = _scan_font_file(p)
                    except Exception as e:  # 깨진 글꼴은 건너뜀
                        cache[key] = []
                    dirty = True
                faces += cache[key]
    if dirty:
        try:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as fh:
                json.dump(cache, fh, ensure_ascii=False)
        except Exception:
            pass
    seen, out = set(), []
    for f in faces:
        k = (f["family"], f["style"], f["weight"], f["italic"])
        if k not in seen and f["family"]:
            seen.add(k)
            out.append(Face(f))
    return out


def lang_of(text):
    """줄의 언어 태그. 글꼴에 따라 언어별로 조판이 달라진다(예: Noto Sans CJK KR은 한국어일 때 띄어쓰기 폭이 넓어진다).
    SVG에 같은 태그(lang)를 적고 여기서도 같은 태그로 그려야, 우리가 맞춰 본 모양과 실제 화면이 일치한다."""
    for ch in text:
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            return "ko"
        if 0x3040 <= o <= 0x30FF:
            return "ja"
    return None


# 한국어 문서의 조판 방식은 두 가지가 섞여 있다. 본고딕·본명조(Noto CJK KR) 같은 글꼴은 '한국어용 글리프 대체' 기능
# (OpenType locl·calt)을 갖고 있어서, 이를 쓰는 프로그램(웹 브라우저 등)에서는 쌍점·괄호·쉼표의 모양과 자리,
# 띄어쓰기 폭이 조금 달라진다. 쓰지 않는 프로그램에서 만든 문서도 많다. 어느 쪽인지는 문서 전체를 보고 정하고
# (decide_locl), SVG에도 같은 설정(font-feature-settings)을 적어서 우리가 맞춰 본 모양과 실제 화면이 같게 한다.
KO_LOCL = True


def _kw(lang):
    if not lang or not RAQM:
        return {}
    return {"language": lang} if KO_LOCL or lang != "ko" else {"language": lang, "features": ["-locl", "-calt"]}


def _is_hangul(ch):
    return 0xAC00 <= ord(ch) <= 0xD7A3


def face_ok(fc, need, text):
    """글꼴이 그 줄을 그릴 수 있는가: 문자 체계가 맞고, 2350자만 남긴 한글 글꼴이면 그 줄의 한글을 모두 가졌는가."""
    if not need <= set(fc.scripts):
        return False
    return getattr(fc, "hangul_full", True) or all(fc.supports(ch) for ch in text if _is_hangul(ch))


# 글자를 놓는 방법은 두 가지다.
#  - Raqm이 있으면 Pillow(HarfBuzz)에 맡긴다: 커닝·합자·언어별 대체까지 브라우저와 같다.
#  - 없으면 '단순 조판'을 직접 한다: 글자를 하나씩, 글꼴에 적힌 폭만큼(반올림 없이) 옮겨 가며 놓는다.
#    Pillow의 기본 조판은 글자 폭을 정수 픽셀로 반올림해서 줄이 길수록 어긋나므로 쓰지 않는다.
#    SVG에도 커닝·합자를 끄라고 적어 두므로(svg_text) 브라우저가 그린 결과가 이 단순 조판과 일치한다.
def t_len(f, text, lang=None):
    """글자열의 폭(px)."""
    if RAQM:
        return f.getlength(text, **_kw(lang))
    return f.px * sum(f.face.adv(ch) for ch in text)


def t_draw(d, xy, text, f, fill=255, lang=None):
    """글자열을 그린다. xy = 첫 글자의 원점(왼쪽·기준선)."""
    if RAQM:
        d.text(xy, text, font=f, fill=fill, anchor="ls", **_kw(lang))
        return
    x = xy[0]
    for ch in text:
        if not ch.isspace():  # 예전 Pillow는 소수 좌표를 버림하므로 미리 반올림해 준다
            d.text((x, xy[1]) if _SUBPIXEL_TEXT else (int(round(x)), int(round(xy[1]))), ch, font=f, fill=fill, anchor="ls")
        x += f.px * f.face.adv(ch)


def t_bbox(f, text, lang=None):
    """글자열이 그려질 범위 (왼쪽, 위, 오른쪽, 아래) — 원점 기준. 그릴 도화지 크기를 정하는 데 쓴다."""
    if RAQM:
        return f.getbbox(text, anchor="ls", **_kw(lang))
    asc, desc = f.getmetrics()
    return -0.25 * f.px, -asc - 0.15 * f.px, t_len(f, text) + 0.35 * f.px, desc + 0.15 * f.px


def space_adv(f, a, b, lang=None):
    """글자 a와 b 사이에 놓인 공백 하나의 폭. 앞뒤 글자·언어에 따라 달라지는 글꼴이 있어 통째로 재서 뺀다."""
    return t_len(f, a + " " + b, lang) - t_len(f, a + b, lang)


def word_starts(f, words, lang=None):
    """각 단어가 시작하는 x(글자 원점 기준). 공백 폭이 앞뒤 글자·언어에 따라 달라지는 글꼴이 있어 통째로 잰다."""
    out, s = [], ""
    for w in words:
        s = w if not s else s + " " + w
        out.append(t_len(f, s, lang) - t_len(f, w, lang))
    return out


def scripts_of(text):
    need = set()
    for ch in text:
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            need.add("hangul")
        elif 0x3040 <= o <= 0x30FF:
            need.add("kana")
        elif 0x4E00 <= o <= 0x9FFF:
            need.add("han")
        elif ch.isalnum() and o < 0x250:
            need.add("latin")
    return need


# ─────────────────────────────────────────────────────────────────────────────
# 4. OCR + 줄 단위 글꼴 매칭
# ─────────────────────────────────────────────────────────────────────────────
def find_text_lines(cmap, comps, cand, H, W, u):
    """글자 후보 요소들을 줄로 묶는다. 각 요소를 좌우로 넉넉히, 위아래로 조금 부풀려 서로 닿으면 같은 줄."""
    ids = np.nonzero(cand)[0]
    for _ in range(3):
        grow = np.zeros((H, W), np.uint8)
        for i in ids:
            _, x, y, w, h, _ = comps[i]
            s = max(w, h, 8 * u)
            cv2.rectangle(grow, (int(x - 0.55 * s), int(y - 0.10 * s)), (int(x + w + 0.55 * s), int(y + h + 0.10 * s)), 1, -1)
        _, cc = cv2.connectedComponents(grow, 8)
        groups = defaultdict(list)
        for i in ids:
            _, x, y, w, h, _ = comps[i]
            groups[int(cc[min(H - 1, y + h // 2), min(W - 1, x + w // 2)])].append(i)
        # 글자들 사이에 낀 훨씬 큰 요소(옆의 그림 조각, 물결선)는 글자가 아니다. 이런 요소는 넓게 부풀어 서로 무관한 것들을
        # 한 줄로 이어 버리므로, 빼고 다시 묶는다
        drop = []
        for g in groups.values():
            if len(g) >= 4:
                g = np.array(g)
                hm = float(np.median(comps[g, 4]))
                drop += list(g[(np.maximum(comps[g, 3], comps[g, 4]) > 3.0 * hm) & (comps[g, 4] > 1.6 * hm)])
        if not drop:
            break
        ids = np.setdiff1d(ids, drop)
    lines = []
    for g in groups.values():
        g = np.array(g)
        y0, y1 = comps[g, 2].min(), (comps[g, 2] + comps[g, 4]).max()
        x0, x1 = comps[g, 1].min(), (comps[g, 1] + comps[g, 3]).max()
        parts = [g]
        if len(g) >= 6 and (x1 - x0) > 3 * (y1 - y0) / 2:  # 두 줄이 붙었으면 빈 가로띠에서 나눈다
            rows = np.isin(cmap[y0:y1, x0:x1], g).any(1)
            edges = np.flatnonzero(np.diff(np.concatenate([[0], rows.astype(np.int8), [0]])))
            bands = [(a, b) for a, b in zip(edges[::2], edges[1::2])]
            tall = max(b - a for a, b in bands)
            major = [bd for bd in bands if bd[1] - bd[0] >= 0.55 * tall]
            if len(major) >= 2:
                mid = np.array([(a + b) / 2 for a, b in major])
                cyc = comps[g, 2] + comps[g, 4] / 2 - y0
                near = np.abs(cyc[:, None] - mid[None]).argmin(1)
                parts = [g[near == j] for j in range(len(major)) if (near == j).any()]
        for part in parts:
            py0, py1 = comps[part, 2].min(), (comps[part, 2] + comps[part, 4]).max()
            px0, px1 = comps[part, 1].min(), (comps[part, 1] + comps[part, 3]).max()
            if py1 - py0 >= 10 * u and px1 - px0 >= 6 * u:
                lines.append(dict(ids=part, box=(int(px0), int(py0), int(px1), int(py1))))
    # 같은 높이대에 나란히 놓인 묶음은 한 줄로 합친다(고정폭 글꼴처럼 띄어쓰기가 넓은 줄). 더 합칠 게 없을 때까지 반복
    changed = True
    while changed and len(lines) > 1:
        changed = False
        lines.sort(key=lambda l: l["box"][0])
        for a in range(len(lines)):
            if lines[a] is None:
                continue
            for b in range(a + 1, len(lines)):
                if lines[b] is None:
                    continue
                ax0, ay0, ax1, ay1 = lines[a]["box"]
                bx0, by0, bx1, by1 = lines[b]["box"]
                ha, hb = ay1 - ay0, by1 - by0
                if bx0 - ax1 > 0.2 * W:
                    break
                ov = min(ay1, by1) - max(ay0, by0)
                if bx0 - ax1 <= 1.2 * max(ha, hb) and ov >= 0.6 * min(ha, hb) and 0.45 < ha / hb < 2.2:
                    lines[a] = dict(ids=np.concatenate([lines[a]["ids"], lines[b]["ids"]]),
                                    box=(min(ax0, bx0), min(ay0, by0), max(ax1, bx1), max(ay1, by1)))
                    lines[b] = None
                    changed = True
        lines = [l for l in lines if l is not None]
    # 줄에 끼지 못한 작은 조각(i의 점, 악센트, 쉼표, 따옴표)을 줄 상자 바로 위·아래에서 찾아 붙인다
    used = np.zeros(len(comps), bool)
    for l in lines:
        used[l["ids"]] = True
    for i in ids:
        if used[i]:
            continue
        _, x, y, w, h, _ = comps[i]
        cx, cy, best = x + w / 2, y + h / 2, None
        for li, l in enumerate(lines):
            x0, y0, x1, y1 = l["box"]
            lh = y1 - y0
            if max(w, h) > 0.5 * lh or not (x0 - 0.3 * lh < cx < x1 + 0.5 * lh):
                continue
            above, below = y0 - cy, cy - y1  # 줄 위쪽은 넉넉히(점·악센트), 아래쪽은 조금만(쉼표)
            if above <= 0.4 * lh and below <= 0.25 * lh:
                d = max(above, below, 0) + (0.1 * lh if below > 0 else 0)
                if best is None or d < best[0]:
                    best = (d, li)
        if best:
            l = lines[best[1]]
            x0, y0, x1, y1 = l["box"]
            l["ids"] = np.append(l["ids"], i)
            l["box"] = (int(min(x0, x)), int(min(y0, y)), int(max(x1, x + w)), int(max(y1, y + h)))
    lines.sort(key=lambda l: ((l["box"][1] + l["box"][3]) / 2, l["box"][0]))
    return lines


def _is_cjk(ch):
    o = ord(ch)
    return 0xAC00 <= o <= 0xD7A3 or 0x3040 <= o <= 0x30FF or 0x4E00 <= o <= 0x9FFF or 0x3130 <= o <= 0x318F


_OCR_FIX = str.maketrans({"ı": "i", "ȷ": "j", "ſ": "s", "ʼ": "'", "‘": "'", "’": "'", "“": '"', "”": '"', "ǀ": "l"})


def _ocr(img, single_line, lang):
    """OCR 한 번. 돌려주는 값: (단어들 [dict(text, x, y, w, h, conf 0~100)], 글자들 [(글자, 왼쪽 x, 오른쪽 x)])"""
    if OCR_BACKEND is not None:
        ws, chars = OCR_BACKEND(img, single_line, lang)
        for w in ws:  # ML Kit이 가끔 내놓는, 글꼴에 거의 없는 닮은 글자(점 없는 ı 등)는 흔한 글자로
            w["text"] = w["text"].translate(_OCR_FIX)
        return ws, chars
    if single_line:
        return _tess(img, lang, 7)
    import pytesseract
    d = pytesseract.image_to_data(Image.fromarray(img), lang=lang, config="--psm 6", output_type=pytesseract.Output.DICT)
    return [dict(text=t.strip(), x=float(d["left"][i]), y=float(d["top"][i]), w=float(d["width"][i]), h=float(d["height"][i]),
                 conf=float(d["conf"][i])) for i, t in enumerate(d["text"]) if t.strip() and float(d["conf"][i]) >= 0], []


def ocr_rows(softs, lang, target=48):
    """줄 그림(잉크 0..1)들을 같은 글자 높이로 맞춰 세로로 쌓고 OCR을 한 번만 부른다.
    줄 찾기를 OCR 엔진에 맡기지 않으므로 줄 앞머리가 잘리는 일이 줄고, 글자 크기가 달라도 인식이 고르다."""
    rows, y, gap, mx = [], 40, 44, 40
    for sft in softs:
        k = target / sft.shape[0]
        im = _resize(sft, k) if abs(k - 1) > 0.15 else sft
        k = im.shape[0] / sft.shape[0]
        rows.append((y, im, k))
        y += im.shape[0] + gap
    sheet = np.full((y, max(r[1].shape[1] for r in rows) + 2 * mx), 255, np.uint8)
    for ry, im, _ in rows:
        sheet[ry:ry + im.shape[0], mx:mx + im.shape[1]] = (255 * (1 - im)).astype(np.uint8)
    tops = np.array([r[0] for r in rows])
    out = [[] for _ in rows]
    for w in _ocr(sheet, False, lang)[0]:
        cyw = w["y"] + w["h"] / 2
        j = int(np.abs(tops + target / 2 - cyw).argmin())
        if abs(tops[j] + rows[j][1].shape[0] / 2 - cyw) > rows[j][1].shape[0]:
            continue
        k = rows[j][2]
        out[j].append(dict(text=w["text"], x=(w["x"] - mx) / k, w=w["w"] / k, conf=w["conf"]))
    return [merge_words(ws, softs[j]) for j, ws in enumerate(out)], sheet


def merge_words(ws, soft):
    """Tesseract는 한글 음절 사이를 자주 띄운다. 두 단어 경계 근처의 실제 빈칸 폭이 좁으면 붙인다."""
    ws = sorted(ws, key=lambda w: w["x"])
    h = soft.shape[0]
    empty = soft.max(0) < 0.25  # 잉크가 없는 세로줄
    merged = []
    for w in ws:
        if merged:
            m = merged[-1]
            latin = not _is_cjk(m["text"][-1]) and not _is_cjk(w["text"][0])
            a, b = int(max(0, m["x"] + 0.5 * m["w"])), int(min(len(empty), w["x"] + 0.5 * w["w"]))
            run = best = 0
            for e in empty[a:b]:
                run = run + 1 if e else 0
                best = max(best, run)
            if not latin and best < 0.2 * h:
                m["text"] += w["text"]
                m["w"] = w["x"] + w["w"] - m["x"]
                m["conf"] = min(m["conf"], w["conf"])
                continue
        merged.append(dict(w))
    return merged


def _tess(img, lang, psm):
    """Tesseract를 한 번 실행해 단어(신뢰도 포함)와 글자별 상자를 함께 얻는다."""
    import subprocess
    import tempfile
    import pytesseract
    with tempfile.TemporaryDirectory() as td:
        ip, op = os.path.join(td, "l.png"), os.path.join(td, "o")
        Image.fromarray(img).save(ip)
        subprocess.run([pytesseract.pytesseract.tesseract_cmd, ip, op, "-l", lang, "--psm", str(psm), "tsv", "makebox"],
                       capture_output=True, timeout=120, check=True)
        words, chars = [], []
        for ln in open(op + ".tsv", encoding="utf-8").read().splitlines()[1:]:
            c = ln.split("\t")
            if len(c) >= 12 and c[11].strip() and float(c[10]) >= 0:
                words.append(dict(text=c[11].strip(), x=float(c[6]), y=float(c[7]), w=float(c[8]), h=float(c[9]), conf=float(c[10])))
        if os.path.exists(op + ".box"):
            for ln in open(op + ".box", encoding="utf-8").read().splitlines():
                c = ln.rsplit(" ", 5)
                if len(c) == 6 and c[0].strip():
                    chars.append((c[0], float(c[1]), float(c[3])))
    return words, chars


def ocr_variants(softs, lang):
    """줄마다 따로, 설정(언어 조합·확대 배율)을 바꿔 가며 다시 읽는다.
    어느 설정이 맞을지는 줄마다 다르다(한글 줄은 kor만 쓸 때, 영문 줄은 eng만 쓸 때 더 잘 읽히곤 한다).
    그래서 여기서는 후보만 모으고, 어느 것이 맞는지는 나중에 '그려 보고' 정한다.
    줄별로 [dict(words=단어 목록, conf=평균 신뢰도, chars=[(글자, 왼쪽 x, 오른쪽 x)]), ...]"""
    from concurrent.futures import ThreadPoolExecutor
    parts = lang.split("+")
    if OCR_BACKEND is not None:  # 언어 설정이 따로 없는 엔진: 확대 배율만 바꿔 본다
        confs = [(lang, 40), (lang, 56), (lang, 72)]
    else:
        confs = [(lang, 40), (lang, 56)] + ([(p_, 56 if p_ == "eng" else 48) for p_ in parts] if len(parts) > 1 else [(lang, 72)])
    pad = 20

    def one(job):
        sft, lg, target = job
        k = target / sft.shape[0]
        im = _resize(sft, k)
        k = im.shape[0] / sft.shape[0]
        sheet = np.full((im.shape[0] + 2 * pad, im.shape[1] + 2 * pad), 255, np.uint8)
        sheet[pad:pad + im.shape[0], pad:pad + im.shape[1]] = (255 * (1 - im)).astype(np.uint8)
        try:
            ws, chars = _ocr(sheet, True, lg)
        except Exception:
            return dict(words=[], conf=0.0, chars=[])
        ws = [dict(w, x=(w["x"] - pad) / k, w=w["w"] / k) for w in ws]
        return dict(words=[w["text"] for w in merge_words(ws, sft)], conf=float(np.mean([w["conf"] for w in ws])) if ws else 0.0,
                    chars=[(ch, (xa - pad) / k, (xb - pad) / k) for ch, xa, xb, *_ in chars])

    if OCR_BACKEND is not None and getattr(OCR_BACKEND, "char_y", False):
        # 기기 OCR은 부르는 횟수가 시간을 좌우한다: 줄들을 쌓은 한 장씩, 설정마다 몇 번만 부른다
        res = [[None] * len(confs) for _ in softs]
        for ci, (lg, tg) in enumerate(confs):
            for c0 in range(0, len(softs), 16):
                part = softs[c0:c0 + 16]
                for j, v in enumerate(_ocr_stack(part, lg, tg)):
                    res[c0 + j][ci] = v
        return res
    jobs = [(sft, lg, tg) for sft in softs for lg, tg in confs]
    if OCR_BACKEND is not None:
        res = [one(j) for j in jobs]
    else:
        with ThreadPoolExecutor(max_workers=max(2, min(8, os.cpu_count() or 2))) as ex:
            res = list(ex.map(one, jobs))
    n = len(confs)
    return [res[i * n:(i + 1) * n] for i in range(len(softs))]


def _ocr_stack(softs, lang, target):
    """줄 그림들을 같은 글자 높이로 쌓아 OCR 한 번 → 줄마다 dict(words, conf, chars). 글자 상자의 세로 위치가 필요하다
    (OCR_BACKEND가 char_y=True이고 글자를 (글자, 왼쪽, 오른쪽, 세로 중심)으로 돌려줄 때)."""
    rows, y, gap, mx = [], 40, 48, 40
    for sft in softs:
        k = target / sft.shape[0]
        im = _resize(sft, k)
        k = im.shape[0] / sft.shape[0]
        rows.append((y, im, k))
        y += im.shape[0] + gap
    sheet = np.full((y, max(r[1].shape[1] for r in rows) + 2 * mx), 255, np.uint8)
    for ry, im, _ in rows:
        sheet[ry:ry + im.shape[0], mx:mx + im.shape[1]] = (255 * (1 - im)).astype(np.uint8)
    centers = np.array([r[0] + r[1].shape[0] / 2 for r in rows])

    def row_of(cy):
        j = int(np.abs(centers - cy).argmin())
        return j if abs(centers[j] - cy) <= rows[j][1].shape[0] * 0.75 else -1

    try:
        ws, chars = OCR_BACKEND(sheet, False, lang)
    except Exception:
        return [dict(words=[], conf=0.0, chars=[]) for _ in softs]
    per_w = [[] for _ in rows]
    per_c = [[] for _ in rows]
    for w in ws:
        j = row_of(w["y"] + w["h"] / 2)
        if j >= 0:
            k = rows[j][2]
            per_w[j].append(dict(w, x=(w["x"] - mx) / k, w=w["w"] / k))
    for c in chars:
        if len(c) < 4:
            continue
        j = row_of(c[3])
        if j >= 0:
            k = rows[j][2]
            per_c[j].append((c[0], (c[1] - mx) / k, (c[2] - mx) / k))
    out = []
    for j, sft in enumerate(softs):
        w_ = per_w[j]
        out.append(dict(words=[w["text"] for w in merge_words(w_, sft)],
                        conf=float(np.mean([w["conf"] for w in w_])) if w_ else 0.0, chars=per_c[j]))
    return out


def render_ref(face, text, lang=None, size=REF):
    """기준 크기로 한 줄을 그린다. (잉크 배열 0..1, 배열 원점의 '글자 원점(왼쪽·기준선)' 기준 좌표)"""
    f = face.pil(size)
    l, t, r, b = t_bbox(f, text, lang)
    if r - l < 2 or b - t < 2:
        return None
    m = 3
    im = Image.new("L", (int(r - l) + 2 * m, int(b - t) + 2 * m), 0)
    t_draw(ImageDraw.Draw(im), (m - l, m - t), text, f, 255, lang)
    arr = np.asarray(im, np.float32) / 255.0
    ys, xs = np.nonzero(arr > 0.2)
    if len(ys) == 0:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    return arr[y0:y1, x0:x1], (l - m + x0, t - m + y0)


def space_cuts(face, words, lang=None, size=REF):
    """단어 사이 공백의 가운데 x좌표들(기준 크기, 글자 원점 기준)."""
    f = face.pil(size)
    st = word_starts(f, words, lang)
    return [(st[i] + t_len(f, words[i], lang) + st[i + 1]) / 2 for i in range(len(words) - 1)]


def spread(arr, off, cuts, delta, scale=1.0):
    """기준 크기 줄 그림을 scale배로 맞춘 뒤, 공백마다 delta(기준 크기 px)만큼 벌리거나 좁힌 배열.
    크기를 먼저 맞추고 벌리므로 단어 위치의 반올림 오차가 스캔 기준 0.5px을 넘지 않는다."""
    if abs(scale - 1.0) > 1e-6:
        arr = _resize(arr, scale)
    if not cuts or abs(delta) < 0.25:
        return arr
    h, w = arr.shape
    dd = delta * scale
    edges = [0] + [int(round(min(max((c - off[0]) * scale, 0), w))) for c in cuts] + [w]
    out = np.zeros((h, max(8, int(math.ceil(w + dd * len(cuts))) + 2)), np.float32)
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        if b <= a:
            continue
        x = int(round(a + i * dd))
        if x < 0:
            a, x = a - x, 0
        b2 = min(b, a + out.shape[1] - x)
        if b2 > a:
            np.maximum(out[:, x:x + b2 - a], arr[:, a:b2], out=out[:, x:x + b2 - a])
    return out


def _resize(a, fx):
    w, h = max(2, int(round(a.shape[1] * fx))), max(2, int(round(a.shape[0] * fx)))
    return cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA if fx < 1 else cv2.INTER_LINEAR)


def _match(scan_pad, s2, templ, cos=False):
    """templ을 scan_pad 안에서 밀어 보며 가장 잘 겹치는 위치와 일치도(soft Dice = 2ΣST / (ΣS² + ΣT²)).
    정규화 상관과 달리 '얼마나 진한가'까지 맞아야 점수가 높다. 가는 글꼴+흐림과 굵은 글꼴을 구별하기 위함.
    단, 잉크의 진하기를 모르는 줄(회색 글자처럼 가는 획에서만 관측된 색)은 진하기를 맞출 기준이 없으므로
    cos=True로 모양만 견준다(ΣST / √(ΣS²·ΣT²)): 굵은 글꼴은 흐려져도 획의 폭이 넓다."""
    H, W = scan_pad.shape
    h, w = templ.shape
    t2 = float((templ * templ).sum())  # 잘려 나간 부분도 불일치로 센다
    if h > H:
        templ, h = templ[(h - H) // 2:(h - H) // 2 + H], H
    if w > W:
        templ, w = templ[:, :W], W
    if t2 < 1e-6:
        return -1.0, (0, 0)
    res = cv2.matchTemplate(scan_pad, np.ascontiguousarray(templ), cv2.TM_CCORR)
    _, mx, _, loc = cv2.minMaxLoc(res)
    return float(mx / math.sqrt(s2 * t2) if cos else 2 * mx / (s2 + t2)), loc


def _blur(a, sigma):
    return cv2.GaussianBlur(a, (0, 0), sigma) if sigma > 0.25 else a


class LineFit:
    """한 줄(스캔 잉크 마스크 + OCR 글자)에 글꼴을 대입해 점수를 매긴다."""
    sigma = 1.0  # 스캔의 흐림 정도(px). 렌더한 글자에도 같은 흐림을 입혀야 굵기를 공정하게 비교할 수 있다
    amp_free = False  # True: 잉크의 진하기를 모르는 줄 → 모양만 견준다(_match 참조)

    def __init__(self, text, words, soft, x0, y0):
        self.text, self.words, self.lang = text, words, lang_of(text)
        self.soft = soft.astype(np.float32)  # 잉크 0..1, 딱 맞게 자른 줄
        self.x0, self.y0 = x0, y0
        self.H, self.W = soft.shape
        self.nsp = max(0, len(words) - 1)
        self.pad = max(3, int(round(0.18 * self.H)))
        self.scan_pad = cv2.copyMakeBorder(self.soft, self.pad, self.pad, self.pad, self.pad, cv2.BORDER_CONSTANT)
        self.c = min(1.0, 26.0 / self.H)  # 1차 비교용 축소 비율
        self.scan_small = _resize(self.scan_pad, self.c) if self.c < 1 else self.scan_pad
        self.s2, self.s2_small = float((self.scan_pad ** 2).sum()), float((self.scan_small ** 2).sum())
        self._ref = {}

    def ref(self, face, size=REF, cuts=True):
        """이 줄의 글을 그 글꼴로 그린 기준 그림 (잉크 배열, 원점 좌표, 공백 위치). 공백 위치는 필요할 때만 잰다."""
        r = self._ref.get((id(face), size))
        if r is None:
            rr = render_ref(face, self.text, self.lang, size)
            r = [rr[0], rr[1], None] if rr else False
            self._ref[(id(face), size)] = r
        if r and cuts and r[2] is None:
            r[2] = space_cuts(face, self.words, self.lang, size)
        return r

    def _delta(self, arr, s, unit=REF):
        """폭 차이를 공백에 고르게 나눈 값(기준 크기 px). 공백이 없으면 0."""
        if not self.nsp:
            return 0.0
        d = (self.W / s - arr.shape[1]) / self.nsp
        return float(np.clip(d, -0.12 * unit, 0.8 * unit))

    def set_words(self, words):
        self.words, self.text, self.nsp, self._ref = list(words), " ".join(words), max(0, len(words) - 1), {}
        self.lang = lang_of(self.text)

    @staticmethod
    def _penalty(d, unit=REF):
        """띄어쓰기를 손봐야만 맞는 가설은 조금 불리하게(글꼴 본래 간격으로 맞는 글꼴이 우선)."""
        return 0.06 * min(1.0, abs(d) / (0.3 * unit))

    def _eval(self, arr, off, cuts, s, d, small=False, sigma=None, penalize=True, unit=REF):
        sigma = self.sigma if sigma is None else sigma
        c = self.c if small else 1.0
        t = _blur(spread(arr, off, cuts, d, s * c), sigma * c)
        sc, loc = _match(self.scan_small if small else self.scan_pad, self.s2_small if small else self.s2, t, self.amp_free)
        return sc - (self._penalty(d, unit) if penalize else 0.0), loc

    def coarse(self, face, small=True):
        """1차 비교(한 글꼴당 한두 번만 그려 본다). 저해상도 비교는 글자도 작게(REF_S) 그려서 쓴다."""
        unit = REF_S if small else REF
        r = self.ref(face, unit, cuts=False)
        if not r:
            return -1.0
        arr, off = r[0], r[1]
        sh, sw = self.H / arr.shape[0], self.W / arr.shape[1]
        best = -1.0
        if abs(math.log(sw / sh)) < 0.25:  # 가설 1: 글꼴 본래 간격 그대로 → 줄 폭으로 크기를 정한다(높이보다 훨씬 정확)
            best = self._eval(arr, off, None, sw, 0.0, small, unit=unit)[0]
        if self.nsp and sw > 1.03 * sh:  # 가설 2: 공백이 늘어난 줄(양쪽 정렬 등) → 높이로 크기, 남는 폭은 공백에
            cuts = self.ref(face, unit)[2]
            best = max(best, self._eval(arr, off, cuts, sh, self._delta(arr, sh, unit), small, unit=unit)[0])
        return best

    def fine(self, face, sigma=None):
        """정밀 비교: 크기를 조금씩 바꿔 보며 최고점을 찾는다."""
        sigma = self.sigma if sigma is None else sigma
        r = self.ref(face)
        if not r:
            return None
        arr, off, cuts = r
        sh, sw = self.H / arr.shape[0], self.W / arr.shape[1]
        s0 = sw if (not self.nsp or abs(math.log(sw / sh)) < 0.08) else sh
        best = None
        for step, rel in ((0.03, (-2, -1, 0, 1, 2)), (0.01, (-2, -1, 1, 2)), (0.004, (-2, -1, 1, 2))):
            base = best[1] if best else s0
            for kk in rel:
                s = base * (1 + kk * step)
                d = self._delta(arr, s)
                if abs(d) < 0.035 * REF:
                    d = 0.0
                sc, loc = self._eval(arr, off, cuts, s, d, False, sigma, penalize=False)  # 크기는 겹침만 보고 고른다
                if best is None or sc > best[0]:
                    best = (sc, s, d, loc)
        sc, s, d, loc = best
        sc -= self._penalty(d)
        return dict(score=sc, face=face, size=REF * s, wsp=d * s,
                    x=self.x0 - self.pad + loc[0] - s * off[0], y=self.y0 - self.pad + loc[1] - s * off[1], s=s, d=d)

    def implied_delta(self, face, s):
        """크기를 s로 놓았을 때 줄 폭이 맞으려면 공백 하나가 얼마나 달라져야 하는가(기준 크기 px)."""
        r = self.ref(face)
        return self._delta(r[0], s) if r else 0.0

    def refit(self, face, s, d):
        """크기 s와 공백 보정 d를 정해 놓고 위치만 다시 맞춘다."""
        r = self.ref(face)
        if not r:
            return None
        arr, off, cuts = r
        sc, loc = self._eval(arr, off, cuts, s, d, False)
        return dict(score=sc, face=face, size=REF * s, wsp=d * s,
                    x=self.x0 - self.pad + loc[0] - s * off[0], y=self.y0 - self.pad + loc[1] - s * off[1], s=s, d=d)

    def cells(self, fit):
        """맞춘 결과를 글자 칸 하나하나로 나눠 다시 비교한다. 줄 전체 점수는 높아도 한 글자가 틀렸을 수 있다.
        돌려주는 값: [(글에서의 위치 j, 칸 왼쪽 x, 칸 오른쪽 x, 겹침 점수, 잉크양)] — x는 줄 그림 좌표."""
        arr, off, cuts = self.ref(fit["face"])
        s, d = fit["s"], fit["d"]
        t = _blur(spread(arr, off, cuts, d, s), self.sigma)
        lx = int(round(fit["x"] + s * off[0] - self.x0))
        ly = int(round(fit["y"] + s * off[1] - self.y0))
        canvas = np.zeros_like(self.soft)
        ya, yb = max(0, ly), min(self.H, ly + t.shape[0])
        xa, xb = max(0, lx), min(self.W, lx + t.shape[1])
        if yb > ya and xb > xa:
            canvas[ya:yb, xa:xb] = t[ya - ly:yb - ly, xa - lx:xb - lx]
        f, kw, ox = fit["face"].pil(REF), _kw(self.lang), fit["x"] - self.x0
        out, j = [], 0
        for k, (w, st) in enumerate(zip(self.words, word_starts(f, self.words, self.lang))):
            for c in range(len(w)):
                a = ox + s * (st + k * d + t_len(f, w[:c], self.lang))
                b = ox + s * (st + k * d + t_len(f, w[:c + 1], self.lang))
                ia, ib = int(max(0, round(a) - 1)), int(min(self.W, round(b) + 1))
                sc, mass = 1.0, 0.0
                if ib - ia >= 3:
                    p, q = self.soft[:, ia:ib].ravel(), canvas[:, ia:ib].ravel()
                    mass = float(p @ p + q @ q)
                    sc = float(2 * (p @ q) / (mass + 1e-6))
                out.append((j, a, b, sc, mass))
                j += 1
            j += 1
        return out

    def weak_cells(self, fit):
        """다른 칸들보다 눈에 띄게 안 맞는 글자 칸 [(j, 왼쪽, 오른쪽, 점수)].
        잉크가 적은 칸(마침표·쌍점 같은 문장부호)은 1px만 어긋나도 점수가 출렁이므로 아주 안 맞을 때만 꼽는다."""
        cs = self.cells(fit)
        if not cs:
            return []
        med = float(np.median([c[3] for c in cs]))
        big = float(np.median([c[4] for c in cs]))
        return [c[:4] for c in cs if c[4] > 2.0 and c[3] < (min(0.80, med - 0.12) if c[4] > 0.35 * big else 0.5)]

    def word_scores(self, fit):
        """맞춘 결과를 단어 구간별로 다시 비교(검토 표시용)."""
        arr, off, cuts = self.ref(fit["face"])
        t = _blur(spread(arr, off, cuts, fit["d"], fit["s"]), self.sigma)
        lx = int(round(fit["x"] + fit["s"] * off[0] - self.x0))
        ly = int(round(fit["y"] + fit["s"] * off[1] - self.y0))
        canvas = np.zeros_like(self.soft)
        ya, yb = max(0, ly), min(self.H, ly + t.shape[0])
        xa, xb = max(0, lx), min(self.W, lx + t.shape[1])
        if yb > ya and xb > xa:
            canvas[ya:yb, xa:xb] = t[ya - ly:yb - ly, xa - lx:xb - lx]
        edges = [0] + [int(round(lx + (c - off[0] + i * fit["d"]) * fit["s"])) for i, c in enumerate(cuts, 1)] + [self.W]
        out = []
        for i in range(len(edges) - 1):
            a, b = max(0, edges[i]), min(self.W, edges[i + 1])
            if b - a < 3:
                out.append(0.0)
                continue
            p, q = self.soft[:, a:b].ravel(), canvas[:, a:b].ravel()
            out.append(float(2 * (p @ q) / (p @ p + q @ q + 1e-6)))
        return out, edges


REGION = {"hangul": " KR", "kana": " JP"}
DOC_REGION = None  # 문서에 한글(또는 가나)이 있으면 그 지역판. 로마자만 있는 줄의 동점 처리에 쓴다


SERIF_HINT = ("serif", "myeongjo", "batang", "명조", "바탕", "times", "tinos", "stix", "garamond", "merriweather",
              "lora", "hahmlet", "song", "georgia", "caladea", "crimson", "baskerville", "playfair", "maruburi")


def is_serif(face):
    n = (face.family + " " + face.style).lower()
    return any(h in n for h in SERIF_HINT) and "sans" not in n


MONO_HINT = ("mono", "coding", "code", "courier", "cousine", "consol")


def is_mono(face):
    n = (face.family or "").lower()
    return any(h in n for h in MONO_HINT)


def default_face(faces, like=None, weight=None, kind=None):
    """기본 글꼴: 닮은 쪽(명조/고딕/고정폭)의 Noto Serif KR / Noto Sans KR / 고정폭 글꼴 가운데 굵기가 가장 가까운 것.
    kind로 'serif'·'sans'·'mono'를 직접 고를 수도 있다."""
    if kind is None:
        kind = "mono" if like is not None and is_mono(like) else "serif" if like is not None and is_serif(like) else "sans"
    w = weight if weight is not None else like.weight if like is not None else 400
    fams = {"serif": ("Noto Serif KR", "Noto Serif CJK KR"), "sans": ("Noto Sans KR", "Noto Sans CJK KR"),
            "mono": ("DejaVu Sans Mono", "Noto Sans Mono", "Cousine", "NanumGothicCoding", "Nanum Gothic Coding")}[kind]
    for fam in fams + (("Noto Sans KR", "Noto Sans CJK KR") if kind != "sans" else ()):
        c = [f for f in faces if f.family == fam and not f.italic]
        if c:
            return min(c, key=lambda f: abs(f.weight - w))
    return None


_ODD = set("|[]{}%©@#$^&~\\¦«»ㆍ") | {chr(c) for c in range(0x3131, 0x3164)}


def readable(text):
    """OCR 결과가 글로 읽히는가(기본 글꼴로 바꿔 넣어도 되는가). 손글씨·그림이 섞여 엉뚱하게 읽힌 줄을 거른다.
    - 이상한 기호가 2개 이상이면 아니다
    - 한글이 주인 줄: 한글 낱말의 60% 이상이 사전에 있고, 두 글자 이상 로마자 덩어리가 한 개 이하
    - 로마자 줄: 낱말의 대부분이 모음을 품은 보통 낱말꼴"""
    t = text.strip()
    if sum(ch in _ODD for ch in t) >= 2:
        return False
    hang = sum("가" <= ch <= "힣" for ch in t)
    lat = sum(ch.isascii() and ch.isalpha() for ch in t)
    if hang >= lat:
        try:
            import korean_lm
            L = korean_lm.lexicon()
            ws = [w for _, _, w in korean_lm.words_of(t) if len(w) >= 2]
        except Exception:
            return True
        if ws and sum(L.known(w) for w in ws) < 0.5 * len(ws):
            return False
        # 한글 줄 속 로마자는 수식 기호(A, AUB 같은 대문자 몇 자)만 받는다: 'Seb', 'aca'처럼 읽힌 건 대개 손글씨다
        return all(c.isupper() and len(c) <= 4 for c in re.findall(r"[A-Za-z]{2,}", t))
    words = re.findall(r"[A-Za-z]+", t)
    ok = [w for w in words if len(w) == 1 or re.search(r"[aeiouyAEIOUY]", w)]
    return len(ok) >= 0.6 * len(words)


def line_ink_color(img, f):
    """줄 잉크의 진한 쪽(밝기 하위 30%) 색"""
    mh, mw = f.mask.shape
    patch = img[f.y0:f.y0 + mh, f.x0:f.x0 + mw]
    m = f.mask[:patch.shape[0], :patch.shape[1]]
    px = patch[m]
    if len(px) < 8:
        return np.uint8([60, 60, 60])
    lum = px.astype(np.float32) @ np.float32([0.114, 0.587, 0.299])
    sel = px[lum <= np.percentile(lum, 30)]
    return np.median(sel, axis=0).astype(np.uint8)


def prune_regional(cands, need):
    """한글(또는 가나)만 쓰는 줄에서는 같은 글꼴 모음(.ttc) 안의 다른 지역판(JP/SC/TC/HK)이 똑같이 그려진다.
    해당 언어판만 남겨 비교 횟수를 줄인다. 로마자·숫자만 있는 줄도 지역판끼리 똑같이 그려지므로 문서의 언어판을 따른다
    (그러지 않으면 한국어 문서의 영문 줄에 '… CJK TC' 같은 엉뚱한 지역판 이름이 붙는다)."""
    tag = next((REGION[s] for s in ("hangul", "kana") if s in need), None) or DOC_REGION
    if not tag or "han" in need:
        return cands
    keep_keys = {(fc.path, fc.weight, "Mono" in fc.family) for fc in cands if tag in fc.family + " "}
    return [fc for fc in cands if tag in fc.family + " " or (fc.path, fc.weight, "Mono" in fc.family) not in keep_keys]


def _adj(score, face, need):
    """동점 처리용 미세 보정(사전 확률). 한글 줄에서는 고정폭판보다 일반판,
    이웃한 굵기끼리 점수가 거의 같으면(예: DemiLight 350 vs Regular 400) 흔한 굵기인 Regular·Bold 쪽.
    사진의 흐림 속에서 굵기 한 단계 차이는 점수 0.01 안팎이라, 그 정도 차이는 증거로 보지 않는다."""
    return (score - (0.002 if "hangul" in need and "Mono" in face.family else 0.0)
            - (0.0 if face.weight in (400, 700) else 0.012))


def respace(fit, face):
    """띄어쓰기를 글꼴 치수로 다시 정한다. OCR은 한글 음절 사이를 자주 잘못 띄우거나 붙인다.
    글꼴을 알면 두 글자 사이 빈틈이 '붙여 썼을 때'와 '띄어 썼을 때' 각각 몇 px이어야 하는지 계산할 수 있으므로,
    스캔에서 잰 빈틈이 어느 쪽에 가까운지로 판정한다. 로마자 단어 속(글자끼리 닿아 빈틈이 없다)은 건드리지 않는다."""
    r = fit.ref(face)
    chars = "".join(fit.words)
    if not r or len(chars) < 2:
        return False
    s = fit.H / r[0].shape[0]  # 줄 높이로 잰 크기(띄어쓰기 오류의 영향을 받지 않는다)
    f, kw = face.pil(REF), _kw(fit.lang)
    memo = {}

    def ink(t):
        """글자열을 스캔과 같은 조건(크기·흐림)으로 그렸을 때 잉크가 '보이는' 가로 범위(스캔 px, 글자 원점 기준).
        빈틈을 재는 것과 같은 문턱(0.25)을 쓴다 — 명조체의 가는 삐침은 흐려지면 문턱 아래로 사라지기 때문이다."""
        if t not in memo:
            rr = render_ref(face, t, fit.lang)
            memo[t] = (0.0, t_len(f, t, fit.lang) * s)
            if rr:
                m = int(3 * LineFit.sigma) + 2
                img = cv2.copyMakeBorder(_resize(rr[0], s), 0, 0, m, m, cv2.BORDER_CONSTANT)
                cols = np.nonzero(_blur(img, LineFit.sigma).max(0) >= 0.25)[0]
                if len(cols):
                    memo[t] = (rr[1][0] * s - m + cols[0], rr[1][0] * s - m + cols[-1] + 1)
        return memo[t]
    empty = np.concatenate([fit.soft.max(0) < 0.25, [False]])
    starts, lens, st = [], [], None
    for i, e in enumerate(empty):
        if e and st is None:
            st = i
        elif not e and st is not None:
            starts.append(st)
            lens.append(i - st)
            st = None
    if not starts:
        return False
    starts, lens = np.array(starts, np.float32), np.array(lens, np.float32)
    had, n = set(), 0
    for w in fit.words[:-1]:
        n += len(w)
        had.add(n - 1)
    spaces, cursor, seg0 = set(), 0.0, 0
    for j in range(len(chars) - 1):
        a, b = chars[j], chars[j + 1]
        both, either = _is_cjk(a) and _is_cjk(b), _is_cjk(a) or _is_cjk(b)
        if j not in had and not both:
            continue
        seg = chars[seg0:j + 1]  # 마지막으로 위치를 확인한 빈틈 이후의 글자들
        l0, r1 = ink(seg)
        edge = cursor + r1 - l0  # 이 글자의 잉크가 끝날 것으로 예상되는 자리
        i = int(np.abs(starts - edge).argmin())
        if abs(starts[i] - edge) > max(2.5, 0.10 * REF * s):  # 예상한 자리에 빈틈이 없다: 판정할 근거가 없으니 그대로 둔다
            if j in had:
                spaces.add(j)
            continue
        g_no = t_len(f, seg, fit.lang) * s - r1 + ink(b)[0]
        g_sp = g_no + space_adv(f, a, b, fit.lang) * s
        if (abs(lens[i] - g_sp) < abs(lens[i] - g_no)) if either else (j in had):
            spaces.add(j)
        cursor, seg0 = float(starts[i] + lens[i]), j + 1
    if spaces == had:
        return False
    words, cur = [], ""
    for j, ch in enumerate(chars):
        cur += ch
        if j in spaces:
            words.append(cur)
            cur = ""
    words.append(cur)
    fit.set_words([w for w in words if w])
    return True


def fix_spaces(fit, face):
    """OCR이 잘못 넣거나 빠뜨린 띄어쓰기를 바로잡는다. 먼저 글꼴 치수로 판정하고(respace),
    남은 것은 '그려 보고' 지운다: 공백 하나를 뺀 문장을 같은 글꼴로 그렸을 때 원본과 더 잘 맞으면 그 공백은 가짜다."""
    def questionable(a, b):
        return _is_cjk(a[-1]) or _is_cjk(b[0])
    changed = respace(fit, face)
    words = list(fit.words)
    base = fit.coarse(face, small=False)
    while len(words) > 1:
        best = (base + 0.004, None)
        for k in range(len(words) - 1):
            if not questionable(words[k], words[k + 1]):
                continue
            fit.set_words(words[:k] + [words[k] + words[k + 1]] + words[k + 2:])
            sc = fit.coarse(face, small=False)
            if sc > best[0]:
                best = (sc, k)
        if best[1] is None:
            break
        k = best[1]
        words = words[:k] + [words[k] + words[k + 1]] + words[k + 2:]
        base, changed = best[0], True
    fit.set_words(words)
    return changed


# ───────── 글꼴 나무: 닮은 글꼴끼리 묶어 위에서부터 내려가며 비교(하나씩 모두 견주지 않는다) ─────────
FONT_TREE = not os.environ.get("SCAN2SVG_NO_TREE")   # 끄고 견줘 볼 때: SCAN2SVG_NO_TREE=1
_TREE_PROBE = {"hangul": "한글 가나다 읽기 국민은행 Ag", "latin": "Hamburgefonstiv Qg 0123"}
_TREE_CACHE = {}


def _face_sig(fc, kind):
    """글꼴의 생김새 지문: 시험 글을 그려 높이 20px로 맞추고 고정 폭으로 늘인 회색조 + 글 폭 비율."""
    try:
        f = fc.pil(40)
        txt = _TREE_PROBE[kind]
        bb = f.getbbox(txt)
        w, h = max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])
        im = Image.new("L", (w + 4, h + 4), 0)
        ImageDraw.Draw(im).text((2 - bb[0], 2 - bb[1]), txt, font=f, fill=255)
        a = np.asarray(im.resize((120, 20), Image.BILINEAR), np.float32) / 255.0
        a = cv2.GaussianBlur(a, (3, 3), 0.8)
        v = a.ravel()
        v = v - v.mean()
        v /= (np.linalg.norm(v) + 1e-6)
        return np.concatenate([v, [0.6 * math.log(w / h)]]).astype(np.float32)
    except Exception:
        return None


def _kmeans(X, k, iters=12, seed=1):
    rng = np.random.default_rng(seed)
    C = X[rng.choice(len(X), k, replace=False)]
    for _ in range(iters):
        d = ((X[:, None, :] - C[None]) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(k):
            if (lab == j).any():
                C[j] = X[lab == j].mean(0)
    return ((X[:, None, :] - C[None]) ** 2).sum(-1).argmin(1)


def _build_tree(idx, X, leaf=8, k=6):
    """글꼴 번호 idx를 닮은 것끼리 나눠 나무로. 마디: {"rep": 대표 글꼴들(가운데에 가까운 순), "kids": […]} 또는 {"leaf": […]}"""
    cen = X[idx].mean(0)
    rep = [idx[j] for j in np.argsort(((X[idx] - cen) ** 2).sum(-1))]
    if len(idx) <= leaf:
        return {"rep": rep, "leaf": list(idx)}
    lab = _kmeans(X[idx], min(k, len(idx)))
    kids = [list(np.asarray(idx)[lab == j]) for j in range(lab.max() + 1) if (lab == j).any()]
    if len(kids) == 1:   # 더 나눠지지 않음
        return {"rep": rep, "leaf": list(idx)}
    return {"rep": rep, "kids": [_build_tree(c, X) for c in kids]}


def font_tree(faces, kind):
    """kind('hangul'/'latin')에 맞는 글꼴들의 나무(한 번 만들어 두고 다시 쓴다)."""
    key = (kind, len(faces), id(faces[0]) if faces else 0)
    t = _TREE_CACHE.get(key)
    if t is not None:
        return t
    pool = [i for i, fc in enumerate(faces) if kind in fc.scripts]
    sigs = {i: _face_sig(faces[i], kind) for i in pool}
    pool = [i for i in pool if sigs[i] is not None]
    if len(pool) < 12:
        _TREE_CACHE[key] = None
        return None
    X = np.zeros((len(faces), len(sigs[pool[0]])), np.float32)
    for i in pool:
        X[i] = sigs[i]
    t = _build_tree(pool, X)
    t["X"], t["pool"] = X, np.asarray(pool)
    _TREE_CACHE[key] = t
    return t


def tree_scan(fit, faces, tree, allowed, adj, beam=4, near=10):
    """나무를 위에서부터 내려가며 비교: 마디마다 대표 글꼴(허용된 것 중 가운데에 가장 가까운 것)만 그려 보고
    점수가 높은 마디 beam개로만 내려간다. 잎에서는 모두 견준다. 돌려주는 값: [(점수, 글꼴)…], 비교 횟수."""
    scored = {}

    def score(i):
        if i not in scored:
            scored[i] = adj(fit.coarse(faces[i]), faces[i])
        return scored[i]

    frontier = [tree]
    while frontier:
        nxt = []
        for node in frontier:
            if "leaf" in node:
                for i in node["leaf"]:
                    if faces[i] in allowed:
                        score(i)
                continue
            opts = []
            for kid in node["kids"]:
                r = next((i for i in kid["rep"] if faces[i] in allowed), None)
                if r is not None:
                    opts.append((score(r), kid))
            opts.sort(key=lambda t: -t[0])
            nxt += [kid for _, kid in opts[:beam]]
        frontier = nxt
    # 가지 경계에서 놓친 글꼴 줍기: 지금까지 상위 3개와 생김새(지문)가 가장 가까운 글꼴 near개씩도 견준다
    # (Poppins가 다른 가지로 갈라져 Raleway에 졌던 일 — diag10)
    X, pool = tree.get("X"), tree.get("pool")
    if X is not None and pool is not None and len(pool):
        top = sorted(scored.items(), key=lambda kv: -kv[1])[:3]
        for i, _ in top:
            d = ((X[pool] - X[i]) ** 2).sum(1)
            k = 0
            for j in pool[np.argsort(d)]:
                j = int(j)
                if j == i or faces[j] not in allowed:
                    continue
                score(j)
                k += 1
                if k >= near:
                    break
    out = sorted(((s, faces[i]) for i, s in scored.items()), key=lambda t: -t[0])
    return out, len(scored)


_EXT = ("jpg|jpeg|png|gif|svg|pdf|py|txt|md|html|htm|css|js|ts|json|csv|xml|zip|docx|xlsx|pptx|hwp|c|h|cpp|java|kt|sh|exe|apk")


def _fix_code_spacing(t):
    """로마자·코드 줄에서 OCR이 파일 이름 안에 넣은 띄어쓰기를 뺀다: 'scan2svg .py' → 'scan2svg.py',
    'photo. jpg'·'photo.j pg' → 'photo.jpg'. 아는 확장자이거나 점 뒤가 1~4글자일 때만(영어 문장의 '. 다음 문장'은 그대로)."""
    if not t or sum(ch.isascii() for ch in t) < 0.9 * len(t):
        return t
    t2 = re.sub(r"(\w) \.([A-Za-z0-9]{1,4})(?=\s|$)", r"\1.\2", t)
    t2 = re.sub(rf"(\w)\. ?({_EXT})(?=\s|$)", r"\1.\2", t2, flags=re.I)
    t2 = re.sub(r"(\w)\.([a-z]) ([a-z]{1,3})(?=\s|$)",
                lambda m: f"{m.group(1)}.{m.group(2)}{m.group(3)}" if re.fullmatch(_EXT, m.group(2) + m.group(3), re.I) else m.group(0), t2)
    return t2


def match_fonts(fits, faces, stats, blur=None):
    """줄 단위 글꼴 매칭.
    1) 크기가 비슷한 줄끼리 묶고, 묶음마다 글자 수가 많은 대표 줄 2개만 전체 글꼴과 비교(저해상도)
    2) 거기서 추린 소수 후보만 나머지 줄에 정밀 대입. 점수가 낮은 줄만 전체 비교로 되돌아감
    3) 같은 묶음 안에서는 가능한 한 같은 글꼴로 합의
    """
    global DOC_REGION
    t0 = time.time()
    for f in fits:   # 파일 이름 속 엉뚱한 띄어쓰기는 글꼴을 견주기 전에 뺀다(고정폭 글꼴에서는 한 칸이 밀려 점수가 크게 깎인다)
        t2 = _fix_code_spacing(f.text)
        if t2 != f.text:
            log(f"    띄어쓰기 고침(파일 이름): {f.text!r} → {t2!r}")
            f.set_words(t2.split(" "))
    need = [scripts_of(f.text) for f in fits]
    seen_scripts = set().union(*need) if need else set()
    DOC_REGION = next((REGION[s] for s in ("hangul", "kana") if s in seen_scripts), None)
    script = [tuple(sorted(n - {"latin"})) or ("latin",) for n in need]  # 숫자·영문이 섞인 한글 줄도 한글 줄로 본다
    ink = [getattr(f, "ink_label", 0) for f in fits]
    order = sorted(range(len(fits)), key=lambda i: (script[i], ink[i], fits[i].H))
    clusters = []
    for i in order:  # 같은 문자 체계 + 같은 글자색 + 비슷한 글자 높이 (색이 다른 줄은 제목처럼 글꼴도 다르기 쉽다)
        if (clusters and script[i] == script[clusters[-1][0]] and ink[i] == ink[clusters[-1][0]]
                and fits[i].H <= 1.22 * fits[clusters[-1][0]].H):
            clusters[-1].append(i)
        else:
            clusters.append([i])
    cand = [prune_regional([fc for fc in faces if face_ok(fc, need[i], fits[i].text)], need[i]) for i in range(len(fits))]
    cand_set = [set(c) for c in cand]
    n_coarse = n_fine = 0
    table = [dict() for _ in fits]  # 줄별 {face: fit}
    full_scanned = set()

    n_tree = 0

    def full_scan(i, top=6):
        nonlocal n_coarse, n_tree
        full_scanned.add(i)
        # 후보가 많으면 글꼴 나무로(닮은 글꼴 묶음의 대표만 견주며 내려간다). 나무에서 찾은 최고점이 낮으면 하나씩 모두 견준다
        kind = "hangul" if "hangul" in need[i] else "latin"
        tree = font_tree(faces, kind) if FONT_TREE and len(cand[i]) > 40 else None
        if tree is not None:
            sc, n = tree_scan(fits[i], faces, tree, cand_set[i], lambda s, fc: _adj(s, fc, need[i]))
            n_coarse += n
            if sc and sc[0][0] >= 0.4:
                n_tree += 1
                return [fc for s, fc in sc[:top] if s > 0]
        sc = [(fits[i].coarse(fc), fc) for fc in cand[i]]
        n_coarse += len(sc)
        sc.sort(key=lambda t: -_adj(t[0], t[1], need[i]))
        return [fc for s, fc in sc[:top] if s > 0]

    def fine(i, fcs):
        nonlocal n_fine
        for fc in fcs:
            if fc not in table[i] and fc in cand_set[i]:
                r = fits[i].fine(fc)
                n_fine += 1
                if r:
                    table[i][fc] = r

    # 0) 스캔 흐림: 면 가장자리에서 잰 값이 있으면 그것을 쓰고, 없으면(글자뿐인 문서) 가장 긴 줄 몇 개에
    #    상위 후보 글꼴을 흐림을 바꿔 가며 입혀 보고 점수가 가장 높은 값을 쓴다
    if blur is not None:
        LineFit.sigma = blur
    else:
        probe = sorted(range(len(fits)), key=lambda i: -len(fits[i].text))[:4]
        tops = {i: full_scan(i, 3) for i in probe}
        sig_score = {}
        for sg in (0.0, 0.5, 0.8, 1.1, 1.4, 1.8, 2.3):
            best = [max((r["score"] for r in (fits[i].fine(fc, sg) for fc in tops[i]) if r), default=0) for i in probe]
            sig_score[sg] = float(np.mean(best)) if best else 0
        LineFit.sigma = max(sig_score, key=sig_score.get)
        full_scanned.clear()
    stats["blur_sigma"] = round(LineFit.sigma, 2)
    stats["blur_from"] = "edges" if blur is not None else "text"

    for cl in clusters:
        reps = sorted(cl, key=lambda i: -len(fits[i].text))[:2]
        short = []
        for i in reps:
            for fc in full_scan(i):
                if fc not in short:
                    short.append(fc)
        rep_best = []
        for i in reps:
            fine(i, short)
            rep_best.append(max((r["score"] for r in table[i].values()), default=0))
        thr = min(0.92, max(0.80, min(rep_best) - 0.03))
        for i in cl:
            fine(i, short)
            best = max((r["score"] for r in table[i].values()), default=-1)
            if best < 0.95 and table[i] and (fits[i].nsp or fits[i].lang):  # 점수가 아쉬운 줄: 띄어쓰기 오인식부터 의심
                top = max(table[i].items(), key=lambda kv: kv[1]["score"])[0]
                if fix_spaces(fits[i], top):
                    table[i].clear()
                    need[i] = scripts_of(fits[i].text)
                    fine(i, short)
                    best = max((r["score"] for r in table[i].values()), default=-1)
            if best < thr and i not in full_scanned:  # 묶음 후보로 설명이 안 되는 줄만 전체 비교
                fine(i, full_scan(i))
            if table[i]:  # 가장 잘 맞은 글꼴 가족의 다른 굵기들도 확인(굵기는 저해상도 비교로 가리기 어렵다)
                top = max(table[i].items(), key=lambda kv: kv[1]["score"])[0]
                fine(i, [fc for fc in cand[i] if fc.family == top.family and fc.italic == top.italic])
        # 합의: 묶음에서 총점이 가장 높은 글꼴을 고르고, 그 글꼴로도 충분히 설명되는 줄(자기 최고점과 근소한 차이)에 배정.
        # 설명 안 되는 줄들만 남겨 같은 일을 반복한다 → 본문은 Regular, 머리글은 Bold처럼 소수의 글꼴로 정리된다
        left = [i for i in cl if table[i]]
        own = {i: max(_adj(r["score"], fc, need[i]) for fc, r in table[i].items()) for i in left}
        while left:
            tot = defaultdict(float)
            for i in left:
                for fc, r in table[i].items():
                    tot[fc] += max(0.0, _adj(r["score"], fc, need[i])) * len(fits[i].text)
            pick = max(tot.items(), key=lambda kv: (kv[1], id(kv[0])))[0]
            got = [i for i in left if pick in table[i] and _adj(table[i][pick]["score"], pick, need[i])
                   >= own[i] - (0.012 + 0.03 / math.sqrt(max(1, len(fits[i].text))))]  # 짧은 줄은 증거가 약하다
            if not got:  # 합의 불가 → 각자 최고점
                for i in left:
                    fits[i].result = max(table[i].items(), key=lambda kv: _adj(kv[1]["score"], kv[0], need[i]))[1]
                break
            for i in got:
                fits[i].result = table[i][pick]
            left = [i for i in left if i not in got]
        for i in cl:
            if table[i]:
                fits[i].runner_up = sorted(((r["score"], fc.label) for fc, r in table[i].items()), reverse=True)[:4]
    stats.update(font_candidates=len(faces), coarse_evals=n_coarse, fine_evals=n_fine,
                 full_scans=len(full_scanned), tree_scans=n_tree, lines=len(fits), font_match_sec=round(time.time() - t0, 2))


def _hangul_2350():
    """KS X 1001 완성형 한글 2,350자(일상 문서에 나오는 음절은 거의 다 여기 있다)."""
    out = []
    for c in range(0xAC00, 0xD7A4):
        try:
            chr(c).encode("euc-kr")
            out.append(chr(c))
        except UnicodeEncodeError:
            pass
    return out


_ALPHA = {}
SYMBOLS = [chr(c) for c in range(33, 127)] + list("·•※–—‘’“”…°×→")


def glyph_fix(f, limit=4):
    """잘 맞은 줄에서 유독 안 맞는 글자 칸에 다른 글자를 '대입'해 본다 — 글꼴·크기·위치를 이미 알고 있으므로
    후보 글자를 같은 자리에 그려 겹침을 재기만 하면 된다. 한글 칸에는 완성형 2,350자를, 그 밖에는 기호·영문·숫자를 넣어 본다.
    폭이 같은 글자는 그 칸만 보고 바꾸고, 폭이 다른 글자(뒤 글자들이 밀린다)는 줄 전체를 다시 맞춰 봐서 더 나을 때만 바꾼다.
    바꾼 글자 수를 돌려준다."""
    r = f.result
    if not RAQM:
        # 단순 조판은 커닝을 흉내 내지 못해 칸이 1~2px씩 어긋날 수 있고, 그 정도 어긋남이면 닮은 글자가 더 잘 맞아 보이기도 한다
        # (T→7, i→I). 칸 단위 판정을 믿을 수 없으므로 하지 않는다
        return 0
    weak = f.weak_cells(r)
    n_ch = len(f.text.replace(" ", ""))
    if len(weak) > max(limit, 0.2 * n_ch):  # 너무 많이 틀렸으면 글자 대입으로 고칠 일이 아니다
        return 0
    if r["score"] < 0.97:
        # 문장부호는 잉크가 적어 칸 점수로는 틀린 줄 모른다(가운뎃점을 붙임표로 읽어도 줄 점수는 거의 그대로다).
        # 대신 폭이 달라 뒤 글자들이 조금씩 밀리므로, 줄이 완벽히 맞지 않을 때는 문장부호 칸도 후보로 올려 줄 전체로 검증한다
        seen = {c[0] for c in weak}
        weak = weak + [c[:4] for c in f.cells(r) if c[0] not in seen and not f.text[c[0]].isalnum() and c[3] < 0.9][:6]
    if not weak:
        return 0
    if "hangul" not in _ALPHA:
        _ALPHA["hangul"] = _hangul_2350()
    face = r["face"]
    fixed = 0
    for j, a, b, sc in sorted(weak, key=lambda c: -c[0]):  # 뒤에서부터: 앞 글자의 위치가 바뀌지 않게
        r = f.result
        font, kw, base_y = face.pil(r["size"]), _kw(f.lang), r["y"] - f.y0
        ch, adv = f.text[j], b - a
        cands = [c for c in (_ALPHA["hangul"] if _is_hangul(ch) else SYMBOLS) if c != ch and face.supports(c)]
        if not cands:
            continue
        advs = np.array([t_len(font, c, f.lang) for c in cands])
        ia = int(max(0, round(a) - 2))
        ib = int(min(f.W, round(a + max(adv, float(advs.max()))) + 2))
        tiles = []
        for c in cands:
            im = Image.new("L", (ib - ia, f.H), 0)
            t_draw(ImageDraw.Draw(im), (a - ia, base_y), c, font, 255, f.lang)
            tiles.append(np.asarray(im, np.float32) / 255.0)
        T_ = np.stack(tiles)
        if f.sigma > 0.3:
            k = max(3, int(2 * round(3 * f.sigma) + 1))
            T_ = np.stack([cv2.GaussianBlur(t_, (k, k), f.sigma) for t_ in T_])
        win = f.soft[:, ia:ib]
        # 각 후보를 '자기 칸'(펜 위치부터 자기 폭까지)에서만 견준다
        cols = np.arange(ib - ia)[None, :]
        own = ((cols >= round(a) - 2 - ia) & (cols < np.round(a + np.minimum(advs, adv))[:, None] + 2 - ia)).astype(np.float32)[:, None, :]
        num = 2 * (T_ * win[None] * own).sum((1, 2))
        dice = num / ((win[None] * win[None] * own).sum((1, 2)) + (T_ * T_ * own).sum((1, 2)) + 1e-6)
        dice[(T_.reshape(len(cands), -1).max(1) < 0.2)] = -1  # 글꼴에 그림이 없는 글자
        same = np.abs(advs - adv) <= max(1.0, 0.04 * adv)
        need = sc + (0.10 if sc >= 0.5 else 0.25)
        i = int(np.where(same, dice, -1).argmax())
        if same[i] and dice[i] > need and dice[i] >= 0.82:  # 폭이 같은 글자: 이 칸만 보고 결정
            f.set_words((f.text[:j] + cands[i] + f.text[j + 1:]).split(" "))
            f.result = f.fine(face) or r
            fixed += 1
            continue
        best = (r["score"] + 0.012, None, None)  # 폭이 다른 글자: 잘 맞는 몇 개만 줄 전체로 검증(확실히 나아질 때만)
        keep = list(f.words)
        for i in np.argsort(-np.where(same, -1, dice))[:3]:
            if dice[i] < 0.5:
                break
            f.set_words((f.text[:j] + cands[i] + f.text[j + 1:]).split(" "))
            r2 = f.fine(face)
            if r2 and r2["score"] > best[0]:
                best = (r2["score"], list(f.words), r2)
            f.set_words(keep)
        if best[1]:
            f.set_words(best[1])
            f.result = best[2]
            fixed += 1
    return fixed


def splice(f, variants):
    """안 맞는 구간을 다른 OCR 결과의 같은 자리 글자들로 바꿔 끼워 본다(예: 한글은 kor 결과가, 'PDF'는 eng 결과가 맞는 줄).
    바꿔 그렸을 때 원본과 더 잘 겹치면 채택한다."""
    changed = 0
    for _ in range(4):
        r = f.result
        weak = f.weak_cells(r)
        if not weak:
            break
        spans = []  # 이웃한 칸은 한 구간으로
        for j, a, b, sc in weak:
            if spans and j - spans[-1][1] <= 2:
                spans[-1][1], spans[-1][3] = j, b
            else:
                spans.append([j, j, a, b])
        best = (r["score"] + 0.01, None, None)
        for j0, j1, xa, xb in spans:
            cur = f.text[j0:j1 + 1].replace(" ", "")
            for v in variants:
                rep = "".join(ch for ch, ca, cb in v["chars"] if min(cb, xb) - max(ca, xa) > 0.6 * (cb - ca))
                if not rep or rep == cur:
                    continue
                words = (f.text[:j0] + rep + f.text[j1 + 1:]).split()
                keep = list(f.words)
                f.set_words(words)
                r2 = f.fine(r["face"])
                if r2 and r2["score"] > best[0]:
                    best = (r2["score"], words, r2)
                f.set_words(keep)
        if best[1] is None:
            break
        f.set_words(best[1])
        f.result = best[2]
        changed += 1
    return changed


def rescue(fits, faces, lang, stats, good=0.93):
    """첫 OCR이 미덥지 않은 줄을 바로잡는다. OCR은 후보를 내는 역할만 하고, 채택은 '그려 본 것과 원본의 겹침'이 결정한다.
      1) 줄을 다른 설정으로 다시 읽어, 읽은 결과들을 하나씩 그려 보고 가장 잘 겹치는 것을 고른다(글꼴은 문서에서 확인된 것부터)
      2) 그래도 안 맞는 구간은 다른 OCR 결과의 같은 자리 글자들로 바꿔 끼워 본다
      3) 마지막으로 안 맞는 글자 칸에 폭이 비슷한 다른 글자를 대입해 본다"""
    t0 = time.time()

    def sc(f):
        return f.result["score"] if getattr(f, "result", None) else -1.0

    hs = [f.H for f in fits if sc(f) >= 0.85]
    hmax = 2.5 * max(hs) if hs else 1e9  # 글자로 확인된 줄보다 훨씬 큰 덩어리는 그림일 가능성이 높다 → 다시 읽지 않는다
    weak = {id(f): bool(f.weak_cells(f.result)) for f in fits if sc(f) >= 0.78}
    todo = [f for f in fits if (sc(f) < good or f.conf < 60 or weak.get(id(f))) and (f.text or (len(f.ids) >= 2 and f.H <= hmax))]
    # 시간 안에 끝내지 못할 수 있으니, 이미 글자로 거의 맞는 줄(고치면 바로 채택될 줄)부터
    todo = sorted(todo, key=lambda f: -(sc(f) + (0.2 if f.text else 0)))[:40]
    stats.update(reread_lines=len(todo), reread_changed=0, chars_fixed=0)
    if not todo:
        return
    use = defaultdict(float)
    for f in fits:
        if sc(f) >= good:
            use[f.result["face"]] += len(f.text)
    doc = [fc for fc, _ in sorted(use.items(), key=lambda kv: -kv[1])[:8]]
    try:
        variants = ocr_variants([getattr(f, "ocr_img", f.soft) for f in todo], lang)
    except Exception as e:
        log(f"    ! 다시 읽기 실패({type(e).__name__})")
        return
    for k_, (f, vs) in enumerate(zip(todo, variants)):
        progress(0.62 + 0.18 * k_ / max(1, len(todo)), "다시 읽기")
        if time.time() - t0 > REREAD_BUDGET:  # 느린 기기에서 끝없이 붙들지 않게: 남은 줄은 첫 결과대로
            stats["reread_cut"] = True
            break
        cur, text0 = getattr(f, "result", None), f.text
        best = (sc(f), list(f.words), cur, f.conf)
        seen, cands = {f.text}, []
        for v in sorted(vs, key=lambda v: -v["conf"]):
            text = " ".join(v["words"])
            if text and text not in seen and any(ch.isalnum() for ch in text):
                seen.add(text)
                cands.append(v)
        scans = 0
        for v in cands:
            f.set_words(v["words"])
            need = scripts_of(f.text)
            ok = [fc for fc in faces if face_ok(fc, need, f.text)]
            short = [fc for fc in dict.fromkeys(([cur["face"]] if cur else []) + doc) if face_ok(fc, need, f.text)]
            rs = [r for r in (f.fine(fc) for fc in short) if r]
            if max((r["score"] for r in rs), default=-1) < 0.85 and scans < 2:  # 이미 쓰인 글꼴로는 설명이 안 됨 → 전체 글꼴과 비교
                scans += 1
                pool = prune_regional(ok, need)
                rank = sorted(((f.coarse(fc), i) for i, fc in enumerate(pool)), reverse=True)[:6]
                rs += [r for r in (f.fine(pool[i]) for s_, i in rank if s_ > 0) if r]
            if not rs:
                continue
            top = max(rs, key=lambda r: _adj(r["score"], r["face"], need))
            if (f.nsp or f.lang) and top["score"] < 0.95 and fix_spaces(f, top["face"]):
                top = f.fine(top["face"]) or top
            sib = [fc for fc in ok if fc.family == top["face"].family and fc.italic == top["face"].italic and fc is not top["face"]]
            rs = [top] + [r for r in (f.fine(fc) for fc in sib) if r]
            top = max(rs, key=lambda r: _adj(r["score"], r["face"], need))
            if top["score"] > best[0] + 0.01:
                best = (top["score"], list(f.words), top, v["conf"])
                f.runner_up = sorted(((r["score"], r["face"].label) for r in rs), reverse=True)[:4]
        f.set_words(best[1])
        f.result, f.conf = best[2], best[3]
        if f.result and f.result["score"] >= 0.78:
            splice(f, vs)
            stats["chars_fixed"] += glyph_fix(f)
        if f.text != text0:
            stats["reread_changed"] += 1
    stats["reread_sec"] = round(time.time() - t0, 2)


CONTEXT_CHECK = True  # 낱말 사전으로 문맥 검사(모르는 낱말을 닮은 글자로 고쳐 보고, 그려 겹쳐 본 뒤 바꾼다)


def context_fix(fits, stats, low_res=False):
    """글자 줄마다 한글 어절을 사전에 비춰 보고, 모르는 낱말은 닮은 글자 하나를 바꾼 후보 가운데
    (1) 아는 낱말이면서 (2) 그 글꼴로 그려 원본과 겹쳐 봤을 때 원래 읽기만큼(거의) 맞는 것으로 바꾼다.
    고친 것·못 고친 것은 f.ctx에 [(시작, 끝, 원래, 바꾼 것 또는 None, 후보들)]로 남긴다."""
    if not CONTEXT_CHECK:
        return
    try:
        import korean_lm
        L = korean_lm.lexicon()
    except Exception as e:
        log(f"    ! 문맥 검사를 건너뜀({type(e).__name__}: {e})")
        return
    t0 = time.time()
    tol = 0.008 if low_res else 0.004
    n_fix = n_unk = 0
    from collections import Counter
    # 띄어쓰기부터(대양혹 점의 → 대양 혹점의): 낱말 경계가 바로 서야 아래 낱말 고치기가 제 낱말을 본다
    n_lat0, n_sp0 = _latin_and_spacing_fix(fits, L, tol)
    # 문서 안에서 여러 번 나온 낱말(같은 낱말이 다른 줄에서는 바르게 읽혔을 수 있다)
    doc = Counter(w for f in fits if getattr(f, "result", None) is not None for _, _, w in korean_lm.words_of(f.text))
    for f in fits:
        r = getattr(f, "result", None)
        f.ctx = []
        if r is None or not any(_is_hangul(c) for c in f.text):
            continue
        for a, b, w in korean_lm.words_of(f.text):
            if len(w) < 2 or L.known(w):
                continue
            # 문서의 다른 곳에 나온 후보를 앞으로
            cands = sorted(L.candidates(w), key=lambda t: -(t[0] + 2.0 * min(3, doc.get(t[1], 0))))[:10]
            best, tried = None, []
            text0 = f.text
            for lm, c, i in cands:
                t2 = text0[:a] + c + text0[b:]
                f.set_words(t2.split(" "))
                rr = f.refit(r["face"], r["s"], r["d"])
                if rr is None:
                    continue
                dv = rr["score"] - r["score"]
                tried.append((round(dv, 4), c))
                if dv >= -tol and (best is None or lm + 40 * dv > best[0]):
                    best = (lm + 40 * dv, c, rr, t2)
            if best is not None:
                f.set_words(best[3].split(" "))
                f.result = r = best[2]
                f.ctx.append((a, b, w, best[1], [c for _, c in sorted(tried, reverse=True)[:3]]))
                n_fix += 1
            else:
                f.set_words(text0.split(" "))
                f.ctx.append((a, b, w, None, [c for _, c in sorted(tried, reverse=True)[:3]]))
                n_unk += 1
    n_fix += _rival_fix(fits, L, tol, doc)
    n_lat, n_sp = _latin_and_spacing_fix(fits, L, tol)
    n_lat, n_sp = n_lat + n_lat0, n_sp + n_sp0
    stats["context_fixed"], stats["context_unknown"] = n_fix, n_unk
    stats["context_latin"], stats["context_spacing"] = n_lat, n_sp
    stats["context_sec"] = round(time.time() - t0, 2)
    if n_fix or n_unk or n_lat or n_sp:
        log(f"    문맥 검사: 낱말 {n_fix}개 고침, 확인이 필요한 낱말 {n_unk}개, 로마자 {n_lat}개, 띄어쓰기 {n_sp}곳 ({stats['context_sec']}s)")


def _rival_fix(fits, L, tol, doc):
    """사전에 있는 낱말이라도 잘못 읽었을 수 있다(태양→대양, 안전→안선, 변화→면화, 지키고→지기고).
    자모 하나만 다른 '훨씬 흔한 낱말'이나 '문서의 다른 곳에 더 많이 나온 낱말'을 같은 글꼴로 그려 원본 잉크와 겹쳐 보고,
    잉크가 더 잘 맞으면(문서에 더 많이 나온 쪽이면 거의 같아도) 바꾼다. 바꾼 것은 f.ctx에 남아 앱에서 되돌릴 수 있다."""
    import korean_lm
    n = 0
    for f in fits:
        r = getattr(f, "result", None)
        if r is None or not any(_is_hangul(c) for c in f.text):
            continue
        for a, b, w in korean_lm.words_of(f.text):
            if len(w) < 2 or not L.known(w) or any(x[0] == a for x in f.ctx):
                continue
            dw = doc.get(w, 0)
            cands = []
            for c, ratio in L.rivals(w):
                dc = doc.get(c, 0)
                if ratio >= 2 or dc > dw:
                    cands.append((min(dc, 3), ratio, c))
            if not cands:
                continue
            cands.sort(reverse=True)
            text0, best, tried = f.text, None, []
            for dc, ratio, c in cands[:3]:
                t2 = text0[:a] + c + text0[b:]
                f.set_words(t2.split(" "))
                rr = f.refit(r["face"], r["s"], r["d"])
                if rr is None:
                    continue
                dv = rr["score"] - r["score"]
                tried.append((round(dv, 4), c))
                support = doc.get(c, 0) > dw
                ok = dv > 0.0015 or (support and dv >= -tol) or (ratio >= 50 and dv >= -0.001)
                if ok and (best is None or dv > best[0]):
                    best = (dv, c, rr, t2)
            if best is not None:
                f.set_words(best[3].split(" "))
                f.result = r = best[2]
                f.ctx.append((a, b, w, best[1], [c for _, c in sorted(tried, reverse=True)[:3]] + [w]))
                doc[best[1]] += 1
                doc[w] -= 1
                n += 1
            else:
                f.set_words(text0.split(" "))
    return n


_AMBIG_CASE = set("COSUVWXZ")      # 대문자·소문자 모양이 같아 OCR이 자주 헷갈리는 글자
_SENT_END = (".", "!", "?", ":", ")")


def _latin_candidate(tok, at_start):
    """로마자·숫자가 섞인 낱말 하나를 모양이 닮은 글자 규칙으로 고친 후보(없으면 None).
    숫자가 더 많으면 숫자 쪽으로(O·o→0, l·I→1), 글자가 더 많으면 글자 쪽으로(0→o, 1·|→l, 5→s),
    소문자가 섞인 낱말 속의 I→l, 모양이 같은 대문자(C O S U V W X Z)→소문자, vv→w, 홀로 선 l·lt·ln→I·It·In."""
    m = re.match(r"^([^A-Za-z0-9|]*)(.*?)([^A-Za-z0-9|]*)$", tok)
    pre, w, post = m.group(1), m.group(2), m.group(3)
    if not w or any(_is_hangul(c) for c in w):
        return None
    letters = sum(c.isalpha() for c in w)
    digits = sum(c.isdigit() for c in w)
    if letters == 0:
        return None
    if digits > letters:
        nw = w.translate(str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1"}))
    else:
        cs = list(w)
        for i, c in enumerate(cs):
            if c == "0":
                cs[i] = "o"
            elif c in "1|" and letters >= 2:
                cs[i] = "l"
            elif c == "5" and letters >= 2 and 0 < i < len(cs) - 1:
                cs[i] = "s"
        nw = "".join(cs).replace("vv", "w")
        if any(c.islower() for c in nw):
            cs = list(nw)
            for i in range(len(cs)):
                if i == 0 and at_start:
                    continue
                if cs[i] == "I" and i > 0:
                    cs[i] = "l"
                elif cs[i] in _AMBIG_CASE and (i > 0 or not at_start):
                    cs[i] = cs[i].lower()
            nw = "".join(cs)
        if nw in ("l", "lt", "ln", "ls", "lf"):
            nw = ("I" if at_start or nw == "l" else "i") + nw[1:]
    if nw == w:
        return None
    return pre + nw + post


def _latin_and_spacing_fix(fits, L, tol):
    """문맥 검사 둘째: (1) 로마자 낱말의 숫자·대소문자 헷갈림, (2) 한글 띄어쓰기(붙은 두 낱말 나누기·잘못 나뉜 낱말 붙이기).
    후보마다 같은 글꼴로 다시 그려 원본과 겹쳐 보고, 원래만큼(거의) 맞을 때만 바꾼다."""
    n_lat = n_sp = 0
    for f in fits:
        r = getattr(f, "result", None)
        if r is None or not f.text.strip():
            continue
        if not hasattr(f, "ctx"):
            f.ctx = []

        def try_text(t2, bonus=0.0):
            nonlocal r
            old = f.text
            f.set_words(t2.split(" "))
            rr = f.refit(r["face"], r["s"], r["d"])
            if rr is not None and rr["score"] - r["score"] >= -tol - bonus:
                f.result = r = rr
                return True
            f.set_words(old.split(" "))
            return False

        # (1) 로마자
        toks = f.text.split(" ")
        for i, tok in enumerate(toks):
            prev = toks[i - 1] if i > 0 else ""
            # 글머리((0  ①  1.  ㉧ 같은 짧은 머리) 바로 뒤도 문장의 시작으로 본다
            at_start = i == 0 or prev.endswith(_SENT_END) or (len(prev) <= 3 and not prev.isalpha())
            c = _latin_candidate(tok, at_start)
            if c is None:
                continue
            t2 = " ".join(toks[:i] + [c] + toks[i + 1:])
            a = len(" ".join(toks[:i])) + (1 if i else 0)
            if try_text(t2, 0.004):
                f.ctx.append((a, a + len(tok), tok, c, [c]))
                toks[i] = c
                f.text = t2
                n_lat += 1
        # (2) 한글 띄어쓰기
        if L is None or not any(_is_hangul(c) for c in f.text):
            continue
        toks = f.text.split(" ")
        i = 0
        while i < len(toks):
            tok = toks[i]
            core = re.sub(r"[^가-힣]", "", tok)
            done = False
            # 붙은 낱말 나누기: 사전이 모르는 4글자 이상 한글 덩어리를, 둘 다 아는 낱말인 곳에서 나눠 본다(끝의 . , 는 떼고 본다)
            tail = tok[len(tok.rstrip(".,")):]
            body = tok[:len(tok) - len(tail)] if tail else tok
            if len(core) >= 4 and core == body and not L.known(body):
                cands = []
                for k in range(2, len(body) - 1):
                    l_, r_ = body[:k], body[k:]
                    if L.known(l_) and L.known(r_):
                        cands.append((L.score(l_) + L.score(r_), k))
                for _, k in sorted(cands, reverse=True)[:4]:
                    t2 = " ".join(toks[:i] + [tok[:k], tok[k:]] + toks[i + 1:])
                    # 원래 덩어리는 사전이 모르고 두 쪽은 다 아는 낱말 → 띄어쓰기가 촘촘한 원본이라 조금 덜 맞아도 받는다
                    if try_text(t2, 0.008):
                        a = len(" ".join(toks[:i])) + (1 if i else 0)
                        f.ctx.append((a, a + len(tok), tok, tok[:k] + " " + tok[k:], []))
                        toks[i:i + 1] = [tok[:k], tok[k:]]
                        f.text = t2
                        n_sp += 1
                        done = True
                        break
            # 띄어쓰기 자리가 한 글자 밀린 것(대양혹 점의 → 대양 혹점의, 흑점외면 화를 → 흑점외 면화를): 경계를 한 글자 옮기면
            # 모르는 낱말이 없어지고 두 쪽 다 아는 낱말일 때(뒤의 낱말 고치기가 이어서 태양·흑점의·변화를로 고친다)
            if not done and i + 1 < len(toks):
                nxt = toks[i + 1]
                ntail = nxt[len(nxt.rstrip(".,")):]
                nb = nxt[:len(nxt) - len(ntail)] if ntail else nxt
                if re.fullmatch(r"[가-힣]{2,}", tok) and re.fullmatch(r"[가-힣]{2,}", nb) and not (L.known(tok) and L.known(nb)):
                    for l_, r_ in ((tok[:-1], tok[-1] + nb), (tok + nb[0], nb[1:])):
                        if len(l_) >= 1 and len(r_) >= 2 and L.known(l_) and L.known(r_):
                            t2 = " ".join(toks[:i] + [l_, r_ + ntail] + toks[i + 2:])
                            if try_text(t2, 0.006):
                                a = len(" ".join(toks[:i])) + (1 if i else 0)
                                f.ctx.append((a, a + len(tok) + 1 + len(nxt), tok + " " + nxt, l_ + " " + r_ + ntail, []))
                                toks[i:i + 2] = [l_, r_ + ntail]
                                f.text = t2
                                n_sp += 1
                                done = True
                                break
            # 잘못 나뉜 낱말 붙이기: 이웃한 두 한글 덩어리 가운데 하나라도 모르는 낱말이고, 붙이면 아는 낱말일 때
            if not done and i + 1 < len(toks):
                nxt = toks[i + 1]
                a_ok = re.fullmatch(r"[가-힣]+", tok) and re.fullmatch(r"[가-힣]+[.,]?", nxt)
                both = L.known(tok) and L.known(nxt.rstrip(".,"))
                if a_ok and L.known((tok + nxt).rstrip(".,")) and (not both or len(tok) + len(nxt.rstrip(".,")) >= 4):
                    t2 = " ".join(toks[:i] + [tok + nxt] + toks[i + 2:])
                    # 둘 다 아는 낱말(유전 / 자가)이면 그림이 원래보다 나빠지지 않을 때만 붙인다
                    if try_text(t2, -tol if both else 0.0):
                        a = len(" ".join(toks[:i])) + (1 if i else 0)
                        f.ctx.append((a, a + len(tok) + 1 + len(nxt), tok + " " + nxt, tok + nxt, []))
                        toks[i:i + 2] = [tok + nxt]
                        f.text = t2
                        n_sp += 1
                        continue
            i += 1
    return n_lat, n_sp


def decide_locl(fits):
    """문서가 '한국어용 글리프 대체(locl·calt)'를 쓰는 방식으로 조판됐는지, 아닌지를 정한다.
    잘 맞은 한글 줄들을 두 방식으로 각각 그려 보고, 전체적으로 더 잘 겹치는 쪽을 문서 전체에 적용한다."""
    global KO_LOCL
    if not RAQM:  # 단순 조판에는 글리프 대체가 없다
        KO_LOCL = False
        return
    ko = [f for f in fits if f.lang == "ko" and getattr(f, "result", None) and f.result["score"] >= 0.85]
    if not ko:
        return
    alt = []
    KO_LOCL = False
    for f in ko:
        f._ref = {}
        alt.append(f.fine(f.result["face"]))
    gain = sum(len(f.text) * ((a["score"] if a else 0) - f.result["score"]) for f, a in zip(ko, alt)) / sum(len(f.text) for f in ko)
    if gain > 0.002:
        for f in fits:
            if f.lang == "ko":
                f._ref = {}
                if getattr(f, "result", None):
                    f.result = f.fine(f.result["face"]) or f.result
    else:
        KO_LOCL = True
        for f in ko:
            f._ref = {}
    return gain


LAYOUT_SNAP = True
SMALL_TEXT_PX = 26  # 이보다 낮은 줄은 OCR에 밝기 그림을 준다(색으로 뽑은 잉크는 작으면 뭉개진다)
BLOCK_UNIFY = True  # 한 글상자 안의 줄은 글꼴·크기·색을 맞춘다(분명히 다를 때만 따로)
HAND_SPLIT = True


def blank_fills(comps, cand, u, W, extra=(), cmap=None, gray=None):
    """빈칸 밑줄(가늘고 긴 가로 조각, 또는 옅은 선으로 먼저 뽑힌 가로선 extra=[(x0, x1, y)]) 바로 위,
    밑줄 폭 안에 들어앉은 조각들의 번호. comps 행: [번호, x, y, w, h, 넓이]"""
    hs = comps[cand, 4]
    if len(hs) < 10:
        return np.zeros(0, np.int64)
    big_h = hs[hs >= 4 * u]
    h0 = float(np.percentile(big_h, 80)) if len(big_h) >= 5 else float(np.median(hs))  # 글자 한 자 높이쯤
    x, y, w, h = comps[:, 1], comps[:, 2], comps[:, 3], comps[:, 4]
    thin = np.where((h <= max(4, 3 * u)) & (w >= 4 * h) & (w <= 0.35 * W))[0]
    thin = thin[thin != 0]
    # 끊긴 밑줄 조각을 잇는다(같은 높이, 틈이 좁으면)
    segs = sorted([[float(x[k]), float(x[k] + w[k]), float(y[k] + h[k] / 2)] for k in thin], key=lambda t: (round(t[2] / 3), t[0]))
    merged = []
    for sg in segs:
        if merged and abs(merged[-1][2] - sg[2]) <= 2 and sg[0] - merged[-1][1] <= 6 * u:
            merged[-1][1] = max(merged[-1][1], sg[1])
        else:
            merged.append(list(sg))
    lines = [tuple(m) for m in merged if m[1] - m[0] >= max(18 * u, 1.5 * h0)] + \
            [(a, b, yy) for a, b, yy in extra if b - a >= max(18 * u, 1.5 * h0)]
    out = set()
    flat_ = (h <= max(4, 3 * u)) & (w >= 4 * h)
    idx = np.where(cand & ~flat_)[0]
    cx = x[idx] + w[idx] / 2
    for lx0, lx1, uy in lines:
        ux0, ux1, ulen = lx0 - 0.4 * h0, lx1 + 0.4 * h0, lx1 - lx0
        inside = idx[(cx >= lx0) & (cx <= lx1) & (x[idx] >= ux0) & (x[idx] + w[idx] <= ux1) &
                     (y[idx] + h[idx] <= uy + 3 * u) & (y[idx] >= uy - 2.3 * h0) & (y[idx] + h[idx] >= uy - 1.8 * h0)]
        # 밑줄 폭에 견주어 너무 많이 차 있으면(밑줄 친 인쇄 글귀) 빼지 않는다 … 빈칸은 대개 듬성듬성 쓴다
        if len(inside) and (w[inside].sum() <= 0.95 * ulen):
            out.update(int(i) for i in inside)
    if out and cmap is not None and gray is not None:
        # 인쇄 글자(진함)는 남기고 연필처럼 옅은 것만: 조각마다 가장 진한 쪽(하위 20%) 밝기를 인쇄 글자들과 견준다
        def dark_of(i):
            _, x_, y_, w_, h_, _ = comps[i]
            px = gray[y_:y_ + h_, x_:x_ + w_][cmap[y_:y_ + h_, x_:x_ + w_] == i]
            return float(np.percentile(px, 20)) if len(px) else 255.0
        ref_ids = np.where(cand)[0]
        if len(ref_ids) > 400:
            ref_ids = ref_ids[np.linspace(0, len(ref_ids) - 1, 400).astype(int)]
        ref = float(np.median([dark_of(i) for i in ref_ids if i not in out] or [0.0]))
        paper = float(np.percentile(gray, 90))
        cut = ref + 0.3 * (paper - ref)
        out = {i for i in out if dark_of(i) > cut}
    return np.array(sorted(out), np.int64)


def regularize_layout(texts, u, stats):
    """워드 문서처럼: 줄마다 따로 놓인 글자 상자를 문서의 틀에 맞춘다.
    - 들여쓰기: 줄 시작 위치(펜 원점)를 모아 몇 단계로 묶고, 같은 단계의 줄은 같은 x에서 시작하게 한다
      ((1), ㄱ., 가., 1. 같은 머리가 같은 자리에 선다)
    - 크기: 크기가 6% 안에 모인 줄들은 한 크기로(글꼴이 달라도 — 기본 글꼴로 바꾼 줄 포함)
    - 줄 간격: 같은 단(가로 겹침)·같은 크기의 줄들이 거의 같은 간격으로 이어지면 그 간격에 딱 맞춘다
    움직임은 작을 때만(들여쓰기 0.45em, 줄 간격 0.2줄 안) 한다 — 원래 자리와 크게 다르면 그대로 둔다."""
    els = [e for e in texts if e.get("fit") is not None]
    if len(els) < 3:
        return
    sizes = np.float32([e["size"] for e in els])
    em = float(np.median(sizes))

    # 1) 크기: 6% 안의 무리
    order = np.argsort(sizes)
    groups, cur = [], [order[0]]
    for i in order[1:]:
        if sizes[i] <= 1.06 * sizes[cur[0]]:
            cur.append(i)
        else:
            groups.append(cur); cur = [i]
    groups.append(cur)
    n_size = 0
    for g in groups:
        if len(g) < 3:
            continue
        w = np.float32([len(els[i]["text"]) for i in g])
        o = np.argsort(sizes[g])
        c = np.cumsum(w[o])
        med = float(sizes[g][o][np.searchsorted(c, c[-1] / 2)])
        for i in g:
            e = els[i]
            if abs(e["size"] - med) <= 0.005 * med:
                continue
            # 크기만 바꾸면 줄 폭이 원본과 달라진다 → 띄어쓰기 폭(wsp)으로 원래 폭을 지킨다.
            # 띄어쓰기가 없는 줄은 폭이 2% 넘게 달라지면 크기를 그대로 둔다.
            nsp = e["text"].count(" ")
            k = med / e["size"]
            try:
                tw = t_len(e["face"].pil(e["size"]), e["text"].replace(" ", ""), e.get("lang"))
            except Exception:
                tw = None
            if nsp == 0:
                if abs(k - 1) > 0.02:
                    continue
            elif tw is not None:
                wsp = e.get("wsp", 0.0) + tw * (1 - k) / nsp
                if wsp < -0.12 * med:
                    continue
                e["wsp"] = wsp
            e["size"] = med
            n_size += 1

    # 2) 들여쓰기: 줄 시작 x를 묶는다
    xs = np.float32([e["x"] for e in els])
    tol = max(3.0 * u, 0.45 * em)
    o = np.argsort(xs)
    clusters, cur = [], [o[0]]
    for i in o[1:]:
        if xs[i] - xs[cur[-1]] <= tol * 0.6:
            cur.append(i)
        else:
            clusters.append(cur); cur = [i]
    clusters.append(cur)
    n_ind, levels = 0, 0
    for c in clusters:
        if len(c) < 2:
            continue
        levels += 1
        # 가장 흔한 자리(가중 중앙값)로
        cx = float(np.median(xs[c]))
        for i in c:
            if 0.3 < abs(els[i]["x"] - cx) <= tol:
                els[i]["x"] = cx
                n_ind += 1

    # 3) 줄 간격: 같은 단·같은 크기의 줄들을 위에서 아래로
    def span(e):
        f = e["fit"]
        return f.x0, f.x0 + f.W
    n_pitch = 0
    used = set()
    idx = sorted(range(len(els)), key=lambda i: els[i]["y"])
    for i in idx:
        if i in used:
            continue
        run = [i]
        a0, a1 = span(els[i])
        for j in idx:
            if j in used or j in run or els[j]["y"] <= els[run[-1]]["y"]:
                continue
            b0, b1 = span(els[j])
            same_col = min(a1, b1) - max(a0, b0) > 0.2 * min(a1 - a0, b1 - b0) or abs(els[j]["x"] - els[i]["x"]) < tol
            if not same_col or abs(els[j]["size"] - els[i]["size"]) > 0.06 * els[i]["size"]:
                continue
            gap = els[j]["y"] - els[run[-1]]["y"]
            if gap > 2.6 * els[i]["size"]:
                break
            if len(run) >= 2:
                p = els[run[-1]]["y"] - els[run[-2]]["y"]
                if abs(gap - p) > 0.18 * p:
                    break
            run.append(j)
        if len(run) < 3:
            continue
        ys = np.float64([els[k]["y"] for k in run])
        kk = np.arange(len(run), dtype=np.float64)
        pitch, y0 = np.polyfit(kk, ys, 1)
        fit = y0 + pitch * kk
        if np.abs(fit - ys).max() > 0.2 * pitch:
            continue
        for k, yy in zip(run, fit):
            if abs(els[k]["y"] - yy) > 0.3:
                els[k]["y"] = float(yy)
                n_pitch += 1
            used.add(k)
    stats.update(indent_levels=levels, indent_snapped=n_ind, pitch_snapped=n_pitch, size_snapped=n_size)


def find_tables(rules, u):
    """표 찾기(1035, 사용자: "표는 진짜 표로 인식해서 안에 글상자를"): 선 찾기에서 나온 곧은 가로·세로 선(테두리 상자의 네 변 포함)이
    서로 이어져 격자(가로 경계 3개 이상 × 세로 경계 3개 이상)를 이루는 곳.
    칸은 격자의 한 칸, 사이 선이 없는 이웃 칸은 합친다(가로·세로 병합). 돌려주는 값:
    [dict(bbox, rows=[y…], cols=[x…], cells=[[x0,y0,x1,y1]…], parts={rules 번호…})]"""
    tol = max(3.0, 4.0 * u)
    hs, vs = [], []   # 가로: (x0, x1, y, k) / 세로: (y0, y1, x, k)
    for k, e in enumerate(rules):   # 옅은 괘선(shape가 아닌 선)도 표의 선일 수 있다 — 모눈 종이는 아래에서 글자 든 칸 수로 거른다
        if e["type"] == "line":
            if abs(e["y1"] - e["y2"]) < 1.5:
                hs.append((min(e["x1"], e["x2"]), max(e["x1"], e["x2"]), 0.5 * (e["y1"] + e["y2"]), k))
            elif abs(e["x1"] - e["x2"]) < 1.5:
                vs.append((min(e["y1"], e["y2"]), max(e["y1"], e["y2"]), 0.5 * (e["x1"] + e["x2"]), k))
        elif e["type"] == "rect" and not e.get("rx") and (e.get("stroke") is not None or min(e["w"], e["h"]) < 2 * tol):
            x, y, w, h = e["x"], e["y"], e["w"], e["h"]
            if min(w, h) < 2 * tol:   # 아주 얇은 '상자'는 선 하나
                if w >= h:
                    hs.append((x, x + w, y + h / 2, k))
                else:
                    vs.append((y, y + h, x + w / 2, k))
            else:
                hs += [(x, x + w, y, k), (x, x + w, y + h, k)]
                vs += [(y, y + h, x, k), (y, y + h, x + w, k)]
    if len(hs) < 3 or len(vs) < 3:
        return []
    n = len(hs) + len(vs)
    par = list(range(n))

    def root(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i, (x0, x1, y, _) in enumerate(hs):
        for j, (y0, y1, x, _) in enumerate(vs):
            if x0 - tol <= x <= x1 + tol and y0 - tol <= y <= y1 + tol:
                par[root(i)] = root(len(hs) + j)
    comps = defaultdict(list)
    for i in range(n):
        comps[root(i)].append(i)

    def clus(vals):
        out = []
        for v in sorted(vals):
            if out and v - out[-1][-1] <= tol:
                out[-1].append(v)
            else:
                out.append([v])
        return [float(np.mean(c)) for c in out]
    tables = []
    for idx in comps.values():
        H_ = [hs[i] for i in idx if i < len(hs)]
        V_ = [vs[i - len(hs)] for i in idx if i >= len(hs)]
        ys, xs = clus([h[2] for h in H_]), clus([v[2] for v in V_])
        if len(ys) < 3 or len(xs) < 3:
            continue
        W_, Ht = xs[-1] - xs[0], ys[-1] - ys[0]
        if W_ < 20 * u or Ht < 10 * u:
            continue
        # 세로 경계 x를 (ya..yb) 가운데에서 덮는 세로선이 있나 / 가로 경계 y를 (xa..xb) 가운데에서 덮는 가로선이 있나
        def vsep(x, ya, yb):
            m = 0.5 * (ya + yb)
            return any(abs(v[2] - x) <= tol and v[0] - tol <= m <= v[1] + tol for v in V_)

        def hsep(y, xa, xb):
            m = 0.5 * (xa + xb)
            return any(abs(h[2] - y) <= tol and h[0] - tol <= m <= h[1] + tol for h in H_)
        R, C = len(ys) - 1, len(xs) - 1
        cp = list(range(R * C))

        def croot(i):
            while cp[i] != i:
                cp[i] = cp[cp[i]]
                i = cp[i]
            return i
        for r in range(R):
            for c in range(C):
                if c + 1 < C and not vsep(xs[c + 1], ys[r], ys[r + 1]):
                    cp[croot(r * C + c)] = croot(r * C + c + 1)
                if r + 1 < R and not hsep(ys[r + 1], xs[c], xs[c + 1]):
                    cp[croot(r * C + c)] = croot((r + 1) * C + c)
        cells = defaultdict(list)
        for i in range(R * C):
            cells[croot(i)].append(i)
        rects = []
        for g in cells.values():
            rr = [i // C for i in g]
            cc = [i % C for i in g]
            rects.append([xs[min(cc)], ys[min(rr)], xs[max(cc) + 1], ys[max(rr) + 1]])
        if len(rects) < 4 or len(rects) > 400:   # 칸이 셋 이하(테두리 상자 + 선 하나 등)나 너무 많으면(모눈) 표로 보지 않는다
            continue
        rects.sort(key=lambda b: (b[1], b[0]))
        parts = {h[3] for h in H_} | {v[3] for v in V_}
        tables.append(dict(bbox=[xs[0], ys[0], xs[-1], ys[-1]], rows=ys, cols=xs, cells=rects, parts=parts))
    return tables


def find_blocks(boxes, rects, hlines):
    """글자 줄들을 '글상자'로 묶는다(워드 문서의 문단·글상자처럼).
    boxes: 줄 상자 [(x0, y0, x1, y1)], rects: 테두리 상자 [(x0, y0, x1, y1)], hlines: 가로선 [(x0, y, x1)]
    - 줄마다 자기를 감싸는 가장 작은 테두리 상자(frame)를 찾는다. 다른 상자에 든 줄끼리는 묶지 않는다
    - 같은 높이에 나란한 줄(띄어 쓴 '점수  /5')과, 바로 아래 줄(줄 간격이 줄 높이 0.9배 안, 가로로 겹치거나 왼쪽이 맞음)을 묶는다
    - 크기가 크게 다른 줄(제목과 본문)이나 사이에 가로선이 있는 줄은 묶지 않는다
    돌려주는 값: [dict(lines=[줄 번호…], frame=상자 번호|None)]"""
    n = len(boxes)
    frame = [None] * n
    for i, b in enumerate(boxes):
        tol = 0.3 * (b[3] - b[1])
        best = None
        for k, r in enumerate(rects):
            if b[0] >= r[0] - tol and b[1] >= r[1] - tol and b[2] <= r[2] + tol and b[3] <= r[3] + tol:
                a = (r[2] - r[0]) * (r[3] - r[1])
                if best is None or a < best[0]:
                    best = (a, k)
        frame[i] = best[1] if best else None
    blocks = []
    for i in sorted(range(n), key=lambda i: (boxes[i][1], boxes[i][0])):
        b = boxes[i]
        h = b[3] - b[1]
        best = None
        for bi, B in enumerate(blocks):
            if B["frame"] != frame[i]:
                continue
            hl = float(np.median([boxes[j][3] - boxes[j][1] for j in B["lines"]]))
            if abs(h - hl) > 0.35 * max(h, hl):
                continue
            # (가) 같은 줄에 나란히
            for j in B["lines"]:
                c = boxes[j]
                if min(b[3], c[3]) - max(b[1], c[1]) > 0.5 * min(h, c[3] - c[1]):
                    gap = max(c[0] - b[2], b[0] - c[2])
                    if gap < 1.5 * max(h, hl) and (best is None or gap < best[0]):
                        best = (gap, bi)
            # (나) 바로 아래 줄
            above = [j for j in B["lines"] if boxes[j][3] <= b[1] + 0.35 * h]
            if not above:
                continue
            L = boxes[max(above, key=lambda j: boxes[j][3])]
            gap = b[1] - L[3]
            if gap > 0.9 * max(h, hl):
                continue
            x0 = min(boxes[j][0] for j in B["lines"])
            x1 = max(boxes[j][2] for j in B["lines"])
            ov = min(b[2], x1) - max(b[0], x0)
            if ov < 0.3 * min(b[2] - b[0], x1 - x0) and abs(b[0] - x0) > 2 * h:
                continue
            cut = any(L[3] - 2 <= y <= b[1] + 2 and min(xb, b[2]) - max(xa, b[0]) > 0.5 * (b[2] - b[0])
                      for xa, y, xb in hlines)
            if cut:
                continue
            if best is None or gap < best[0]:
                best = (gap, bi)
        if best is None:
            blocks.append(dict(lines=[i], frame=frame[i]))
        else:
            blocks[best[1]]["lines"].append(i)
    return blocks


def unify_blocks(blocks, fits, texts, stats):
    """한 글상자 안의 글자 줄은 글꼴·크기·색이 분명히 다르지 않으면 하나로 맞춘다.
    - 글꼴: 글상자에서 가장 많이(글자 수×일치도) 쓰인 글꼴로 다른 줄도 그려 보고, 겹침이 거의 줄지 않으면(글자 수에 따른 여유 안) 바꾼다.
      제 글꼴이 그보다 뚜렷이 더 잘 맞는 줄(굵은 제목 등)은 그대로 둔다
    - 크기: 같은 글꼴이 된 줄들의 크기가 5% 안이면 가운데값으로(줄 폭이 맞게 띄어쓰기만 다시 맞춘다)
    - 색: 색 차이가 작으면(Lab 거리 20 안) 한 색으로"""
    by_fit = {id(el["fit"]): el for el in texts}
    n_font = n_size = n_col = 0
    for B in blocks:
        els = [by_fit[id(fits[j])] for j in B["lines"] if id(fits[j]) in by_fit]
        if len(els) < 2:
            continue
        w = defaultdict(float)
        for el in els:
            w[el["face"]] += len(el["text"].replace(" ", "")) * max(0.1, el["score"])
        dom, dw = max(w.items(), key=lambda kv: kv[1])
        if dw >= 0.4 * sum(w.values()):
            for el in els:
                if el["face"] is dom:
                    continue
                f = el["fit"]
                n_ch = max(1, len(el["text"].replace(" ", "")))
                # 기본 글꼴로 대신 그린 줄(맞는 글꼴을 못 찾은 줄)은 제 글꼴에 매달릴 까닭이 적다 → 더 너그럽게
                tol = 0.03 + 0.1 / math.sqrt(n_ch) + (0.05 if el.get("fallback") else 0.0)
                if not face_ok(dom, set(scripts_of(el["text"])), el["text"]):
                    continue
                rr = f.fine(dom)
                if rr is not None and rr["score"] >= el["score"] - tol:
                    el.update(face=dom, size=rr["size"], x=rr["x"], y=rr["y"], wsp=rr["wsp"], score=rr["score"])
                    f.result = rr
                    n_font += 1
            same = [el for el in els if el["face"] is dom]
            if len(same) >= 2:
                sz = np.float32([el["size"] for el in same])
                med = float(np.median(sz))
                for el in same:
                    # 크기 맞추기는 5% 안에서만(그보다 다르면 정말 다른 크기로 본다)
                    if abs(el["size"] - med) > 0.003 * med and abs(el["size"] - med) <= 0.05 * med:
                        f = el["fit"]
                        s = med / REF
                        d = f.implied_delta(dom, s) if f.nsp else 0.0
                        rr = f.refit(dom, s, d)
                        n_ch = max(1, len(el["text"].replace(" ", "")))
                        if rr is not None and rr["score"] >= el["score"] - (0.01 + 0.04 / math.sqrt(n_ch)):
                            el.update(size=rr["size"], x=rr["x"], y=rr["y"], wsp=rr["wsp"], score=rr["score"])
                            f.result = rr
                            n_size += 1
        cols = np.array([to_lab(np.asarray(el["bgr"], np.uint8)[None, None])[0, 0] for el in els], np.float32)
        wts = np.float32([len(el["text"]) for el in els])
        # 무채색 잉크끼리의 밝기 차이는 대부분 재는 오차다(획 굵기·흐림에 따라 같은 검정이 회색으로 재진다) → 밝기 차이는 반만 친다.
        # 글상자에서 글자 수로 가장 많이 쓰인 색을 고르고, 그 색과 가까운 줄은 모두 그 색으로(한 문단 안에서 회색·검정 줄이 섞이던 것)
        neu = np.hypot(cols[:, 1], cols[:, 2]) < np.where(cols[:, 0] < 50, 22, 14)

        def cdist(i, j):
            if neu[i] and neu[j]:
                return 0.5 * abs(float(cols[i, 0] - cols[j, 0]))
            return float(np.linalg.norm(cols[i] - cols[j]))
        n_ = len(els)
        sup = [sum(wts[j] for j in range(n_) if cdist(i, j) < 12) for i in range(n_)]
        k0 = int(np.argmax(sup))
        grp = [j for j in range(n_) if cdist(k0, j) < 12]
        c0 = (cols[grp] * wts[grp, None]).sum(0) / wts[grp].sum()
        c = snap_color(c0, True)
        if neu[k0] and not np.asarray(els[k0]["bgr"]).any():
            c = np.array([0, 0, 0], np.uint8)   # 본문이 이미 검정으로 맞춰졌다
        for j, el in enumerate(els):
            if cdist(k0, j) < 30 and not np.array_equal(np.asarray(el["bgr"]), np.asarray(c)):
                el["bgr"] = c
                n_col += 1
    stats.update(blocks=len(blocks), block_font_unified=n_font, block_size_unified=n_size, block_color_unified=n_col)


def harmonize(fits):
    # 크기·띄어쓰기 합의: 같은 글꼴이고 크기가 4% 안에 모인 줄들은 한 문단의 줄들로 보고 값을 통일한다.
    # 줄 하나만으로는 '글자가 조금 작다'와 '띄어쓰기가 조금 좁다'를 가르기 어렵지만, 크기를 함께 정하고 나면
    # 줄 폭(가장 정확히 잴 수 있는 값)에서 띄어쓰기를 역산할 수 있다.
    def wmedian(v, w):
        o = np.argsort(v)
        c = np.cumsum(np.asarray(w, np.float64)[o])
        return float(np.asarray(v)[o][np.searchsorted(c, c[-1] / 2)])

    by_face = defaultdict(list)
    for i, f in enumerate(fits):
        if getattr(f, "result", None):
            by_face[f.result["face"]].append(i)
    for fc, ids in by_face.items():
        ids.sort(key=lambda i: fits[i].result["s"])
        groups = [[ids[0]]]
        for i in ids[1:]:
            if fits[i].result["s"] <= 1.04 * fits[groups[-1][0]].result["s"]:
                groups[-1].append(i)
            else:
                groups.append([i])
        for g in groups:
            if len(g) < 2:
                continue
            s_c = wmedian([fits[i].result["s"] for i in g], [len(fits[i].text) for i in g])
            d_own = {i: fits[i].implied_delta(fc, s_c) if fits[i].nsp else 0.0 for i in g}
            sp = [i for i in g if fits[i].nsp]
            d_c = wmedian([d_own[i] for i in sp], [fits[i].nsp for i in sp]) if sp else 0.0
            if abs(d_c) < 0.02 * REF:
                d_c = 0.0
            for i in g:
                d = d_own[i]
                if fits[i].nsp and abs(d - d_c) < 1.5 / (s_c * fits[i].nsp) + 0.01 * REF:
                    d = d_c  # 문단 공통값과 측정 오차 안에서 같다(양쪽 정렬처럼 줄마다 다른 경우는 제 값을 유지)
                elif abs(d) < 0.035 * REF:
                    d = 0.0
                new = fits[i].refit(fc, s_c, d)
                if new and new["score"] >= fits[i].result["score"] - (0.012 + 0.05 / math.sqrt(max(1, len(fits[i].text)))):
                    fits[i].result = new


# ─────────────────────────────────────────────────────────────────────────────
# 5. 도형: 가설을 그려 보고 맞으면 기본 도형으로
# ─────────────────────────────────────────────────────────────────────────────
SS = 4  # 도형 마스크 슈퍼샘플 배율


def _poly(big, pts, val=255):
    """연속 좌표의 다각형을 SS배 캔버스에 채운다(여러 개면 even-odd)."""
    polys = pts if isinstance(pts, list) else [pts]
    cv2.fillPoly(big, [np.round((np.asarray(q, np.float64) * SS - 0.5) * 8).astype(np.int32) for q in polys], val,
                 lineType=cv2.LINE_8, shift=3)


def rrect_pts(x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    if r < 0.3:
        return np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], np.float64)
    out = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        a = np.radians(np.linspace(a0, a0 + 90, 10))
        out.append(np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], 1))
    return np.vstack(out)


def ellipse_pts(cx, cy, rx, ry, ang=0.0, n=96):
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    p = np.stack([rx * np.cos(a), ry * np.sin(a)], 1)
    t = math.radians(ang)
    R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
    return p @ R.T + [cx, cy]


def shape_mask(el, shape, ox=0.0, oy=0.0):
    """도형 하나를 0..255 알파 마스크로 그린다(검증·미리보기 공용)."""
    m = np.zeros((shape[0] * SS, shape[1] * SS), np.uint8)
    t, sw = el["type"], el.get("sw", 0.0)
    o = np.array([ox, oy])

    def filled_or_stroked(outer, inner):
        if el.get("stroke") is None:
            _poly(m, outer(0.0) - o)
        else:
            _poly(m, outer(sw / 2) - o)
            inn = inner(sw / 2)
            if inn is not None:
                _poly(m, inn - o, 0)
    if t == "rect":
        x, y, w, h, r = el["x"], el["y"], el["w"], el["h"], el.get("rx", 0.0)
        filled_or_stroked(lambda g: rrect_pts(x - g, y - g, w + 2 * g, h + 2 * g, r + g if r > 0.3 else 0),
                          lambda g: rrect_pts(x + g, y + g, w - 2 * g, h - 2 * g, max(0, r - g))
                          if w > 2 * g and h > 2 * g else None)
    elif t == "ellipse":
        cx, cy, rx, ry, a = el["cx"], el["cy"], el["rx"], el["ry"], el.get("angle", 0.0)
        filled_or_stroked(lambda g: ellipse_pts(cx, cy, rx + g, ry + g, a),
                          lambda g: ellipse_pts(cx, cy, rx - g, ry - g, a) if rx > g and ry > g else None)
    elif t == "line":
        p1, p2 = np.array([el["x1"], el["y1"]]), np.array([el["x2"], el["y2"]])
        d = p2 - p1
        L = np.linalg.norm(d) + 1e-9
        nrm = np.array([-d[1], d[0]]) / L * sw / 2
        if el.get("dash"):  # 점선: 토막마다 그린다
            on, off = el["dash"]
            a = 0.0
            while a < L:
                q1, q2 = p1 + d * (a / L), p1 + d * (min(L, a + on) / L)
                _poly(m, np.array([q1 + nrm, q2 + nrm, q2 - nrm, q1 - nrm]) - o)
                a += on + off
        else:
            _poly(m, np.array([p1 + nrm, p2 + nrm, p2 - nrm, p1 - nrm]) - o)
    elif t == "path":
        polys = [flatten_subpath(sp) - o for sp in el["subpaths"]]
        polys = [q for q in polys if len(q) >= 3]
        if polys:
            _poly(m, polys)
    return cv2.resize(m, (shape[1], shape[0]), interpolation=cv2.INTER_AREA)


def _agree(M, R):
    """1px 오차를 허용한 일치도(가는 선도 공정하게)와 IoU."""
    k = np.ones((3, 3), np.uint8)
    a = (M & cv2.dilate(R, k)).sum() / max(1, M.sum())
    b = (R & cv2.dilate(M, k)).sum() / max(1, R.sum())
    return min(a, b), (M & R).sum() / max(1, (M | R).sum())


def fit_primitive(M, u):
    """이진 마스크 M(여백 포함)에 기본 도형을 맞춰 본다. 맞으면 요소 목록, 아니면 None."""
    cnts, _ = cv2.findContours(M, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    cnt = max(cnts, key=len)
    x, y, bw, bh = cv2.boundingRect(cnt)
    A = int(M.sum())
    filled = np.zeros_like(M)
    cv2.drawContours(filled, [cnt], -1, 1, cv2.FILLED)
    Ao = int(filled.sum())
    hn, hcc, hst, _ = cv2.connectedComponentsWithStats(filled & (1 - M), 4)
    holes = [hst[i] for i in range(1, hn) if hst[i][4] >= max(6, 0.004 * Ao)]
    # 글자를 뺀 자국(색 칸 안의 글자 모양 구멍들): 작은 구멍 여럿은 메우고 맞춘다. 안 메우면 구멍 사이 띠를 '굵은 선'으로
    # 잘못 맞춰 둥근 모서리 칸이 각진 띠가 된다(diag10 노란 '문의' 칸)
    if holes and all(h_[4] < 0.03 * Ao for h_ in holes) and sum(h_[4] for h_ in holes) < 0.3 * Ao:
        M = filled.copy()
        A = Ao
        holes = []
    cands = []

    def r_of():
        r = math.sqrt(max(0.0, bw * bh - Ao) / (4 - math.pi))
        return 0.0 if r < max(2.0, 2.5 * u) else min(r, bw / 2, bh / 2)

    if not holes:
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(cnt)
        lng, sht = max(rw, rh) + 1, min(rw, rh) + 1
        # 아주 굵은 띠(두께가 글자 높이쯤 넘음)는 선이 아니라 칸이다 — 선 후보에서 뺀다(노란 '문의' 칸이 각진 띠가 됐다)
        if lng >= 5 * sht and lng >= 10 * u and A >= 0.75 * lng * sht and sht <= max(8.0, 20 * u):
            th = math.radians(ang if rw >= rh else ang + 90)
            dx, dy = math.cos(th) * lng / 2, math.sin(th) * lng / 2
            sw = A / lng
            if abs(dy) < max(0.6, 0.004 * lng):
                cands.append(dict(type="line", x1=x, y1=y + bh / 2, x2=x + bw, y2=y + bh / 2, sw=A / bw, stroke=1))
            elif abs(dx) < max(0.6, 0.004 * lng):
                cands.append(dict(type="line", x1=x + bw / 2, y1=y, x2=x + bw / 2, y2=y + bh, sw=A / bh, stroke=1))
            else:
                cands.append(dict(type="line", x1=cx + .5 - dx, y1=cy + .5 - dy, x2=cx + .5 + dx, y2=cy + .5 + dy,
                                  sw=sw, stroke=1))
        r = r_of()
        round_ = r > 0.42 * min(bw, bh) and abs(bw - bh) < 0.1 * max(bw, bh)  # 사실상 원 → 타원 후보에 맡긴다
        if not round_:
            cands.append(dict(type="rect", x=x, y=y, w=bw, h=bh, rx=r))
        cands.append(dict(type="ellipse", cx=x + bw / 2, cy=y + bh / 2, rx=bw / 2, ry=bh / 2))
        if len(cnt) >= 12 and min(bw, bh) >= 8:
            (ex, ey), (ea, eb), eang = cv2.fitEllipse(cnt)
            if abs((eang + 45) % 90 - 45) > 4 and max(ea, eb) < 2 * max(bw, bh):
                cands.append(dict(type="ellipse", cx=ex + .5, cy=ey + .5, rx=ea / 2 + .5, ry=eb / 2 + .5, angle=eang))
    elif len(holes) == 1 and holes[0][4] >= 0.25 * Ao:
        hx, hy, hw, hh, _ = holes[0]
        gaps = np.array([hx - x, hy - y, x + bw - hx - hw, y + bh - hy - hh], np.float64)
        t = float(np.median(gaps))
        r = r_of()
        not_round = not (r > 0.42 * min(bw, bh) and abs(bw - bh) < 0.1 * max(bw, bh))
        if t >= 1 and np.abs(gaps - t).max() <= max(1.5, 0.4 * t):
            if not_round:
                cands.append(dict(type="rect", x=x + t / 2, y=y + t / 2, w=bw - t, h=bh - t,
                                  rx=max(0.0, r - t / 2) if r else 0.0, sw=t, stroke=1))
            cands.append(dict(type="ellipse", cx=x + bw / 2, cy=y + bh / 2, rx=(bw - t) / 2, ry=(bh - t) / 2,
                              sw=t, stroke=1))
        elif t >= 1 and not_round and np.abs(gaps - t).max() <= max(2.5, 0.9 * t):
            # 손으로 그렸거나 번진 상자: 변마다 굵기가 조금씩 달라도 직사각형으로 본다(굵기는 가운데값)
            cands.append(dict(type="rect", x=x + t / 2, y=y + t / 2, w=bw - t, h=bh - t,
                              rx=max(0.0, r - t / 2) if r else 0.0, sw=t, stroke=1))
    best = None
    for el in cands:
        ag, iou = _agree(M, (shape_mask(el, M.shape) >= 128).astype(np.uint8))
        if el["type"] == "rect" and el.get("rx", 0) > 0 and not el.get("stroke"):
            # 둥근 모서리 반지름은 넓이로 어림하면 테두리가 거칠 때 크게 나온다 → 몇 가지를 그려 보고 가장 잘 맞는 것으로
            for fct in (0.3, 0.45, 0.6, 0.75, 0.9):
                e2 = dict(el, rx=el["rx"] * fct)
                a2, i2 = _agree(M, (shape_mask(e2, M.shape) >= 128).astype(np.uint8))
                if i2 > iou:
                    el, ag, iou = e2, a2, i2
        # 웬만한 도형은 직사각형으로: 직사각형은 조금 덜 맞아도 받고, 비슷하면 직사각형을 고른다
        # 모서리가 아주 둥근 '직사각형'(반지름이 짧은 변의 4분의 1 넘음)은 사실상 덩어리 — 덤도 없고 기준도 다른 도형과 같게
        # (행성의 반원 지붕이 둥근 네모로 맞춰져 모서리가 원 밖으로 삐져나왔다 — diag10)
        is_rect = el["type"] == "rect" and el.get("rx", 0) <= 0.25 * min(el["w"], el["h"])
        thr = (0.88 if is_rect else 0.93) if el.get("stroke") else (0.94 if is_rect else 0.965)
        key = iou + (0.015 if is_rect else 0.0)
        if ag >= thr and (best is None or key > best[0]):
            best = (key, el)
    if best:
        iou, el = best
        if el["type"] == "rect" and el.get("rx", 0) <= 0.25 * min(el["w"], el["h"]):
            iou -= 0.015   # 고를 때 준 덤은 빼고 모서리 반지름을 견준다
        if el["type"] == "ellipse" and abs(el["rx"] - el["ry"]) < 0.08 * max(el["rx"], el["ry"]):
            # 이심률이 낮은 타원은 거의 다 원이다(사진의 원근으로 조금 눌린 원): 원으로, 회전은 의미 없다
            r_ = (el["rx"] + el["ry"]) / 2
            el = {k_: v_ for k_, v_ in el.items() if k_ != "angle"}
            el["rx"] = el["ry"] = r_
            best = (iou, el)
        if el["type"] == "rect" and el.get("rx", 0) > 0:  # 모서리 반지름은 넓이로 어림한 값 주변을 그려 보고 고른다
            for f in (0.45, 0.55, 0.65, 0.75, 0.85, 0.93, 1.07, 1.15):
                e2 = dict(el, rx=el["rx"] * f)
                i2 = _agree(M, (shape_mask(e2, M.shape) >= 128).astype(np.uint8))[1]
                if i2 > iou:
                    iou, best = i2, (i2, e2)
        return [best[1]]
    # 가로·세로 직선 묶음(표, 칸막이가 있는 상자)
    Lmin = int(max(14 * u, 14))
    hor = cv2.morphologyEx(M, cv2.MORPH_OPEN, np.ones((1, Lmin), np.uint8))
    ver = cv2.morphologyEx(M, cv2.MORPH_OPEN, np.ones((Lmin, 1), np.uint8))
    els = []
    for img, horiz in ((hor, True), (ver, False)):
        n, cc, st, _ = cv2.connectedComponentsWithStats(img, 8)
        for i in range(1, n):
            lx, ly, lw, lh, la = st[i]
            if horiz and lh <= max(3, 0.25 * lw):
                els.append(dict(type="line", x1=lx, y1=ly + lh / 2, x2=lx + lw, y2=ly + lh / 2, sw=la / lw, stroke=1))
            elif not horiz and lw <= max(3, 0.25 * lh):
                els.append(dict(type="line", x1=lx + lw / 2, y1=ly, x2=lx + lw / 2, y2=ly + lh, sw=la / lh, stroke=1))
    if len(els) >= 2:
        R = np.zeros_like(M)
        for el in els:
            R |= (shape_mask(el, M.shape) >= 128).astype(np.uint8)
        if _agree(M, R)[0] >= 0.95:
            sws = np.array([e["sw"] for e in els])
            if sws.max() <= 1.6 * sws.min():  # 같은 굵기로 그린 선들로 보고 중앙값으로 통일
                for e in els:
                    e["sw"] = float(np.median(sws))
            return _lines_to_rect(els, x, y, bw, bh)
    return _circle_split(M, u)


def _circle_split(M, u):
    """한 덩어리 안에 원(테두리)과 다른 획이 붙어 있으면(고리 있는 행성: 원 + 고리) 원을 따로 떼어 낸다.
    돌려주는 값: [원, 나머지 조각들(기본 도형 또는 경로)…] 또는 None."""
    h, w = M.shape
    if min(h, w) < 20 or M.sum() < 60:
        return None
    dist = cv2.distanceTransform(M, cv2.DIST_L2, 3)
    t = float(2 * np.median(dist[dist > 0.5])) if (dist > 0.5).any() else 2.0
    g = cv2.GaussianBlur((M * 255).astype(np.uint8), (5, 5), 1.5)
    cs = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.2, minDist=max(h, w) / 4.0, param1=120, param2=16,
                          minRadius=int(max(8, 5 * u)), maxRadius=int(max(h, w) / 2) + 2)
    if cs is None:
        return None
    Md = cv2.dilate(M, np.ones((3, 3), np.uint8))
    ang = np.linspace(0, 2 * np.pi, 144, endpoint=False)

    def cover(cx, cy, r):
        xs = np.round(cx + r * np.cos(ang)).astype(int)
        ys = np.round(cy + r * np.sin(ang)).astype(int)
        ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        return float(Md[ys[ok], xs[ok]].sum()) / len(ang)

    best = None
    for cx, cy, r in cs[0][:6]:
        for dr in (-2, -1, 0, 1, 2):
            c = cover(cx, cy, r + dr)
            if best is None or c > best[0]:
                best = (c, float(cx), float(cy), float(r + dr))
    if best is None or best[0] < 0.8:
        return None
    _, cx, cy, r = best
    circ = dict(type="ellipse", cx=cx + 0.5, cy=cy + 0.5, rx=r, ry=r, sw=max(1.0, t), stroke=1)
    cm = (shape_mask(circ, M.shape) >= 128).astype(np.uint8)
    cm = cv2.dilate(cm, np.ones((5, 5), np.uint8))
    rest = M & (1 - cm)
    explained = int((M & cm).sum())
    if explained < 0.25 * M.sum() or rest.sum() < 0.05 * M.sum():
        return None   # 원뿐이거나(이미 위에서 맞췄어야 함) 원이 거의 없는 덩어리
    out = [circ]
    n, lab, st, _ = cv2.connectedComponentsWithStats(rest, 8)
    for i in range(1, n):
        if st[i][4] < max(8, 2 * t * t):
            continue
        P = (lab == i).astype(np.uint8)
        sub = None
        if P.sum() < 0.9 * M.sum():
            sub = fit_primitive(P, u)
        if sub is None:
            subs = trace_mask(P)
            sub = [dict(type="path", subpaths=subs)] if subs else []
        out += sub
    return out


def _lines_to_rect(els, x, y, bw, bh):
    """직선 묶음에서 바깥 테두리 4개를 찾으면 <rect> 하나로 합친다."""
    tol = lambda e: 2.0 + e["sw"]
    hs = [e for e in els if abs(e["y1"] - e["y2"]) < 1e-6 and abs(e["x1"] - x) < tol(e) and abs(e["x2"] - x - bw) < tol(e)]
    vs = [e for e in els if abs(e["x1"] - e["x2"]) < 1e-6 and abs(e["y1"] - y) < tol(e) and abs(e["y2"] - y - bh) < tol(e)]
    top = [e for e in hs if abs(e["y1"] - e["sw"] / 2 - y) < tol(e)]
    bot = [e for e in hs if abs(e["y1"] + e["sw"] / 2 - y - bh) < tol(e)]
    lef = [e for e in vs if abs(e["x1"] - e["sw"] / 2 - x) < tol(e)]
    rig = [e for e in vs if abs(e["x1"] + e["sw"] / 2 - x - bw) < tol(e)]
    if top and bot and lef and rig:
        four = [top[0], bot[0], lef[0], rig[0]]
        sw = float(np.mean([e["sw"] for e in four]))
        rest = [e for e in els if not any(e is f for f in four)]
        rect = dict(type="rect", x=lef[0]["x1"], y=top[0]["y1"], w=rig[0]["x1"] - lef[0]["x1"],
                    h=bot[0]["y1"] - top[0]["y1"], rx=0.0, sw=sw, stroke=1)
        return [rect] + rest
    return els


# ─────────────────────────────────────────────────────────────────────────────
# 6. 베지어 트레이싱 (Schneider의 곡선 적합)
# ─────────────────────────────────────────────────────────────────────────────
def _bez(c, t):
    t = t[:, None]
    mt = 1 - t
    return mt ** 3 * c[0] + 3 * mt ** 2 * t * c[1] + 3 * mt * t ** 2 * c[2] + t ** 3 * c[3]


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-9 else np.array([1.0, 0.0])


def _gen_bezier(pts, uu, t1, t2):
    p0, p3 = pts[0], pts[-1]
    b0, b1, b2, b3 = (1 - uu) ** 3, 3 * uu * (1 - uu) ** 2, 3 * uu ** 2 * (1 - uu), uu ** 3
    A1, A2 = t1[None] * b1[:, None], t2[None] * b2[:, None]
    c00, c01, c11 = (A1 * A1).sum(), (A1 * A2).sum(), (A2 * A2).sum()
    tmp = pts - (p0[None] * (b0 + b1)[:, None] + p3[None] * (b2 + b3)[:, None])
    x0, x1 = (A1 * tmp).sum(), (A2 * tmp).sum()
    det = c00 * c11 - c01 * c01
    seg = float(np.linalg.norm(p3 - p0))
    arc = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    if abs(det) > 1e-9:
        al, ar = (x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det
    else:
        al = ar = seg / 3
    if al < 1e-3 * seg or ar < 1e-3 * seg or al > arc or ar > arc:
        al = ar = seg / 3
    return np.array([p0, p0 + t1 * al, p3 + t2 * ar, p3])


def _reparam(c, pts, uu):
    d1 = 3 * (c[1:] - c[:-1])
    d2 = 2 * (d1[1:] - d1[:-1])
    t = uu[:, None]
    q = _bez(c, uu)
    q1 = (1 - t) ** 2 * d1[0] + 2 * (1 - t) * t * d1[1] + t ** 2 * d1[2]
    q2 = (1 - t) * d2[0] + t * d2[1]
    num = ((q - pts) * q1).sum(1)
    den = (q1 * q1).sum(1) + ((q - pts) * q2).sum(1)
    return np.clip(uu - np.where(np.abs(den) > 1e-12, num / np.where(den == 0, 1, den), 0), 0, 1)


def fit_curve(pts, t1, t2, tol, depth=0):
    """점열을 오차 tol 이내의 3차 베지어 조각들로."""
    n = len(pts)
    if n < 2:
        return []
    if n == 2:
        d = float(np.linalg.norm(pts[1] - pts[0])) / 3
        return [np.array([pts[0], pts[0] + t1 * d, pts[1] + t2 * d, pts[1]])]
    cl = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    if cl[-1] < 1e-6:
        return []
    uu = cl / cl[-1]
    c = _gen_bezier(pts, uu, t1, t2)
    for it in range(5):
        err = np.linalg.norm(_bez(c, uu) - pts, axis=1)
        i = int(err[1:-1].argmax()) + 1
        if err[i] <= tol:
            return [c]
        if err[i] > 4 * tol or it == 4:
            break
        uu = _reparam(c, pts, uu)
        c = _gen_bezier(pts, uu, t1, t2)
    if depth > 24:
        return [c]
    tc = _unit(pts[max(0, i - 3)] - pts[min(n - 1, i + 3)])  # 넓게 잡아야 접선이 덜 흔들린다
    return fit_curve(pts[:i + 1], t1, tc, tol, depth + 1) + fit_curve(pts[i:], -tc, t2, tol, depth + 1)


def _smooth(P, sigma, closed):
    """점열을 따라 가우시안 평활(닫힌 곡선은 이어 붙여서, 열린 조각은 양 끝을 고정)."""
    if sigma <= 0 or len(P) < 5:
        return P
    m = int(3 * sigma) + 1
    Q = np.concatenate([P[-m:], P, P[:m]]) if closed else np.concatenate([np.repeat(P[:1], m, 0), P, np.repeat(P[-1:], m, 0)])
    Q = cv2.GaussianBlur(Q.reshape(-1, 1, 2).astype(np.float64), (1, 0), sigmaX=1e-6, sigmaY=sigma,
                         borderType=cv2.BORDER_REPLICATE).reshape(-1, 2)[m:-m]
    if not closed:
        Q[0], Q[-1] = P[0], P[-1]
    return Q


def fit_closed(P, tol, step, k):
    """닫힌 윤곽 점열(조밀) → 부분경로: [시작점, ('L', p) | ('C', c1, c2, p), ...].
    모서리를 먼저 찾아 거기서 끊고, 모서리 사이 구간은 살짝 다듬은 뒤 베지어로 맞춘다(픽셀 계단이 곡선에 남지 않게)."""
    n = len(P)
    if n < 4 * k:
        ap = cv2.approxPolyDP(P.reshape(-1, 1, 2).astype(np.float32), tol, True).reshape(-1, 2)
        return [ap[0]] + [("L", p) for p in ap[1:]] if len(ap) >= 3 else None
    Ps = _smooth(P, k / 3.0, True)
    idx = np.arange(n)
    v1, v2 = Ps - Ps[(idx - k) % n], Ps[(idx + k) % n] - Ps
    cosang = (v1 * v2).sum(1) / (np.linalg.norm(v1, axis=1) * np.linalg.norm(v2, axis=1) + 1e-9)
    ang = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
    corners, taken = [], np.zeros(n, bool)
    for i in np.argsort(-ang):
        if ang[i] < 52:
            break
        if not taken[i]:
            corners.append(int(i))
            taken[(i + np.arange(-k, k + 1)) % n] = True
    is_corner = set(corners)
    breaks = sorted(corners)
    if len(breaks) == 0:
        breaks = [0, n // 2]
    elif len(breaks) == 1:
        breaks = sorted([breaks[0], (breaks[0] + n // 2) % n])
    Pc = _smooth(P, 0.9 * step, True)  # 매끈한 이음점에서 쓸 접선·위치
    sub = None
    for a, b in zip(breaks, breaks[1:] + [breaks[0] + n]):
        ids = np.arange(a, b + 1) % n
        seg = P[ids].astype(np.float64).copy()
        if a % n not in is_corner:
            seg[0] = Pc[a % n]
        if b % n not in is_corner:
            seg[-1] = Pc[b % n]
        seg = _smooth(seg, 1.2 * step, False)
        sel = np.unique(np.concatenate([np.arange(0, len(seg), step), [len(seg) - 1]]))
        pts = seg[sel]
        m = min(len(pts) - 1, 3)
        t1 = _unit(pts[m] - pts[0]) if a % n in is_corner else _unit(Pc[(a + k) % n] - Pc[(a - k) % n])
        t2 = _unit(pts[-1 - m] - pts[-1]) if b % n in is_corner else -_unit(Pc[(b + k) % n] - Pc[(b - k) % n])
        if sub is None:
            sub = [pts[0]]
        for c in fit_curve(pts, t1, t2, tol):
            chord = c[3] - c[0]
            L = float(np.linalg.norm(chord))
            dev = np.abs((c[1:3] - c[0]) @ np.array([-chord[1], chord[0]])) / (L + 1e-9)
            sub.append(("L", c[3]) if dev.max() < 0.35 else ("C", c[1], c[2], c[3]))
    return sub


def trace_mask(M, tol=0.5, up=3):
    """이진 마스크 → 베지어 부분경로 목록(구멍 포함, even-odd)."""
    big = cv2.resize(M.astype(np.float32), None, fx=up, fy=up, interpolation=cv2.INTER_LINEAR)
    big = cv2.GaussianBlur(big, (0, 0), up * 0.6)
    cnts, _ = cv2.findContours((big > 0.5).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    subs = []
    for c in cnts:
        if len(c) < 3 * up:
            continue
        sp = fit_closed((c.reshape(-1, 2).astype(np.float64) + 0.5) / up, tol, up, int(round(3.5 * up)))
        if sp and len(sp) >= 3:
            subs.append(sp)
    return subs


def flatten_subpath(sp, n=10):
    pts, cur = [np.asarray(sp[0], np.float64)], np.asarray(sp[0], np.float64)
    t = np.linspace(0, 1, n + 1)[1:]
    for seg in sp[1:]:
        if seg[0] == "L":
            pts.append(np.asarray(seg[1], np.float64))
        else:
            pts.extend(_bez(np.array([cur, seg[1], seg[2], seg[3]], np.float64), t))
        cur = np.asarray(seg[-1], np.float64)
    return np.array(pts)


def shift_el(el, dx, dy):
    """ROI 기준 좌표의 요소를 페이지 좌표로."""
    e = dict(el)
    for kx, ky in (("x", "y"), ("cx", "cy"), ("x1", "y1"), ("x2", "y2")):
        if kx in e:
            e[kx], e[ky] = e[kx] + dx, e[ky] + dy
    if "subpaths" in e:
        o = np.array([dx, dy], np.float64)
        e["subpaths"] = [[np.asarray(sp[0]) + o] + [(s[0], *[np.asarray(p) + o for p in s[1:]]) for s in sp[1:]]
                         for sp in e["subpaths"]]
    return e


# ─────────────────────────────────────────────────────────────────────────────
# 7. 출력: 래스터 미리보기(검증용) + SVG
# ─────────────────────────────────────────────────────────────────────────────
def el_bbox(el, W, H, pad=3):
    t = el["type"]
    sw = el.get("sw", 0) if el.get("stroke") is not None else 0
    if t == "rect":
        b = (el["x"], el["y"], el["x"] + el["w"], el["y"] + el["h"])
    elif t == "ellipse":
        r = max(el["rx"], el["ry"]) if el.get("angle") else None
        b = (el["cx"] - (r or el["rx"]), el["cy"] - (r or el["ry"]), el["cx"] + (r or el["rx"]), el["cy"] + (r or el["ry"]))
    elif t == "line":
        b = (min(el["x1"], el["x2"]), min(el["y1"], el["y2"]), max(el["x1"], el["x2"]), max(el["y1"], el["y2"]))
    elif t == "path":
        P = np.vstack([flatten_subpath(sp, 4) for sp in el["subpaths"]])
        b = (*P.min(0), *P.max(0))
    else:
        return 0, 0, W, H
    g = sw / 2 + pad
    return (max(0, int(b[0] - g)), max(0, int(b[1] - g)), min(W, int(math.ceil(b[2] + g))), min(H, int(math.ceil(b[3] + g))))


def _math_shapes(inner):
    """ziamath가 만든 SVG 조각(M·L·Q·Z 경로와 사각형) → 채울 다각형 목록(그 좌표계)."""
    polys = []
    for d in re.findall(r'<path[^>]* d="([^"]+)"', inner):
        t = re.findall(r"[MLQZmlqz]|-?\d*\.?\d+(?:e-?\d+)?", d)
        i, cur, sub, cmd = 0, (0.0, 0.0), [], None
        while i < len(t):
            if t[i] in "MLQZmlqz":
                cmd = t[i].upper()
                i += 1
                if cmd == "Z":
                    if len(sub) > 2:
                        polys.append(np.array(sub, np.float32))
                    sub = []
                continue
            if cmd == "M":
                if len(sub) > 2:
                    polys.append(np.array(sub, np.float32))
                cur = (float(t[i]), float(t[i + 1]))
                sub = [cur]
                i += 2
                cmd = "L"
            elif cmd == "L":
                cur = (float(t[i]), float(t[i + 1]))
                sub.append(cur)
                i += 2
            elif cmd == "Q":
                c = (float(t[i]), float(t[i + 1]))
                e = (float(t[i + 2]), float(t[i + 3]))
                for k in range(1, 7):
                    a = k / 6
                    sub.append(((1 - a) ** 2 * cur[0] + 2 * (1 - a) * a * c[0] + a * a * e[0],
                                (1 - a) ** 2 * cur[1] + 2 * (1 - a) * a * c[1] + a * a * e[1]))
                cur = e
                i += 4
            else:
                i += 1
        if len(sub) > 2:
            polys.append(np.array(sub, np.float32))
    for x, y, w, h in re.findall(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)"', inner):
        x, y, w, h = float(x), float(y), float(w), float(h)
        polys.append(np.array([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], np.float32))
    return polys


def _math_raster(polys, s, tx, ty, W, H):
    m = np.zeros((H, W), np.uint8)
    pts = [np.round((p * s + (tx, ty)) * 8).astype(np.int32) for p in polys]
    if pts:
        cv2.fillPoly(m, pts, 255, lineType=cv2.LINE_AA, shift=3)
    return m.astype(np.float32) / 255.0


def place_formulas(flat, labels, u, stats):
    """수식을 찾아 LaTeX로 읽고, 다시 그려 원본 잉크와 겹쳐 본 뒤 잘 맞는 것만 채택한다.
    채택한 수식의 잉크는 labels에서 지운다(글자 줄·도형으로 다시 다루지 않게). 돌려주는 값: 수식 요소 목록"""
    mb = MATH_BACKEND
    font = getattr(mb, "font", None)
    if mb is None or not font:
        return []
    import math_ocr
    H, W = labels.shape
    t0 = time.time()
    try:
        boxes = [b for b in mb.find(flat) if b[4] >= 0.55]
    except Exception as e:
        log(f"    ! 수식 찾기 실패({type(e).__name__}: {e})")
        return []
    stats["math_found"] = len(boxes)
    out, tried = [], 0
    for k_, (x1, y1, x2, y2, sc, kind) in enumerate(sorted(boxes, key=lambda b: (b[1], b[0]))):
        progress(0.14 + 0.16 * k_ / max(1, len(boxes)), "수식")
        # 상자 둘레를 넉넉히 잡고, 상자 안에 주로 들어 있는 잉크 덩어리만 수식으로 본다
        # (상자에 걸친 모눈 조각·옆 글자를 넣으면 크기 맞춤이 틀어지고, 지울 때 남의 것까지 지운다)
        m_ = int(12 * u)
        X0, Y0 = max(0, int(x1) - m_), max(0, int(y1) - m_)
        X1, Y1 = min(W, int(math.ceil(x2)) + m_), min(H, int(math.ceil(y2)) + m_)
        raw = (labels[Y0:Y1, X0:X1] > 0).astype(np.uint8)
        n_, cc_, st_, _ = cv2.connectedComponentsWithStats(raw, 8)
        inner_ = np.zeros_like(raw)
        bx0, by0, bx1, by1 = int(x1) - X0 - 2, int(y1) - Y0 - 2, int(math.ceil(x2)) - X0 + 2, int(math.ceil(y2)) - Y0 + 2
        inner_[max(0, by0):by1, max(0, bx0):bx1] = 1
        keep_ = np.zeros(n_, bool)
        for c_ in range(1, n_):
            area_ = st_[c_, 4]
            inside_ = int(((cc_ == c_) & (inner_ > 0)).sum())
            keep_[c_] = inside_ >= 0.7 * area_
        ink = keep_[cc_]
        if ink.sum() < 15 * u * u:
            continue
        ys, xs = np.nonzero(ink)
        ix0, ix1, iy0, iy1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        tried += 1
        # 한글이 읽히는 상자는 수식이 아니다(표 안의 '화요일' 같은 짧은 낱말을 수식으로 잘못 찾는 일이 있다)
        # 1035: 넉넉히 잡은 둘레(X0..X1)가 아니라 찾은 상자 자체만 읽어 본다 — 한글 문장 속 수식(… 일 때 f(x) = x² …)은
        # 둘레에 옆 한글이 들어와 늘 '한글'로 버려졌다
        try:
            tb0, tb1 = max(0, int(x1) - 2), min(W, int(math.ceil(x2)) + 2)
            g_ = cv2.cvtColor(flat[max(0, int(y1) - 2):min(H, int(math.ceil(y2)) + 2), tb0:tb1], cv2.COLOR_BGR2GRAY)
            g_ = cv2.copyMakeBorder(g_, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=int(np.percentile(g_, 90)))
            ws_, _ = _ocr(g_, True, "kor+eng")
            if any(_is_hangul(ch) for w_ in ws_ for ch in w_["text"]):
                stats.setdefault("math", []).append(dict(latex="(한글)", det=round(sc, 3), box=[X0, Y0, X1, Y1], accepted=False))
                continue
        except Exception:
            pass
        try:
            mb.box = (x1, y1, x2, y2)  # (검사용 엔진이 어느 상자인지 알 수 있게)
            tex = mb.read(flat[Y0:Y1, X0:X1]).strip()
        except Exception as e:
            log(f"    ! 수식 읽기 실패({type(e).__name__})")
            continue
        if not tex:
            continue
        # 모델이 끝에 쉼표·마침표·간격 기호를 덧붙이곤 한다 → 떼어 낸 판도 그려 보고 더 잘 맞는 쪽을 쓴다
        cands = [tex]
        t2 = re.sub(r"(\s*(\\[,;:!]|[,.;]|\\quad|\\qquad))+\s*$", "", tex).strip()
        if t2 and t2 != tex:
            cands.append(t2)
        best = None
        for tx_ in cands:
            r = math_ocr.latex_svg(tx_, 100, font)
            if not r:
                continue
            inner = re.sub(r"^.*?<svg[^>]*>|</svg>\s*$", "", r[0], flags=re.S).replace(' fill="black"', "")
            polys = _math_shapes(inner)
            if not polys:
                continue
            allp = np.vstack(polys)
            gx0, gy0 = allp.min(0)
            gx1, gy1 = allp.max(0)
            sw_, sh_ = (ix1 - ix0) / max(gx1 - gx0, 1e-3), (iy1 - iy0) / max(gy1 - gy0, 1e-3)
            s_ = sw_ if abs(math.log(max(sw_, 1e-3) / max(sh_, 1e-3))) < 0.4 else math.sqrt(sw_ * sh_)
            tx = X0 + (ix0 + ix1) / 2 - (gx0 + gx1) / 2 * s_
            ty = Y0 + (iy0 + iy1) / 2 - (gy0 + gy1) / 2 * s_
            rm = _math_raster(polys, s_, tx - X0, ty - Y0, X1 - X0, Y1 - Y0)
            # 수식 글꼴·간격은 원본과 조금씩 다르다: 글자 높이에 비례해 넉넉히 흐려 견준다(엉뚱하게 읽은 것만 걸러 내려는 것)
            sig = max(1.5 * u, 0.12 * (iy1 - iy0))
            a = cv2.GaussianBlur(rm, (0, 0), sig)
            b = cv2.GaussianBlur(ink.astype(np.float32), (0, 0), sig)
            sc_ = float((a * b).sum() / (math.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))
            if best is None or sc_ + (0.03 if tx_ != cands[0] else 0) > best[0] + (0.03 if best[1] != cands[0] else 0):
                best = (sc_, tx_, inner, polys, s_, tx, ty)
        if best is None:
            continue
        score, tex, inner, polys, s_, tx, ty = best
        n_sym = len(re.sub(r"\\[a-zA-Z]+|[\s{}]", "", tex))  # 기호 수(명령어·괄호·띄어쓰기 빼고)
        ok = (score >= 0.8 or (score >= 0.74 and n_sym >= 8))
        if n_sym <= 3:  # 짧은 것(축 이름 x, 낱글자)은 그림 겹침만으로 가리기 어렵다: 찾기 점수도 높아야
            ok = ok and score >= 0.93 and sc >= 0.7
        stats.setdefault("math", []).append(dict(latex=tex, score=round(score, 3), det=round(sc, 3), box=[X0, Y0, X1, Y1], accepted=ok))
        if not ok:
            continue
        px = flat[Y0:Y1, X0:X1][ink]
        col = px[np.argsort(px.astype(np.int32).sum(1))[: max(1, len(px) // 4)]].mean(0).astype(np.uint8)  # 번진 가장자리 말고 획 속 색
        out.append(dict(type="math", latex=tex, inner=inner, polys=polys, s=s_, tx=tx, ty=ty, bgr=col, score=score, font=font))
        labels[Y0:Y1, X0:X1][ink] = 0
    stats["math_sec"] = round(time.time() - t0, 2)
    if boxes:
        log(f"    수식: 찾은 {len(boxes)}개 중 {len(out)}개를 수식으로 다시 그림 ({stats['math_sec']}s)")
    return out


def svg_math(el, k):
    return (f'<g id="{el.get("id") or f"math-{k}"}" data-latex={quoteattr(el["latex"])} fill="{to_hex(el["bgr"])}" '
            f'transform="translate({_n(el["tx"])} {_n(el["ty"])}) scale({el["s"]:.5f})">'
            f'<title>{escape(el["latex"])}</title>{el["inner"]}</g>')


def render(elements, W, H):
    """요소 목록을 그려 본다(BGR). SVG 렌더러 없이도 결과를 검증·미리보기할 수 있게."""
    canvas = np.full((H, W, 3), 255, np.float32)
    texts = []

    def draw(items):
        for el in items:
            t = el["type"]
            if t == "text":
                texts.append(el)
            elif t == "group":
                draw(el["items"])
            elif t == "math":
                al = _math_raster(el["polys"], el["s"], el["tx"], el["ty"], W, H)[..., None]
                canvas[:] = canvas * (1 - al) + np.asarray(el["bgr"], np.float32) * al
            elif t == "image":
                x, y = int(el["x"]), int(el["y"])
                im, al = el["bgr"].astype(np.float32), (el["alpha"].astype(np.float32) / 255)[..., None]
                h, w = im.shape[:2]
                canvas[y:y + h, x:x + w] = canvas[y:y + h, x:x + w] * (1 - al) + im * al
            else:
                _draw_shape(canvas, el, W, H)
    draw(elements)
    out = np.clip(canvas, 0, 255).astype(np.uint8)
    if texts:
        im = Image.fromarray(out[:, :, ::-1].copy())
        d = ImageDraw.Draw(im)
        for el in texts:
            draw_text(d, el, fill=(int(el["bgr"][2]), int(el["bgr"][1]), int(el["bgr"][0])))
        out = np.array(im)[:, :, ::-1].copy()
    return out


def draw_text(d, el, ox=0.0, oy=0.0, fill=255):
    """글자 요소 하나를 SVG 렌더러와 같은 규칙(언어별 조판 + word-spacing)으로 그린다."""
    f = el["face"].pil(el["size"])
    lang, words = el.get("lang"), el["text"].split(" ")
    for i, (w, x) in enumerate(zip(words, word_starts(f, words, lang))):
        t_draw(d, (el["x"] - ox + x + i * el.get("wsp", 0.0), el["y"] - oy), w, f, fill, lang)


def text_alpha(el, x0, y0, x1, y1):
    """글자 요소가 덮는 정도(0..1)를 페이지의 한 구역 [y0:y1, x0:x1]에 그린 것."""
    im = Image.new("L", (x1 - x0, y1 - y0), 0)
    draw_text(ImageDraw.Draw(im), el, x0, y0)
    return np.asarray(im, np.float32) / 255.0


def _draw_shape(canvas, el, W, H):
    x0, y0, x1, y1 = el_bbox(el, W, H)
    if x1 <= x0 or y1 <= y0:
        return
    a = (shape_mask(el, (y1 - y0, x1 - x0), x0, y0).astype(np.float32) / 255)[..., None]
    canvas[y0:y1, x0:x1] = canvas[y0:y1, x0:x1] * (1 - a) + np.float32(el["bgr"]) * a


def _n(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _path_d(subpaths):
    out = []
    for sp in subpaths:
        out.append(f"M{_n(sp[0][0])} {_n(sp[0][1])}")
        for s in sp[1:]:
            out.append(s[0] + " ".join(f"{_n(p[0])} {_n(p[1])}" for p in s[1:]))
        out.append("Z")
    return "".join(out)


def _png_b64(bgr, alpha=None):
    img = bgr if alpha is None else np.dstack([bgr, alpha])
    return base64.b64encode(cv2.imencode(".png", img)[1].tobytes()).decode()


def svg_shape(el, extra=""):
    t = el["type"]
    if t == "image":
        h, w = el["bgr"].shape[:2]
        return (f'<image x="{_n(el["x"])}" y="{_n(el["y"])}" width="{w}" height="{h}" '
                f'href="data:image/png;base64,{_png_b64(el["bgr"], el["alpha"])}"{extra}/>')
    col = to_hex(el["bgr"])
    paint = (f'fill="none" stroke="{col}" stroke-width="{_n(el["sw"])}"' if el.get("stroke") is not None
             else f'fill="{col}"')
    if t == "rect":
        r = f' rx="{_n(el["rx"])}"' if el.get("rx", 0) > 0.3 else ""
        return f'<rect x="{_n(el["x"])}" y="{_n(el["y"])}" width="{_n(el["w"])}" height="{_n(el["h"])}"{r} {paint}{extra}/>'
    if t == "ellipse":
        rot = f' transform="rotate({_n(el["angle"])} {_n(el["cx"])} {_n(el["cy"])})"' if el.get("angle") else ""
        if abs(el["rx"] - el["ry"]) < 0.02 * max(el["rx"], el["ry"]) + 0.5 and not rot:
            return f'<circle cx="{_n(el["cx"])}" cy="{_n(el["cy"])}" r="{_n((el["rx"] + el["ry"]) / 2)}" {paint}{extra}/>'
        return f'<ellipse cx="{_n(el["cx"])}" cy="{_n(el["cy"])}" rx="{_n(el["rx"])}" ry="{_n(el["ry"])}"{rot} {paint}{extra}/>'
    if t == "line":
        dash = f' stroke-dasharray="{_n(el["dash"][0])} {_n(el["dash"][1])}"' if el.get("dash") else ""
        return (f'<line x1="{_n(el["x1"])}" y1="{_n(el["y1"])}" x2="{_n(el["x2"])}" y2="{_n(el["y2"])}" '
                f'stroke="{col}" stroke-width="{_n(el["sw"])}"{dash}{extra}/>')
    if t == "path":
        return f'<path d="{_path_d(el["subpaths"])}" fill="{col}" fill-rule="evenodd"{extra}/>'
    raise ValueError(t)


def svg_text(el):
    fc = el["face"]
    a = [f'x="{_n(el["x"])}"', f'y="{_n(el["y"])}"', f"font-family={quoteattr(fc.family)}",
         f'font-size="{_n(el["size"])}"', f'font-weight="{fc.weight}"']
    if fc.italic:
        a.append('font-style="italic"')
    if abs(el.get("wsp", 0)) > 0.05:
        a.append(f'word-spacing="{_n(el["wsp"])}"')
    style = []
    if el.get("lang"):
        a.append(f'xml:lang="{el["lang"]}" lang="{el["lang"]}"')
        if el["lang"] == "ko" and not el.get("locl", True):
            style.append("font-feature-settings:'locl' 0, 'calt' 0")
    if not RAQM:
        style.append("font-kerning:none;font-variant-ligatures:none")
    if style:
        a.append('style="' + ";".join(style) + '"')
    a += [f'fill="{to_hex(el["bgr"])}"', 'xml:space="preserve"', f'data-match="{el["score"]:.2f}"']
    if el.get("id"):
        a.insert(0, f'id="{el["id"]}"')
    return f"<text {' '.join(a)}>{escape(el['text'])}</text>"


def write_svg(path, W, H, page_mm, layers, reference=None, review=None):
    size = (f'width="{page_mm[0]:g}mm" height="{page_mm[1]:g}mm"' if page_mm else f'width="{W}" height="{H}"')
    o = ['<?xml version="1.0" encoding="UTF-8"?>',
         f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
         f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" {size} viewBox="0 0 {W} {H}">']

    def layer(id_, label, body, hidden=False):
        o.append(f'<g id="{id_}" inkscape:groupmode="layer" inkscape:label={quoteattr(label)}'
                 + (' style="display:none"' if hidden else "") + ">")
        o.extend(body)
        o.append("</g>")

    layer("paper", "종이(배경)", [f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>'])
    if reference is not None:
        b64 = base64.b64encode(cv2.imencode(".jpg", reference, [cv2.IMWRITE_JPEG_QUALITY, 72])[1].tobytes()).decode()
        layer("reference", "원본 스캔(참고용)", [f'<image x="0" y="0" width="{W}" height="{H}" '
                                           f'preserveAspectRatio="none" href="data:image/jpeg;base64,{b64}"/>'], True)
    def xf(el, svg_):
        m = el.get("xf")
        if not m:
            return svg_
        return f'<g transform="matrix({" ".join(_n(v) for v in m)})">{svg_}</g>'

    for id_, label, els in layers:
        body = []
        for el in els:
            if el["type"] == "group":
                m = el.get("xf")
                body.append(f'<g id="{el["id"]}"' + (f' transform="matrix({" ".join(_n(v) for v in m)})"' if m else "") + ">")
                body += ["  " + xf(e, svg_shape(e)) for e in el["items"]]
                body.append("</g>")
            elif el["type"] == "text":
                body.append(svg_text(el))
            elif el["type"] == "math":
                body.append(svg_math(el, len(body) + 1))
            else:
                body.append(xf(el, svg_shape(el)))
        layer(id_, label, body)
    if review:
        layer("review", "검토 필요(낮은 일치도)", review, True)
    o.append("</svg>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(o))


# ─────────────────────────────────────────────────────────────────────────────
# 8. 전체 흐름
# ─────────────────────────────────────────────────────────────────────────────
def prepare(src, max_side=2400, do_rectify=True):
    """1단계(빠름): 용지를 찾아 펴고 조명을 고른 사진. 돌려주는 값: (flat, page_mm, 용지를 찾았나).
    앱은 이것을 먼저 '스캔'으로 보여 주고(필기 가능), 재구성은 뒤에서 이어 한다. 좌표는 재구성과 같다."""
    img = cv2.imread(src)
    if img is None:
        raise SystemExit(f"이미지를 열 수 없습니다: {src}")
    img = merge_burst(img, src)
    global FOCAL_HINT, QUAD_HINT, PRINCIPAL, FULL_MAX
    PRINCIPAL = FULL_MAX = None
    ci = _load_crop(src)
    if ci is not None:   # 이미 종이 둘레만 잘라 둔 원본: 초점거리·광축(렌즈 가운데)은 잘라 내기 전 사진 기준으로
        X0, Y0, W0, H0, f0 = ci
        FOCAL_HINT = f0 if f0 > 0 else None
        PRINCIPAL, FULL_MAX = (W0 / 2.0 - X0, H0 / 2.0 - Y0), float(max(W0, H0))
    else:
        FOCAL_HINT = _focal_px(src, img.shape)
    QUAD_HINT = _load_quad_hint(src, img.shape) if do_rectify else None
    if do_rectify and CROP_ORIGINAL and ci is None and QUAD_HINT is not None:
        try:
            img, QUAD_HINT = _crop_to_hint(src, img, QUAD_HINT)
        except Exception as e:
            log(f"    (원본 잘라 두기 실패: {e})")
    try:
        page, page_mm, found = rectify_auto(img, max_side) if do_rectify else (None, None, False)
    finally:
        PRINCIPAL = FULL_MAX = None   # 카메라 화면의 종이 찾기(같은 파이썬)에 남지 않게
    if page is None:
        k = min(1.0, max_side / max(img.shape[:2]))
        page, page_mm = (cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img), None
    if found and _LAST_HOW.startswith("글자"):  # 내용으로 편 쪽에는 종이 밖(책상)이 남을 수 있다 → 종이까지만
        page = trim_to_paper(page)
    flat = flatten_illumination(page)
    if found:
        flat = refine_geometry(flat)
        if PAPER_A4:
            flat, page_mm = snap_a4(flat, page_mm, max_side)
    if COVER_STAPLES and do_rectify:  # 찍은 종이에만(불러온 PDF에는 스테이플러가 없다)
        flat = cover_staples_holes(flat)
    if UPSCALE_SMALL:
        flat = upscale_small_text(flat)
    return flat, page_mm, found


UPSCALE_SMALL = True  # 글자가 작게 찍힌 사진은 키워서 처리한다(메신저로 받아 줄어든 사진, 멀리서 찍은 두 쪽 등)


def _read_frame(p):
    """여러 장 찍기의 한 장: burst_K.yuv(앱이 손실 없이 쓴 NV21, 머리 16바이트) 또는 예전 burst_K.jpg. 못 읽으면 None."""
    if p is None:
        return None
    if p.endswith(".yuv"):
        raw = np.fromfile(p, np.uint8)
        if len(raw) < 16 or raw[:4].tobytes() != b"NV21":
            return None
        w, h, rot = (int(v) for v in np.frombuffer(raw[4:16].tobytes(), "<i4"))
        n = w * h * 3 // 2
        if w <= 0 or h <= 0 or len(raw) < 16 + n:
            return None
        bgr = cv2.cvtColor(raw[16:16 + n].reshape(h * 3 // 2, w), cv2.COLOR_YUV2BGR_NV21)
        r = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(rot % 360)
        return cv2.rotate(bgr, r) if r is not None else bgr
    return cv2.imread(p)


MERGE_CLEANUP = True  # 합친 뒤 큰 원본 장들(.yuv, 장당 18MB)을 지우고 merged.jpg 하나만 남긴다


def _hp(g):
    """위상 상관용: 낮은 주파수(조명·그늘)를 빼서 무늬만 남긴다(밋밋한 곳이 이동 0으로 끌어당기지 않게)."""
    return g - cv2.GaussianBlur(g, (0, 0), 3)


def _tile_shifts(R, G, tile, xs, ys, win, min_std=0.15, min_resp=0.3):
    """칸마다 G가 R에 비해 얼마나 밀렸나(위상 상관, 부화소). 무늬가 없거나 믿기 어려운 칸은 nan."""
    out = np.full((len(ys), len(xs), 2), np.nan, np.float32)
    lim = tile / 4
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            A = R[y:y + tile, x:x + tile]
            if A.std() < min_std:
                continue
            (sx, sy), rr = cv2.phaseCorrelate(A, G[y:y + tile, x:x + tile], win)
            if rr >= min_resp and abs(sx) < lim and abs(sy) < lim:
                out[j, i] = (sx, sy)
    return out


def _fill_field(f):
    """빈 칸(nan)은 이웃의 가중 평균으로 메우고, 있는 칸도 이웃과 반씩 섞어 매끈하게."""
    m = ~np.isnan(f[..., 0])
    den = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 1.5)
    out = np.zeros_like(f)
    for c in range(2):
        v = np.where(m, f[..., c], 0).astype(np.float32)
        sm = np.where(den > 0.05, cv2.GaussianBlur(v, (0, 0), 1.5) / np.maximum(den, 1e-6), 0)
        out[..., c] = np.where(m, 0.5 * v + 0.5 * sm, sm)
    return out


FIELD_STEP = 64          # 남은 이동 마당의 칸 크기(반 크기 그림에서, 원본 128px)
FIELD_T = FIELD_STEP     # 칸 가운데 = FIELD_T/2 + i·FIELD_STEP


def _field_maps(H, fld, w, h, scale=1.0):
    """기준 좌표 (x,y) → (+이동 마당) → H → 이 장의 좌표를 2채널 지도(cv2.remap(src, 지도, None)용)로.
    H는 이 크기의 좌표, 마당은 반 크기에서 구한 것이면 scale=2. (모두 OpenCV 안에서 — numpy로 하면 몇 배 느리다)"""
    # 마당(칸 가운데 = FIELD_T/2 + i·FIELD_STEP)을 이 크기로 늘림: 칸 격자 → 픽셀 좌표의 아핀 변환
    st = FIELD_STEP * scale
    A = np.float32([[st, 0, (FIELD_T / 2) * scale], [0, st, (FIELD_T / 2) * scale]])
    fl = cv2.warpAffine(np.ascontiguousarray(fld, dtype=np.float32), A, (w, h), flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE)
    if scale != 1.0:
        fl *= scale
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    fl[..., 0] += gx
    fl[..., 1] += gy
    del gx, gy
    return cv2.perspectiveTransform(fl, np.asarray(H, np.float64))


def _align_frame(Rh, Gh):
    """반 크기·고주파 그림 Rh(기준), Gh(맞출 장) → (H, 이동 마당) — 반 크기 좌표. 못 맞추면 None.
    폰 카메라의 여러 장 합성처럼: 전체 이동 → 칸별 이동으로 호모그래피(종이 평면·손떨림 회전·원근) →
    촘촘한 칸별 남은 이동(렌즈 왜곡·롤링 셔터·살짝 휜 종이)을 매끈한 마당으로. OpenCV 위상 상관은 부화소 이동을
    조금 덜 재므로(약 85%) 맞춘 뒤 다시 재기를 되풀이한다."""
    h, w = Rh.shape
    k = 1000.0 / max(h, w)
    a = cv2.resize(Rh, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    b = cv2.resize(Gh, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    (dx, dy), _ = cv2.phaseCorrelate(a, b, cv2.createHanningWindow(a.shape[::-1], cv2.CV_32F))
    H = np.array([[1, 0, dx / k], [0, 1, dy / k], [0, 0, 1]], np.float64)
    T = 192
    win = cv2.createHanningWindow((T, T), cv2.CV_32F)
    xs = np.linspace(0, w - T, 7).astype(int)
    ys = np.linspace(0, h - T, 9).astype(int)
    cx, cy = np.meshgrid(xs + T / 2, ys + T / 2)
    n_in = 0
    for it in range(2):
        gw = cv2.warpPerspective(Gh, H, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT)
        sh = _tile_shifts(Rh, gw, T, xs, ys, win)
        ok = ~np.isnan(sh[..., 0])
        if ok.sum() < 10:
            return None
        src = np.c_[cx[ok], cy[ok]]
        dst = cv2.perspectiveTransform((src + sh[ok]).reshape(-1, 1, 2).astype(np.float64), H).reshape(-1, 2)
        Hn, inl = cv2.findHomography(src, dst, cv2.RANSAC, 1.5)
        if Hn is None:
            return None
        H, n_in = Hn, int(inl.sum())
    if n_in < 8:
        return None
    # 남은 이동: 칸(FIELD_STEP)마다 루카스-카나데 최소제곱(기울기로 직접 푼다 — 위상 상관의 부화소 치우침이 없다)
    S_ = FIELD_STEP
    nbx, nby = w // S_, h // S_
    fld = np.zeros((nby, nbx, 2), np.float32)
    Rs = cv2.GaussianBlur(Rh, (0, 0), 1.0)
    crop = (slice(0, nby * S_), slice(0, nbx * S_))

    def bsum(a):  # 칸마다 평균
        return cv2.resize(np.ascontiguousarray(a[crop]), (nbx, nby), interpolation=cv2.INTER_AREA)
    for it in range(3):
        mp = _field_maps(H, fld, w, h)
        gw = cv2.GaussianBlur(cv2.remap(Gh, mp, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT), (0, 0), 1.0)
        avg = 0.5 * (Rs + gw)
        gx = cv2.Sobel(avg, cv2.CV_32F, 1, 0, ksize=3) / 8.0
        gy = cv2.Sobel(avg, cv2.CV_32F, 0, 1, ksize=3) / 8.0
        e = Rs - gw
        a11, a12, a22 = bsum(gx * gx), bsum(gx * gy), bsum(gy * gy)
        b1, b2 = bsum(gx * e), bsum(gy * e)
        det = a11 * a22 - a12 * a12
        tr = a11 + a22
        lam_min = 0.5 * (tr - np.sqrt(np.maximum(tr * tr - 4 * det, 0)))
        ok = lam_min > 0.02 * float(np.median(tr)) + 1e-6  # 무늬가 한 방향뿐이거나 없는 칸은 빼고 이웃으로 메운다
        dx = np.where(ok, (a22 * b1 - a12 * b2) / np.where(ok, det, 1), np.nan)
        dy = np.where(ok, (a11 * b2 - a12 * b1) / np.where(ok, det, 1), np.nan)
        f = np.stack([dx, dy], -1).astype(np.float32)
        f[np.hypot(f[..., 0], f[..., 1]) > 2] = np.nan  # 한 번에 크게 움직이라는 칸은 믿지 않는다(움직인 물건·반사)
        fld = fld + _fill_field(f)
    return H, fld


def merge_burst(img, src):
    """앱의 무음 찍기는 카메라 영상에서 여러 장(burst_0.yuv …, 예전 판은 src.jpg + burst_1.jpg …)을 이어서 떼어 낸다.
    폰 카메라가 사진을 찍을 때 하는 여러 장 합성과 같은 일을 한다:
      1) 가장 선명한 장을 기준으로 고르고, 흔들려 흐린 장(선명도 기준의 60% 미만)은 뺀다
      2) 나머지를 기준에 맞춘다 — 칸별 위상 상관으로 호모그래피(종이 평면·원근), 그 위에 칸별 남은 이동(_align_frame)
      3) 픽셀마다 기준과 얼마나 다른지로 무게를 줘 합친다(움직인 것·덜 맞은 곳이 겹쳐 보이는 '고스트'를 막는다)
    잡음은 대략 √(장수)배 준다. 합친 그림은 merged.jpg로 남겨 다시 처리할 때 그대로 쓴다."""
    import glob
    d = os.path.dirname(os.path.abspath(src))
    merged_p = os.path.join(d, "merged.jpg")
    if os.path.isfile(merged_p):
        m = cv2.imread(merged_p)
        if m is not None:
            log("    여러 장 합친 그림(merged.jpg)을 씀")
            return m

    def idx(p):
        try:
            return int(os.path.basename(p).split("_")[1].split(".")[0])
        except Exception:
            return 0
    yuv = sorted(glob.glob(os.path.join(d, "burst_*.yuv")), key=idx)
    if yuv:
        cand = yuv
    else:
        jp = sorted(glob.glob(os.path.join(d, "burst_*.jpg")), key=idx)
        if not jp:
            return img
        cand = [None] + jp  # None = img(src.jpg)
    try:
        t0 = time.time()
        h, w = img.shape[:2]
        kh = 0.5 if max(h, w) > 2400 else 1.0  # 맞추기는 반 크기에서(빠르다; 0.05px 정밀도 → 원본 0.1px)

        def load(p):
            f = img if p is None else _read_frame(p)
            return f if f is not None and f.shape == img.shape else None

        def half_hp(f):
            g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
            if kh < 1:
                g = cv2.resize(g, None, fx=kh, fy=kh, interpolation=cv2.INTER_AREA)
            return _hp(g.astype(np.float32))

        scores = []  # 선명도: 4분의 1 크기 그림의 고주파 세기
        for p in cand:
            f = load(p)
            if f is None:
                scores.append(-1.0)
                continue
            g = cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
            scores.append(float(_hp(g.astype(np.float32)).var()))
        best = int(np.argmax(scores))
        if scores[best] <= 0:
            return img
        # 카메라가 보여 준 사각형(quad.txt)은 첫 장 기준이다 → 첫 장이 많이 흐리지 않으면 첫 장을 기준으로(좌표가 그대로 맞게)
        if yuv and os.path.isfile(os.path.join(d, "quad.txt")) and scores[0] >= 0.7 * scores[best]:
            best = 0
        ref = load(cand[best])
        # 종이 둘레만 합친다(사진의 3분의 1쯤 — 빠르고 메모리도 적게). 못 찾으면 전체
        x0, y0, x1, y1 = 0, 0, w, h
        q = _load_quad_hint(src, img.shape) if best == 0 else None  # 카메라가 보여 준 사각형이 있으면 그것으로
        if q is None:
            try:
                q = find_page_quad(ref, refine=False)
            except Exception:
                q = None
        if q is not None:
            mg = 0.04 * max(h, w)
            x0, y0 = max(0, int(q[:, 0].min() - mg)), max(0, int(q[:, 1].min() - mg))
            x1, y1 = min(w, int(q[:, 0].max() + mg)), min(h, int(q[:, 1].max() + mg))
            if (x1 - x0) * (y1 - y0) < 0.05 * w * h:
                x0, y0, x1, y1 = 0, 0, w, h
        cw, ch = x1 - x0, y1 - y0
        kh = 0.5 if max(cw, ch) > 1600 else 1.0
        refc = ref[y0:y1, x0:x1]
        Rh = half_hp(refc)
        ref_full = cv2.GaussianBlur(cv2.cvtColor(refc, cv2.COLOR_BGR2GRAY), (0, 0), 1.2).astype(np.float32)
        acc = refc.astype(np.float32)
        wsum = np.ones((ch, cw), np.float32)
        D = np.diag([1 / kh, 1 / kh, 1.0])
        n = 1
        TAU = 12.0
        for i, p in enumerate(cand):
            if i == best or scores[i] < 0.6 * scores[best]:
                continue
            f = load(p)
            if f is None:
                continue
            fc = np.ascontiguousarray(f[y0:y1, x0:x1])
            del f
            r = _align_frame(Rh, half_hp(fc))
            if r is None:
                continue
            Hh, fld = r
            Hf = D @ Hh @ np.linalg.inv(D)
            mp = _field_maps(Hf, fld, cw, ch, scale=1 / kh)
            wf = cv2.remap(fc, mp, None, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
            valid = cv2.inRange(mp, (0.0, 0.0), (cw - 1.0, ch - 1.0))
            del mp
            dg = cv2.GaussianBlur(cv2.cvtColor(wf, cv2.COLOR_BGR2GRAY), (0, 0), 1.2).astype(np.float32)
            cv2.subtract(dg, ref_full, dst=dg)
            cv2.multiply(dg, dg, dst=dg, scale=1.0 / (TAU * TAU))
            wt = cv2.divide(1.0, dg + 1.0)               # 기준과 다를수록 무게가 작다(고스트 막기)
            wt[valid == 0] = 0
            cv2.accumulateProduct(wf.astype(np.float32), cv2.merge([wt, wt, wt]), acc)
            wsum += wt
            n += 1
            del wf, valid, dg, wt, fc
        if n < 2:
            return ref
        out = ref.copy()
        out[y0:y1, x0:x1] = np.clip(acc / wsum[..., None] + 0.5, 0, 255).astype(np.uint8)
        log(f"    여러 장 합성: {len(cand)}장 중 {n}장을 맞춰 합침(잡음 약 {math.sqrt(float(wsum.mean())):.1f}분의 1, {time.time() - t0:.1f}초)")
        if yuv:
            try:
                cv2.imwrite(merged_p, out, [cv2.IMWRITE_JPEG_QUALITY, 95])
                if MERGE_CLEANUP:
                    for p in yuv:
                        os.remove(p)
            except Exception as e:
                log(f"    (합친 그림 저장 실패: {e})")
        return out
    except Exception as e:
        log(f"    (여러 장 겹치기 실패: {e})")
        return img


def text_char_px(flat):
    """글자 높이(px) 어림: 밝기 문턱으로 잉크 조각을 나눠, 글자 크기 조각들의 높이(상위 사분위). 근거가 부족하면 None.
    한글은 한 글자가 여러 조각(ㅎ·ㅏ·ㄴ)으로 나뉘므로 가운데값 대신 75% 값을 쓴다."""
    g = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)
    th = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    n, cc, st, _ = cv2.connectedComponentsWithStats(th, 8)
    h, w, a = st[1:, 3], st[1:, 2], st[1:, 4]
    sel = (h >= 4) & (h <= 200) & (w >= 2) & (w <= 3 * h) & (a >= 6)
    if sel.sum() < 60:
        return None
    return float(np.percentile(h[sel], 75))


def upscale_small_text(flat, target=22.0, max_scale=3.0, max_side=4200):
    """글자 높이가 target보다 많이 작으면(1.3배 넘게) 사진을 키운다: 고차 보간(바이큐빅) + 약한 선명화.
    정보가 늘지는 않지만, OCR과 글꼴 대조·윤곽 따기가 픽셀이 너무 적어 뭉개지는 것을 막는다."""
    try:
        cpx = text_char_px(flat)
        if cpx is None or cpx <= 0:
            return flat
        k = min(max_scale, target / cpx, max_side / max(flat.shape[:2]))
        if k < 1.3:
            return flat
        up = cv2.resize(flat, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        blur = cv2.GaussianBlur(up, (0, 0), 0.8 * k)
        up = cv2.addWeighted(up, 1.5, blur, -0.5, 0)  # 키우며 무뎌진 획 가장자리를 조금 세운다
        log(f"    작은 글자(약 {cpx:.0f}px) → 사진을 {k:.1f}배 키워 처리 {flat.shape[1]}x{flat.shape[0]} → {up.shape[1]}x{up.shape[0]}")
        return up
    except Exception as e:
        log(f"    (작은 사진 키우기 실패: {e})")
        return flat


_LAST_HOW = ""
COVER_STAPLES = True  # 스테이플러 심·펀치 구멍을 종이 색으로 덮는다(대부분 글자를 가리지 않는 자리에 있다)


def cover_staples_holes(flat):
    """종이 가장자리의 스테이플러 심과 펀치 구멍을 찾아 종이 색으로 덮는다.
    - 펀치 구멍: 가장자리 12% 안, 지름이 쪽 폭의 1.5~5%인 둥근 얼룩(원에 가까움 0.7 이상, 속이 꽉 참)
    - 스테이플러 심: 네 귀퉁이 18% 안, 길이가 쪽 폭의 2~9%이고 가늘고 긴(길이/두께 4 이상) 막대, 검정보다 옅은 쇠붙이 회색
      (글자 'l'·'1'은 짧고, 밑줄·괘선은 길어서 걸리지 않는다). 주변에 다른 잉크가 붙어 있으면(글자 위) 덮지 않는다"""
    try:
        H, W = flat.shape[:2]
        lab = cv2.cvtColor(flat, cv2.COLOR_BGR2LAB).astype(np.float32)
        Lc = lab[..., 0]
        bright = lab[Lc >= np.percentile(Lc, 70)]
        paper = np.median(bright, axis=0)
        ink = (np.linalg.norm(lab - paper, axis=2) > 28).astype(np.uint8)
        ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, cc, st, cen = cv2.connectedComponentsWithStats(ink, 8)
        cover = np.zeros((H, W), np.uint8)
        found = {"구멍": 0, "심": 0}
        S_ = min(H, W)
        for i in range(1, n):
            x, y, w, h, a = st[i]
            cx, cy = cen[i]
            near = min(cx, cy, W - cx, H - cy)
            m = (cc[y:y + h, x:x + w] == i).astype(np.uint8)
            kind = None
            d = max(w, h)
            # 구멍 지름은 5.5~6.5mm(A4 짧은 변의 2.6~3.1%). 동그라미 숫자(①②, 1.2~1.8%)는 작고 속이 비어 걸리지 않게
            if near < 0.12 * S_ and 0.022 * S_ <= d <= 0.05 * S_ and 0.75 <= w / max(1, h) <= 1.33:
                cn, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                per = sum(cv2.arcLength(c, True) for c in cn)
                circ = 4 * math.pi * a / max(1.0, per * per)
                if circ >= 0.7 and a >= 0.8 * math.pi * (d / 2) ** 2:
                    kind = "구멍"
            if kind is None and min(cx, W - cx) < 0.18 * W and min(cy, H - cy) < 0.18 * H and 0.02 * S_ <= d <= 0.09 * S_:
                cn, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
                (_, _), (rw, rh), _ = cv2.minAreaRect(max(cn, key=cv2.contourArea))
                L_, T_ = max(rw, rh), max(1.0, min(rw, rh))
                meanL = float(Lc[y:y + h, x:x + w][m > 0].mean())
                if L_ / T_ >= 4 and T_ <= 0.012 * S_ and meanL > 70 and a >= 0.5 * L_ * T_:
                    kind = "심"
            if kind is None:
                continue
            # 둘레에 다른 잉크(글자)가 붙어 있으면 덮지 않는다
            g = int(0.01 * S_) + 2
            X0, Y0, X1, Y1 = max(0, x - g), max(0, y - g), min(W, x + w + g), min(H, y + h + g)
            ring = (cc[Y0:Y1, X0:X1] != i) & (ink[Y0:Y1, X0:X1] > 0)
            if ring.sum() > 0.15 * a:
                continue
            found[kind] += 1
            cover[y:y + h, x:x + w] |= m
        if not cover.any():
            return flat
        cover = cv2.dilate(cover, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        out = flat.copy()
        out[cover > 0] = cv2.cvtColor(np.uint8([[paper]]), cv2.COLOR_LAB2BGR)[0, 0]
        log(f"    스테이플러 심 {found['심']}개·펀치 구멍 {found['구멍']}개를 종이 색으로 덮음")
        return out
    except Exception as e:
        log(f"    (스테이플러·구멍 덮기 실패: {e})")
        return flat


def trim_to_paper(page):
    """편 쪽(조명 보정 전)에서 종이 밖(책상·바닥)을 잘라낸다. 이미 반듯하게 편 뒤라 종이 가장자리는 가로·세로 직선이다.
    네 변마다 가장자리 18% 안에서, 거의 모든 줄에 걸쳐 같은 방향으로 밝기가 바뀌는 세로(가로) 경계를 찾고
    (글자는 드문드문이라 가운데값에 안 잡힌다), 경계 밖이 종이와 색이 다르면 거기서 자른다."""
    try:
        H, W = page.shape[:2]
        k = 800.0 / max(H, W)
        sm = cv2.resize(page, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB).astype(np.float32)
        L = cv2.GaussianBlur(lab[..., 0], (0, 0), 1.5)
        h, w = L.shape
        gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
        c = lab[int(h * 0.3):int(h * 0.7), int(w * 0.3):int(w * 0.7)].reshape(-1, 3)
        paper = np.median(c[c[:, 0] >= np.percentile(c[:, 0], 50)], axis=0)
        mx, my = int(0.18 * w), int(0.18 * h)
        # 열(행)마다 세로(가로) 경계의 세기: 거의 온 길이에 걸친 경계만 남도록 가운데값(상자 선은 쪽의 일부에만 걸쳐 빠진다)
        colx = np.abs(np.median(gx[int(h * 0.03):int(h * 0.97)], axis=0))
        rowy = np.abs(np.median(gy[:, int(w * 0.03):int(w * 0.97)], axis=1))

        def peaks(prof, lo, hi, outer_first_from_low):
            """경계 후보(세기 6 이상인 봉우리)를 바깥쪽부터"""
            ps = [j for j in range(max(1, lo), min(len(prof) - 1, hi))
                  if prof[j] >= 6.0 and prof[j] >= prof[j - 1] and prof[j] >= prof[j + 1]]
            return ps if outer_first_from_low else ps[::-1]

        # 글자 같은 가는 어두운 획(블랙햇): 잘라낼 쪽에 이것이 있으면 종이 내용이 걸친 것이므로 자르지 않는다
        k9 = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        clo = cv2.morphologyEx(L, cv2.MORPH_CLOSE, k9)
        chroma_ok = np.linalg.norm(cv2.GaussianBlur(lab[..., 1:], (0, 0), 3) - paper[1:], axis=2) < 8
        # 종이 색 바탕 위의 획만 센다(책상 무늬·바닥의 반사는 바탕이 종이 색이 아니다)
        bh = ((clo - L) > 35) & (clo > 0.75 * paper[0]) & chroma_ok
        bh[:4, :] = bh[-4:, :] = bh[:, :4] = bh[:, -4:] = False  # 그림 끝의 닫기 연산 찌꺼기

        def differs(region, strokes):
            if region.size == 0 or strokes.size == 0:
                return False
            if int(strokes.sum()) > 25:  # 쪽 번호 한 글자라도 걸치면 자르지 않는다
                return False
            med = np.median(region.reshape(-1, 3), axis=0)
            # 그늘진 종이는 어두워져도 색(a·b)은 그대로다 → 색이 다르거나(책상), 아주 어두울 때(검은 바닥)만 종이 밖으로 본다
            return float(np.linalg.norm(med[1:] - paper[1:])) > 6.0 or med[0] < 0.45 * paper[0]

        # 바깥에서 안쪽으로 보며, 경계 밖이 종이와 다른(책상) 첫 경계에서 자른다. 상자 선은 밖도 종이라 걸리지 않는다
        x0, x1, y0, y1 = 0, w, 0, h
        cy0, cy1, cx0, cx1 = int(h * 0.3), int(h * 0.7), int(w * 0.3), int(w * 0.7)
        for e in peaks(colx, 2, mx, True):
            if differs(lab[cy0:cy1, :max(1, e - 2)], bh[:, :max(1, e - 2)]):
                x0 = e + 2
                break
        for e in peaks(colx, w - mx, w - 2, False):
            if differs(lab[cy0:cy1, min(w - 1, e + 3):], bh[:, min(w - 1, e + 3):]):
                x1 = e - 1
                break
        for e in peaks(rowy, 2, my, True):
            if differs(lab[:max(1, e - 2), cx0:cx1], bh[:max(1, e - 2), :]):
                y0 = e + 2
                break
        for e in peaks(rowy, h - my, h - 2, False):
            if differs(lab[min(h - 1, e + 3):, cx0:cx1], bh[min(h - 1, e + 3):, :]):
                y1 = e - 1
                break
        if (x0, y0, x1, y1) == (0, 0, w, h) or (x1 - x0) * (y1 - y0) < 0.5 * w * h:
            return page
        X0, Y0, X1, Y1 = int(x0 / k), int(y0 / k), int(min(W, x1 / k)), int(min(H, y1 / k))
        log(f"    종이 밖 잘라내기: {W}x{H} → {X1 - X0}x{Y1 - Y0}")
        out = page[Y0:Y1, X0:X1].copy()
        # 종이 가장자리가 살짝 비뚤어 남은 바닥(아주 어두운 조각, 가장자리에 붙고 띠 4% 안)은 종이 색으로 메운다
        o_lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
        dark = (o_lab[..., 0].astype(np.float32) < 0.45 * paper[0]).astype(np.uint8)
        n_, cc_, st_, _ = cv2.connectedComponentsWithStats(dark, 8)
        oh, ow = out.shape[:2]
        band = 0.04 * min(oh, ow)
        fillm = np.zeros((oh, ow), bool)
        for i in range(1, n_):
            x, y, bw, bh2, a = st_[i]
            touch = x == 0 or y == 0 or x + bw >= ow or y + bh2 >= oh
            thin = min(y + bh2, oh - y) <= band or min(x + bw, ow - x) <= band
            if touch and thin and (bh2 <= band or bw <= band):
                fillm |= cc_ == i
        if fillm.any():
            pc = np.median(out[o_lab[..., 0] >= np.percentile(o_lab[..., 0], 70)].reshape(-1, 3), axis=0).astype(np.uint8)
            out[cv2.dilate(fillm.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0] = pc
        return out
    except Exception as e:
        log(f"    (종이 밖 잘라내기 실패: {e})")
        return page


QUAD_HINT = None  # 카메라 화면에 보였던 종이 사각형(이 그림의 px, TL·TR·BR·BL). prepare가 quad.txt에서 읽는다


CROP_ORIGINAL = True  # 카메라로 찍은 쪽: 화면에 보였던 종이 사각형 둘레만 잘라 원본(src.jpg)으로 삼는다(전체는 src_full.jpg)
PRINCIPAL = None      # 잘라 낸 원본에서 광축(렌즈 가운데)의 위치(px). None이면 그림 가운데
FULL_MAX = None       # 잘라 내기 전 사진의 긴 변(px). 초점거리를 모를 때 어림에 쓴다


def _load_crop(src):
    """crop.txt("x0 y0 원래폭 원래높이 초점거리px") → 값 다섯 개, 없으면 None."""
    p = os.path.join(os.path.dirname(os.path.abspath(src)), "crop.txt")
    try:
        v = [float(t) for t in open(p, encoding="utf-8").read().split()]
        return tuple(v) if len(v) == 5 else None
    except Exception:
        return None


def _crop_to_hint(src, img, quad):
    """종이 사각형 둘레(5% 여유)만 잘라 src.jpg로 쓴다. 사진 전체는 src_full.jpg로 남기고, 잘라 낸 자리·초점거리는
    crop.txt에, 사각형은 잘라 낸 그림 기준의 quad.txt(회전 0)로 다시 쓴다. 돌려주는 값: (잘라 낸 그림, 그 안의 사각형)."""
    h, w = img.shape[:2]
    q = np.asarray(quad, np.float64)
    (x0, y0), (x1, y1) = q.min(0), q.max(0)
    m = 0.05 * max(x1 - x0, y1 - y0)
    X0, Y0 = max(0, int(x0 - m)), max(0, int(y0 - m))
    X1, Y1 = min(w, int(math.ceil(x1 + m))), min(h, int(math.ceil(y1 + m)))
    if (X1 - X0) * (Y1 - Y0) > 0.75 * w * h:   # 종이가 사진을 거의 채움 → 자를 것이 없다
        return img, quad
    global PRINCIPAL
    crop = np.ascontiguousarray(img[Y0:Y1, X0:X1])
    d = os.path.dirname(os.path.abspath(src))
    full = os.path.join(d, "src_full.jpg")
    if not os.path.exists(full):
        os.replace(src, full)                  # 처음 찍은 사진 전체는 지우지 않고 따로 둔다
    tmp = os.path.join(d, ".src_crop.jpg")
    cv2.imwrite(tmp, crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
    os.replace(tmp, src)
    mp = os.path.join(d, "merged.jpg")
    if os.path.isfile(mp):                     # 다시 변환할 때 merge_burst가 쓰는 합친 그림도 같은 자리로
        cv2.imwrite(tmp, crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
        os.replace(tmp, mp)
    with open(os.path.join(d, "crop.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"{X0} {Y0} {w} {h} {FOCAL_HINT or 0:.2f}")
    q2 = q - np.array([X0, Y0], np.float64)
    cw, ch = X1 - X0, Y1 - Y0
    with open(os.path.join(d, "quad.txt"), "w", encoding="utf-8") as fh:
        fh.write("0 " + " ".join(f"{x / cw:.6f} {y / ch:.6f}" for x, y in q2))
    global FULL_MAX
    PRINCIPAL, FULL_MAX = (w / 2.0 - X0, h / 2.0 - Y0), float(max(w, h))
    log(f"    원본을 종이 둘레로 잘라 둠: {w}x{h} → {cw}x{ch} (사진 전체는 src_full.jpg)")
    return crop, q2.astype(np.float32)


def _load_quad_hint(src, shape):
    """quad.txt("회전 x0 y0 … x3 y3", 센서 방향 0..1) → 이 그림(회전 적용된) 좌표의 사각형. 없거나 이상하면 None."""
    p = os.path.join(os.path.dirname(os.path.abspath(src)), "quad.txt")
    if not os.path.isfile(p):
        return None
    try:
        v = [float(t) for t in open(p, encoding="utf-8").read().split()]
        if len(v) != 9:
            return None
        rot = int(round(v[0])) % 360
        h, w = shape[:2]
        sw_, sh_ = (w, h) if rot in (0, 180) else (h, w)  # 센서 방향 그림의 크기
        pts = []
        for i in range(4):
            x, y = v[1 + 2 * i] * sw_, v[2 + 2 * i] * sh_
            x, y = {90: (sh_ - y, x), 180: (sw_ - x, sh_ - y), 270: (y, sw_ - x)}.get(rot, (x, y))
            pts.append((x, y))
        q = np.array(pts, np.float64)
        # 순서: 가운데 둘레 각도로 돌린 뒤 x+y가 가장 작은 점(왼쪽 위)부터 시계 방향
        c = q.mean(0)
        q = q[np.argsort(np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]))]
        q = np.roll(q, -int(np.argmin(q.sum(1))), axis=0)
        if cv2.contourArea(q.astype(np.float32)) < 0.03 * w * h:
            return None
        return q.astype(np.float32)
    except Exception:
        return None


def _quad_from_hint(img, hint):
    """카메라가 보여 준 사각형을 바탕으로: 엔진이 찾은 사각형이 거의 같으면(모서리 4% 안) 그것, 아니면 각 변을 바로 옆
    (1.2% 안)의 종이 경계에 맞춘 것(2% 넘게 움직이면 안 믿음), 그것도 아니면 보여 준 그대로."""
    h, w = img.shape[:2]
    diag = math.hypot(h, w)
    q0 = np.asarray(hint, np.float32)

    def dist(a, b):
        return float(np.max(np.linalg.norm(np.asarray(a, np.float64) - np.asarray(b, np.float64), axis=1)))
    try:
        qe = find_page_quad(img)
    except Exception:
        qe = None
    if qe is not None and dist(qe, q0) < 0.04 * diag:
        log("    종이 사각형: 카메라 화면의 사각형(엔진이 다시 찾은 것과 같음)")
        return qe
    try:
        qr = _refine_quad(img, q0)
        if np.all(np.isfinite(qr)) and dist(qr, q0) < 0.02 * diag:
            log("    종이 사각형: 카메라 화면의 사각형(경계에 맞춰 다듬음)")
            return qr
    except Exception:
        pass
    log("    종이 사각형: 카메라 화면의 사각형 그대로")
    return q0


def _paper_fills_image(img):
    """사진 가장자리(네 변의 얇은 띠) 가운데 셋 이상이 종이색(가운데 종이만큼 밝고 색이 거의 없음)이면 True:
    종이가 사진을 꽉 채웠거나, 이미 잘라 낸 스캔·화면 캡처, 흰 바탕 위 종이."""
    h, w = img.shape[:2]
    k = min(1.0, 400.0 / max(h, w))
    sm = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img
    g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY).astype(np.float32)
    sat = cv2.cvtColor(sm, cv2.COLOR_BGR2HSV)[..., 1].astype(np.float32)
    hh, ww = g.shape
    core = g[hh // 4: 3 * hh // 4, ww // 4: 3 * ww // 4]
    paper = float(np.percentile(core, 90))
    if paper < 120:
        return False
    is_paper = (g > 0.8 * paper) & (sat < 55)
    bw, bh = max(2, int(0.03 * ww)), max(2, int(0.03 * hh))
    sides = [is_paper[:bh, :], is_paper[-bh:, :], is_paper[:, :bw], is_paper[:, -bw:]]
    return sum(float(s.mean()) >= 0.8 for s in sides) >= 3


def rectify_auto(img, max_side=2400):
    """용지 테두리로 펴되, 테두리가 사진 가장자리에 걸렸거나 글자·선의 방향과 어긋나면 내용(소실점)으로 편다.
    편 뒤 남은 작은 기울기는 straighten으로 마저 없앤다. 돌려주는 값: (그림 또는 None, page_mm, 폈나)."""
    # 바탕은 '찾은 사각형대로 자르기'다:
    #  - 앱 카메라로 찍었으면 화면에 보여 준 사각형(quad.txt)을 그대로 쓴다(엔진이 찾은 것이 거의 같거나, 바로 옆에
    #    또렷한 종이 경계가 있을 때만 그쪽으로 조금 옮긴다)
    #  - 아니면 엔진이 찾은 사각형. 네 변이 사진 안에 있으면 무조건 그것으로 자른다
    #  글자 방향으로 펴기는 사각형이 없거나 종이가 사진 밖으로 넘칠 때만 쓴다
    #  (예전엔 찾은 사각형을 글자 방향과 견줘 버리곤 해서, 옆 종이에 끌려 책상째 펴는 일이 있었다)
    global _LAST_HOW, _LAST_3D
    quad, hinted = None, False
    if QUAD_HINT is not None:
        quad, hinted = _quad_from_hint(img, QUAD_HINT), True
    if quad is None:
        quad = find_page_quad(img)
    # 종이가 사진을 꽉 채웠거나(이미 잘라 낸 스캔·화면 캡처·흰 바탕) 가장자리가 모두 종이색이면, 찾은 사각형이 작을 때
    # 그것은 종이 테두리가 아니라 종이 안의 상자·표다 → 사진 전체를 쪽으로 보고 글자·선 방향으로 기울기만 편다
    if _paper_fills_image(img):
        a_img = float(img.shape[0] * img.shape[1])
        a_q = float(cv2.contourArea(np.float32(quad))) if quad is not None else 0.0
        if a_q < 0.55 * a_img:
            log(f"    용지 펴기: 종이가 사진을 채움(찾은 사각형 {a_q / a_img:.0%}는 종이 안의 상자로 봄) → 사진 전체")
            _LAST_3D = False
            page = None
            try:
                vp = content_vps(img)
                if vp is not None:
                    page = rectify_by_content(img, vp, max_side)
            except Exception as e:
                log(f"    (내용으로 펴기 실패: {e})")
            if page is None:
                k = min(1.0, max_side / max(img.shape[:2]))
                page = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img.copy()
                _LAST_HOW = "사진 전체"
            else:
                _LAST_HOW = "사진 전체+글자·선 방향"
            return page, None, True
    vp = None
    inside_ok = quad is not None and (hinted or not quad_on_border(quad, img.shape))
    if not inside_ok:
        try:
            vp = content_vps(img, region=quad if quad is not None else None)
            if vp is None and quad is not None:
                vp = content_vps(img)
        except Exception as e:  # 내용으로 펴기는 덤 — 실패해도 예전처럼
            log(f"    (내용으로 펴기 실패: {e})")
            vp = None
    page, page_mm, how = None, None, ""
    _LAST_3D = False
    if quad is not None and (inside_ok or vp is None or quad_agrees(quad, vp, img.shape)):
        page, page_mm = rectify(img, quad, max_side)
        how = "테두리"
        if PAGE_3D:
            try:
                r3 = rectify_3d(img, quad, page, max_side)
            except Exception as e:
                log(f"    (입체 모델 실패: {e})")
                r3 = None
            if r3 is not None:
                page, page_mm = r3
                how = "테두리+입체 모델"
                _LAST_3D = True
    elif vp is not None:
        page = rectify_by_content(img, vp, max_side)
        how = "글자·선 방향"
    if page is None and quad is not None:
        page, page_mm = rectify(img, quad, max_side)
        how = "테두리(내용 펴기 실패)"
    _LAST_HOW = how
    if page is None:
        return None, None, False
    log(f"    용지 펴기: {how}")
    return page, page_mm, True


def detect_spread(flat):
    """펼친 책처럼 한 사진에 두 쪽이 나란히 있으면 나눌 자리(가로 비율 0..1), 아니면 None.
    조건: 가로로 긴 쪽(가로/세로 1.15~2.1)이고, 가운데(40~60%)에 위에서 아래까지 글자가 없는 틈이나 접힌 곳 그늘(어두운 세로 골)이
    있으며, 왼쪽·오른쪽 반 모두에 글자가 꽤 있다. 판단은 사용자에게 묻는 데만 쓴다(저절로 나누지 않는다)."""
    h, w = flat.shape[:2]
    if not (1.15 <= w / h <= 2.1):
        return None
    g = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.resize(g, (800, max(50, int(800 * h / w))), interpolation=cv2.INTER_AREA)
    hh, ww = g.shape
    band = g[int(0.08 * hh):int(0.92 * hh)]
    bg = cv2.GaussianBlur(band, (0, 0), 12)
    ink = (band < bg - 25).astype(np.float32)            # 글자(주변보다 어두운 작은 것)
    prof = cv2.GaussianBlur(ink.mean(0)[None, :], (0, 0), 3)[0]
    bright = cv2.GaussianBlur(band.mean(0)[None, :], (0, 0), 4)[0]
    a, b = int(0.4 * ww), int(0.6 * ww)
    L = float(prof[int(0.08 * ww):int(0.4 * ww)].mean())
    R = float(prof[int(0.6 * ww):int(0.92 * ww)].mean())
    if min(L, R) < 0.012:
        return None
    xg = a + int(np.argmin(prof[a:b]))                     # 글자가 가장 적은 세로 줄
    gap = prof[xg] < 0.2 * min(L, R)
    side = 0.5 * (np.percentile(bright[int(0.15 * ww):int(0.4 * ww)], 70) + np.percentile(bright[int(0.6 * ww):int(0.85 * ww)], 70))
    xs = a + int(np.argmin(bright[a:b]))                   # 가장 어두운 세로 골(책이 접힌 곳 그늘)
    shadow = bright[xs] < side - 18 and abs(xs - xg) < 0.06 * ww
    if not (gap or shadow):
        return None
    return float((xs if shadow else xg) / ww)


PAPER_A4 = True  # 앱 설정 "종이를 A4 비율로 펴기": 잰 비율이 A4에 가까우면 A4(1:√2)로 맞춘다
A4_RANGE = (1.22, 1.62)        # 종이 테두리로 편 쪽: 이 안이면 A4로 본다(사진으로 잰 비율은 ±10%쯤 틀리곤 한다)
A4_RANGE_WHOLE = (1.33, 1.50)  # 사진 전체를 쪽으로 쓴 경우(잘라 낸 스캔·화면 캡처): 화면 비율(16:10=1.6)은 건드리지 않게 좁게


def snap_a4(flat, page_mm, max_side=2400):
    """편 쪽의 비율이 A4에 가까우면 A4 비율(세로 297:가로 210)로 늘이거나 줄인다. 짧은 변은 그대로 두고 긴 변을 맞춘다
    (해상도를 잃지 않게). 영수증·카드·정사각 메모지처럼 A4와 먼 종이는 잰 비율 그대로 둔다."""
    h, w = flat.shape[:2]
    r = max(h, w) / max(1, min(h, w))
    lo, hi = A4_RANGE_WHOLE if _LAST_HOW.startswith("사진 전체") else A4_RANGE
    if not (lo <= r <= hi):
        log(f"    A4 맞추기 안 함: 비율 {r:.3f}는 A4({math.sqrt(2):.3f})와 멀어 실제 비율로 둠")
        return flat, page_mm
    mm = (210.0, 297.0) if h >= w else (297.0, 210.0)
    short = min(h, w)
    long_ = int(round(short * math.sqrt(2)))
    if long_ > max_side:
        long_, short = max_side, int(round(max_side / math.sqrt(2)))
    nw, nh = (short, long_) if h >= w else (long_, short)
    if (nw, nh) == (w, h):
        return flat, mm
    out = cv2.resize(flat, (nw, nh), interpolation=cv2.INTER_CUBIC if nw * nh > w * h else cv2.INTER_AREA)
    log(f"    A4 비율로 맞춤: {w}x{h} (비율 {r:.3f}) → {nw}x{nh}")
    return out, mm


PAGE_3D = True   # 종이를 3차원(한 방향으로 휜 판)으로 맞춰 펴기
_LAST_3D = False
FOCAL_HINT = None  # 사진의 초점거리(px, 긴 변 기준 비율이 아닌 실제 px). prepare가 EXIF에서 읽어 넣는다


def _focal_px(src, shape):
    """사진 EXIF의 35mm 환산 초점거리 → 이 그림의 px 초점거리(대각선 기준). 없으면 None."""
    try:
        from PIL import Image
        ex = Image.open(src).getexif()
        f35 = ex.get_ifd(0x8769).get(41989) or ex.get(41989)
        if f35 and 10 <= float(f35) <= 300:
            return float(f35) / 43.27 * math.hypot(shape[0], shape[1])
    except Exception:
        pass
    return None


def rectify_3d(img, quad, page0, max_side=2400):
    """종이 테두리(휜 대로)와 글자 줄로 3차원 모델을 맞춰 편다. 휘지 않았거나 근거가 약하면 None(평면 펴기를 그대로 쓴다).
    돌려주는 값: (편 그림, page_mm)."""
    import page3d
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), 1.5).astype(np.float32)
    edges = page3d.edge_points(gray, np.asarray(quad, np.float32))
    # 변을 밝기로 못 찾은 곳(연한 색 책상)은 '종이다움'으로
    if sum(len(e) for e in edges) < 200:
        P = cv2.GaussianBlur(_paperness(cv2.cvtColor(img, cv2.COLOR_BGR2LAB)).astype(np.float32), (0, 0), 1.5)
        e2 = page3d.edge_points(P, np.asarray(quad, np.float32))
        edges = [b if len(b) > len(a) else a for a, b in zip(edges, e2)]
    # 글자 줄: 평면으로 편 쪽에서 찾아 사진 좌표로 되돌린다
    tl, tr, br, bl = quad
    Hh, Ww = page0.shape[:2]
    M = cv2.getPerspectiveTransform(np.float32([tl, tr, br, bl]), np.float32([[0, 0], [Ww, 0], [Ww, Hh], [0, Hh]]))
    Mi = np.linalg.inv(M)
    htr, vtr = _ink_segments(page0, tracks=True)

    def back(t):
        p = np.c_[np.asarray(t, np.float64), np.ones(len(t))] @ Mi.T
        return p[:, :2] / p[:, 2:3]
    htr = [back(t) for t in htr]
    vtr = [back(t) for t in vtr]
    res = page3d.fit(img.shape, quad, edges, htr, vtr, f0=FOCAL_HINT, log=log, c0=PRINCIPAL, full_max=FULL_MAX)
    if res is None:
        return None
    # 쓰는 때: (가) 눈에 띄게 휘었고(활꼴 높이 0.4% 넘음) 휜 모델이 근거를 평면보다 잘 설명할 때,
    #          (나) 휘지 않았어도 네 변이 모두 또렷하고 잘 맞을 때(변을 따라 정확히 자르므로 꼭짓점 네 개로 펴기보다 정확)
    curved_ok = res["curved"] >= 0.004 and res["cost"] <= 0.9 * res["cost_plane"] and res["cost"] <= 6.0
    edges_ok = res["n_edge"] == 4 and res["cost"] <= 2.5
    if not (curved_ok or edges_ok):
        return None
    # 말이 안 되는 휨은 버린다: 책상 위 낱장이 활꼴 높이 8%(A4에서 2.4cm)를 넘게 휘는 일은 드물고,
    # 근거(글자 줄)가 적을 때 모델이 엉뚱하게 크게 휘는 쪽으로 빠지곤 했다(쪽이 23% 휜 것으로 보고 길게 늘림)
    if res["curved"] > 0.08 or (res["curved"] > 0.03 and len(htr) + len(vtr) < 30):
        log(f"    (입체 모델 버림: 휜 정도 {100 * res['curved']:.1f}%는 믿기 어려움)")
        return None
    out, (Wu, Hu) = page3d.unwarp(img, res, max_side)
    ratio, page_mm = Hu / Wu, None
    # 펴진 비율이 네 꼭짓점으로 잰 비율과 크게 다르면(휨으로 늘어나는 길이는 몇 %도 안 된다) 모델이 틀린 것
    r_plane = true_aspect(quad, img.shape, FOCAL_HINT)
    tol = 0.07
    if r_plane is None:
        tl_, tr_, br_, bl_ = [np.asarray(p, np.float64) for p in quad]
        r_plane = (np.linalg.norm(bl_ - tl_) + np.linalg.norm(br_ - tr_)) / (np.linalg.norm(tr_ - tl_) + np.linalg.norm(br_ - bl_))
        tol = 0.15
    if abs(ratio / r_plane - 1) > tol:
        log(f"    (입체 모델 버림: 펴진 비율 {ratio:.3f}가 꼭짓점으로 잰 비율 {r_plane:.3f}와 너무 다름)")
        return None
    if abs(ratio / math.sqrt(2) - 1) < 0.03:
        page_mm = (210.0, 297.0)
    elif abs(ratio * math.sqrt(2) - 1) < 0.03:
        page_mm = (297.0, 210.0)
    log(f"    입체 모델로 폄: {out.shape[1]}x{out.shape[0]} (휜 정도 {100 * res['curved']:.1f}%)")
    return out, page_mm


def refine_geometry(flat):
    """편 쪽(조명을 고른 뒤)에 남은 기울기·휨을 마저 바로잡는다. 긴 직선이 실제로 더 곧아질 때만 받아들인다
    — 이미 잘 편 쪽을 흔들지 않게. 조명을 고르기 전에 재면 그늘 경계가 선으로 잡혀 틀린다."""
    try:
        dev = axis_dev(flat)
        for name, fn in (("기울기", straighten), ("휜 곳", dewarp)):
            if dev is None or dev < 0.12:
                break
            p2, amt = fn(flat)
            if not amt or p2 is flat:
                continue
            d2 = axis_dev(p2)
            if d2 is not None and d2 < dev - max(0.05, 0.25 * dev):
                log(f"    {name} 보정: 긴 직선의 기울기 {dev:.2f}→{d2:.2f}도")
                flat, dev = p2, d2
    except Exception as e:
        log(f"    (기울기·휨 보정 실패: {e})")
    if CURL_FLATTEN and not _LAST_3D:  # 입체 모델로 이미 폈으면 한 번 더 펴지 않는다
        try:
            flat, _ = curl_flatten(flat)  # 휜 종이(원통형 면) 펴기 — 줄이 실제로 곧아질 때만
        except Exception as e:
            log(f"    (입체 펴기 실패: {e})")
    return flat


CURL_FLATTEN = True


def process(src, out_svg, lang="kor+eng", font_dirs=None, max_side=2400, do_rectify=True,
            embed_reference=True, debug_dir=None, min_text_score=0.78, prepared=None):
    T = {}
    t0 = time.time()
    if prepared is None:
        img = cv2.imread(src)
        if img is None:
            raise SystemExit(f"이미지를 열 수 없습니다: {src}")
    stats = dict(source=os.path.basename(src))

    # 1) 펴기 + 평탄화 (앱은 미리 해 둔 것을 넘긴다)
    if prepared is None:
        prepared = prepare(src, max_side, do_rectify)
    flat, page_mm, found = prepared
    quad = True if found else None
    H, W = flat.shape[:2]
    u = W / 1654.0  # 길이 임계값의 기준 단위(A4 200dpi에서 1)
    rules, work = extract_rules(flat, u)
    stats.update(page_found=quad is not None, size=[W, H], page_mm=page_mm)
    try:
        sp = detect_spread(flat)
        if sp:
            stats["spread"] = round(sp, 4)
            log(f"    펼친 책 두 쪽으로 보임(나눌 자리: 가로 {sp:.0%}) — 앱이 나눌지 묻는다")
    except Exception as e:
        log(f"    (두 쪽 찾기 실패: {e})")
    T["rectify"] = time.time() - t0
    progress(0.08, "용지 펴기")
    log(f"[1] 용지 {'검출' if quad is not None else '미검출(전체 사용)'} → {W}x{H}px")
    if not RAQM:
        log("    (Pillow에 Raqm 조판 기능이 없어 단순 조판으로 진행합니다: 커닝·합자 없이 글자를 놓습니다)")
    stats["raqm"] = bool(RAQM)

    # 2) 색 면 분할
    t = time.time()
    labels, palette, pal_bgr, pal_thick, photos, photo_mask, lab = segment(work, u)
    paper_ink = 0
    if mark_reversed(labels, len(palette), u):  # 어두운 바탕 위의 흰 글자·무늬
        palette = np.vstack([palette, WHITE[None]])
        pal_bgr, pal_thick = pal_bgr + [np.array([255, 255, 255], np.uint8)], np.append(pal_thick, True)
        paper_ink = len(palette)
    maths = place_formulas(work, labels, u, stats) if MATH_BACKEND is not None else []
    cmap, comps = label_components(labels, len(palette), max(4, int(6 * u * u)))
    T["segment"] = time.time() - t
    progress(0.32, "색 나누기")
    log(f"[2] 팔레트 {len(palette)}색: {' '.join(to_hex(c) for c in pal_bgr)} / 사진 영역 {len(photos)}곳")

    # 3) 글자 줄 찾기 → 줄별 잉크 그림 → OCR
    t = time.time()
    big = (comps[:, 4] > 0.09 * H) | (comps[:, 3] > 0.30 * W) | (comps[:, 5] > (0.08 * W) ** 2)
    cand = ~big & (comps[:, 5] >= 6 * u * u)
    cand[0] = False
    # 빈칸 밑줄 위에 써 넣은 것(대개 손글씨)은 인쇄 글자 줄에 섞이면 OCR을 흐린다 → 글자 줄 찾기에서 빼고 '손글씨' 층으로
    ul = [(min(r["x1"], r["x2"]), max(r["x1"], r["x2"]), r["y1"]) for r in rules
          if r.get("type") == "line" and abs(r["y1"] - r["y2"]) < 1.5 and abs(r["x2"] - r["x1"]) <= 0.35 * W]
    hand_ids = blank_fills(comps, cand, u, W, ul, cmap, cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)) if HAND_SPLIT \
        else np.zeros(0, np.int64)
    hand_map = np.zeros((H, W), bool)
    if len(hand_ids):
        cand[hand_ids] = False
        for i in hand_ids:
            _, x_, y_, w_, h_, _ = comps[i]
            hand_map[y_:y_ + h_, x_:x_ + w_] |= cmap[y_:y_ + h_, x_:x_ + w_] == i
        log(f"    빈칸 손글씨: 밑줄 위 조각 {len(hand_ids)}개를 글자 줄에서 뺌")
    stats["blank_fill_parts"] = int(len(hand_ids))
    pre = []
    gray_full = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)  # 작은 글자 줄의 OCR용
    for ln in find_text_lines(cmap, comps, cand, H, W, u):
        x0, y0, x1, y1 = ln["box"]
        ids = ln["ids"]
        if len(ids) <= 2:  # 요소 한두 개가 전부 원·사각형이면 글자("O", "ㅁ")보다 도형일 가능성이 높다
            prim = []
            for i in ids:
                _, cx_, cy_, cw_, ch_, _ = comps[i]
                Mi = cv2.copyMakeBorder((cmap[cy_:cy_ + ch_, cx_:cx_ + cw_] == i).astype(np.uint8), 4, 4, 4, 4, cv2.BORDER_CONSTANT)
                e = fit_primitive(Mi, u)
                prim.append(bool(e) and len(e) == 1 and e[0]["type"] != "line")
            if all(prim):
                continue
        if len(ids) >= 3:  # 글자 높이에 비해 아주 길고 납작한 요소(밑줄·괘선)는 글자가 아니다
            hs = np.percentile(comps[ids, 4], 75)
            keep = ~((comps[ids, 3] > 2.2 * hs) & (comps[ids, 4] < 0.25 * hs))
            if keep.sum() >= 2 and not keep.all():
                ids = ids[keep]
                x0, y0 = int(comps[ids, 1].min()), int(comps[ids, 2].min())
                x1, y1 = int((comps[ids, 1] + comps[ids, 3]).max()), int((comps[ids, 2] + comps[ids, 4]).max())
                ln["box"] = (x0, y0, x1, y1)
        lh = y1 - y0
        if len(ids) >= 3:  # 줄 맨 앞에 뚝 떨어져 있는 원·사각형은 글머리표/체크박스로 보고 글자에서 뺀다
            order = ids[np.argsort(comps[ids, 1])]
            f0 = order[0]
            _, fx, fy, fw, fh, _ = comps[f0]
            if comps[order[1:], 1].min() - (fx + fw) >= 0.35 * lh and fh >= 0.25 * lh:
                Mi = cv2.copyMakeBorder((cmap[fy:fy + fh, fx:fx + fw] == f0).astype(np.uint8), 4, 4, 4, 4, cv2.BORDER_CONSTANT)
                e = fit_primitive(Mi, u)
                if e and len(e) == 1 and e[0]["type"] != "line":
                    ids = order[1:]
                    x0, y0 = int(comps[ids, 1].min()), int(comps[ids, 2].min())
                    x1, y1 = int((comps[ids, 1] + comps[ids, 3]).max()), int((comps[ids, 2] + comps[ids, 4]).max())
                    ln["box"], lh = (x0, y0, x1, y1), y1 - y0
        pad = int(0.3 * lh)
        cnt = np.bincount(labels[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad].ravel(), minlength=len(palette) + 1)
        bg = int(cnt.argmax())  # 줄 둘레에서 가장 흔한 라벨 = 바탕(종이 또는 색 면). 글자는 소수다
        ids = ids[comps[ids, 0] != bg]  # 'ㅇ' 안쪽처럼 글자에 갇힌 바탕 조각은 글자가 아니다
        if len(ids) == 0:
            continue
        ink_label = int(np.bincount(comps[ids, 0], weights=comps[ids, 5]).argmax())
        bgc = WHITE if bg == 0 else palette[bg - 1]
        inkc = to_lab(pal_bgr[ink_label - 1][None, None])[0, 0]
        v = inkc - bgc
        # 줄의 잉크와 다른 색 조각(압축 잡음, 옆의 장식)은 뺀다. 같은 잉크가 흐려져 바탕 쪽으로 옅어진 색은 남긴다
        pc = np.vstack([WHITE[None], palette])[comps[ids, 0]] - bgc
        tt = (pc @ v) / max(float(v @ v), 1e-6)
        same = (np.linalg.norm(pc - tt[:, None] * v[None], axis=1) < 30) & (tt > 0.25)
        same |= comps[ids, 0] == ink_label
        if not same.all():
            ids = ids[same]
            x0, y0 = int(comps[ids, 1].min()), int(comps[ids, 2].min())
            x1, y1 = int((comps[ids, 1] + comps[ids, 3]).max()), int((comps[ids, 2] + comps[ids, 4]).max())
            ln["box"] = (x0, y0, x1, y1)
        m = np.isin(cmap[y0:y1, x0:x1], ids)
        # 잉크가 덮은 정도 = (픽셀색 - 바탕색)을 '바탕→잉크' 방향에 투영한 값. 밝기 차이가 충분하면 색상 성분은 덜 믿는다
        # (JPEG와 카메라는 색상 정보를 밝기보다 뭉개서 저장하므로, 색 바탕 위의 색 글자가 실제보다 굵어 보인다)
        wv = v * np.float32([1.0, 0.3, 0.3] if abs(v[0]) > 30 else [1.0, 1.0, 1.0])
        proj = ((lab[y0:y1, x0:x1] - bgc) * wv).sum(2) / max(float(v @ wv), 1e-6)
        # 두꺼운 면에서 얻은 색(또는 검정)이면 그 색이 100%. 가는 획에서 추정한 색이면 관측된 최댓값을 100%로 본다
        full = 1.0
        if not pal_thick[ink_label - 1] and pal_bgr[ink_label - 1].any():
            full = max(1.0, float(np.percentile(proj[m], 97)))
        soft = np.clip(proj / full, 0, 1) * cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8))
        ocr_img = soft
        if bg == 0 and (y1 - y0) < SMALL_TEXT_PX:
            # 작게 찍힌 줄(줄 높이 26px 미만): 색으로 뽑은 잉크 그림은 JPEG 색 번짐 때문에 획이 뭉개져 OCR이 못 읽는다
            # → OCR에는 밝기만으로 만든 그림(대비만 늘림)을 준다. 글꼴 맞추기에는 그대로 soft를 쓴다
            gcrop = gray_full[y0:y1, x0:x1].astype(np.float32)
            lo, hi = float(np.percentile(gcrop, 2)), float(np.percentile(gcrop, 98))
            if hi - lo > 30:
                ocr_img = np.clip((hi - gcrop) / (hi - lo), 0, 1)
        pre.append(dict(ids=ids, box=ln["box"], bg=bg, ink_label=ink_label, soft=soft.astype(np.float32), mask=m,
                        ocr_img=ocr_img.astype(np.float32)))
    try:
        words, ocr_sheet = ocr_rows([p_["ocr_img"] for p_ in pre], lang) if pre else ([], None)
    except Exception as e:  # Tesseract가 없거나 언어 데이터가 없을 때: 글자도 도형(경로)으로 남긴다
        log(f"    ! OCR 실패({type(e).__name__}: {str(e)[:80]}) → 글자는 경로로 처리합니다")
        words, ocr_sheet = [[] for _ in pre], None
    T["ocr"] = time.time() - t

    # 4) 줄 단위 글꼴 매칭
    t = time.time()
    faces = load_fonts((font_dirs or []) + default_font_dirs())
    T["fonts_index"] = time.time() - t
    t = time.time()
    fits_all = []
    for p_, ws in zip(pre, words):
        text = " ".join(w["text"] for w in ws)
        conf = float(np.mean([w["conf"] for w in ws])) if ws else 0.0
        if conf < 35 or not any(ch.isalnum() for ch in text):
            ws, conf = [], 0.0  # 첫 OCR이 못 읽은 줄: 아래 '다시 읽기'에서 한 번 더 기회를 준다
        f = LineFit(" ".join(w["text"] for w in ws), [w["text"] for w in ws], p_["soft"], p_["box"][0], p_["box"][1])
        f.ids, f.bg, f.ink_label, f.conf, f.mask, f.result = p_["ids"], p_["bg"], p_["ink_label"], conf, p_["mask"], None
        f.ocr_img = p_["ocr_img"]
        f.amp_free = bool(not pal_thick[f.ink_label - 1] and pal_bgr[f.ink_label - 1].any())
        fits_all.append(f)
    fits = [f for f in fits_all if f.text]
    progress(0.42, "글자 읽기")
    log(f"[3] 글자 줄 후보 {len(pre)}개 → 첫 OCR로 읽힌 줄 {len(fits)}개")
    global KO_LOCL
    KO_LOCL = True
    match_fonts(fits, faces, stats, estimate_blur(lab, labels, palette))
    decide_locl(fits)
    stats["ko_locl"] = KO_LOCL
    T["font_match"] = time.time() - t
    n_pairs = len(fits) * len(faces)
    progress(0.55, "글꼴 맞추기")
    log(f"[4] 글꼴 대입: 줄 {len(fits)}개 × 후보 글꼴 {len(faces)}개 = {n_pairs}쌍 중, 작게 그려 훑기 {stats['coarse_evals']}회"
        f"(전체 글꼴과 견준 줄은 {stats['full_scans']}개) + 제 크기 정밀 비교 {stats['fine_evals']}쌍 ({T['font_match']:.1f}s)")
    t = time.time()
    rescue(fits_all, faces, lang, stats)
    fits = [f for f in fits_all if f.text and f.result]
    harmonize(fits)
    progress(0.82, "문맥 검사")
    hs_ = sorted(f.H for f in fits)
    context_fix(fits, stats, bool(hs_ and hs_[len(hs_) // 2] < 28))
    T["reread"] = time.time() - t
    if stats.get("reread_lines"):
        log(f"    다시 읽기: 미심쩍은 {stats['reread_lines']}줄을 다른 설정으로 재인식 → {stats['reread_changed']}줄 교체 ({T['reread']:.1f}s)")

    # 문서에서 이미 자리 잡은 글꼴(글자 수 기준 상위): 맞는 글꼴이 없는 줄도 먼저 이 글꼴들로 그려 본다(문서 한 벌의 글꼴처럼)
    doc_faces = defaultdict(float)
    for f in fits:
        r = f.result
        if r is not None and r["score"] >= min_text_score and len(f.text) >= 4:
            doc_faces[r["face"]] += len(f.text)
    doc_faces = [fc for fc, _ in sorted(doc_faces.items(), key=lambda kv: -kv[1])[:3]]
    texts, review, text_report = [], [], []
    # 표의 칸(아래 글상자 묶기에서도 쓴다): 칸 안의 짧은 글(A, 17, 원소)은 우연히 맞을 걱정이 적다 → 글자로 바꾸는 기준을 낮춘다
    tables_pre = find_tables(rules, u)
    cells_pre = [c_ for T_ in tables_pre for c_ in T_["cells"]]

    def in_cell(f):
        cx_, cy_ = f.x0 + f.W / 2, f.y0 + f.H / 2
        return any(c_[0] <= cx_ <= c_[2] and c_[1] <= cy_ <= c_[3] and f.W <= c_[2] - c_[0] + 4 for c_ in cells_pre)
    for f in fits:
        r = f.result
        n_ch = len(f.text.replace(" ", ""))
        cell = bool(cells_pre) and in_cell(f)
        # 글자 수가 적을수록 우연히 맞기 쉽다(주황 삼각형이 굵은 'A'와 꽤 닮았다) → 기준을 높인다
        ok = r is not None and r["score"] >= (min_text_score if n_ch >= 4 or cell else 0.88 if n_ch == 3 else 0.93)
        fallback = False
        # 1035(사용자: "글을 인식했는데도 변환 안 한다, 바로 변환해"): OCR 확신 60 → 45, 아래 겹침 기준 0.55 → 0.5로 낮춰
        # 읽은 줄은 되도록 글자로 바꾼다(문맥 검사가 더 많은 오독을 잡게 됐다). 표 칸 안은 한 글자도
        if not ok and FALLBACK_FONT and (n_ch >= 2 or cell and n_ch >= 1 and f.text.strip().isalnum()) \
                and f.conf >= (30 if cell else 45) and (readable(f.text) or cell and len(f.text.strip()) <= 6):
            # 맞는 글꼴이 없을 때: 원래 모양 대신 기본 글꼴로 글자를 만든다(위치·크기는 원본에 맞춘다).
            # 굵기는 보통·굵게 둘 다 그려 보고 잉크와 더 잘 맞는 쪽(엉뚱한 줄에 아주 굵은 글꼴이 붙지 않게)
            best = None
            tries = [default_face(faces, r["face"] if r else None, weight=w) for w in (400, 500, 700)]
            ascii_line = sum(ch.isascii() for ch in f.text) >= 0.9 * max(1, len(f.text))
            if ascii_line:   # 로마자·코드 줄: 고정폭(타자기꼴)도 그려 본다(python scan2svg.py … 같은 줄)
                tries += [default_face(faces, None, weight=w, kind="mono") for w in (400, 700)]
            tries += [fc for fc in doc_faces if fc not in tries and f.text.strip() and all(fc.supports(ch) for ch in f.text if not ch.isspace())]
            tries = [fc for i_, fc in enumerate(tries) if fc is not None and fc not in tries[:i_]]
            w_doc = doc_faces[0].weight if doc_faces else 400
            def adj(rr):  # 본문 굵기에서 멀어질수록 조금 깎는다(흐린 사진에서는 굵은 글꼴이 잉크를 더 덮어 점수가 오르기 쉽다)
                return rr["score"] - 0.0001 * abs(rr["face"].weight - w_doc)
            # 로마자 줄은 OCR이 넣은 엉뚱한 띄어쓰기(photo. j pg)도 빼 본다: 짧은 조각(2글자 이하) 옆의 띄어쓰기를 하나씩·모두
            variants = [f.text]
            if ascii_line:
                tk = f.text.split(" ")
                idx = [j for j in range(len(tk) - 1) if (len(tk[j]) <= 3 or len(tk[j + 1]) <= 3
                                                         or tk[j + 1].startswith(".") or tk[j].endswith("."))
                       and not tk[j + 1].startswith("-") and not tk[j].startswith("-")]   # -o 같은 옵션은 그대로
                for j in idx[:4]:
                    variants.append(" ".join(tk[:j] + [tk[j] + tk[j + 1]] + tk[j + 2:]))
                if len(idx) > 1:
                    merged, j = [], 0
                    while j < len(tk):
                        cur = tk[j]
                        while j + 1 < len(tk) and j in idx:
                            j += 1
                            cur += tk[j]
                        merged.append(cur)
                        j += 1
                    variants.append(" ".join(merged))
            text0, best_text = f.text, f.text
            for vt in dict.fromkeys(variants):
                f.set_words(vt.split(" "))
                for df in tries:
                    rr = f.fine(df)
                    if rr is not None and (best is None or adj(rr) > adj(best)):
                        best, best_text = rr, vt
            f.set_words((best_text if best is not None else text0).split(" "))
            if best is not None and best["score"] >= 0.5:
                r, f.result, ok, fallback = best, best, True, True
        f._rep = len(text_report)
        text_report.append(dict(text=f.text, ocr_conf=round(f.conf), accepted=bool(ok),
                                font=r["face"].label if r else None, score=round(r["score"], 3) if r else None,
                                size_px=round(r["size"], 1) if r else None,
                                word_spacing_px=round(r["wsp"], 2) if r else None,
                                alternatives=[[round(s, 3), n] for s, n in getattr(f, "runner_up", [])]))
        if not ok:  # 글자로 확신 못 하면 지우지 않는다 → 아래에서 도형(경로)으로 남는다. OCR 추정값은 검토 레이어에 적어 둔다
            review.append(f'<rect x="{f.x0 - 3}" y="{f.y0 - 3}" width="{f.W + 6}" height="{f.H + 6}" fill="none" stroke="#1971c2" '
                          f'stroke-width="2" stroke-dasharray="6 4"><title>글자로 바꾸지 않음(경로로 유지). OCR 추정: {escape(f.text)}</title></rect>')
            continue
        el = dict(type="text", text=f.text, face=r["face"], size=r["size"], x=r["x"], y=r["y"],
                  wsp=r["wsp"], bgr=pal_bgr[f.ink_label - 1], score=r["score"],
                  lang=f.lang, locl=KO_LOCL, fit=f, fallback=fallback, ctx=getattr(f, "ctx", []),
                  alts=[n for _, n in getattr(f, "runner_up", [])][:6])
        if fallback:  # 글꼴이 다르면 '덮인 정도'로 색을 되짚을 수 없다 → 잉크의 진한 쪽 색을 그대로 쓴다
            el["bgr"] = line_ink_color(flat, f)
        elif not pal_thick[f.ink_label - 1] and pal_bgr[f.ink_label - 1].any():
            # 가는 획만 있는 색(회색 본문 등)은 흐려져서 실제보다 옅게 관측된다. 이제 글꼴을 알았으니, 맞춘 글자를 같은 흐림으로
            # 그렸을 때 잉크가 가장 많이 덮이는 자리(a%)의 관측색에서 '100% 덮였다면'의 색을 되짚는다
            al = _blur(text_alpha(el, f.x0, f.y0, f.x0 + f.W, f.y0 + f.H), LineFit.sigma)
            top = al >= max(0.5, 0.92 * float(al.max()))
            if top.sum() >= 12:
                bgc_ = np.float32([255, 255, 255]) if f.bg == 0 else pal_bgr[f.bg - 1].astype(np.float32)
                obs = flat[f.y0:f.y0 + f.H, f.x0:f.x0 + f.W][top].astype(np.float32).mean(0)
                ink_ = np.clip(bgc_ + (obs - bgc_) / float(al[top].mean()), 0, 255)
                el["bgr"] = snap_color(to_lab(ink_.astype(np.uint8)[None, None])[0, 0], True)
        texts.append(el)
        weak = f.weak_cells(r)
        if r["score"] < 0.9 or f.conf < 60:
            review.append(f'<rect x="{f.x0 - 3}" y="{f.y0 - 3}" width="{f.W + 6}" height="{f.H + 6}" fill="none" '
                          f'stroke="#e8590c" stroke-width="2"><title>{escape(f.text)} (일치 {r["score"]:.2f}, OCR {f.conf:.0f})</title></rect>')
        for j, a, b, sc_ in weak:  # 줄은 맞아도 이 글자는 의심스럽다
            review.append(f'<rect x="{f.x0 + a:.1f}" y="{f.y0 - 2}" width="{max(4.0, b - a):.1f}" height="{f.H + 4}" '
                          f'fill="#e03131" fill-opacity="0.25"><title>글자 \'{escape(f.text[j])}\' 일치 {sc_:.2f}</title></rect>')
        text_report[-1]["weak_chars"] = [[f.text[j], round(sc_, 2)] for j, a, b, sc_ in weak]
        # 글자가 있던 자리는 바탕(종이/색 면)으로 메운다. 단, 새로 그린 글자가 덮지 못하는 잉크 조각(OCR이 빠뜨린 ①·② 같은 기호)은
        # 지우지 않는다 → 아래 5)에서 원래 모양(윤곽)으로 남는다
        sub = cmap[f.y0:f.y0 + f.H, f.x0:f.x0 + f.W]
        cov = cv2.dilate((text_alpha(el, f.x0, f.y0, f.x0 + f.W, f.y0 + f.H) > 0.2).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        cov = cov[:sub.shape[0], :sub.shape[1]]
        ids_c = []
        for i_ in f.ids:
            pm = sub == i_
            a_ = int(pm.sum())
            if a_ and int((pm & cov).sum()) >= 0.5 * a_:
                ids_c.append(i_)
        sel = np.isin(sub, ids_c)
        labels[f.y0:f.y0 + f.H, f.x0:f.x0 + f.W][sel] = f.bg
    # 글자가 너무 작게 찍혔으면 닮은 글자(활/할, 천/전)를 겹쳐 보기로 가려낼 수 없다. 점수는 높게 나오므로 따로 알린다
    hs = sorted(el["fit"].H for el in texts) or sorted(f.H for f in fits_all)  # 글자로 바꾼 줄이 없으면 모든 줄로
    stats["median_text_px"] = int(hs[len(hs) // 2]) if hs else None
    stats["low_resolution"] = bool(hs and hs[len(hs) // 2] < 28)
    if stats["low_resolution"]:
        log(f"    ! 글자가 작게 찍혔습니다(줄 높이 중앙값 {hs[len(hs) // 2]}px). 닮은 글자의 오인식을 걸러내기 어려우니 "
            "더 가까이서, 또는 더 높은 해상도로 찍어 주세요")
    # 같은 잉크로 보이는 줄들은 글자색을 하나로 통일한다(줄마다 따로 되짚은 색은 조금씩 다르다)
    by_ink = defaultdict(list)
    for el in texts:
        by_ink[el["fit"].ink_label].append(el)
    for els in by_ink.values():
        cols = np.array([to_lab(np.asarray(e["bgr"], np.uint8)[None, None])[0, 0] for e in els])
        wts = np.array([len(e["text"]) for e in els], np.float32)
        med = cols[np.argsort(cols[:, 0])[np.searchsorted(np.cumsum(wts[np.argsort(cols[:, 0])]), wts.sum() / 2)]]
        near = np.linalg.norm(cols - med, axis=1) < 10
        if near.sum() >= 2:
            c = snap_color((cols[near] * wts[near, None]).sum(0) / wts[near].sum(), True)
            for e, n_ in zip(els, near):
                if n_:
                    e["bgr"] = c
    # 본문 검정: 사진으로 찍은 검은 인쇄 글씨는 획이 가늘수록 바탕이 섞여 회색(Lab 밝기 30~55)으로 재진다 — 굵은 글씨만 검정으로
    # 남고 본문은 회색이 되던 문제(사용자). 문서에서 글자 수가 가장 많은 무채색 색이 웬만큼 어두우면 그것은 검정 잉크로 보고,
    # 그 색보다 조금 밝은 것까지의 무채색 글자를 모두 순수 검정으로 맞춘다(일부러 옅게 쓴 회색 글씨는 그보다 훨씬 밝다).
    if texts:
        labs = [to_lab(np.asarray(e["bgr"], np.uint8)[None, None])[0, 0].astype(np.float32) for e in texts]
        # 무채색: 어두운 색은 조명(누런 책상 등)이 섞여 색 기운이 조금 있어도(채도 22 미만) 무채색으로 본다 — 진짜 색 글씨는 30을 넘는다
        isn = lambda c_: math.hypot(c_[1], c_[2]) < (22 if c_[0] < 50 else 14)
        neutral = [(float(c_[0]), len(e["text"])) for e, c_ in zip(texts, labs) if isn(c_)]
        if neutral:
            neutral.sort()
            tot = sum(w_ for _, w_ in neutral)
            acc, body_L = 0, neutral[-1][0]
            for L_, w_ in neutral:
                acc += w_
                if acc >= tot / 2:
                    body_L = L_
                    break
            if body_L < 62:
                n_black = 0
                for e, c_ in zip(texts, labs):
                    if isn(c_) and c_[0] <= body_L + 10 and np.asarray(e["bgr"]).any():
                        e["bgr"] = np.array([0, 0, 0], np.uint8)
                        n_black += 1
                stats["text_black_snapped"] = n_black
                log(f"    본문 글자색: 무채색 본문(밝기 {body_L:.0f}) → 검정으로 맞춤 {n_black}줄")
    # 글상자 묶기: 줄 → 글상자 → (감싸는) 테두리 상자. 앱에서 한 요소로 고르고, 글상자 안은 글꼴·크기·색을 맞춘다
    frames = [r for r in rules if r.get("shape") and r["type"] == "rect"]
    for k_, r_ in enumerate(frames):
        r_["_fk"] = k_
    hls = [(min(r_["x1"], r_["x2"]), r_["y1"], max(r_["x1"], r_["x2"])) for r_ in rules
           if r_["type"] == "line" and abs(r_["y1"] - r_["y2"]) < 1]
    # 표: 격자를 이루는 선들 → 표 하나(선들은 한 묶음), 칸마다 글상자(칸 안의 줄끼리만 묶인다)
    line_boxes = [(f.x0, f.y0, f.x0 + f.W, f.y0 + f.H) for f in fits_all]
    tables = []
    for T_ in tables_pre:
        n_in = 0
        for c_ in T_["cells"]:
            if any(c_[0] - 2 <= 0.5 * (b[0] + b[2]) <= c_[2] + 2 and c_[1] - 2 <= 0.5 * (b[1] + b[3]) <= c_[3] + 2 for b in line_boxes):
                n_in += 1
        if n_in >= 2:   # 글자가 든 칸이 둘 이상(빈 모눈·장식 격자는 표가 아니다)
            tables.append(T_)
    cell_frames = [(ti, c_) for ti, T_ in enumerate(tables) for c_ in T_["cells"]]
    stats["tables"] = len(tables)
    if tables:
        log(f"    표 {len(tables)}개(칸 {len(cell_frames)}개)")
    blocks = find_blocks(line_boxes,
                         [(r_["x"], r_["y"], r_["x"] + r_["w"], r_["y"] + r_["h"]) for r_ in frames]
                         + [tuple(c_) for _, c_ in cell_frames], hls)
    for B in blocks:   # 칸에 든 글상자: 테두리 = 그 표(앱에서 표를 고르면 칸의 글까지 함께), 칸 자리도 적어 둔다(고칠 때 줄 너비)
        if B["frame"] is not None and B["frame"] >= len(frames):
            ti, c_ = cell_frames[B["frame"] - len(frames)]
            B["frame"], B["table"], B["cell"] = None, ti, [float(v) for v in c_]
    for bi, B in enumerate(blocks):
        for j in B["lines"]:
            fits_all[j].blk = bi
    if BLOCK_UNIFY and texts:
        unify_blocks(blocks, fits_all, texts, stats)
        for el in texts:
            rp = text_report[el["fit"]._rep]
            rp.update(font=el["face"].label, score=round(el["score"], 3), size_px=round(el["size"], 1))
        log(f"    글상자 {len(blocks)}개: 글꼴 맞춘 줄 {stats.get('block_font_unified', 0)}, 크기 {stats.get('block_size_unified', 0)}, "
            f"색 {stats.get('block_color_unified', 0)}")
    for el in texts:
        el["blk"] = getattr(el["fit"], "blk", None)
    # 글자로 확정한 줄에 붙어 있던 부스러기(줄에 끼지 못한 i의 점·쉼표, 획 가장자리의 번짐 조각)는
    # 새로 그린 글자가 이미 설명한다 → 따로 도형으로 남기지 않고 지운다
    if texts:
        cm2, cp2 = label_components(labels, len(palette), 1)
        for el in texts:
            f = el["fit"]
            g = int(0.4 * f.H) + 3
            X0, Y0, X1, Y1 = max(0, f.x0 - g), max(0, f.y0 - g), min(W, f.x0 + f.W + g), min(H, f.y0 + f.H + g)
            cover = cv2.dilate((text_alpha(el, X0, Y0, X1, Y1) > 0.25).astype(np.uint8), np.ones((5, 5), np.uint8))
            roi = cm2[Y0:Y1, X0:X1]
            ids, cnt = np.unique(roi[cover > 0], return_counts=True)
            for i, c in zip(ids, cnt):
                if i == 0 or cp2[i][0] == f.bg:
                    continue
                _, cx, cy, cw, ch, area = cp2[i]
                if c >= 0.6 * area and max(cw, ch) <= 0.8 * f.H and cx >= X0 and cy >= Y0 and cx + cw <= X1 and cy + ch <= Y1:
                    labels[Y0:Y1, X0:X1][roi == i] = f.bg
    log(f"    글자로 확정 {len(texts)}/{len(pre)}줄" + (f", 낱글자 대입으로 고친 글자 {stats['chars_fixed']}개" if stats.get("chars_fixed") else ""))

    if LAYOUT_SNAP and texts:
        t = time.time()
        regularize_layout(texts, u, stats)
        log(f"    문서 틀 맞추기: 들여쓰기 {stats.get('indent_levels', 0)}단계로 {stats.get('indent_snapped', 0)}줄, "
            f"줄 간격 {stats.get('pitch_snapped', 0)}줄, 크기 {stats.get('size_snapped', 0)}줄 ({time.time() - t:.2f}s)")

    # 글자로 바꾸지 못한 줄의 잉크 자리: 아래 5)에서 이 자리의 조각은 사각형·타원으로 어림하지 않고
    # 원래 윤곽을 매끈한 곡선으로 따서, 줄마다 한 묶음('읽지 못한 글자')으로 둔다
    accepted = {id(el["fit"]) for el in texts}
    rej = [f for f in fits_all if id(f) not in accepted]
    rej_map = np.zeros((H, W), np.int32)
    for j, f in enumerate(rej, 1):
        mh, mw = f.mask.shape
        sl = rej_map[f.y0:f.y0 + mh, f.x0:f.x0 + mw]
        sl[f.mask[:sl.shape[0], :sl.shape[1]] & (sl == 0)] = j

    # 5) 남은 요소 → 도형 / 경로
    t = time.time()
    cmap, comps = label_components(labels, len(palette), max(4, int(8 * u * u)))
    Lp = palette[:, 0].copy() if len(palette) else np.zeros(0)
    if paper_ink:
        Lp[paper_ink - 1] = -1.0  # 흰 잉크는 항상 맨 위에 그린다
    n_cl, cl_map = cv2.connectedComponents((cmap > 0).astype(np.uint8), 8)
    k3 = np.ones((3, 3), np.uint8)
    # 무엇이 무엇 위에 놓였나: 넓고 꽉 찬 색 면(남색 띠)에 둘러싸인 요소(그 위의 노란 글자)는 그 면 '위'에 그려야 한다.
    # 반대로 가는 외곽선에 둘러싸인 면(검은 테두리 안의 노란 채움)은 종전대로 외곽선 '밑'에 깐다.
    nC, solid = len(comps), {}

    def solidity(j):
        if j not in solid:
            _, jx, jy, jw, jh, ja = comps[j]
            Mj = (cmap[jy:jy + jh, jx:jx + jw] == j).astype(np.uint8)
            cn, _ = cv2.findContours(Mj, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            fl = np.zeros_like(Mj)
            cv2.drawContours(fl, cn, -1, 1, cv2.FILLED)
            solid[j] = ja / max(1, int(fl.sum()))
        return solid[j]

    parent = np.zeros(nC, np.int32)
    for i in range(1, nC):
        _, x, y, w, h, area = comps[i]
        X0, Y0, X1, Y1 = max(0, x - 1), max(0, y - 1), min(W, x + w + 1), min(H, y + h + 1)
        Mi = (cmap[Y0:Y1, X0:X1] == i).astype(np.uint8)
        ring = cmap[Y0:Y1, X0:X1][cv2.dilate(Mi, k3) > Mi]
        if len(ring):
            ids, cnt = np.unique(ring, return_counts=True)
            j = int(ids[cnt.argmax()])
            if j and cnt.max() >= 0.7 * len(ring) and comps[j][5] > 3 * area and solidity(j) >= 0.5:
                parent[i] = j
    level = np.zeros(nC, np.int32)
    for i in range(1, nC):
        j, d = parent[i], 0
        while j and d < 8:
            j, d = parent[j], d + 1
        level[i] = d
    items = []  # (cluster, lightness, area, [elements], is_primitive, level)
    glyphs = defaultdict(list)  # 읽지 못한 글자 줄 번호 → 조각들
    hand_items = []  # 빈칸 손글씨 조각들
    for i in range(1, len(comps)):
        k, x, y, w, h, area = comps[i]
        p = 4
        X0, Y0, X1, Y1 = max(0, x - p), max(0, y - p), min(W, x + w + p), min(H, y + h + p)
        M = (cmap[Y0:Y1, X0:X1] == i).astype(np.uint8)
        lr = labels[Y0:Y1, X0:X1]
        # 이 요소 밑으로 면이 이어진다고 볼 것들: (a) 더 진한 이웃(외곽선 등)  (b) 이 면 위에 놓인 것(level이 더 높은 요소)
        over = (lr > 0) & (np.concatenate([[1e9], Lp])[lr] < Lp[k - 1] - 8) & (lr != paper_ink) if level[i] == 0 else np.zeros_like(M, bool)
        over |= level[cmap[Y0:Y1, X0:X1]] > level[i]
        if k != paper_ink and over.any():  # 구멍을 메우고 1px 겹친다
            cn, _ = cv2.findContours(M, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            filled = np.zeros_like(M)
            cv2.drawContours(filled, cn, -1, 1, cv2.FILLED)
            hn, hcc, hst, _ = cv2.connectedComponentsWithStats(filled & (1 - M), 4)
            for j in range(1, hn):
                hm = hcc == j
                if over[hm].mean() > 0.85:
                    M[hm] = 1
            M |= cv2.dilate(M, np.ones((5, 5), np.uint8)) & over.astype(np.uint8)
        gl = 0
        if hand_map[Y0:Y1, X0:X1][M > 0].mean() >= 0.6 if area else False:
            gl = -1
        elif rej:
            rv = rej_map[Y0:Y1, X0:X1][M > 0]
            rv = rv[rv > 0]
            if len(rv) >= 0.6 * area:
                gl = int(np.bincount(rv).argmax())
        els = None if gl else fit_primitive(M, u)
        prim = els is not None
        if not prim:
            subs = trace_mask(M)
            els = [dict(type="path", subpaths=subs)] if subs else []
        els = [dict(shift_el(e, X0, Y0), bgr=pal_bgr[k - 1]) for e in els]
        if els and gl == -1:
            hand_items.append([0, float(Lp[k - 1]), int(area), els, False, int(level[i])])
        elif els and gl:
            glyphs[gl].append([0, float(Lp[k - 1]), int(area), els, False, int(level[i])])
        elif els:
            cl = int(cl_map[y, x + int(np.argmax(cmap[y, x:x + w] == i))])
            items.append([cl, float(Lp[k - 1]), int(area), els, prim, int(level[i])])
    by_cluster = defaultdict(list)
    for it in items:
        by_cluster[it[0]].append(it)
    shapes, groups_src = [], []
    for cl, its in by_cluster.items():
        if len(its) == 1 and its[0][4]:
            shapes += its[0][3]
        else:
            groups_src.append((cl, its))
    # 가까이 있는 조각들은 한 일러스트로 묶는다
    illus = []
    if groups_src:
        gm = np.isin(cl_map, [cl for cl, _ in groups_src]).astype(np.uint8)
        r = int(round(12 * u))
        gm = cv2.dilate(gm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        _, gcc = cv2.connectedComponents(gm, 8)
        merged = defaultdict(list)
        for cl, its in groups_src:
            yy, xx = np.nonzero(cl_map == cl)
            merged[int(gcc[yy[0], xx[0]])] += its
        for gi, (_, its) in enumerate(sorted(merged.items(), key=lambda kv: min(e_y(i[3][0]) for i in kv[1])), 1):
            its.sort(key=lambda it: (it[5], -it[1], -it[2]))  # 바탕 면 먼저. 같은 층에서는 밝은 면 먼저, 진한 외곽선이 위로
            illus.append(dict(type="group", id=f"illust-{gi}", items=[e for it in its for e in it[3]]))
    unread = []
    for j in sorted(glyphs, key=lambda j: (rej[j - 1].y0, rej[j - 1].x0)):
        its = sorted(glyphs[j], key=lambda it: (it[5], -it[1], -it[2]))
        f = rej[j - 1]
        unread.append(dict(type="group", items=[e for it in its for e in it[3]], ocr=f.text,
                           box=[int(f.x0), int(f.y0), int(f.x0 + f.W), int(f.y0 + f.H)], blk=getattr(f, "blk", None),
                           size=float(f.H)))
    hand = []
    if hand_items:  # 가까운 조각끼리(같은 빈칸) 한 묶음으로
        boxes = []
        for it in hand_items:
            b = [1e9, 1e9, -1e9, -1e9]
            for e in it[3]:
                bb = el_bbox(e, W, H, 0)
                b = [min(b[0], bb[0]), min(b[1], bb[1]), max(b[2], bb[2]), max(b[3], bb[3])]
            boxes.append(b)
        order_ = sorted(range(len(hand_items)), key=lambda i: (boxes[i][1], boxes[i][0]))
        grp = []
        for i in order_:
            b = boxes[i]
            for g in grp:
                gb = g["box"]
                if b[0] <= gb[2] + 25 * u and b[2] >= gb[0] - 25 * u and b[1] <= gb[3] + 6 * u and b[3] >= gb[1] - 6 * u:
                    g["its"].append(hand_items[i]); g["box"] = [min(gb[0], b[0]), min(gb[1], b[1]), max(gb[2], b[2]), max(gb[3], b[3])]
                    break
            else:
                grp.append(dict(its=[hand_items[i]], box=list(b)))
        for g in grp:
            hand.append(dict(type="group", items=[e for it in g["its"] for e in it[3]], box=[int(v) for v in g["box"]]))
    # 선 찾기에서 나온 상자·진한 선은 '도형' 층으로(옅은 선·모눈 층에는 옅은 선만)
    # 표의 선들(진한 선·옅은 괘선 모두)은 표 하나의 묶음으로 뺀다
    tbl_items = defaultdict(list)
    for ti, T_ in enumerate(tables):
        for k_ in T_["parts"]:
            rules[k_]["_tbl"] = ti
    for e in rules:
        if "_tbl" in e:
            tbl_items[e["_tbl"]].append({k_: v_ for k_, v_ in e.items() if k_ not in ("rule", "shape", "_tbl", "_fk")})
    shapes = [{k_: v_ for k_, v_ in e.items() if k_ not in ("rule", "shape")} for e in rules
              if e.get("shape") and "_tbl" not in e] + shapes
    rules = [e for e in rules if not e.get("shape") and "_tbl" not in e]
    shapes = merge_dashes(shapes)
    shapes.sort(key=lambda e: -e_light(e) if e_light(e) < 254 else 1)
    for ti, its in sorted(tbl_items.items()):
        T_ = tables[ti]
        shapes.append(dict(type="group", items=its, _table=ti, table=dict(rows=T_["rows"], cols=T_["cols"], cells=T_["cells"])))
    images = []
    for i, (x, y, w, h) in enumerate(photos, 1):
        images.append(dict(type="image", id=f"photo-{i}", x=x, y=y, bgr=flat[y:y + h, x:x + w].copy(),
                           alpha=(photo_mask[y:y + h, x:x + w] * 255).astype(np.uint8)))
    T["shapes"] = time.time() - t
    kinds = defaultdict(int)
    for e in shapes:
        kinds[e["type"] + ("(선)" if e.get("stroke") is not None and e["type"] != "line" else "")] += 1
    if rules:
        kinds["옅은 선"] = len(rules)
    progress(0.92, "도형·그림")
    log(f"[5] 기본 도형 {dict(kinds)} / 일러스트 묶음 {len(illus)}개(경로 {sum(len(g['items']) for g in illus)}개) / 이미지 {len(images)}개")

    # 6) 출력 + 검증
    grid = [dict(type="group", id="rules", items=rules)] if rules else []
    layers = [("images", "이미지 조각(벡터화 안 함)", images), ("rules", "옅은 선·모눈", grid), ("shapes", "도형", shapes),
              ("illustrations", "일러스트", illus), ("unread", "읽지 못한 글자(윤곽)", unread), ("hand", "빈칸 손글씨", hand),
              ("math", "수식", maths), ("text", "글자", texts)]
    import edit as _edit
    _edit.assign_ids(layers)
    fk2id = {e["_fk"]: e["id"] for e in shapes if "_fk" in e}
    tb2id = {e["_table"]: e["id"] for e in shapes if "_table" in e}
    mem = defaultdict(list)
    for e in texts + unread:
        if e.get("blk") is not None:
            mem[e["blk"]].append(e["id"])
    blocks_out = [dict(id=f"b{bi + 1}", members=mem[bi],
                       frame=tb2id.get(B["table"]) if B.get("table") is not None else fk2id.get(B["frame"]),
                       cell=B.get("cell"))
                  for bi, B in enumerate(blocks) if mem[bi]]
    stats["blocks"] = len(blocks_out)
    write_svg(out_svg, W, H, page_mm, layers, flat if embed_reference else None, review)
    try:
        _edit.save_elements(os.path.dirname(os.path.abspath(out_svg)), W, H, page_mm, layers, review, blocks_out)
    except Exception as e:
        log(f"    ! 편집용 요소 목록을 남기지 못함({type(e).__name__}: {e})")
    preview = render(images + rules + shapes + illus + unread + hand + maths + texts, W, H)
    diff = cv2.absdiff(cv2.GaussianBlur(flat, (0, 0), 1.5), cv2.GaussianBlur(preview, (0, 0), 1.5)).max(2)
    stats.update(mean_abs_diff=round(float(diff.mean()), 2), pixels_off=round(float((diff > 60).mean()) * 100, 3),
                 texts=text_report, palette=[to_hex(c) for c in pal_bgr],
                 counts=dict(text_lines=len(texts), shapes=len(shapes), illustration_groups=len(illus),
                             illustration_paths=sum(len(g["items"]) for g in illus), images=len(images), formulas=len(maths),
                             unread_lines=len(unread)),
                 seconds={k: round(v, 2) for k, v in T.items()}, total_sec=round(time.time() - t0, 2))
    base = os.path.splitext(out_svg)[0]
    heat = cv2.applyColorMap(np.clip(diff.astype(np.float32) * 2, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
    cv2.imwrite(base + "_compare.jpg", np.hstack([flat, preview, heat]), [cv2.IMWRITE_JPEG_QUALITY, 85])
    cv2.imwrite(base + "_preview.png", preview)
    cv2.imwrite(base + "_scan.jpg", flat, [cv2.IMWRITE_JPEG_QUALITY, 90])  # 펴고 보정한 원본(앱에서 확인·필기 배경용)
    stats["page_px"] = [int(W), int(H)]
    with open(base + "_report.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)
    if debug_dir:
        os.makedirs(debug_dir, exist_ok=True)
        cv2.imwrite(os.path.join(debug_dir, "1_flat.png"), flat)
        vis = np.full((H, W, 3), 255, np.uint8)
        for k, c in enumerate(pal_bgr, 1):
            vis[labels == k] = c
        cv2.imwrite(os.path.join(debug_dir, "2_labels_after_text_removal.png"), vis)
        if ocr_sheet is not None:
            cv2.imwrite(os.path.join(debug_dir, "3_ocr_input.png"), ocr_sheet)
    log(f"[6] {os.path.basename(out_svg)} 저장 — 평균 차이 {stats['mean_abs_diff']}/255, 크게 다른 픽셀 {stats['pixels_off']}% (총 {stats['total_sec']}s)")
    return stats


def merge_dashes(shapes):
    """한 줄로 늘어선 같은 색·같은 크기의 작은 토막들은 점선 하나로 바꾼다(토막 48개보다 점선 1개가 편집하기 좋다)."""
    def box(e):
        if e.get("stroke") is not None and e["type"] != "line" or e.get("angle"):
            return None
        if e["type"] == "rect":
            return e["x"], e["y"], e["x"] + e["w"], e["y"] + e["h"]
        if e["type"] == "ellipse":
            return e["cx"] - e["rx"], e["cy"] - e["ry"], e["cx"] + e["rx"], e["cy"] + e["ry"]
        if e["type"] == "line" and not e.get("dash"):
            hw = e["sw"] / 2
            if abs(e["y1"] - e["y2"]) < 0.5:
                return min(e["x1"], e["x2"]), e["y1"] - hw, max(e["x1"], e["x2"]), e["y1"] + hw
            if abs(e["x1"] - e["x2"]) < 0.5:
                return e["x1"] - hw, min(e["y1"], e["y2"]), e["x1"] + hw, max(e["y1"], e["y2"])
        return None

    out, used = [], set()
    for horiz in (True, False):
        items = []
        for i, e in enumerate(shapes):
            b = box(e)
            if i in used or b is None:
                continue
            x0, y0, x1, y1 = b if horiz else (b[1], b[0], b[3], b[2])  # 세로 점선은 축을 바꿔 같은 식으로
            if x1 - x0 >= 1.3 * (y1 - y0) and y1 - y0 <= 12:
                items.append((tuple(int(v) for v in e["bgr"]), x0, (y0 + y1) / 2, x1 - x0, y1 - y0, i))
        items.sort(key=lambda t: (t[0], round(t[2] / 3), t[1]))
        run = []

        def flush():
            if len(run) >= 4:
                ln = float(np.median([t[3] for t in run]))
                pitch = float(np.median(np.diff([t[1] for t in run])))
                a, b_, c = run[0][1], run[-1][1] + run[-1][3], float(np.median([t[2] for t in run]))
                sw = float(np.median([t[4] for t in run]))
                e = dict(type="line", sw=sw, stroke=1, bgr=shapes[run[0][5]]["bgr"], dash=(ln, max(1.0, pitch - ln)))
                e.update(dict(x1=a, y1=c, x2=b_, y2=c) if horiz else dict(x1=c, y1=a, x2=c, y2=b_))
                out.append(e)
                used.update(t[5] for t in run)
        for t in items:
            if run:
                p = run[-1]
                ok = (t[0] == p[0] and abs(t[2] - p[2]) <= 2.5 and 0.6 < t[3] / p[3] < 1.6 and 0 < t[1] - (p[1] + p[3]) < 2.5 * p[3])
                if ok and len(run) >= 2:  # 간격이 일정해야 점선이다
                    ok = abs((t[1] - p[1]) - (p[1] - run[-2][1])) <= 0.25 * (p[1] - run[-2][1]) + 2
                if not ok:
                    flush()
                    run = []
            run.append(t)
        flush()
    return [e for i, e in enumerate(shapes) if i not in used] + out


def e_y(el):
    for k in ("y", "cy", "y1"):
        if k in el:
            return el[k]
    return float(el["subpaths"][0][0][1])


def e_light(el):
    b, g, r = (int(v) for v in el["bgr"])
    return 0.114 * b + 0.587 * g + 0.299 * r


def main():
    ap = argparse.ArgumentParser(description="문서 사진 → 편집 가능한 SVG")
    ap.add_argument("image")
    ap.add_argument("-o", "--out", help="출력 SVG 경로 (기본: 입력이름.svg)")
    ap.add_argument("--lang", default="kor+eng", help="Tesseract 언어 (기본 kor+eng)")
    ap.add_argument("--fonts", action="append", default=[], help="추가 글꼴 폴더(여러 번 지정 가능)")
    ap.add_argument("--max-side", type=int, default=2400)
    ap.add_argument("--no-rectify", action="store_true", help="용지 검출·원근 보정 생략(이미 스캔본일 때)")
    ap.add_argument("--no-reference", action="store_true", help="원본 스캔을 참고 레이어로 넣지 않음")
    ap.add_argument("--debug", help="중간 결과 이미지를 저장할 폴더")
    ap.add_argument("--min-text-score", type=float, default=0.78,
                    help="이 일치도 미만인 줄은 글자로 바꾸지 않고 원래 모양(경로)으로 둔다 (기본 0.78, 높일수록 보수적)")
    a = ap.parse_args()
    out = a.out or os.path.splitext(a.image)[0] + ".svg"
    process(a.image, out, a.lang, a.fonts, a.max_side, not a.no_rectify, not a.no_reference, a.debug, a.min_text_score)


if __name__ == "__main__":
    main()
