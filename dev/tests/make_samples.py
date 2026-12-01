#!/usr/bin/env python3
"""앱의 '예시'에 넣을 가짜 시험 사진을 만든다(사용자 문서는 쓰지 않는다 — 시험도 이것으로 한다).
문서 종류(시험지·영어 지문·수학·코드·손글씨·시간표·신문·도형·영수증·메모지·펼친 책 두 쪽)를 앱에 넣은 글꼴로 그린 뒤,
찍는 상황(책상 위·흰 바탕·휜 종이·멀리서)을 흉내 내 사진으로 만든다. 사진이 아닌 것(슬라이드·화면 캡처)은 넣지 않는다.
사용: python dev/tests/make_samples.py [출력 폴더=app/src/main/assets/samples] [장수=24]"""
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
N = int(sys.argv[2]) if len(sys.argv) > 2 else 24
W, H = 1654, 2339   # A4 200dpi
_fc = {}


def F(name, size):
    k = (name, size)
    if k not in _fc:
        _fc[k] = ImageFont.truetype(os.path.join(FONTS, name), size)
    return _fc[k]


KO_SANS = ["NotoSansKR-Regular.ttf", "NanumGothic-Regular.ttf", "Pretendard-Regular.ttf", "NanumBarunGothic.ttf",
           "SUIT-Regular.ttf", "SpoqaHanSansNeo-Regular.ttf", "GothicA1-Regular.ttf", "IBMPlexSansKR-Regular.ttf",
           "Paperlogy-4Regular.ttf", "WantedSans-Regular.ttf"]
KO_BOLD = ["NotoSansKR-Bold.ttf", "NanumGothic-Bold.ttf", "Pretendard-Bold.ttf", "NanumBarunGothicBold.ttf",
           "Paperlogy-7Bold.ttf", "NanumSquareNeo-dEb.ttf", "BlackHanSans-Regular.ttf", "SUIT-Bold.ttf"]
KO_SERIF = ["NotoSerifKR-Regular.ttf", "NanumMyeongjo-Regular.ttf", "MaruBuri-Regular.ttf", "GowunBatang-Regular.ttf",
            "Hahmlet-Regular.ttf"]
KO_HAND = ["NanumPenScript-Regular.ttf", "Gaegu-Regular.ttf", "NanumBarunpenR.ttf", "GamjaFlower-Regular.ttf",
           "HiMelody-Regular.ttf", "PoorStory-Regular.ttf"]
EN_SERIF = ["Lora-Regular.ttf", "EBGaramond-Regular.ttf", "Merriweather-Regular.ttf", "lmroman10-regular.otf",
            "SourceSerif4-Regular.ttf", "LibreBaskerville-Regular.ttf", "Tinos-Regular.ttf"]
EN_SANS = ["Roboto-Regular.ttf", "OpenSans-Regular.ttf", "Inter-Regular.ttf", "Lato-Regular.ttf", "Poppins-Regular.ttf",
           "SourceSans3-Regular.ttf", "Arimo-Regular.ttf"]
MONO = ["D2Coding-Ver1.4.0-20261003.ttf", "CascadiaCode-Regular.ttf", "JetBrainsMono-Regular.ttf", "Hack-Regular.ttf",
        "FiraMono-Regular.ttf", "SourceCodePro-Regular.ttf", "DejaVuSansMono.ttf", "NanumGothicCoding-Regular.ttf"]

KO_TEXT = ("우리 학교 과학 탐구 동아리는 매주 목요일 방과 후에 모여 실험을 설계하고 결과를 함께 분석합니다. "
           "올해는 태양 흑점의 변화를 관측하고, 그 자료로 자전 주기를 구하는 활동을 계획하고 있습니다. "
           "관측 기록은 공유 문서에 날짜별로 정리하며, 학기 말에는 탐구 보고서를 발표합니다. "
           "실험 도구를 쓸 때에는 안전 수칙을 반드시 지키고, 사용한 기구는 제자리에 정리합니다.")
