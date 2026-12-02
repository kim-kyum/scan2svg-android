#!/usr/bin/env python3
"""앱의 '예시'에 넣을 가짜 시험 사진을 만든다(사용자 문서는 쓰지 않는다 — 시험도 이것으로 한다).

1035부터(사용자: "같은 것을 너무 많이 했어, 헛소리를 쓸 바에는 수는 적어도 더 자세하게, 평탄하지 말고 입체로 휜 효과를"):
- 문서는 10장. 장마다 내용이 다르고(같은 문단을 되풀이하지 않는다), 실제 학교 자료처럼 말이 되는 글을 쓴다.
- 표(병합 칸 포함)·그래프·붙어 있는 도형(고리 있는 행성, 부딪치는 두 공)·글상자·손글씨·코드·펼친 책을 고루 넣는다.
- 사진은 종이를 3차원 곡면(아치처럼 들뜬 종이, 책 제본 쪽으로 휘어 들어간 쪽, 접힌 자국, 들린 모서리, 물결)으로 만든 뒤
  기울어진 카메라로 원근 투영하고, 곡면의 기울기에 따른 명암(빛의 방향)을 입힌다. 조각조각 아핀 변환(삼각형 그물)으로 찍는다.
사용: python dev/tests/make_samples.py [출력 폴더=app/src/main/assets/samples]"""
import math
import os
import random
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
FONTS = os.path.join(ROOT, "app", "src", "main", "assets", "fonts")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "app", "src", "main", "assets", "samples")
W, H = 1654, 2339   # A4 200dpi
_fc = {}


def F(name, size):
    k = (name, size)
    if k not in _fc:
        _fc[k] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _fc[k]


BLACK = (20, 20, 20)


def wrap(d, text, font, width):
    lines, cur = [], ""
    for w in text.split(" "):
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def para(d, x, y, text, font, width, gap=1.6, fill=BLACK, indent=0):
    first = True
    for ln in wrap(d, text, font, width - indent):
        d.text((x + (indent if first else 0), y), ln, font=font, fill=fill)
        first = False
        y += int(font.size * gap)
    return y


def page(bg=(255, 255, 255), size=(W, H)):
    im = Image.new("RGB", size, bg)
    return im, ImageDraw.Draw(im)


def table(d, x, y, col_w, row_h, rows, font, head_font=None, head_fill=None, line=BLACK, lw=2, merge=None, pad=14):
    """표: rows = [[칸 글…]…], merge = {(r, c): (가로 칸 수, 세로 칸 수)} — 병합된 칸의 나머지 자리는 None"""
    merge = merge or {}
    xs = [x]
    for w_ in col_w:
        xs.append(xs[-1] + w_)
    for r, row in enumerate(rows):
        for c, txt in enumerate(row):
            if txt is None:
                continue
            cs, rs = merge.get((r, c), (1, 1))
            x0, y0, x1, y1 = xs[c], y + r * row_h, xs[c + cs], y + (r + rs) * row_h
            fill = head_fill if (r == 0 and head_fill) else None
            d.rectangle([x0, y0, x1, y1], outline=line, width=lw, fill=fill)
            f = head_font if (r == 0 and head_font) else font
            tw = d.textlength(txt, font=f)
            d.text((x0 + (x1 - x0 - tw) / 2 if (r == 0 or len(txt) <= 6) else x0 + pad, y0 + (y1 - y0 - f.size) / 2 - 3),
                   txt, font=f, fill=BLACK)
    return y + len(rows) * row_h


