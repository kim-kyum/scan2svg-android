#!/usr/bin/env python3
"""세 번째 테스트: 실제로 실패한 사진과 닮은 조건.
수학 학습지(옅은 모눈, 좌표축, 수식, 작은 글자)를 여러 가지 책상 위에 놓고 찍은 것처럼 만든다.
앞의 두 테스트는 어두운 책상이라 용지 찾기가 쉬웠다. 여기서는 밝은 회색 책상에 빛 얼룩이 있거나,
흰 책상이거나, 나뭇결이거나, 주변에 다른 물건·선이 있거나, 종이가 화면 밖으로 잘린 경우를 만든다.

사용: make_test3.py <출력폴더> [변형 이름…]   (변형: blotch white wood dark clutter cut tilt)"""
import json
import os
import sys

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

W, H = 1654, 2339
T = []


def text(x, y, s, fam, weight, size, fill="#000", italic=False, anchor="start"):
    T.append(dict(text=s, family=fam, weight=weight, size=size, x=x, baseline=y))
    it = ' font-style="italic"' if italic else ""
    esc = s.replace("&", "&amp;").replace("<", "&lt;")
    return (f'<text x="{x}" y="{y}" font-family="{fam}" font-weight="{weight}" font-size="{size}"{it} '
            f'text-anchor="{anchor}" fill="{fill}" xml:space="preserve">{esc}</text>')


def math(x, y, mathml, size=30):
    """수식은 MathML로 조판한다(분수·위첨자가 있는 진짜 수식 모양). 정답 글자열에는 넣지 않는다."""
    return (f'<foreignObject x="{x}" y="{y - size * 1.5}" width="700" height="{size * 3}">'
            f'<div xmlns="http://www.w3.org/1999/xhtml" style="font-size:{size}px;line-height:{size * 3}px;white-space:nowrap">'
            f'<math xmlns="http://www.w3.org/1998/Math/MathML" style="font-family:\'Latin Modern Math\'">{mathml}</math></div></foreignObject>')


def frac(a, b):
    return f"<mfrac><mrow>{a}</mrow><mrow>{b}</mrow></mfrac>"


FORMULAS = [
    "<mi>y</mi><mo>=</mo><mi>sin</mi><mi>x</mi><mspace width='0.8em'/><mo>(</mo><mo>−</mo><mn>2</mn><mi>π</mi><mo>≤</mo><mi>x</mi><mo>≤</mo><mn>2</mn><mi>π</mi><mo>)</mo>",
    "<mi>y</mi><mo>=</mo><mn>2</mn><mi>cos</mi><mo>(</mo><mi>x</mi><mo>−</mo>" + frac("<mi>π</mi>", "<mn>3</mn>") + "<mo>)</mo><mo>+</mo><mn>1</mn>",
    "<mi>y</mi><mo>=</mo><mi>tan</mi>" + frac("<mi>x</mi>", "<mn>2</mn>") + "<mspace width='0.8em'/><mo>(</mo><mo>−</mo><mi>π</mi><mo>&lt;</mo><mi>x</mi><mo>&lt;</mo><mi>π</mi><mo>)</mo>",
    "<mi>y</mi><mo>=</mo><msup><mi>sin</mi><mn>2</mn></msup><mi>x</mi><mo>+</mo><msup><mi>cos</mi><mn>2</mn></msup><mi>x</mi>",
    "<mi>y</mi><mo>=</mo><mo>|</mo><mi>sin</mi><mn>2</mn><mi>x</mi><mo>|</mo><mo>−</mo>" + frac("<mn>1</mn>", "<mn>2</mn>"),
    "<mi>y</mi><mo>=</mo><msqrt><mn>3</mn></msqrt><mi>sin</mi><mi>x</mi><mo>+</mo><mi>cos</mi><mi>x</mi>",
]