EN_TEXT = ("Scientists have long wondered why the sky is blue during the day and red at sunset. The answer lies in "
           "the way sunlight scatters off the molecules in our atmosphere. Shorter wavelengths scatter far more than "
           "longer ones, so blue light reaches our eyes from every direction. At sunset the light travels through more "
           "air, and most of the blue is scattered away before it arrives.")
Q_TEXT = ["다음 중 광합성에 대한 설명으로 옳은 것을 고르시오.", "그림은 어떤 물체의 운동을 나타낸 것이다. 이에 대한 설명으로 옳지 않은 것은?",
          "표는 세 원소의 원자 번호와 전자 배치를 나타낸 것이다.", "다음 글을 읽고 물음에 답하시오.",
          "함수 f(x)의 그래프가 다음과 같을 때, 극댓값을 구하시오.", "밑줄 친 부분의 의미로 가장 알맞은 것은?"]
CHOICES = ["엽록체에서 일어난다", "빛에너지를 화학 에너지로 바꾼다", "산소가 발생한다", "포도당이 분해된다", "이산화 탄소를 흡수한다"]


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


def para(d, x, y, text, font, width, gap=1.55, fill=(25, 25, 25)):
    for ln in wrap(d, text, font, width):
        d.text((x, y), ln, font=font, fill=fill)
        y += int(font.size * gap)
    return y


def page(bg=(255, 255, 255), size=(W, H)):
    im = Image.new("RGB", size, bg)
    return im, ImageDraw.Draw(im)