# ───────────── 문서 ─────────────
def doc_exam(r):
    """통합과학 기말고사 1쪽: 두 단, 그래프 문항, 표 문항(<보기> 상자), 글상자 문항"""
    im, d = page()
    M = 100
    serif, bold = "MaruBuri-Regular.ttf", "NanumGothic-Bold.ttf"
    d.rectangle([M, 80, W - M, 250], outline=BLACK, width=4)
    d.text((M + 30, 102), "2026학년도 2학기 기말고사  통합과학", font=F(bold, 46), fill=BLACK)
    d.text((M + 30, 180), "1학년  ___반  ___번   이름: __________", font=F(serif, 30), fill=BLACK)
    d.text((W - M - 300, 180), "제한 시간 50분", font=F(serif, 30), fill=BLACK)
    colw = (W - 2 * M - 70) // 2
    d.line([W // 2, 290, W // 2, H - 150], fill=BLACK, width=2)
    f, fq = F(serif, 29), F(bold, 31)
    # 1번: 속력-시간 그래프
    x, y = M, 300
    d.text((x, y), "1.", font=fq, fill=BLACK)
    y = para(d, x + 45, y, "그림은 직선 위를 움직이는 물체의 속력을 시간에 따라 나타낸 것이다. 이에 대한 설명으로 옳은 것은? [3점]", f, colw - 45)
    ox, oy = x + 120, y + 330
    d.line([ox, oy, ox + 520, oy], fill=BLACK, width=3)
    d.line([ox, oy, ox, oy - 290], fill=BLACK, width=3)
    d.line([(ox, oy), (ox + 160, oy - 220), (ox + 360, oy - 220), (ox + 480, oy)], fill=BLACK, width=4)
    for k, t in enumerate([0, 2, 4, 6]):
        d.text((ox + k * 160 - 8, oy + 10), str(t), font=F(serif, 24), fill=BLACK)
    d.line([ox - 8, oy - 220, ox + 8, oy - 220], fill=BLACK, width=3)
    d.text((ox - 45, oy - 236), "10", font=F(serif, 24), fill=BLACK)
    d.text((ox + 500, oy + 10), "시간(s)", font=F(serif, 24), fill=BLACK)
    d.text((ox - 30, oy - 330), "속력(m/s)", font=F(serif, 24), fill=BLACK)
    y = oy + 60
    for k, c in enumerate(["0~2초 동안 속력이 일정하다.", "2~4.5초 동안 가속도는 0이다.", "6초 이후에도 계속 움직인다.",
                           "이동 거리는 그래프 아래 넓이와 같다.", "운동 방향이 두 번 바뀐다."]):
        d.text((x + 45, y), f"{'①②③④⑤'[k]} {c}", font=f, fill=BLACK)
        y += 46
    # 2번: 표 + 보기
    y += 40
    d.text((x, y), "2.", font=fq, fill=BLACK)
    y = para(d, x + 45, y, "표는 원소 A~C의 원자 번호와 원자가 전자 수를 나타낸 것이다. 이에 대한 설명으로 옳은 것만을 <보기>에서 있는 대로 고른 것은? [4점]",
             f, colw - 45)
    y = table(d, x + 60, y + 15, [170, 190, 230], 62, [["원소", "원자 번호", "원자가 전자 수"], ["A", "3", "1"], ["B", "8", "6"], ["C", "11", "1"]],
              F(serif, 28), F(bold, 27), (238, 238, 238)) + 25
    d.rectangle([x + 60, y, x + colw - 10, y + 175], outline=BLACK, width=2)
    d.text((x + colw // 2 - 20, y - 18), "보기", font=F(bold, 26), fill=BLACK)
    for k, t in enumerate(["ㄱ. A와 C는 같은 족 원소이다.", "ㄴ. B는 비금속 원소이다.", "ㄷ. A와 B는 같은 주기 원소이다."]):
        d.text((x + 85, y + 22 + 48 * k), t, font=f, fill=BLACK)
    y += 200
    d.text((x + 45, y), "① ㄱ    ② ㄴ    ③ ㄱ, ㄴ    ④ ㄴ, ㄷ    ⑤ ㄱ, ㄴ, ㄷ", font=f, fill=BLACK)
    # 오른쪽 단: 3번 광합성, 4번 판의 경계(글상자)
    x, y = W // 2 + 35, 300
    d.text((x, y), "3.", font=fq, fill=BLACK)
    y = para(d, x + 45, y, "광합성에 대한 설명으로 옳지 않은 것은? [3점]", f, colw - 45) + 10
    for k, c in enumerate(["엽록체에서 일어난다.", "빛에너지를 화학 에너지로 전환한다.", "이산화 탄소와 물을 이용한다.",
                           "산소가 만들어진다.", "포도당이 분해되어 에너지가 나온다."]):
        d.text((x + 45, y), f"{'①②③④⑤'[k]} {c}", font=f, fill=BLACK)
        y += 46
    y += 50
    d.text((x, y), "4.", font=fq, fill=BLACK)
    y = para(d, x + 45, y, "다음은 판의 경계에 대한 설명이다. (가)와 (나)에 들어갈 말을 옳게 짝지은 것은? [3점]", f, colw - 45) + 15
    d.rounded_rectangle([x + 45, y, x + colw - 10, y + 250], radius=24, outline=BLACK, width=2)
    para(d, x + 70, y + 25, "(가) 경계에서는 두 판이 서로 멀어지며 해령과 열곡이 만들어진다. (나) 경계에서는 두 판이 가까워지며 "
         "해구나 습곡 산맥이 만들어지고, 지진과 화산 활동이 활발하다.", f, colw - 110)
    y += 280
    for k, (a, b) in enumerate([("발산형", "수렴형"), ("수렴형", "발산형"), ("발산형", "보존형"), ("보존형", "수렴형"), ("수렴형", "보존형")]):
        d.text((x + 45, y), f"{'①②③④⑤'[k]} (가) {a}   (나) {b}", font=f, fill=BLACK)
        y += 46
    y += 50
    d.text((x, y), "5.", font=fq, fill=BLACK)
    y = para(d, x + 45, y, "그림과 같이 질량이 같은 두 공 A, B가 마주 보고 움직이다가 부딪쳤다. 충돌 전후에 보존되는 물리량을 쓰시오. [서술형 4점]",
             f, colw - 45) + 30
    # 붙어 있는 두 공(접한 원)과 화살표
    cy = y + 90
    d.ellipse([x + 140, cy - 70, x + 280, cy + 70], fill=(205, 225, 245), outline=BLACK, width=4)
    d.ellipse([x + 280, cy - 70, x + 420, cy + 70], fill=(250, 215, 200), outline=BLACK, width=4)
    d.text((x + 197, cy - 20), "A", font=F(bold, 34), fill=BLACK)
    d.text((x + 337, cy - 20), "B", font=F(bold, 34), fill=BLACK)
    d.line([x + 60, cy, x + 125, cy], fill=BLACK, width=4)
    d.polygon([(x + 125, cy - 12), (x + 140, cy), (x + 125, cy + 12)], fill=BLACK)
    d.line([x + 500, cy, x + 435, cy], fill=BLACK, width=4)
    d.polygon([(x + 435, cy - 12), (x + 420, cy), (x + 435, cy + 12)], fill=BLACK)
    d.line([x + 45, cy + 150, x + colw - 10, cy + 150], fill=(120, 120, 120), width=1)
    d.line([x + 45, cy + 210, x + colw - 10, cy + 210], fill=(120, 120, 120), width=1)
    d.text((W // 2 - 30, H - 110), "- 1 -", font=F(serif, 26), fill=BLACK)
    return im


def doc_textbook(r):
    """과학 교과서 한 쪽: 단원 제목, 문단, 그림(태양·공전 궤도·지구 넷·고리 있는 행성), 그림 설명, 탐구 상자, 쪽 번호"""
    im, d = page((253, 252, 248))
    M = 130
    serif, bold, sans = "NotoSerifKR-Regular.ttf", "NotoSansKR-Bold.ttf", "NotoSansKR-Regular.ttf"
    d.rectangle([0, 70, 30, 200], fill=(40, 110, 170))
    d.text((M, 80), "Ⅲ. 지구와 우주", font=F(sans, 30), fill=(40, 110, 170))
    d.text((M, 130), "02 지구의 자전과 공전", font=F(bold, 54), fill=BLACK)
    f = F(serif, 31)
    y = 240
    for t in ["지구는 자전축을 중심으로 하루에 한 바퀴씩 서쪽에서 동쪽으로 돈다. 그래서 우리 눈에는 태양과 별이 동쪽에서 떠서 "
              "서쪽으로 지는 것처럼 보인다. 이처럼 천체가 하루 동안 움직이는 것처럼 보이는 현상을 일주 운동이라고 한다.",
              "지구는 자전하는 동시에 태양 둘레를 일 년에 한 바퀴씩 공전한다. 자전축이 공전 궤도면에 대해 약 23.5° 기울어져 "
              "있기 때문에, 공전 궤도의 위치에 따라 태양의 남중 고도와 낮의 길이가 달라지고 계절이 바뀐다."]:
        y = para(d, M, y, t, f, W - 2 * M, 1.75, indent=31) + 22
    # 그림: 태양 + 점선 공전 궤도 + 지구 4개(자전축) + 토성(고리)
    gy = y + 30
    cx, cy = W // 2 - 120, gy + 300
    d.ellipse([cx - 470, cy - 190, cx + 470, cy + 190], outline=(90, 90, 90), width=3)
    for k in range(0, 360, 6):   # 점선 느낌: 궤도 위를 종이색으로 끊는다
        a = math.radians(k)
        px, py = cx + 470 * math.cos(a), cy + 190 * math.sin(a)
        d.ellipse([px - 4, py - 4, px + 4, py + 4], fill=(253, 252, 248))
    d.ellipse([cx - 70, cy - 70, cx + 70, cy + 70], fill=(250, 190, 60), outline=(200, 120, 20), width=4)
    for k in range(12):   # 햇살(원에 붙은 짧은 선)
        a = math.radians(k * 30)
        d.line([cx + 72 * math.cos(a), cy + 72 * math.sin(a), cx + 105 * math.cos(a), cy + 105 * math.sin(a)], fill=(200, 120, 20), width=5)
    for k, (a, lab) in enumerate([(0, "여름"), (90, "가을"), (180, "겨울"), (270, "봄")]):
        t = math.radians(a)
        ex, ey = cx + 470 * math.cos(t), cy + 190 * math.sin(t)
        d.ellipse([ex - 42, ey - 42, ex + 42, ey + 42], fill=(110, 170, 230), outline=BLACK, width=3)
        d.line([ex - 22, ey - 58, ex + 22, ey + 58], fill=BLACK, width=3)   # 기울어진 자전축
        d.text((ex - 30, ey + 52 if k != 1 else ey - 100), lab, font=F(sans, 28), fill=BLACK)
    # 고리 있는 행성(원과 고리 타원이 겹쳐 붙은 도형)
    sx, sy = W - M - 150, gy + 120
    d.ellipse([sx - 85, sy - 85, sx + 85, sy + 85], fill=(235, 205, 140), outline=BLACK, width=4)
    d.arc([sx - 160, sy - 40, sx + 160, sy + 40], 330, 210, fill=BLACK, width=5)
    d.text((sx - 32, sy + 100), "토성", font=F(sans, 28), fill=BLACK)
    y = cy + 250
    d.text((M + 200, y), "그림 3-2  지구의 공전과 계절의 변화", font=F(sans, 27), fill=(70, 70, 70))
    y += 80
    # 탐구 상자
    d.rounded_rectangle([M, y, W - M, y + 520], radius=30, fill=(236, 244, 252), outline=(40, 110, 170), width=3)
    d.rounded_rectangle([M + 30, y - 24, M + 210, y + 30], radius=16, fill=(40, 110, 170))
    d.text((M + 62, y - 20), "탐구", font=F(bold, 34), fill=(255, 255, 255))
    d.text((M + 240, y - 16), "지구본과 전등으로 계절 변화 알아보기", font=F(bold, 32), fill=BLACK)
    fy = y + 60
    d.text((M + 40, fy), "준비물  지구본, 전등, 각도기, 30 cm 자", font=F(sans, 29), fill=BLACK)
    fy += 60
    for k, t in enumerate(["전등을 책상 가운데에 놓고, 지구본을 전등에서 30 cm 떨어진 곳에 둔다.",
                           "자전축의 기울기를 그대로 유지한 채 지구본을 전등 둘레의 네 곳으로 옮긴다.",
                           "위치마다 우리나라에 닿는 빛과 지면이 이루는 각을 각도기로 잰다.",
                           "잰 각도를 비교하여 계절에 따라 태양의 남중 고도가 어떻게 달라지는지 이야기해 보자."]):
        d.text((M + 40, fy), "①②③④"[k], font=F(sans, 29), fill=(40, 110, 170))
        fy = para(d, M + 85, fy, t, F(sans, 29), W - 2 * M - 130, 1.55) + 14
    d.text((W - M - 30, H - 100), "87", font=F(serif, 28), fill=(80, 80, 80))
    return im


def doc_english(r):
    """영어 지문 + 낱말 표(머리 줄 색칠) + 문제"""
    im, d = page()
    M = 140
    d.text((M, 110), "Reading 5  —  The Secret Life of Honeybees", font=F("Merriweather-Regular.ttf", 46), fill=(20, 50, 120))
    d.line([M, 190, W - M, 190], fill=(20, 50, 120), width=4)
    f = F("Lora-Regular.ttf", 33)
    y = 240
    for t in ["A single honeybee colony can hold more than fifty thousand bees, yet almost all of them are female workers. "
              "In her short life of about six weeks, a worker changes jobs as she grows older. Young bees clean the cells and feed "
              "the larvae, while older ones guard the entrance or fly out to collect nectar and pollen.",
              "When a forager finds a rich patch of flowers, she returns to the hive and performs a waggle dance. The angle of the "
              "dance tells her sisters the direction of the food relative to the sun, and the length of each waggle shows how far "
              "away it is. In this way, information spreads through the colony without a single spoken word."]:
        y = para(d, M, y, t, f, W - 2 * M, 1.62, indent=40) + 26
    y += 20
    d.text((M, y), "Vocabulary", font=F("NotoSansKR-Bold.ttf", 38), fill=BLACK)
    y += 70
    y = table(d, M, y, [330, 270, W - 2 * M - 600], 66,
              [["단어", "품사", "뜻"], ["colony", "명사", "(벌·개미의) 집단, 군체"], ["larva", "명사", "애벌레 (복수형 larvae)"],
               ["forager", "명사", "먹이를 찾아다니는 일벌"], ["relative to", "전치사구", "~에 대하여, ~을 기준으로"],
               ["spread", "동사", "퍼지다, 퍼뜨리다"]], F("NanumGothic-Regular.ttf", 30), F("NanumGothic-Bold.ttf", 30),
              (225, 235, 250), line=(90, 90, 90))
    y += 60
    y = para(d, M, y, "Q1. 윗글의 내용과 일치하지 않는 것은?", F("NotoSansKR-Regular.ttf", 32), W - 2 * M) + 10
    for k, t in enumerate(["벌 군체의 대부분은 암컷 일벌이다.", "일벌은 나이에 따라 하는 일이 바뀐다.", "어린 일벌은 주로 꽃가루를 모으러 나간다.",
                           "춤의 각도는 먹이가 있는 방향을 알려 준다.", "꼬리 흔들기의 길이는 먹이까지의 거리를 나타낸다."]):
        d.text((M + 30, y), f"{'①②③④⑤'[k]} {t}", font=F("NotoSansKR-Regular.ttf", 30), fill=BLACK)
        y += 50
    return im


def doc_math(r):
    """수학 학습지: 미분 문제(수식 기호), 모눈 위 3차 함수 그래프, 삼각형 그림"""
    im, d = page()
    M = 120
    bold, serif = "NanumSquareNeo-dEb.ttf", "NanumMyeongjo-Regular.ttf"
    d.text((M, 100), "수학Ⅱ  3. 도함수의 활용  학습지", font=F(bold, 48), fill=BLACK)
    d.text((W - M - 360, 170), "2학년 ___반  이름 _______", font=F(serif, 28), fill=BLACK)
    lm = F("lmroman10-italic.otf", 40)
    f = F(serif, 32)
    y = 250
    probs = ["함수 f(x) = x³ − 6x² + 9x + 1 의 극댓값과 극솟값을 구하시오.",
             "곡선 y = x² − 4x 위의 점 (1, −3)에서의 접선의 방정식을 구하시오.",
             "닫힌구간 [0, 4]에서 함수 f(x) = x³ − 6x² + 9x + 1 의 최댓값을 구하시오."]
    for k, p in enumerate(probs):
        d.text((M, y), f"{k + 1}.", font=F(bold, 34), fill=BLACK)
        y = para(d, M + 55, y, p, f, W - 2 * M - 55, 1.6) + 70
    # 모눈 + 그래프 y = x³ − 6x² + 9x + 1 (0 ≤ x ≤ 4.3)
    ox, oy, s = M + 150, y + 620, 110
    for g in range(-1, 6):
        d.line([ox + g * s, y + 40, ox + g * s, oy + 110], fill=(205, 215, 225), width=1)
    for g in range(-1, 6):
        d.line([ox - s, oy - g * s, ox + 5 * s, oy - g * s], fill=(205, 215, 225), width=1)
    d.line([ox - s, oy, ox + 5 * s + 20, oy], fill=BLACK, width=3)
    d.line([ox, oy + 110, ox, y + 30], fill=BLACK, width=3)
    fx = lambda t: t ** 3 - 6 * t ** 2 + 9 * t + 1
    pts = [(ox + t * s, oy - fx(t) * s * 0.9) for t in np.linspace(-0.25, 4.25, 90)]
    d.line(pts, fill=(200, 40, 40), width=4)
    for tx in (1, 3):
        px, py = ox + tx * s, oy - fx(tx) * s * 0.9
        d.ellipse([px - 9, py - 9, px + 9, py + 9], fill=BLACK)
        d.line([px, py, px, oy], fill=(120, 120, 120), width=2)
    d.text((ox + 5 * s + 30, oy - 22), "x", font=lm, fill=BLACK)
    d.text((ox + 14, y + 20), "y", font=lm, fill=BLACK)
    d.text((ox - 36, oy + 6), "O", font=lm, fill=BLACK)
    # 삼각형 ABC와 수선
    tx0, ty0 = W - M - 430, y + 120
    A, B, C = (tx0 + 200, ty0), (tx0, ty0 + 360), (tx0 + 420, ty0 + 360)
    Hh = (A[0], B[1])
    d.polygon([A, B, C], outline=BLACK, width=4)
    d.line([A, Hh], fill=BLACK, width=3)
    d.rectangle([Hh[0], Hh[1] - 22, Hh[0] + 22, Hh[1]], outline=BLACK, width=2)
    for p, t in ((A, "A"), (B, "B"), (C, "C"), (Hh, "H")):
        d.text((p[0] - 12 + (0 if t != "B" else -20) + (14 if t == "C" else 0), p[1] + (-55 if t == "A" else 8)), t, font=lm, fill=BLACK)
    y = oy + 170
    y = para(d, M, y, "4. 위 그림에서 함수 y = f(x)의 그래프와 x축, 두 직선 x = 1, x = 3으로 둘러싸인 부분의 넓이를 어림하여 쓰시오.",
             f, W - 2 * M, 1.6)
    return im


def doc_code(r):
    """정보 수행평가: 코드(행 번호·주석 색), 실행 결과, 시간 복잡도 표"""
    im, d = page()
    M = 110
    d.text((M, 100), "정보 수행평가 ③ — 너비 우선 탐색(BFS)", font=F("Pretendard-Bold.ttf", 46), fill=BLACK)
    sans = F("Pretendard-Regular.ttf", 31)
    y = para(d, M, 190, "아래 코드는 그래프에서 시작 정점부터 가까운 정점을 먼저 방문한다. 큐에서 꺼낸 정점의 이웃 가운데 아직 방문하지 않은 "
             "정점만 큐에 넣는다는 점에 주의하여 물음에 답하시오.", sans, W - 2 * M, 1.6)
    code = ["from collections import deque", "", "def bfs(graph, start):", "    visited = {start}        # 방문한 정점",
            "    q = deque([start])", "    order = []", "    while q:", "        v = q.popleft()      # 가장 먼저 넣은 정점",
            "        order.append(v)", "        for w in graph[v]:", "            if w not in visited:", "                visited.add(w)",
            "                q.append(w)", "    return order", "", "G = {1: [2, 3], 2: [4], 3: [4, 5], 4: [6], 5: [6], 6: []}",
            "print(bfs(G, 1))"]
    mono = F("D2Coding-Ver1.4.0-20261003.ttf", 30)
    y += 30
    d.rectangle([M, y, W - M, y + 40 + 48 * len(code)], fill=(246, 247, 249), outline=(170, 170, 170), width=2)
    for k, ln in enumerate(code):
        d.text((M + 20, y + 20 + 48 * k), f"{k + 1:2d}", font=mono, fill=(150, 150, 150))
        if "#" in ln:
            a, b = ln.split("#", 1)
            d.text((M + 95, y + 20 + 48 * k), a, font=mono, fill=(30, 30, 30))
            d.text((M + 95 + d.textlength(a, font=mono), y + 20 + 48 * k), "#" + b, font=mono, fill=(40, 120, 50))
        else:
            d.text((M + 95, y + 20 + 48 * k), ln, font=mono, fill=(30, 30, 30))
    y += 90 + 48 * len(code)
    d.text((M, y), "실행 결과", font=F("Pretendard-Bold.ttf", 32), fill=BLACK)
    d.rectangle([M + 190, y - 6, M + 700, y + 46], outline=(120, 120, 120), width=2)
    d.text((M + 210, y), "[1, 2, 3, 4, 5, 6]", font=mono, fill=BLACK)
    y += 100
    y = table(d, M, y, [400, 360, W - 2 * M - 760], 64,
              [["자료 구조", "한 번 꺼내기", "전체 시간"], ["큐(deque)", "O(1)", "O(V + E)"], ["리스트 pop(0)", "O(V)", "O(V² + E)"]],
              F("Pretendard-Regular.ttf", 30), F("Pretendard-Bold.ttf", 30), (230, 236, 245))
    y += 50
    para(d, M, y, "(1) 큐 대신 스택을 쓰면 방문 순서가 어떻게 바뀌는지 쓰시오.  (2) 7번 줄의 반복이 끝나는 조건을 설명하시오.", sans, W - 2 * M)
    return im


def doc_note(r):
    """손글씨 공책: 줄 공책, 형광펜, 두 공 충돌 그림(붙은 원), 화살표, 별표"""
    im, d = page((252, 252, 246))
    for yy in range(220, H - 100, 76):
        d.line([80, yy, W - 80, yy], fill=(170, 200, 230), width=2)
    d.line([200, 100, 200, H - 80], fill=(230, 150, 150), width=2)
    hand = F("NanumPenScript-Regular.ttf", 64)
    hand2 = F("Gaegu-Regular.ttf", 50)
    d.text((240, 140), "12/3 (수)  물리 — 운동량과 충격량", font=hand, fill=(20, 20, 120))
    rows = [("운동량 p = 질량 × 속도 (단위 kg·m/s)", BLACK), ("충격량 = 힘 × 시간 = 운동량의 변화량", BLACK),
            ("외력이 없으면 충돌 전후 운동량의 합이 같다", (180, 30, 30)), ("탄성 충돌: 운동 에너지도 보존된다", BLACK),
            ("비탄성 충돌: 일부가 열·소리로 바뀐다", BLACK), ("에어백 → 충돌 시간을 늘려 힘을 줄인다", BLACK)]
    for k, (t, col) in enumerate(rows):
        yy = 220 + 76 * (k + 1) - 58
        if k == 2:
            d.rectangle([232, yy + 14, 240 + int(d.textlength(t, font=hand2)) + 10, yy + 58], fill=(255, 240, 120))
        d.text((240, yy), t, font=hand2, fill=col)
    # 그림: 붙어 있는 두 공 + 속도 화살표 + 손글씨 이름
    cy = 1050
    d.ellipse([360, cy - 110, 580, cy + 110], outline=(30, 30, 150), width=6)
    d.ellipse([580, cy - 90, 760, cy + 90], outline=(30, 30, 150), width=6)
    d.text((440, cy - 30), "m₁", font=hand2, fill=(30, 30, 150))
    d.text((640, cy - 30), "m₂", font=hand2, fill=(30, 30, 150))
    d.line([360, cy + 170, 600, cy + 170], fill=BLACK, width=5)
    d.polygon([(600, cy + 150), (640, cy + 170), (600, cy + 190)], fill=BLACK)
    d.text((380, cy + 190), "v₁ = 3 m/s", font=hand2, fill=BLACK)
    d.text((900, cy - 70), "충돌 후 한 덩어리로", font=hand2, fill=BLACK)
    d.text((900, cy), "→ (m₁+m₂)v′ = m₁v₁", font=hand2, fill=BLACK)
    d.polygon([(1300, 1500), (1323, 1555), (1382, 1555), (1335, 1590), (1352, 1648), (1300, 1614), (1248, 1648),
               (1265, 1590), (1218, 1555), (1277, 1555)], outline=(200, 30, 30), width=4)
    d.text((1060, 1550), "시험 범위!", font=hand, fill=(200, 30, 30))
    return im


def doc_timetable(r):
    """시간표: 머리 줄·열 색칠, 점심시간은 한 줄 전체 병합, 7교시 동아리 병합"""
    im, d = page()
    M = 100
    d.text((M, 100), "2026학년도 2학기 시간표  1학년 3반", font=F("NanumSquareNeo-eHv.ttf", 50), fill=BLACK)
    days = ["", "월", "화", "수", "목", "금"]
    plan = [["국어", "수학", "영어", "통합과학", "한국사"], ["수학", "영어", "국어", "정보", "통합사회"],
            ["통합과학", "체육", "수학", "영어", "국어"], ["통합사회", "국어", "음악", "수학", "통합과학"],
            None, ["영어", "통합과학", "미술", "체육", "수학"], ["한국사", "정보", "통합사회", "국어", "영어"], ["창체", "동아리", None, None, "자율"]]
    rows = [days]
    labels = ["1교시", "2교시", "3교시", "4교시", "점심", "5교시", "6교시", "7교시"]
    merge = {}
    for i, p in enumerate(plan, 1):
        if p is None:
            rows.append([labels[i - 1], "점심시간 (12:20 ~ 13:20)", None, None, None, None])
            merge[(i, 1)] = (5, 1)
        else:
            rows.append([labels[i - 1]] + p)
    merge[(8, 2)] = (3, 1)
    cw = (W - 2 * M) // 6
    table(d, M, 230, [cw] * 6, 150, rows, F("NanumGothic-Regular.ttf", 36), F("NanumGothic-Bold.ttf", 40), (215, 228, 245), merge=merge)
    d.text((M, 230 + 9 * 150 + 40), "※ 수요일 7교시는 진로 상담 주간에 상담으로 바뀝니다.", font=F("NanumGothic-Regular.ttf", 30), fill=(90, 90, 90))
    return im


def doc_news(r):
    """학교 소식지 3단: 제호, 굵은 표제, 기사 세 편(서로 다른 내용), 사진 칸, 단 사이 선"""
    im, d = page((250, 248, 240))
    M = 90
    d.text((M, 70), "한빛 과학 소식", font=F("BlackHanSans-Regular.ttf", 100), fill=BLACK)
    d.text((W - M - 420, 120), "제18호 · 2026년 12월 3일", font=F("NanumMyeongjo-Regular.ttf", 30), fill=BLACK)
    d.line([M, 220, W - M, 220], fill=BLACK, width=6)
    d.line([M, 232, W - M, 232], fill=BLACK, width=2)
    d.text((M, 260), "천문 동아리, 옥상에서 목성의 위성 네 개 관측", font=F("NotoSansKR-Bold.ttf", 54), fill=BLACK)
    colw = (W - 2 * M - 80) // 3
    f = F("NanumMyeongjo-Regular.ttf", 28)
    heads = ["목성 관측 성공", "급식 잔반 줄이기", "도서관 새 책 안내"]
    arts = [["지난달 27일 밤, 천문 동아리 학생 12명이 학교 옥상에서 굴절 망원경으로 목성을 관측했다. 구름이 걷힌 뒤 목성 둘레에 "
             "나란히 놓인 밝은 점 네 개가 보였는데, 이는 갈릴레이가 처음 발견한 이오, 유로파, 가니메데, 칼리스토였다.",
             "동아리 부장 김하늘 학생은 \"한 시간 간격으로 다시 보니 위성의 자리가 조금씩 바뀌어 있어 신기했다\"며 다음에는 토성의 "
             "고리를 사진으로 남기겠다고 말했다."],
            ["학생회가 지난 한 달 동안 '빈 그릇 운동'을 벌인 결과 하루 평균 잔반이 42 kg에서 29 kg으로 줄었다. 학생회는 "
             "먹을 만큼만 받기, 싫어하는 반찬 미리 말하기 같은 약속을 정하고 반별 잔반량을 게시판에 붙였다.",
             "영양 교사 박서연 선생님은 \"잔반이 줄면 그만큼 처리 비용과 온실가스도 줄어든다\"며 겨울 방학 전까지 운동을 이어 "
             "가겠다고 밝혔다."],
            ["도서관에 과학 교양서 35권이 새로 들어왔다. 우주 탐사의 역사를 다룬 책부터 인공지능의 원리를 쉽게 풀어 쓴 책, "
             "기후 위기를 데이터로 살펴보는 책까지 고루 갖추었다.",
             "새 책은 이번 주 금요일부터 빌릴 수 있으며, 한 사람이 한 번에 세 권까지 2주 동안 빌릴 수 있다. 읽은 뒤 짧은 서평을 "
             "남기면 학기 말에 추첨으로 문화 상품권을 준다."]]
    for c in range(3):
        x, y = M + c * (colw + 40), 380
        d.text((x, y), heads[c], font=F("NotoSansKR-Bold.ttf", 36), fill=(150, 30, 30))
        y += 70
        if c == 0:   # 사진 칸: 밤하늘 그러데이션 + 목성과 위성
            g = np.linspace(20, 70, 360).astype(np.uint8)
            ph = np.dstack([np.tile(g[:, None], (1, colw)) + 20, np.tile(g[:, None], (1, colw)), np.tile(g[:, None], (1, colw)) // 2])
            im.paste(Image.fromarray(ph.astype(np.uint8)), (x, y))
            jx, jy = x + colw // 2, y + 180
            d.ellipse([jx - 45, jy - 45, jx + 45, jy + 45], fill=(235, 200, 150))
            for k, dx in enumerate([-150, -95, 90, 160]):
                d.ellipse([jx + dx - 6, jy - 6 + (k % 2) * 4, jx + dx + 6, jy + 6 + (k % 2) * 4], fill=(250, 250, 240))
            d.text((x, y + 370), "▲ 망원경에 휴대 전화를 대고 찍은 목성", font=F("NotoSansKR-Regular.ttf", 23), fill=(70, 70, 70))
            y += 430
        for t in arts[c]:
            y = para(d, x, y, t, f, colw, 1.62, indent=28) + 20
        if c < 2:
            d.line([x + colw + 20, 380, x + colw + 20, H - 140], fill=(130, 130, 130), width=1)
    return im


def doc_lab(r):
    """실험 보고서: 제목 표, 목적·과정, 결과 표, 막대그래프, 결론"""
    im, d = page()
    M = 120
    bold, sans = "SUIT-Bold.ttf" if os.path.exists(os.path.join(FONTS, "SUIT-Bold.ttf")) else "NanumGothic-Bold.ttf", "SUIT-Regular.ttf"
    d.text((M, 100), "실험 보고서 — 온도에 따른 설탕의 용해 속도", font=F(bold, 46), fill=BLACK)
    y = table(d, M, 190, [220, 480, 220, W - 2 * M - 920], 64,
              [["실험 날짜", "2026년 11월 26일 (목)", "모둠", "3모둠 (4명)"]], F(sans, 30), F(sans, 30))
    f = F(sans, 31)
    y += 50
    d.text((M, y), "1. 목적", font=F(bold, 34), fill=BLACK)
    y = para(d, M + 30, y + 55, "물의 온도가 높을수록 설탕이 더 빨리 녹는지 확인하고, 그 까닭을 입자의 운동으로 설명한다.", f, W - 2 * M - 30) + 25
    d.text((M, y), "2. 과정", font=F(bold, 34), fill=BLACK)
    y += 55
    for k, t in enumerate(["비커 네 개에 물을 100 mL씩 담고, 온도를 각각 20 °C, 40 °C, 60 °C, 80 °C로 맞춘다.",
                           "각설탕 한 개(4 g)를 넣고 유리 막대로 같은 빠르기로 저으며 다 녹을 때까지의 시간을 잰다.",
                           "온도마다 세 번씩 되풀이하여 평균을 낸다."]):
        y = para(d, M + 30, y, f"({k + 1}) {t}", f, W - 2 * M - 30, 1.55) + 10
    y += 20
    d.text((M, y), "3. 결과", font=F(bold, 34), fill=BLACK)
    y = table(d, M + 30, y + 60, [260, 230, 230, 230, 230], 62,
              [["물의 온도", "1회(초)", "2회(초)", "3회(초)", "평균(초)"], ["20 °C", "182", "176", "185", "181"],
               ["40 °C", "121", "118", "126", "122"], ["60 °C", "74", "79", "75", "76"], ["80 °C", "45", "41", "44", "43"]],
              F(sans, 30), F(bold, 30), (240, 240, 240)) + 50
    # 막대그래프
    bx, by = M + 160, y + 380
    d.line([bx, by, bx + 900, by], fill=BLACK, width=3)
    d.line([bx, by, bx, by - 380], fill=BLACK, width=3)
    for k, v in enumerate([181, 122, 76, 43]):
        x0 = bx + 60 + k * 210
        d.rectangle([x0, by - v * 1.9, x0 + 120, by], fill=[(90, 140, 220), (110, 170, 120), (240, 170, 60), (220, 80, 80)][k], outline=BLACK, width=2)
        d.text((x0 + 22, by + 12), ["20 °C", "40 °C", "60 °C", "80 °C"][k], font=F(sans, 27), fill=BLACK)
        d.text((x0 + 30, by - v * 1.9 - 40), str(v), font=F(sans, 27), fill=BLACK)
    d.text((bx - 110, by - 400), "시간(초)", font=F(sans, 27), fill=BLACK)
    y = by + 80
    d.text((M, y), "4. 결론", font=F(bold, 34), fill=BLACK)
    para(d, M + 30, y + 55, "물의 온도가 높을수록 설탕이 녹는 데 걸린 시간이 짧았다. 온도가 높으면 물 입자의 운동이 활발해져 설탕 입자 사이로 "
         "더 빨리 파고들기 때문이다.", f, W - 2 * M - 30)
    return im


def doc_book(r):
    """펼친 책 두 쪽(서로 다른 내용, 가운데 제본 그늘) — 두 쪽 나누기 시험"""
    pw, ph = 1150, 1630
    S = (2 * pw, ph)
    im, d = page((250, 247, 238), S)
    f = F("MaruBuri-Regular.ttf", 29)
    pages = [("제3장 달의 운동", ["달은 약 27.3일에 한 번 지구 둘레를 공전하며, 같은 시간 동안 한 번 자전한다. 공전 주기와 자전 주기가 같기 "
                                 "때문에 지구에서는 언제나 달의 같은 면만 보인다.",
                                 "달이 태양 빛을 반사하는 부분 가운데 지구에서 보이는 모양은 날마다 달라진다. 이를 달의 위상 변화라고 하며, "
                                 "삭에서 상현, 망, 하현을 거쳐 다시 삭으로 돌아오는 데 약 29.5일이 걸린다.",
                                 "공전 주기보다 위상 변화의 주기가 긴 까닭은, 달이 공전하는 동안 지구도 태양 둘레를 공전하여 태양과 "
                                 "지구와 달이 다시 같은 배열이 되려면 조금 더 돌아야 하기 때문이다."]),
             ("3. 일식과 월식", ["태양, 달, 지구가 한 줄로 놓일 때 달이 태양을 가리면 일식이, 지구의 그림자가 달을 가리면 월식이 일어난다.",
                                "일식은 달의 그림자가 닿는 좁은 지역에서만 볼 수 있지만, 월식은 달이 떠 있는 밤이라면 지구의 절반 어디에서나 "
                                "볼 수 있다. 그래서 한 지역에서는 일식보다 월식을 더 자주 보게 된다.",
                                "달의 공전 궤도면은 지구의 공전 궤도면과 약 5° 기울어져 있어서, 삭이나 망이 될 때마다 일식이나 월식이 "
                                "일어나는 것은 아니다."])]
    for side, (title, ps) in enumerate(pages):
        x0 = side * pw + (110 if side == 0 else 90)
        d.text((x0, 90), title, font=F("MaruBuri-Bold.ttf", 44), fill=BLACK)
        y = 190
        for t in ps:
            y = para(d, x0, y, t, f, pw - 210, 1.7, indent=29) + 26
        if side == 1:   # 일식 그림: 태양·달·지구가 한 줄(달과 그림자 원뿔이 붙어 있다)
            gy = y + 120
            d.ellipse([x0 + 10, gy - 90, x0 + 190, gy + 90], fill=(250, 200, 70))
            d.ellipse([x0 + 520, gy - 28, x0 + 576, gy + 28], fill=(150, 150, 150), outline=BLACK, width=3)
            d.polygon([(x0 + 576, gy - 20), (x0 + 820, gy - 6), (x0 + 820, gy + 6), (x0 + 576, gy + 20)], fill=(90, 90, 90))
            d.ellipse([x0 + 800, gy - 80, x0 + 960, gy + 80], fill=(100, 160, 220), outline=BLACK, width=3)
            for t, xx in (("태양", x0 + 70), ("달", x0 + 530), ("지구", x0 + 850)):
                d.text((xx, gy + 100), t, font=F("NotoSansKR-Regular.ttf", 26), fill=BLACK)
        d.text((side * pw + pw // 2 - 20, ph - 90), str(64 + side), font=F("MaruBuri-Regular.ttf", 28), fill=(60, 60, 60))
    return im


# 문서와 그 문서를 찍는 3차원 상황(곡면) — 장마다 다르게
DOCS = [(doc_exam, "arch"), (doc_textbook, "bookpage"), (doc_english, "wave"), (doc_math, "corner"), (doc_code, "tilt"),
        (doc_note, "arch"), (doc_timetable, "fold"), (doc_news, "fold"), (doc_lab, "curl"), (doc_book, "spread")]


# ───────────── 3차원 종이 → 사진 ─────────────
def surface(kind, w, h, r):
    """종이 위 점(u, v: 0..1)의 높이 z(종이 짧은 변 길이 단위)를 돌려주는 함수"""
    if kind == "arch":       # 가운데가 들뜬 종이(세로로 아치)
        a = r.uniform(0.035, 0.06)
        return lambda u, v: a * np.sin(np.pi * u) * (0.85 + 0.15 * np.sin(np.pi * v))
    if kind == "bookpage":   # 책의 한 쪽: 왼쪽 제본으로 갈수록 휘어 들어간다
        a = r.uniform(0.08, 0.12)
        return lambda u, v: a * (1 - np.exp(-u / 0.16)) - 0.012 * u
    if kind == "wave":       # 물결(두 번 휜 종이)
        a = r.uniform(0.012, 0.02)
        return lambda u, v: a * np.sin(2 * np.pi * (u * 1.3 + 0.2)) + 0.01 * v
    if kind == "corner":     # 오른쪽 아래 모서리가 들렸다
        a = r.uniform(0.10, 0.16)
        return lambda u, v: a * np.clip((u + v - 1.25) / 0.75, 0, None) ** 2
    if kind == "fold":       # 가운데 가로로 접혔다 편 자국(능선)
        a = r.uniform(0.02, 0.035)
        return lambda u, v: a * np.maximum(0, 1 - np.abs(v - 0.5) / 0.5) ** 1.5 + 0.004 * np.sin(6 * u)
    if kind == "curl":       # 아래쪽이 말려 올라간다
        a = r.uniform(0.09, 0.14)
        return lambda u, v: a * np.clip((v - 0.62) / 0.38, 0, None) ** 2.2
    if kind == "spread":     # 펼친 책: 가운데 제본 골짜기, 양쪽이 부풀었다
        a = r.uniform(0.05, 0.08)
        return lambda u, v: a * (1 - np.exp(-np.abs(u - 0.5) / 0.07)) * (1 - 0.6 * np.abs(u - 0.5))
    return lambda u, v: 0 * u + 0.0 * v   # tilt: 평평(카메라만 많이 기운다)


def rot(ax, ay, az):
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def desk_bg(r, w, h):
    base = np.array(r.choice([(120, 150, 185), (95, 110, 130), (150, 160, 170), (70, 90, 120), (175, 195, 210), (200, 205, 200)]), np.float32)
    n = cv2.GaussianBlur(np.random.default_rng(r.randint(0, 9999)).normal(0, 1, (h // 8, w // 8)).astype(np.float32), (0, 0), 3)
    img = base[None, None, :] + cv2.resize(n, (w, h))[..., None] * 12
    if r.random() < 0.5:   # 나뭇결
        img += (np.sin(np.linspace(0, r.uniform(20, 60), h))[:, None] * 7)[..., None]
    return np.clip(img, 0, 255)


def photo(r, im, kind):
    pg = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR).astype(np.float32)
    h, w = pg.shape[:2]
    short = float(min(w, h))
    z = surface(kind, w, h, r)
    # 종이 위 그물(격자점) → 3차원 점
    gw, gh = (64, 46) if w > h else (46, 64)
    us, vs = np.meshgrid(np.linspace(0, 1, gw + 1), np.linspace(0, 1, gh + 1))
    Z = z(us, vs) * short
    P = np.stack([(us - 0.5) * w, (vs - 0.5) * h, -Z], -1)   # 카메라 쪽(위)이 -z
    # 기울어진 카메라: 종이를 돌리고 앞에 둔다
    tilt = 0.35 if kind == "tilt" else 0.18
    R = rot(r.uniform(-tilt, tilt), r.uniform(-tilt, tilt) * 0.8, r.uniform(-0.06, 0.06))
    Pc = P @ R.T
    landscape = w > h
    CW, CH = (3000, 2250) if landscape else (2250, 3000)
    fill = r.uniform(0.66, 0.8)
    fpx = 0.9 * max(CW, CH)                               # 초점거리(px)
    dist = fpx * max(w / (fill * CW), h / (fill * CH))     # 종이까지 거리(종이 px 단위)
    Pc[..., 2] += dist
    cx, cy = CW / 2 + r.uniform(-0.04, 0.04) * CW, CH / 2 + r.uniform(-0.04, 0.04) * CH
    X = fpx * Pc[..., 0] / Pc[..., 2] + cx
    Y = fpx * Pc[..., 1] / Pc[..., 2] + cy
    # 명암: 곡면의 법선과 빛(왼쪽 위 앞) — 들뜬 곳·휘어 들어간 곳이 밝고 어둡게
    dzu = np.gradient(Z, axis=1) / (w / gw)
    dzv = np.gradient(Z, axis=0) / (h / gh)
    nrm = np.stack([dzu, dzv, -np.ones_like(Z)], -1)   # 위(-z)를 보는 법선
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    nrm = nrm @ R.T
    L = np.array([r.uniform(-0.5, -0.1), r.uniform(-0.6, -0.2), -1.0])
    L /= np.linalg.norm(L)
    shade = 0.55 + 0.5 * np.clip((nrm * L).sum(-1), 0, 1)
    shade = cv2.resize(shade.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    if kind in ("bookpage", "spread"):   # 제본 쪽 그늘
        uu = np.linspace(0, 1, w)[None, :]
        g = np.exp(-uu / 0.05) if kind == "bookpage" else np.exp(-np.abs(uu - 0.5) / 0.025)
        shade = shade * (1 - 0.35 * g)
    pg = pg * shade[..., None]
    # 삼각형 그물마다 아핀 변환으로 찍는다
    out = desk_bg(r, CW, CH)
    mask = np.zeros((CH, CW), np.float32)
    canvas = np.zeros((CH, CW, 3), np.float32)
    S = np.stack([us * (w - 1), vs * (h - 1)], -1)
    D = np.stack([X, Y], -1)
    for i in range(gh):
        for j in range(gw):
            for tri in (((i, j), (i, j + 1), (i + 1, j)), ((i + 1, j + 1), (i + 1, j), (i, j + 1))):
                s = np.float32([S[a, b] for a, b in tri])
                dd = np.float32([D[a, b] for a, b in tri])
                x0, y0 = np.floor(dd.min(0)).astype(int)
                x1, y1 = np.ceil(dd.max(0)).astype(int) + 1
                x0, y0, x1, y1 = max(0, x0), max(0, y0), min(CW, x1), min(CH, y1)
                if x1 <= x0 or y1 <= y0:
                    continue
                sx0, sy0 = np.floor(s.min(0)).astype(int) - 2
                sx1, sy1 = np.ceil(s.max(0)).astype(int) + 3
                sx0, sy0, sx1, sy1 = max(0, sx0), max(0, sy0), min(w, sx1), min(h, sy1)
                A = cv2.getAffineTransform((s - [sx0, sy0]).astype(np.float32), (dd - [x0, y0]).astype(np.float32))
                patch = cv2.warpAffine(pg[sy0:sy1, sx0:sx1], A, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
                m = np.zeros((y1 - y0, x1 - x0), np.uint8)
                cv2.fillConvexPoly(m, np.round((dd - [x0, y0]) * 4).astype(np.int32), 1, lineType=cv2.LINE_8, shift=2)
                sel = (m > 0) & (mask[y0:y1, x0:x1] == 0)
                canvas[y0:y1, x0:x1][sel] = patch[sel]
                mask[y0:y1, x0:x1][sel] = 1
    # 종이 그림자(책상 위)
    sh = cv2.GaussianBlur(cv2.warpAffine(mask, np.float32([[1, 0, 22], [0, 1, 28]]), (CW, CH)), (0, 0), 28)
    out *= (1 - 0.35 * sh)[..., None]
    mk = cv2.GaussianBlur(mask, (0, 0), 0.7)[..., None]
    out = out * (1 - mk) + canvas * mk
    gx = np.linspace(r.uniform(0.8, 0.95), r.uniform(0.98, 1.05), CW)[None, :]
    gy = np.linspace(r.uniform(0.86, 1.0), r.uniform(0.95, 1.04), CH)[:, None]
    out *= (gx * gy)[..., None]
    out = cv2.GaussianBlur(out, (0, 0), r.uniform(0.6, 1.0))
    out += np.random.default_rng(r.randint(0, 9999)).normal(0, r.uniform(2, 4), out.shape)
    return out.clip(0, 255).astype(np.uint8)


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in os.listdir(OUT):
        os.remove(os.path.join(OUT, f))
    r = random.Random(2026)
    tot = 0
    for i, (fn, kind) in enumerate(DOCS):
        im = fn(r)
        ph = photo(r, im, kind)
        name = f"{i + 2:02d}_{fn.__name__[4:]}_{kind}.jpg"
        p = os.path.join(OUT, name)
        cv2.imwrite(p, ph, [cv2.IMWRITE_JPEG_QUALITY, 84])
        tot += os.path.getsize(p)
        print(name, ph.shape[1], ph.shape[0], os.path.getsize(p) // 1024, "KB", flush=True)
    print("합계", round(tot / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
