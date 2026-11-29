#!/usr/bin/env python3
"""수학 문제지(모눈 그래프 6칸 + 수식 + 작은 글자)를 그리고, 밝은 책상 위에서 태블릿으로 찍은 사진처럼 만든다.
실기기에서 실패한 문제지(용지 못 찾음, 모눈이 도형 수백 개로, 글자 0줄)를 흉내 내는 검사용.
사용: python tests/make_worksheet.py out.jpg"""
import io
import json
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 1654, 2339
NOTO = "/usr/share/fonts/opentype/noto/"
truth = {"texts": [], "formulas": []}


def f(path, size, idx=1):
    return ImageFont.truetype(path, size, index=idx)


def mathimg(tex, size):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(0.01, 0.01), dpi=100)
    fig.text(0, 0, f"${tex}$", fontsize=size * 0.72, math_fontfamily="stix")
    buf = io.BytesIO()
    fig.savefig(buf, dpi=100, transparent=False, bbox_inches="tight", pad_inches=0.02, facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("L")


def draw_page():
    im = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(im)
    reg = NOTO + "NotoSerifCJK-Regular.ttc"
    bold = NOTO + "NotoSansCJK-Bold.ttc"
    sans = NOTO + "NotoSansCJK-Regular.ttc"

    def text(xy, s, path, size, fill=0):
        d.text(xy, s, font=f(path, size), fill=fill, anchor="ls")
        truth["texts"].append({"text": s, "x": xy[0], "baseline": xy[1], "size": size})

    text((120, 150), "2. 이차함수의 그래프 그리기 (교과서 52쪽)", bold, 34)
    text((1000, 150), "반 ____  번 ____  이름 ________", sans, 26)
    d.line((120, 175, 1534, 175), fill=0, width=3)
    text((120, 225), "다음 이차함수의 그래프를 좌표평면 위에 그리고, 꼭짓점의 좌표와 축의 방정식을 구하시오.", reg, 26)
    formulas = [r"y=x^2-4x+3", r"y=-\frac{1}{2}x^2+2x", r"y=2(x-1)^2-3",
                r"y=-x^2+6x-5", r"y=\frac{1}{3}(x+2)^2+1", r"y=x^2+2x+4"]
    for k in range(6):
        col, row = k % 2, k // 2
        x0, y0 = 120 + col * 730, 300 + row * 640
        text((x0, y0 + 30), f"({k + 1})", sans, 28)
        mi = mathimg(formulas[k], 34)
        im.paste(mi, (x0 + 60, y0 + 30 - int(mi.height * 0.75)))
        truth["formulas"].append({"tex": formulas[k], "x": x0 + 60, "y": y0})
        text((x0 + 470, y0 + 30), "꼭짓점 (   ,   )", sans, 22)
        # 모눈(10x10) + 축
        gx, gy, cell = x0 + 40, y0 + 60, 50
        for i in range(11):
            d.line((gx + i * cell, gy, gx + i * cell, gy + 10 * cell), fill=165, width=1)
            d.line((gx, gy + i * cell, gx + 10 * cell, gy + i * cell), fill=165, width=1)
        d.line((gx + 5 * cell, gy - 10, gx + 5 * cell, gy + 10 * cell + 10), fill=0, width=3)
        d.line((gx - 10, gy + 5 * cell, gx + 10 * cell + 10, gy + 5 * cell), fill=0, width=3)
        d.text((gx + 10 * cell + 14, gy + 5 * cell + 8), "x", font=f(reg, 24), fill=0, anchor="ls")
        d.text((gx + 5 * cell + 8, gy - 6), "y", font=f(reg, 24), fill=0, anchor="ls")
        d.text((gx + 5 * cell - 22, gy + 5 * cell + 26), "O", font=f(reg, 22), fill=0, anchor="ls")
        text((x0 + 580, y0 + 300), "축: x =", sans, 22)
    text((120, 2260), "경기북과학고등학교 22기 수학Ⅰ", sans, 22)
    text((1500, 2260), "- 3 -", sans, 22)
    return np.array(im)


def to_photo(page, seed=3):
    rng = np.random.default_rng(seed)
    PW, PH = 3000, 4000
    # 밝은 회청색 책상(종이와 대비가 낮다)
    bg = np.full((PH, PW, 3), (205, 196, 188), np.float32)
    grain = cv2.GaussianBlur(rng.normal(0, 1, (PH // 6, PW // 6)).astype(np.float32), (0, 0), 3)
    bg += cv2.resize(grain, (PW, PH))[..., None] * 18
    quad = np.float32([[150, 230], [2890, 120], [2960, 3880], [90, 3930]])
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    Hm = cv2.getPerspectiveTransform(src, quad)
    pg = np.repeat(page[..., None], 3, 2).astype(np.float32) / 255 * np.float32([238, 244, 246])
    warped = cv2.warpPerspective(pg, Hm, (PW, PH), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.ones((H, W), np.float32), Hm, (PW, PH), flags=cv2.INTER_AREA)[..., None]
    img = warped * mask + bg * (1 - mask)
    yy, xx = np.mgrid[0:PH, 0:PW].astype(np.float32)
    # 태블릿·손 그림자: 왼쪽 위가 어둡고 얼룩진다
    light = 1.0 - 0.22 * np.clip(1 - xx / PW * 1.6, 0, 1) - 0.12 * np.clip(1 - yy / PH * 2.5, 0, 1)
    blob = np.exp(-(((xx - 600) / 900) ** 2 + ((yy - 900) / 1100) ** 2))
    light *= 1 - 0.18 * blob
    img *= light[..., None]
    img = cv2.GaussianBlur(img, (0, 0), 1.6)
    img += rng.normal(0, 4.0, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "worksheet.jpg"
    page = draw_page()
    cv2.imwrite(out.replace(".jpg", "_clean.png"), page)
    cv2.imwrite(out, to_photo(page), [cv2.IMWRITE_JPEG_QUALITY, 90])
    with open(out.replace(".jpg", "_truth.json"), "w", encoding="utf-8") as fh:
        json.dump(truth, fh, ensure_ascii=False, indent=1)
    print("wrote", out)
