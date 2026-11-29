#!/usr/bin/env python3
"""두 번째 테스트 문서: 조판을 PIL이 아니라 브라우저(Chromium)가 한다.
scan2svg가 내부에서 쓰는 글자 그리기(Pillow)와 전혀 다른 엔진으로 만든 문서에서도 통하는지 보기 위함.
배치·글꼴·색·도형도 첫 번째 테스트와 다르게 했다(흰 글자, 회색 글자, 기울임, 체크박스, 점선, 삼각형, 마름모 등)."""
import json
import sys

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

W, H = 1654, 2339
T = []  # truth


def text(x, y, s, fam, weight, size, fill="#000", style=None, italic=False):
    T.append(dict(text=s, family=fam, weight=weight, style=style, size=size, x=x, baseline=y))
    it = ' font-style="italic"' if italic else ""
    esc = s.replace("&", "&amp;").replace("<", "&lt;")
    return (f'<text x="{x}" y="{y}" font-family="{fam}" font-weight="{weight}" font-size="{size}"{it} '
            f'fill="{fill}" xml:space="preserve">{esc}</text>')


def build():
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" lang="ko">',
         '<defs><filter id="grain" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" baseFrequency="0.035" numOctaves="3" seed="7"/>'
         '<feColorMatrix type="matrix" values="0.9 0 0 0 0.05  0 0.7 0 0 0.15  0 0 1.0 0 0.1  0 0 0 0 1"/></filter>'
         '<radialGradient id="glow" cx="35%" cy="40%" r="60%"><stop offset="0" stop-color="#fff3bf" stop-opacity="0.95"/><stop offset="1" stop-color="#ff6b6b" stop-opacity="0"/></radialGradient></defs>',
         f'<rect width="{W}" height="{H}" fill="#fff"/>']
    # 어두운 배너 + 흰/노란 글자
    o.append('<rect x="110" y="120" width="1434" height="230" fill="#1f2a44"/>')
    o.append(text(160, 232, "제12회 교내 과학 탐구 발표회", "Noto Sans CJK KR", 900, 78, "#ffffff", "Black"))
    o.append(text(162, 305, "Annual Science Fair · Friday, 20 November", "Inter", 500, 36, "#ffd43b", "Medium"))
    # 빨간 머리글 + 밑줄
    o.append(text(110, 470, "발표 일정", "Noto Sans CJK KR", 700, 48, "#c92a2a", "Bold"))
    o.append('<line x1="110" y1="492" x2="1544" y2="492" stroke="#c92a2a" stroke-width="4"/>')
    for i, s in enumerate(["발표회는 본관 4층 시청각실에서 오후 2시부터 진행됩니다.",
                           "참가 팀은 발표 자료를 11월 18일까지 담당 교사에게 제출해야 하며,",
                           "발표 시간은 팀당 7분, 질의응답은 3분입니다."]):
        o.append(text(110, 570 + i * 62, s, "Noto Serif CJK KR", 400, 37, "#000", "Regular"))
    # 체크리스트
    o.append(text(110, 820, "준비물 확인", "Noto Sans CJK KR", 700, 48, "#c92a2a", "Bold"))
    o.append('<line x1="110" y1="842" x2="800" y2="842" stroke="#c92a2a" stroke-width="4"/>')
    for i, s in enumerate(["발표 자료(PDF) 제출", "실험 노트 원본 지참", "팀원 전원 참석 확인"]):
        y = 915 + i * 66
        o.append(f'<rect x="114" y="{y - 30}" width="34" height="34" fill="none" stroke="#000" stroke-width="4"/>')
        o.append(text(172, y, s, "Noto Sans CJK KR", 400, 35, "#000", "Regular"))
    # 오른쪽: 둥근 테두리 상자(초록) + 안의 글자
    o.append('<rect x="900" y="800" width="644" height="250" rx="26" fill="none" stroke="#2b8a3e" stroke-width="5"/>')
    o.append(text(940, 872, "문의", "Noto Sans CJK KR", 700, 40, "#2b8a3e", "Bold"))
    o.append(text(940, 935, "과학부 교무실 (내선 204)", "Noto Sans CJK KR", 400, 33, "#000", "Regular"))
    o.append(text(940, 1000, "Tel. 02-1234-5678", "Inter", 400, 32, "#000", "Regular"))
    # 영문: 기울임 세리프 / 산세리프
    o.append(text(110, 1170, "All teams should arrive fifteen minutes early.", "Liberation Serif", 400, 38, "#000", "Italic", italic=True))
    o.append(text(110, 1228, "Questions? Email the committee at fair@school.example", "Liberation Sans", 400, 32, "#000", "Regular"))
    # 점선
    o.append('<line x1="110" y1="1290" x2="1544" y2="1290" stroke="#000" stroke-width="3" stroke-dasharray="18 12"/>')
    # 도형: 삼각형(채움), 마름모(테두리), 화살표, 채운 둥근 사각형
    o.append('<polygon points="190,1350 280,1500 100,1500" fill="#f08c00"/>')
    o.append('<polygon points="420,1345 500,1425 420,1505 340,1425" fill="none" stroke="#000" stroke-width="5"/>')
    o.append('<line x1="570" y1="1425" x2="770" y2="1425" stroke="#000" stroke-width="6"/><polygon points="770,1400 820,1425 770,1450" fill="#000"/>')
    o.append('<rect x="880" y="1360" width="260" height="130" rx="65" fill="#74c0fc"/>')
    o.append('<ellipse cx="1360" cy="1425" rx="150" ry="70" fill="none" stroke="#7048e8" stroke-width="6"/>')
    # 일러스트: 삼각 플라스크(연두 액체 + 검은 외곽선 + 방울)
    o.append('<g transform="translate(150,1600)">'
             '<path d="M70 250 L150 250 L150 330 L260 520 Q275 560 230 560 L-10 560 Q-55 560 -40 520 L70 330 Z" fill="#d8f5a2"/>'
             '<path d="M22 420 L198 420 L260 520 Q275 560 230 560 L-10 560 Q-55 560 -40 520 Z" fill="#69db7c"/>'
             '<path d="M70 250 L150 250 L150 330 L260 520 Q275 560 230 560 L-10 560 Q-55 560 -40 520 L70 330 Z" fill="none" stroke="#141414" stroke-width="8" stroke-linejoin="round"/>'
             '<path d="M52 250 L168 250" stroke="#141414" stroke-width="10" stroke-linecap="round"/>'
             '<circle cx="80" cy="480" r="16" fill="#fff" stroke="#141414" stroke-width="6"/>'
             '<circle cx="140" cy="510" r="11" fill="#fff" stroke="#141414" stroke-width="6"/>'
             '<circle cx="110" cy="200" r="14" fill="none" stroke="#141414" stroke-width="6"/>'
             '<circle cx="150" cy="150" r="9" fill="none" stroke="#141414" stroke-width="6"/></g>')
    # 손글씨풍 곡선(자유 곡선): 물결 밑줄
    o.append('<path d="M520 2090 C570 2050 620 2130 670 2090 S770 2050 820 2090 S920 2130 970 2090" fill="none" stroke="#e03131" stroke-width="7" stroke-linecap="round"/>')
    # 사진 같은 영역(질감 + 그라디언트)
    o.append('<g><rect x="1010" y="1620" width="534" height="400" filter="url(#grain)"/><rect x="1010" y="1620" width="534" height="400" fill="url(#glow)"/></g>')
    o.append(text(1010, 2062, "그림 1. 작년 발표회 현장", "Noto Sans CJK KR", 400, 28, "#495057", "Regular"))
    # 바닥글(작은 회색 글자) + 쪽번호
    o.append(text(110, 2200, "※ 일정은 학교 사정에 따라 변경될 수 있습니다.", "Noto Sans CJK KR", 400, 27, "#495057", "Regular"))
    o.append(text(790, 2262, "- 1 -", "DejaVu Sans", 400, 26, "#000", "Book"))
    o.append("</svg>")
    return "\n".join(o)