def grid(ox, oy, cols=7, rows=6, cell=64):
    o = []
    gw, gh = cols * cell, rows * cell
    for i in range(cols + 1):
        o.append(f'<line x1="{ox + i * cell}" y1="{oy}" x2="{ox + i * cell}" y2="{oy + gh}" stroke="#c4c4c4" stroke-width="1.6"/>')
    for j in range(rows + 1):
        o.append(f'<line x1="{ox}" y1="{oy + j * cell}" x2="{ox + gw}" y2="{oy + j * cell}" stroke="#c4c4c4" stroke-width="1.6"/>')
    ax, ay = ox + (cols // 2) * cell, oy + (rows // 2) * cell
    o.append(f'<line x1="{ox - 26}" y1="{ay}" x2="{ox + gw + 26}" y2="{ay}" stroke="#000" stroke-width="2.6"/>')
    o.append(f'<line x1="{ax}" y1="{oy + gh + 26}" x2="{ax}" y2="{oy - 26}" stroke="#000" stroke-width="2.6"/>')
    o.append(f'<polygon points="{ox + gw + 40},{ay} {ox + gw + 22},{ay - 7} {ox + gw + 22},{ay + 7}" fill="#000"/>')
    o.append(f'<polygon points="{ax},{oy - 40} {ax - 7},{oy - 22} {ax + 7},{oy - 22}" fill="#000"/>')
    for i in range(cols + 1):
        if i != cols // 2:
            o.append(f'<line x1="{ox + i * cell}" y1="{ay - 7}" x2="{ox + i * cell}" y2="{ay + 7}" stroke="#000" stroke-width="2.2"/>')
    for j in range(rows + 1):
        if j != rows // 2:
            o.append(f'<line x1="{ax - 7}" y1="{oy + j * cell}" x2="{ax + 7}" y2="{oy + j * cell}" stroke="#000" stroke-width="2.2"/>')
    o.append(f'<text x="{ox + gw + 46}" y="{ay + 30}" font-family="Latin Modern Math" font-style="italic" font-size="28">x</text>')
    o.append(f'<text x="{ax + 14}" y="{oy - 30}" font-family="Latin Modern Math" font-style="italic" font-size="28">y</text>')
    o.append(f'<text x="{ax - 30}" y="{ay + 32}" font-family="Latin Modern Math" font-size="26">O</text>')
    return o


def build():
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" lang="ko">',
         f'<rect width="{W}" height="{H}" fill="#fff"/>']
    o.append(text(120, 168, "2. 여러 가지 그래프 그리기 : 삼각함수", "Noto Sans CJK KR", 700, 34))
    o.append(text(960, 168, "학번 :", "Noto Sans CJK KR", 400, 28))
    o.append('<line x1="1050" y1="172" x2="1200" y2="172" stroke="#000" stroke-width="2"/>')
    o.append(text(1240, 168, "이름 :", "Noto Sans CJK KR", 400, 28))
    o.append('<line x1="1330" y1="172" x2="1530" y2="172" stroke="#000" stroke-width="2"/>')
    o.append('<line x1="827" y1="230" x2="827" y2="2130" stroke="#000" stroke-width="2"/>')
    for k in range(6):
        col, row = k % 2, k // 2
        x0, y0 = 120 + col * 760, 290 + row * 640
        o.append(text(x0, y0, f"({k + 1})", "Noto Serif CJK KR", 400, 30))
        o.append(math(x0 + 56, y0 - 10, FORMULAS[k]))
        o.append(f'<rect x="{x0 + 452}" y="{y0 + 40}" width="34" height="30" fill="none" stroke="#000" stroke-width="2"/>')
        o.append(text(x0 + 496, y0 + 65, "주기 :", "Noto Sans CJK KR", 400, 24))
        o += grid(x0 + 60, y0 + 100)
    o.append(text(120, 2210, "경기북과학고등학교 22기", "Noto Sans CJK KR", 700, 30))
    o.append(text(1534, 2210, "4", "Noto Sans CJK KR", 400, 28, anchor="end"))
    o.append("</svg>")
    return "\n".join(o)