# ───────────── 문서 종류 ─────────────
def doc_exam(r):
    im, d = page()
    M = 110
    serif = r.choice(KO_SERIF)
    d.rectangle([M, 90, W - M, 260], outline=(0, 0, 0), width=4)
    d.text((M + 30, 115), "2026학년도 2학기 기말고사", font=F(r.choice(KO_BOLD), 44), fill=(0, 0, 0))
    d.text((M + 30, 185), "과목: 통합과학   학년: 1학년   제한 시간: 50분", font=F(serif, 30), fill=(0, 0, 0))
    d.text((W - M - 380, 185), "이름: __________", font=F(serif, 30), fill=(0, 0, 0))
    colw = (W - 2 * M - 60) // 2
    d.line([W // 2, 300, W // 2, H - 150], fill=(0, 0, 0), width=2)
    for col in range(2):
        x, y = M + col * (colw + 60), 320
        for qn in range(3):
            q = col * 3 + qn + 1
            d.text((x, y), f"{q}.", font=F(r.choice(KO_BOLD), 32), fill=(0, 0, 0))
            y = para(d, x + 50, y, r.choice(Q_TEXT) + f" [{r.choice([3, 4, 5])}점]", F(serif, 30), colw - 60)
            if qn == 1:   # 표
                tw, th = colw - 60, 60
                for rr in range(3):
                    for cc in range(4):
                        d.rectangle([x + 50 + cc * tw // 4, y + 10 + rr * th, x + 50 + (cc + 1) * tw // 4, y + 10 + (rr + 1) * th],
                                    outline=(0, 0, 0), width=2)
                        d.text((x + 65 + cc * tw // 4, y + 22 + rr * th), ["원소", "A", "B", "C"][cc] if rr == 0 else str(r.randint(1, 20)),
                               font=F(serif, 26), fill=(0, 0, 0))
                y += 3 * th + 30
            if qn == 2:   # 그림(축과 곡선)
                ox, oy = x + 80, y + 260
                d.line([ox, oy, ox + 380, oy], fill=(0, 0, 0), width=3)
                d.line([ox, oy, ox, oy - 240], fill=(0, 0, 0), width=3)
                pts = [(ox + t, oy - 200 * math.sin(math.pi * t / 380) ** 2 - 10) for t in range(0, 380, 6)]
                d.line(pts, fill=(0, 0, 0), width=3)
                d.text((ox + 385, oy - 15), "t", font=F(serif, 26), fill=(0, 0, 0))
                d.text((ox - 30, oy - 270), "v", font=F(serif, 26), fill=(0, 0, 0))
                y += 300
            for k, c in enumerate(r.sample(CHOICES, 5)):
                d.text((x + 50, y), f"{'①②③④⑤'[k]} {c}", font=F(serif, 28), fill=(0, 0, 0))
                y += 44
            y += 40
    d.text((W // 2 - 40, H - 120), "- 1 -", font=F(serif, 26), fill=(0, 0, 0))
    return im


def doc_english(r):
    im, d = page()
    M = 140
    d.text((M, 120), "Reading Passage 7", font=F(r.choice(EN_SANS), 56), fill=(20, 40, 120))
    d.line([M, 205, W - M, 205], fill=(20, 40, 120), width=4)
    f = F(r.choice(EN_SERIF), 34)
    y = 260
    for _ in range(2):
        y = para(d, M, y, EN_TEXT, f, W - 2 * M, 1.6) + 30
    # 밑줄 친 낱말
    d.text((M, y), "Underlined: scatter, wavelength, atmosphere", font=f, fill=(0, 0, 0))
    d.line([M + 180, y + 42, M + 300, y + 42], fill=(0, 0, 0), width=2)
    y += 110
    d.text((M, y), "Vocabulary", font=F(r.choice(KO_BOLD), 38), fill=(0, 0, 0))
    y += 70
    words = [("scatter", "흩뿌리다, 산란시키다"), ("wavelength", "파장"), ("atmosphere", "대기"), ("molecule", "분자"), ("arrive", "도착하다")]
    for k, (a, b) in enumerate(words):
        d.rectangle([M, y, W - M, y + 64], outline=(120, 120, 120), width=2, fill=(240, 244, 255) if k % 2 == 0 else None)
        d.text((M + 20, y + 12), a, font=F(r.choice(EN_SANS), 32), fill=(0, 0, 0))
        d.text((M + 420, y + 12), b, font=F(r.choice(KO_SANS), 30), fill=(0, 0, 0))
        y += 64
    y += 60
    y = para(d, M, y, "Q. 글의 주제로 가장 알맞은 것을 고르시오. " + KO_TEXT[:60], F(r.choice(KO_SANS), 32), W - 2 * M)
    return im


def doc_math(r):
    im, d = page()
    M = 130
    d.text((M, 120), "수학Ⅱ  미분 단원 평가", font=F(r.choice(KO_BOLD), 50), fill=(0, 0, 0))
    mf = F("STIXTwoMath-Regular.ttf", 42)
    lm = F(r.choice(["lmroman10-italic.otf", "STIXTwoText-Italic.ttf"]), 42)
    y = 240
    probs = ["f(x) = x³ − 3x² + 2 일 때, f′(2)의 값을 구하시오.", "lim(x→1) (x² − 1)/(x − 1) 의 값은?",
             "곡선 y = x² 위의 점 (1, 1)에서의 접선의 방정식을 구하시오.", "∫₀¹ (3x² + 2x) dx 를 계산하시오."]
    for k, p in enumerate(probs):
        d.text((M, y), f"{k + 1}.", font=F(r.choice(KO_BOLD), 38), fill=(0, 0, 0))
        d.text((M + 60, y), p, font=F(r.choice(KO_SERIF), 36), fill=(0, 0, 0))
        y += 110
    d.text((M + 60, y), "f(x) = ax² + bx + c", font=lm, fill=(0, 0, 0))
    d.text((M + 560, y), "Σ  √  π  ≤  ≥  ±  ∞", font=mf, fill=(0, 0, 0))
    y += 120
    # 그래프 + 모눈
    ox, oy, s = M + 300, y + 520, 80
    for g in range(-3, 9):
        d.line([ox + g * s, y + 40, ox + g * s, y + 840], fill=(210, 210, 210), width=1)
    for g in range(-4, 7):
        d.line([ox - 3 * s, oy - g * s, ox + 8 * s, oy - g * s], fill=(210, 210, 210), width=1)
    d.line([ox - 3 * s, oy, ox + 8 * s, oy], fill=(0, 0, 0), width=3)
    d.line([ox, y + 40, ox, y + 840], fill=(0, 0, 0), width=3)
    fx = lambda t: (t - 1) * (t - 3) * (t - 5) / 4
    pts = [(ox + t * s, oy - fx(t) * s) for t in np.linspace(0.3, 5.7, 80)]   # 모눈 안에 들어오는 구간만
    d.line(pts, fill=(200, 30, 30), width=4)
    tx = 3 - 2 / math.sqrt(3)   # 극대점
    d.ellipse([ox + tx * s - 8, oy - fx(tx) * s - 8, ox + tx * s + 8, oy - fx(tx) * s + 8], fill=(0, 0, 0))
    d.text((ox + 8 * s + 10, oy - 20), "x", font=lm, fill=(0, 0, 0))
    d.text((ox + 10, y + 30), "y", font=lm, fill=(0, 0, 0))
    return im


def doc_code(r):
    im, d = page()
    M = 120
    d.text((M, 110), "정보 수행평가 — 너비 우선 탐색(BFS)", font=F(r.choice(KO_BOLD), 46), fill=(0, 0, 0))
    y = para(d, M, 200, "아래 코드는 그래프에서 시작 정점부터 가까운 순서로 방문한다. 주석을 읽고 빈칸을 채우시오.",
             F(r.choice(KO_SANS), 32), W - 2 * M)
    code = ["from collections import deque", "", "def bfs(graph, start):", "    visited = {start}      # 방문한 정점",
            "    q = deque([start])", "    order = []", "    while q:", "        v = q.popleft()", "        order.append(v)",
            "        for w in graph[v]:", "            if w not in visited:", "                visited.add(w)",
            "                q.append(w)", "    return order", "", "print(bfs(G, 1))  # 실행: python bfs.py -o out.txt"]
    mono = F(r.choice(MONO), 31)
    y += 40
    d.rectangle([M, y, W - M, y + 40 + 50 * len(code)], fill=(246, 246, 246), outline=(180, 180, 180), width=2)
    for k, ln in enumerate(code):
        d.text((M + 20, y + 20 + 50 * k), f"{k + 1:2d}", font=mono, fill=(150, 150, 150))
        d.text((M + 100, y + 20 + 50 * k), ln, font=mono, fill=(30, 30, 30) if "#" not in ln else (30, 110, 40))
    y += 100 + 50 * len(code)
    para(d, M, y, "실행 결과: [1, 2, 3, 4, 5, 6]   시간 복잡도: O(V + E)", F(r.choice(MONO), 32), W - 2 * M)
    return im


def doc_slide(r):
    S = (1920, 1080)
    im, d = page((250, 250, 248), S)
    d.rectangle([0, 0, S[0], 150], fill=(30, 50, 110))
    d.text((70, 38), "지구의 운동과 계절 변화", font=F(r.choice(["Paperlogy-7Bold.ttf", "NanumSquareNeo-eHv.ttf", "Pretendard-ExtraBold.ttf"]), 66),
           fill=(255, 255, 255))
    y = 220
    for b in ["지구는 자전축이 23.5° 기울어진 채 공전한다", "태양의 남중 고도가 계절마다 달라진다", "낮의 길이와 기온이 함께 변한다"]:
        d.ellipse([90, y + 18, 110, y + 38], fill=(30, 50, 110))
        d.text((140, y), b, font=F(r.choice(KO_SANS), 44), fill=(20, 20, 20))
        y += 90
    # 막대그래프
    bx, by = 1150, 900
    for k, v in enumerate([28, 45, 70, 52]):
        d.rectangle([bx + k * 160, by - v * 8, bx + k * 160 + 100, by], fill=[(90, 140, 220), (240, 170, 60), (220, 80, 80), (100, 180, 120)][k])
        d.text((bx + k * 160 + 20, by + 15), ["봄", "여름", "가을", "겨울"][k], font=F(r.choice(KO_SANS), 34), fill=(0, 0, 0))
    d.line([bx - 30, by, bx + 640, by], fill=(0, 0, 0), width=3)
    d.ellipse([160, 600, 460, 900], outline=(30, 50, 110), width=6)
    d.ellipse([250, 690, 370, 810], fill=(240, 190, 40))
    d.text((1700, 1010), "3 / 12", font=F(r.choice(EN_SANS), 30), fill=(120, 120, 120))
    return im


def doc_note(r):
    im, d = page((252, 252, 246))
    for y in range(220, H - 100, 72):
        d.line([80, y, W - 80, y], fill=(170, 200, 230), width=2)
    d.line([200, 100, 200, H - 80], fill=(230, 150, 150), width=2)
    hand = F(r.choice(KO_HAND), 56)
    lines = ["물리 정리 — 운동량 보존", "충돌 전후 운동량의 합은 같다", "p = mv,  m₁v₁ + m₂v₂ = m₁v₁′ + m₂v₂′",
             "탄성 충돌: 운동 에너지도 보존!", "비탄성 충돌: 열·소리로 에너지 손실", "→ 시험에 꼭 나옴 ★"]
    for k, ln in enumerate(lines):   # 두 줄마다 한 줄씩, 줄 위에 얹히게
        col = [(20, 20, 120), (20, 20, 20), (20, 20, 20), (180, 30, 30), (20, 20, 20), (180, 30, 30)][k]
        y = 220 + 144 * (k + 1) - 62
        if k == 3:   # 형광펜
            d.rectangle([230, y + 18, 230 + int(d.textlength(ln, font=hand)) + 10, y + 64], fill=(255, 240, 120))
        d.text((240, y), ln, font=hand, fill=col)
    d.ellipse([1150, 1000, 1450, 1300], outline=(30, 30, 150), width=5)
    d.line([1180, 1400, 1450, 1400], fill=(30, 30, 30), width=5)
    d.polygon([(1450, 1380), (1490, 1400), (1450, 1420)], fill=(30, 30, 30))
    return im


def doc_timetable(r):
    im, d = page()
    M = 100
    d.text((M, 110), "2학기 시간표 (1학년 3반)", font=F(r.choice(KO_BOLD), 54), fill=(0, 0, 0))
    days = ["", "월", "화", "수", "목", "금"]
    subj = ["국어", "수학", "영어", "통합과학", "한국사", "체육", "음악", "정보", "미술", "통합사회"]
    cw, ch = (W - 2 * M) // 6, 150
    colors = {s: c for s, c in zip(subj, [(255, 225, 225), (225, 235, 255), (225, 255, 230), (255, 245, 210), (240, 225, 255),
                                          (225, 250, 250), (255, 235, 245), (235, 235, 235), (250, 240, 225), (230, 245, 225)])}
    y0 = 240
    for rr in range(8):
        for cc in range(6):
            x0, yy = M + cc * cw, y0 + rr * ch
            if rr == 0:
                d.rectangle([x0, yy, x0 + cw, yy + ch], fill=(40, 60, 110), outline=(0, 0, 0), width=2)
                d.text((x0 + cw // 2 - 20, yy + 50), days[cc], font=F(r.choice(KO_BOLD), 44), fill=(255, 255, 255))
            elif cc == 0:
                d.rectangle([x0, yy, x0 + cw, yy + ch], fill=(235, 235, 235), outline=(0, 0, 0), width=2)
                d.text((x0 + 40, yy + 50), f"{rr}교시", font=F(r.choice(KO_SANS), 36), fill=(0, 0, 0))
            else:
                s = r.choice(subj)
                d.rectangle([x0, yy, x0 + cw, yy + ch], fill=colors[s], outline=(0, 0, 0), width=2)
                d.text((x0 + 20, yy + 50), s, font=F(r.choice(KO_SANS), 36), fill=(0, 0, 0))
    return im


def doc_news(r):
    im, d = page((250, 248, 240))
    M = 90
    d.text((M, 80), "과학고 신문", font=F(r.choice(["NanumSquareNeo-eHv.ttf", "BlackHanSans-Regular.ttf", "Paperlogy-9Black.ttf"]), 96), fill=(0, 0, 0))
    d.line([M, 220, W - M, 220], fill=(0, 0, 0), width=6)
    d.line([M, 232, W - M, 232], fill=(0, 0, 0), width=2)
    d.text((M, 260), "천문 동아리, 학교 옥상에서 목성 위성 관측 성공", font=F(r.choice(KO_BOLD), 56), fill=(0, 0, 0))
    colw = (W - 2 * M - 80) // 3
    f = F(r.choice(KO_SERIF), 28)
    for c in range(3):
        x = M + c * (colw + 40)
        y = 400
        if c == 1:   # 사진 자리(그러데이션 + 동그라미)
            g = np.linspace(40, 200, colw).astype(np.uint8)
            ph = Image.fromarray(np.dstack([np.tile(g, (420, 1)), np.tile(g[::-1], (420, 1)), np.full((420, colw), 120, np.uint8)]))
            im.paste(ph, (x, y))
            d.ellipse([x + colw // 2 - 60, y + 150, x + colw // 2 + 60, y + 270], fill=(250, 220, 150))
            d.text((x, y + 430), "▲ 관측에 쓴 망원경 영상", font=F(r.choice(KO_SANS), 24), fill=(60, 60, 60))
            y += 500
        for _ in range(3):
            y = para(d, x, y, KO_TEXT, f, colw, 1.6) + 20
        if c < 2:
            d.line([x + colw + 20, 400, x + colw + 20, H - 120], fill=(120, 120, 120), width=1)
    return im


def doc_shapes(r):
    im, d = page()
    M = 120
    d.text((M, 110), "도형 모음 — 인식 시험", font=F(r.choice(KO_BOLD), 50), fill=(0, 0, 0))
    d.rectangle([M, 260, M + 400, 520], outline=(0, 0, 0), width=6)
    d.rounded_rectangle([M + 480, 260, M + 900, 520], radius=40, fill=(255, 238, 150))
    d.text((M + 520, 360), "둥근 네모 칸", font=F(r.choice(KO_SANS), 40), fill=(0, 0, 0))
    d.ellipse([M + 980, 260, M + 1240, 520], outline=(0, 0, 0), width=6)
    d.ellipse([M, 620, M + 300, 920], fill=(220, 70, 60))
    d.ellipse([M + 380, 650, M + 820, 890], outline=(40, 90, 200), width=6)
    # 고리 있는 행성
    cx, cy = M + 1050, 770
    d.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], fill=(126, 183, 238), outline=(0, 0, 0), width=5)
    d.arc([cx - 230, cy - 50, cx + 230, cy + 50], 340, 200, fill=(0, 0, 0), width=5)
    # 별
    sx, sy, R1, R2 = M + 200, 1250, 150, 60
    star = [(sx + (R1 if k % 2 == 0 else R2) * math.sin(k * math.pi / 5), sy - (R1 if k % 2 == 0 else R2) * math.cos(k * math.pi / 5)) for k in range(10)]
    d.polygon(star, fill=(253, 219, 94), outline=(0, 0, 0))
    # 화살표·점선
    d.line([M + 450, 1250, M + 900, 1250], fill=(0, 0, 0), width=6)
    d.polygon([(M + 900, 1220), (M + 960, 1250), (M + 900, 1280)], fill=(0, 0, 0))
    for x in range(M, W - M, 40):
        d.line([x, 1480, x + 22, 1480], fill=(0, 0, 0), width=4)
    d.polygon([(M + 1050, 1100), (M + 1300, 1400), (M + 800 + 200, 1400)], outline=(0, 120, 0), width=6)
    # 그러데이션 그림
    g = np.zeros((300, 900, 3), np.uint8)
    for k in range(3):
        g[..., k] = (np.linspace(0, 255, 900)[None, :] * (k + 1) / 3 + np.linspace(0, 120, 300)[:, None]).astype(np.uint8) % 256
    im.paste(Image.fromarray(g), (M, 1600))
    d.text((M, 1950), "python scan2svg.py photo.jpg -o result.svg", font=F(r.choice(MONO), 34), fill=(0, 0, 0))
    return im


def doc_receipt(r):
    S = (700, 1800)
    im, d = page((255, 255, 252), S)
    f = F(r.choice(MONO), 30)
    y = 60
    d.text((180, y), "과학고 매점", font=F(r.choice(KO_BOLD), 48), fill=(0, 0, 0))
    y += 110
    for name, p in [("삼각김밥", 1500), ("우유 200ml", 1200), ("초코바", 1000), ("볼펜(검정)", 800), ("포스트잇", 2000)]:
        d.text((50, y), name, font=F(r.choice(KO_SANS), 32), fill=(0, 0, 0))
        d.text((480, y), f"{p:>6,}", font=f, fill=(0, 0, 0))
        y += 60
    d.line([40, y + 10, 660, y + 10], fill=(0, 0, 0), width=2)
    d.text((50, y + 40), "합계", font=F(r.choice(KO_BOLD), 36), fill=(0, 0, 0))
    d.text((460, y + 40), "6,500", font=f, fill=(0, 0, 0))
    d.text((50, y + 140), "2026-12-01 12:41  #0042", font=f, fill=(60, 60, 60))
    return im


def doc_memo(r):
    S = (1300, 1300)
    im, d = page((255, 238, 140), S)
    hand = F(r.choice(KO_HAND), 72)
    y = 140
    for ln in ["할 일 ✔", "- 물리 정상파 보고서", "- 수학 문제집 p.155~", "- 영어 단어 60개", "금요일까지!!"]:
        d.text((110, y), ln, font=hand, fill=(30, 30, 110) if ln[0] != "금" else (200, 30, 30))
        y += 190
    return im


def doc_book(r):
    """펼친 책 두 쪽(가운데 접힌 곳이 어둡다) — 앱이 '두 쪽으로 나눌까요?'를 묻는지 시험."""
    pw, ph = 1150, 1630
    S = (2 * pw, ph)
    im, d = page((250, 247, 238), S)
    f = F(r.choice(KO_SERIF), 30)
    for side in range(2):
        x0 = side * pw + (110 if side == 0 else 90)
        d.text((x0, 90), ["제3장 지구의 운동", "3. 계절의 변화"][side], font=F(r.choice(KO_BOLD), 44), fill=(20, 20, 20))
        y = 190
        for _ in range(4):
            y = para(d, x0, y, KO_TEXT, f, pw - 210, 1.65) + 26
            if y > ph - 260:
                break
        d.text((side * pw + pw // 2 - 20, ph - 90), str(52 + side), font=F(r.choice(KO_SERIF), 28), fill=(60, 60, 60))
    # 접힌 곳 그늘
    a = np.array(im).astype(np.float32)
    xs = np.arange(S[0], dtype=np.float32)
    shade = 1 - 0.45 * np.exp(-((xs - pw) / 38.0) ** 2) - 0.12 * np.exp(-((xs - pw) / 160.0) ** 2)
    a *= shade[None, :, None]
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


# 사진이 아닌 것(슬라이드·화면 캡처·흑백 복사본)은 뺀다 — 앱은 종이를 찍은 사진을 다룬다. 대부분 A4, 몇 장은 다른 비율(영수증·메모지·책)
DOCS = [doc_exam, doc_english, doc_math, doc_code, doc_note, doc_timetable, doc_news, doc_shapes, doc_receipt, doc_memo, doc_book]


# ───────────── 찍는 상황 ─────────────
def desk_bg(r, w, h, white=False):
    if white:
        base = np.array([r.randint(228, 245)] * 3, np.float32)
    else:
        base = np.array(r.choice([(120, 150, 185), (95, 110, 130), (150, 160, 170), (70, 90, 120), (175, 195, 210)]), np.float32)
    n = cv2.GaussianBlur(np.random.default_rng(r.randint(0, 9999)).normal(0, 1, (h // 8, w // 8)).astype(np.float32), (0, 0), 3)
    n = cv2.resize(n, (w, h))
    img = base[None, None, :] + n[..., None] * (6 if white else 14)
    if not white and r.random() < 0.5:   # 나뭇결
        stripes = np.sin(np.linspace(0, r.uniform(20, 60), h))[:, None] * 8
        img += stripes[..., None]
    return np.clip(img, 0, 255)


def photo(r, im, mode):
    pg = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR).astype(np.float32)
    h, w = pg.shape[:2]
    if mode == "screen":
        k = 1600 / max(w, h)
        return cv2.resize(pg, None, fx=k, fy=k, interpolation=cv2.INTER_AREA).clip(0, 255).astype(np.uint8)
    if mode == "scan":    # 흑백 복사본, 살짝 기울어짐
        g = cv2.cvtColor(pg.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)
        g = np.clip((g - 30) * 1.15 + np.random.default_rng(1).normal(0, 4, g.shape), 0, 255)
        M = cv2.getRotationMatrix2D((w / 2, h / 2), r.uniform(-1.8, 1.8), 1.0)
        g = cv2.warpAffine(g, M, (w, h), borderValue=245)
        return cv2.cvtColor(g.astype(np.uint8), cv2.COLOR_GRAY2BGR)
    if mode == "curl":    # 가운데가 들뜬 종이(세로 방향으로 휨)
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
        a = r.uniform(25, 55)
        dy = a * np.sin(np.pi * xs / w)
        pg = cv2.remap(pg, xs, (ys - dy * (1 - ys / h * 0.3)).astype(np.float32), cv2.INTER_LINEAR, borderValue=(255, 255, 255))
    landscape = w > h
    CW, CH = (3000, 2250) if landscape else (2250, 3000)
    fill = 0.38 if mode == "far" else r.uniform(0.62, 0.8)
    s = fill * min(CW / w, CH / h)
    pw, ph = w * s, h * s
    cx, cy = CW / 2 + r.uniform(-0.06, 0.06) * CW, CH / 2 + r.uniform(-0.05, 0.05) * CH
    j = 0.05 * min(pw, ph)
    dst = np.float32([[cx - pw / 2 + r.uniform(-j, j), cy - ph / 2 + r.uniform(-j, j)],
                      [cx + pw / 2 + r.uniform(-j, j), cy - ph / 2 + r.uniform(-j, j)],
                      [cx + pw / 2 + r.uniform(-j, j), cy + ph / 2 + r.uniform(-j, j)],
                      [cx - pw / 2 + r.uniform(-j, j), cy + ph / 2 + r.uniform(-j, j)]])
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    Hm = cv2.getPerspectiveTransform(src, dst)
    bg = desk_bg(r, CW, CH, white=(mode == "white"))
    mask = cv2.warpPerspective(np.ones((h, w), np.float32), Hm, (CW, CH))
    shadow = cv2.GaussianBlur(cv2.warpAffine(mask, np.float32([[1, 0, 18], [0, 1, 24]]), (CW, CH)), (0, 0), 25)
    bg *= (1 - 0.35 * shadow)[..., None]
    warped = cv2.warpPerspective(pg, Hm, (CW, CH))
    out = bg * (1 - mask[..., None]) + warped * mask[..., None]
    # 조명: 한쪽이 어두운 기울기 + 얼룩
    gx = np.linspace(r.uniform(0.78, 0.95), r.uniform(0.98, 1.06), CW)[None, :]
    gy = np.linspace(r.uniform(0.85, 1.0), r.uniform(0.95, 1.05), CH)[:, None]
    out *= (gx * gy)[..., None]
    out = cv2.GaussianBlur(out, (0, 0), r.uniform(0.6, 1.3 if mode == "far" else 1.0))
    out += np.random.default_rng(r.randint(0, 9999)).normal(0, r.uniform(2, 5), out.shape)
    return out.clip(0, 255).astype(np.uint8)


MODES = ["desk", "desk", "white", "curl", "desk", "far"]


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in os.listdir(OUT):
        os.remove(os.path.join(OUT, f))
    r = random.Random(2026)
    tot = 0
    for i in range(N):
        fn = DOCS[i % len(DOCS)]
        mode = MODES[(i + i // len(DOCS)) % len(MODES)]
        if fn is doc_book and mode == "curl":
            mode = "desk"
        im = fn(r)
        ph = photo(r, im, mode)
        name = f"{i + 2:02d}_{fn.__name__[4:]}_{mode}.jpg"
        p = os.path.join(OUT, name)
        cv2.imwrite(p, ph, [cv2.IMWRITE_JPEG_QUALITY, 82])
        tot += os.path.getsize(p)
        print(name, ph.shape[1], ph.shape[0], os.path.getsize(p) // 1024, "KB", flush=True)
    print("합계", round(tot / 1e6, 1), "MB")


if __name__ == "__main__":
    main()