def to_photo(page, seed=5):
    """첫 테스트와 다른 조건: 해상도 낮음(2000x2667), 반대쪽으로 기운 원근, 왼쪽 위의 짙은 그림자, 푸른 조명, 더 센 노이즈."""
    rng = np.random.default_rng(seed)
    PW, PH = 2000, 2667
    bg = np.full((PH, PW, 3), (58, 62, 60), np.float32)
    bg += cv2.resize(cv2.GaussianBlur(rng.normal(0, 1, (PH // 6, PW // 6)).astype(np.float32), (0, 0), 1.5), (PW, PH))[..., None] * 35
    quad = np.float32([[205, 215], [1745, 300], [1800, 2480], [150, 2395]])
    Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), quad)
    pg = page.astype(np.float32) / 255 * np.float32([250, 247, 243])
    warped = cv2.warpPerspective(pg, Hm, (PW, PH), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.ones((H, W), np.float32), Hm, (PW, PH), flags=cv2.INTER_AREA)[..., None]
    sh = cv2.GaussianBlur(np.roll(mask[..., 0], (10, -12), (0, 1)), (0, 0), 10)[..., None]
    bg *= 1 - 0.5 * sh * (1 - mask)
    img = warped * mask + bg * (1 - mask)
    yy, xx = np.mgrid[0:PH, 0:PW].astype(np.float32)
    light = 0.72 + 0.28 * (0.6 * xx / PW + 0.4 * (1 - yy / PH))
    light *= 1 - 0.28 * np.exp(-(((xx - 350) / 520) ** 2 + ((yy - 600) / 700) ** 2))
    img *= light[..., None]
    img *= np.float32([1.0, 0.97, 0.92])  # 푸른 기
    img = cv2.GaussianBlur(img, (0, 0), 0.9)
    img += rng.normal(0, 4.0, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


if __name__ == "__main__":
    out = sys.argv[1]
    svg = build()
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        pg.set_content(f'<html><body style="margin:0">{svg}</body></html>')
        pg.wait_for_timeout(400)
        pg.screenshot(path=out.replace(".jpg", "_clean.png"), clip=dict(x=0, y=0, width=W, height=H))
        b.close()
    page = cv2.imread(out.replace(".jpg", "_clean.png"))
    cv2.imwrite(out, to_photo(page), [cv2.IMWRITE_JPEG_QUALITY, 82])
    json.dump(dict(page_w=W, texts=T), open(out.replace(".jpg", "_truth.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("wrote", out)
