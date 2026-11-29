#!/usr/bin/env python3
"""테스트용 '문서 사진' 합성기.

정답(어떤 글꼴·도형이 어디에 있는지)을 아는 문서를 그린 뒤,
원근 왜곡·그림자·색온도·흐림·노이즈·JPEG 압축을 입혀 휴대폰 사진처럼 만든다.
정답은 *_truth.json 으로 저장해 scan2svg 결과와 대조할 수 있다.
"""
import json
import math
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

S = 2  # 슈퍼샘플 배율 (2배로 그리고 줄여서 안티에일리어싱)
W, H = 1654, 2339  # A4 @ 200dpi

NOTO = "/usr/share/fonts/opentype/noto/"
GF = "/usr/share/fonts/truetype/google-fonts/"
FONTS = {
    "title": (NOTO + "NotoSerifCJK-Bold.ttc", 1, "Noto Serif CJK KR", 700),
    "sub": (GF + "Poppins-Medium.ttf", 0, "Poppins", 500),
    "body": (NOTO + "NotoSansCJK-Regular.ttc", 1, "Noto Sans CJK KR", 400),
    "bodyb": (NOTO + "NotoSansCJK-Bold.ttc", 1, "Noto Sans CJK KR", 700),
    "en": (GF + "Lora-Variable.ttf", 0, "Lora", 400),
    "mono": ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0, "DejaVu Sans Mono", 400),
}
truth = {"texts": [], "shapes": []}


def font(key, size):
    path, idx, _, _ = FONTS[key]
    return ImageFont.truetype(path, size * S, index=idx)


def text(d, xy, s, key, size, fill=(0, 0, 0)):
    d.text((xy[0] * S, xy[1] * S), s, font=font(key, size), fill=fill, anchor="ls")
    truth["texts"].append({"text": s, "family": FONTS[key][2], "weight": FONTS[key][3],
                           "size": size, "x": xy[0], "baseline": xy[1]})


def sc(*v):
    return [x * S for x in v]