def _noise(rng, shape, scale, sigma):
    h, w = shape
    n = rng.normal(0, 1, (max(2, h // scale), max(2, w // scale))).astype(np.float32)
    n = cv2.GaussianBlur(n, (0, 0), sigma)
    n = cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC)
    return (n - n.mean()) / (n.std() + 1e-6)


def to_photo(page, variant="blotch", seed=11, quad_frac=None, size=(3000, 4000)):
    rng = np.random.default_rng(seed)
    PW, PH = size
    H, W = page.shape[:2]
    yy, xx = np.mgrid[0:PH, 0:PW].astype(np.float32)
    # 스크린샷에서 읽은 실제 사진의 종이 위치(화면의 80% 남짓, 살짝 기울고 아래가 넓다)
    quad = np.float32([[0.13, 0.060], [0.90, 0.087], [0.94, 0.92], [0.04, 0.895]]) * [PW, PH]
    paper_tone = np.float32([247, 248, 246])
    if variant == "blotch":      # 밝은 회색 책상 + 창문 빛이 만든 흰 얼룩(종이와 이어진다)
        bg = np.full((PH, PW, 3), (176, 170, 164), np.float32)
        b = _noise(rng, (PH, PW), 260, 1.6)
        bg += (np.clip(b - 0.1, 0, None) * 95)[..., None]
        bg += _noise(rng, (PH, PW), 40, 1.2)[..., None] * 5
    elif variant == "white":     # 흰 책상: 종이와 거의 같은 밝기, 경계는 얇은 그림자뿐
        bg = np.full((PH, PW, 3), (236, 236, 233), np.float32) + _noise(rng, (PH, PW), 200, 2)[..., None] * 4
    elif variant == "wood":      # 나뭇결
        g = 150 + 18 * np.sin(xx / 23 + 3 * _noise(rng, (PH, PW), 300, 2)) + 10 * _noise(rng, (PH, PW), 8, 1)
        bg = np.stack([g * 0.62, g * 0.80, g * 1.0], -1).astype(np.float32)
    elif variant == "dark":
        bg = np.full((PH, PW, 3), (58, 62, 60), np.float32) + _noise(rng, (PH, PW), 6, 1.5)[..., None] * 8
    elif variant == "clutter":   # 회색 책상 + 타일 줄눈 같은 긴 직선 + 다른 종이
        bg = np.full((PH, PW, 3), (150, 152, 150), np.float32) + _noise(rng, (PH, PW), 50, 1.5)[..., None] * 6
        for x in range(180, PW, 900):
            cv2.line(bg, (x, 0), (x + 120, PH), (95, 97, 96), 9)
        for y in range(300, PH, 1100):
            cv2.line(bg, (0, y), (PW, y - 150), (95, 97, 96), 9)
        cv2.fillConvexPoly(bg, np.int32([[2350, -50], [3100, 100], [3050, 900], [2500, 760]]), (238, 236, 230))
    elif variant == "cut":       # 종이가 화면 왼쪽·아래로 잘림
        bg = np.full((PH, PW, 3), (120, 118, 112), np.float32) + _noise(rng, (PH, PW), 60, 1.5)[..., None] * 8
        quad = np.float32([[-0.05, 0.05], [0.90, 0.03], [0.93, 1.04], [-0.08, 1.06]]) * [PW, PH]
    elif variant == "tilt":      # 많이 돌아간 종이, 중간 밝기 책상
        bg = np.full((PH, PW, 3), (140, 135, 128), np.float32) + _noise(rng, (PH, PW), 80, 1.5)[..., None] * 10
        quad = np.float32([[0.30, 0.07], [0.93, 0.20], [0.72, 0.93], [0.08, 0.78]]) * [PW, PH]
    else:
        raise SystemExit(variant)
    if quad_frac is not None:
        quad = np.float32(quad_frac) * [PW, PH]
    quad = np.float32(quad)
    Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), quad)
    pg = page.astype(np.float32) / 255 * paper_tone
    warped = cv2.warpPerspective(pg, Hm, (PW, PH), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.ones((H, W), np.float32), Hm, (PW, PH), flags=cv2.INTER_AREA)[..., None]
    sh = cv2.GaussianBlur(np.roll(mask[..., 0], (14, 10), (0, 1)), (0, 0), 9)[..., None]   # 종이 가장자리의 얇은 그림자
    bg = bg * (1 - 0.35 * sh * (1 - mask))
    if variant in ("blotch", "white", "clutter"):  # 화면 귀퉁이의 어두운 물건
        cv2.fillConvexPoly(bg, np.int32([[0, PH - 0.0825 * PH], [0.173 * PW, PH - 0.03 * PH], [0.207 * PW, PH], [0, PH]]), (38, 36, 40))
    img = warped * mask + bg * (1 - mask)
    light = 0.80 + 0.20 * (0.5 * xx / PW + 0.5 * (1 - yy / PH))
    light *= 1 - 0.22 * np.exp(-(((xx - 0.77 * PW) / (0.3 * PW)) ** 2 + ((yy - 0.82 * PH) / (0.25 * PH)) ** 2))   # 손·휴대전화 그림자
    light *= 1 + 0.06 * _noise(rng, (PH, PW), 400, 2)
    img *= light[..., None]
    img *= np.float32([1.0, 0.985, 0.96])
    img = cv2.GaussianBlur(img, (0, 0), 1.3)
    img += rng.normal(0, 3.0, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8), quad


if __name__ == "__main__":
    out_dir = sys.argv[1]
    variants = sys.argv[2:] or ["blotch", "white", "wood", "dark", "clutter", "cut", "tilt"]
    os.makedirs(out_dir, exist_ok=True)
    clean = os.path.join(out_dir, "test3_clean.png")
    svg = build()
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        pg.set_content(f'<html><body style="margin:0">{svg}</body></html>')
        pg.wait_for_timeout(500)
        pg.screenshot(path=clean, clip=dict(x=0, y=0, width=W, height=H))
        b.close()
    page = cv2.imread(clean)
    for v in variants:
        img, quad = to_photo(page, v)
        cv2.imwrite(os.path.join(out_dir, f"test3_{v}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 86])
        json.dump(dict(page_w=W, page_h=H, quad=quad.tolist(), texts=T),
                  open(os.path.join(out_dir, f"test3_{v}_truth.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("wrote", v)