def star_points(cx, cy, r1, r2, n=5, rot=-90):
    pts = []
    for i in range(n * 2):
        r = r1 if i % 2 == 0 else r2
        a = math.radians(rot + i * 180 / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def bezier(p0, p1, p2, p3, n=60):
    t = np.linspace(0, 1, n)[:, None]
    p0, p1, p2, p3 = map(np.array, (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3


def draw_page():
    im = Image.new("RGB", (W * S, H * S), (255, 255, 255))
    d = ImageDraw.Draw(im)
    M = 130

    text(d, (M, 230), "과학 동아리 신입 부원 모집", "title", 96)
    text(d, (M, 320), "Science Club Recruitment 2026", "sub", 46, fill=(31, 58, 138))
    d.line(sc(M, 370, W - M, 370), fill=(0, 0, 0), width=5 * S)
    truth["shapes"].append("가로선 1개")

    # 테두리 상자 + 본문
    d.rectangle(sc(M, 430, W - M, 730), outline=(0, 0, 0), width=5 * S)
    truth["shapes"].append("테두리 사각형 1개")
    body = ["우리 동아리는 매주 목요일 방과 후에 물리 실험실에서 모입니다.",
            "천체 관측, 데이터 분석, 간단한 실험을 함께 진행합니다.",
            "관심 있는 학생은 누구나 지원할 수 있습니다."]
    for i, s in enumerate(body):
        text(d, (M + 40, 520 + i * 78), s, "body", 42)

    for i, s in enumerate(["We meet every Thursday after school in the physics lab.",
                           "Bring your curiosity, a notebook, and a sharp pencil."]):
        text(d, (M, 830 + i * 62), s, "en", 40)

    # 표 (3x3)
    tx, ty, tw, th = M, 950, W - 2 * M, 300
    for r in range(4):
        y = ty + r * th // 3
        d.line(sc(tx, y, tx + tw, y), fill=(0, 0, 0), width=3 * S)
    for c in range(4):
        x = tx + c * tw // 3
        d.line(sc(x, ty, x, ty + th), fill=(0, 0, 0), width=3 * S)
    truth["shapes"].append("3x3 표")
    cells = [["활동", "요일", "장소"], ["천체 관측", "목요일", "학교 옥상"], ["데이터 분석", "화요일", "컴퓨터실"]]
    for r, row in enumerate(cells):
        for c, s in enumerate(row):
            text(d, (tx + c * tw // 3 + 36, ty + r * th // 3 + 66), s, "bodyb" if r == 0 else "body", 38)

    # 색 면 위의 글자 (연노랑 둥근 사각형)
    d.rounded_rectangle(sc(M, 1320, M + 760, 1450), radius=28 * S, fill=(255, 236, 160))
    truth["shapes"].append("연노랑 둥근 사각형(채움)")
    text(d, (M + 44, 1402), "문의: 2학년 3반 교실 앞 게시판", "body", 40)

    # 원 두 개: 테두리만 / 채움
    d.ellipse(sc(1020, 1310, 1170, 1460), outline=(0, 0, 0), width=6 * S)
    d.ellipse(sc(1230, 1310, 1380, 1460), fill=(217, 72, 59))
    truth["shapes"] += ["테두리 원", "빨간 채움 원"]

    # 일러스트: 혜성(별 + 꼬리) — 노란 면 + 검은 외곽선
    ox, oy = 170, 1560
    tail = np.vstack([bezier((ox + 330, oy + 110), (ox + 230, oy + 180), (ox + 110, oy + 300), (ox + 10, oy + 420)),
                      bezier((ox + 10, oy + 420), (ox + 160, oy + 360), (ox + 300, oy + 300), (ox + 410, oy + 200))])
    d.polygon([tuple(p * S) for p in tail], fill=(255, 214, 92))
    d.line([tuple(p * S) for p in np.vstack([tail, tail[:1]])], fill=(20, 20, 20), width=7 * S, joint="curve")
    st = star_points(ox + 400, oy + 130, 130, 56)
    d.polygon([(x * S, y * S) for x, y in st], fill=(255, 214, 92))
    d.line([(x * S, y * S) for x, y in st + st[:2]], fill=(20, 20, 20), width=7 * S, joint="curve")
    for k in range(3):  # 속도선
        p = bezier((ox + 60 + k * 70, oy + 470), (ox + 150 + k * 70, oy + 430), (ox + 250 + k * 70, oy + 380),
                   (ox + 330 + k * 70, oy + 320))
        d.line([tuple(q * S) for q in p], fill=(20, 20, 20), width=6 * S, joint="curve")
    # 고리 달린 행성 (하늘색 면 + 외곽선)
    px, py = 760, 1830
    d.ellipse(sc(px - 90, py - 90, px + 90, py + 90), fill=(127, 179, 230), outline=(20, 20, 20), width=7 * S)
    d.arc(sc(px - 170, py - 50, px + 170, py + 50), start=-10, end=190, fill=(20, 20, 20), width=7 * S)
    truth["shapes"].append("일러스트: 혜성(노랑+외곽선), 행성(하늘색+외곽선)")

    text(d, (M, 2210), "python scan2svg.py photo.jpg -o result.svg", "mono", 30)

    im = im.resize((W, H), Image.LANCZOS)
    page = np.array(im)[:, :, ::-1].copy()

    # 사진 조각(그라디언트+질감): 벡터로 만들면 안 되는 영역
    ph, pw = 330, 470
    yy, xx = np.mgrid[0:ph, 0:pw].astype(np.float32)
    rng = np.random.default_rng(3)
    base = np.stack([60 + 150 * xx / pw, 90 + 100 * np.sin(yy / 40) ** 2, 200 - 150 * yy / ph], -1)
    glow = np.exp(-(((xx - 300) / 110) ** 2 + ((yy - 120) / 90) ** 2))[..., None] * 120
    tex = cv2.GaussianBlur(rng.normal(0, 40, (ph, pw, 1)).astype(np.float32), (0, 0), 3)[..., None]
    patch = np.clip(base + glow + tex, 0, 255).astype(np.uint8)
    page[1640:1640 + ph, 1050:1050 + pw] = patch
    truth["shapes"].append("사진 조각(벡터화 불가 → 이미지로 유지)")
    return page


def to_photo(page, seed=1):
    rng = np.random.default_rng(seed)
    PW, PH = 2448, 3264
    # 책상 배경
    bg = np.full((PH, PW, 3), (70, 95, 122), np.float32)  # BGR 갈색
    grain = cv2.GaussianBlur(rng.normal(0, 1, (PH // 8, PW // 2)).astype(np.float32), (0, 0), 2)
    bg += cv2.resize(grain, (PW, PH))[..., None] * 60
    quad = np.float32([[310, 340], [2170, 265], [2285, 3010], [195, 2925]])
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    Hm = cv2.getPerspectiveTransform(src, quad)
    paper = np.full_like(page, 0)
    paper[:] = (244, 248, 250)  # 약간 누런 종이
    pg = (page.astype(np.float32) / 255 * paper.astype(np.float32))
    warped = cv2.warpPerspective(pg, Hm, (PW, PH), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.ones((H, W), np.float32), Hm, (PW, PH), flags=cv2.INTER_AREA)[..., None]
    # 종이 그림자
    sh = cv2.GaussianBlur(np.roll(mask[..., 0], (14, 10), (0, 1)), (0, 0), 12)[..., None]
    bg *= 1 - 0.45 * sh * (1 - mask)
    img = warped * mask + bg * (1 - mask)
    # 조명: 대각선 그라디언트 + 손/폰 그림자 얼룩
    yy, xx = np.mgrid[0:PH, 0:PW].astype(np.float32)
    light = 1.0 - 0.26 * (0.55 * xx / PW + 0.45 * yy / PH)
    blob = np.exp(-(((xx - 1900) / 620) ** 2 + ((yy - 2700) / 520) ** 2))
    light *= 1 - 0.20 * blob
    img *= light[..., None]
    img *= np.float32([0.90, 0.97, 1.0])  # 따뜻한 조명 (BGR)
    img = cv2.GaussianBlur(img, (0, 0), 1.0)
    img += rng.normal(0, 3.0, img.shape)
    img = np.clip(img, 0, 255).astype(np.uint8)
    return img


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "test_photo.jpg"
    page = draw_page()
    cv2.imwrite(out.replace(".jpg", "_clean.png"), page)
    cv2.imwrite(out, to_photo(page), [cv2.IMWRITE_JPEG_QUALITY, 88])
    with open(out.replace(".jpg", "_truth.json"), "w", encoding="utf-8") as f:
        json.dump(truth, f, ensure_ascii=False, indent=1)
    print("wrote", out)
