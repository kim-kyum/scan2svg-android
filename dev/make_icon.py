# 사용: python dev/make_icon.py [미리보기.png]
# Scanote 아이콘: 연한 베이지 바탕에 비스듬히 놓인 종이와 그 위에서 쓰는 만년필.
# 1960년대 인쇄물처럼 거의 한 가지 색(베이지·세피아) + 모든 도형에 진한 갈색 테두리.
# 같은 도형으로 벡터 XML(전경·단색·옛 기기용)과 미리보기 PNG를 만든다.
import math, os, sys
import numpy as np, cv2

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "src", "main", "res")
OUT = sys.argv[1] if len(sys.argv) > 1 else "icon_preview.png"

# ---- 색(Ui.kt의 색과 맞춤) ----
BG = "#E9DFCB"        # 바탕: 연한 베이지
RING = "#C2B293"      # 바탕의 두 겹 원
INK = "#3B3024"       # 테두리·글씨: 진한 세피아
PAPER = "#F7F1E3"     # 종이: 상아색
PAPER_BACK = "#E2D5BC"  # 접힌 귀퉁이 뒷면
SHADOW = "#D2C4A8"    # 그림자
RULE = "#BBA987"      # 여백선
SCRIPT = "#5A4B3C"    # 손글씨 줄
BODY = "#3A2F27"      # 펜 몸통(진한 갈색 에보나이트)
BODY_HI = "#6B5B4C"   # 몸통 광택 줄
BRASS = "#CDB98F"     # 금속(바랜 황동)
BRASS_HI = "#E6D8B6"
OUTLINE_W = 1.1

shapes = []  # (fill, stroke, stroke_w, pts, closed, in_mono)
def add(pts, fill=None, stroke=INK, sw=OUTLINE_W, closed=True, mono=True):
    # mono: True = 단색 아이콘에 그대로, "line" = 단색에서는 테두리만, False = 단색에서 뺌
    shapes.append((fill, stroke, sw, [tuple(map(float, p)) for p in pts], closed, mono))

def circle_pts(c, r, n=72):
    return [(c[0] + r * math.cos(2 * math.pi * k / n), c[1] + r * math.sin(2 * math.pi * k / n)) for k in range(n)]

# ---- 바탕의 두 겹 원(오래된 상표 느낌) ----
add(circle_pts((54, 54), 35.2), None, RING, 0.9, mono=False)
add(circle_pts((54, 54), 33.4), None, RING, 0.45, mono=False)

# ---- 종이: A 왼쪽 아래, u 가로, v 세로 ----
A = np.array([29.0, 76.5]); u = np.array([36.0, -7.0]); v = np.array([10.0, -26.0])
def P(s, t): return A + s * u + t * v
FS, FT = 0.15, 0.17   # 오른쪽 위 귀퉁이 접힘 크기(종이 비율)
paper = [P(0, 0), P(1, 0), P(1, 1 - FT), P(1 - FS, 1), P(0, 1)]
add([p + np.array([2.2, 2.8]) for p in paper], SHADOW, None, 0, mono=False)
add(paper, PAPER, mono="line")
add([P(1, 1 - FT), P(1 - FS, 1), P(1 - FS * 1.15, 1 - FT * 1.2)], PAPER_BACK, sw=0.9, mono="line")   # 접힌 귀퉁이
# 여백선
add([P(0.11, 0.07), P(0.11, 0.93)], None, RULE, 0.6, closed=False, mono=False)

# 손글씨 줄(물결): 마지막 줄은 펜 끝에서 끝난다
def script(t, s0, s1, seed, w=0.6):
    rng = np.random.default_rng(seed)
    ph = rng.uniform(0, 6.28, 3)
    pts = []
    for s in np.linspace(s0, s1, int((s1 - s0) * 260) + 2):
        a = 0.013 * (0.55 + 0.45 * math.sin(s * 19 + ph[0]))
        dt = a * math.sin(s * 95 + ph[1]) + 0.005 * math.sin(s * 210 + ph[2])
        pts.append(P(s, t + dt))
    add(pts, None, SCRIPT, w, closed=False)
add([P(0.17, 0.80), P(0.47, 0.80)], None, INK, 1.5, closed=False)   # 제목 줄(굵게)
script(0.63, 0.17, 0.84, 1)
script(0.46, 0.17, 0.80, 2)
script(0.29, 0.17, 0.55, 3)
tip = P(0.55, 0.29)

# ---- 만년필: 끝이 마지막 줄 끝, 오른쪽 위로 기울어짐 ----
d = np.array([0.30, -1.0]); d /= np.linalg.norm(d)
n = np.array([-d[1], d[0]])
def at(s, w): return tip + s * d + w * n
def band(s0, s1, h0, h1=None):
    h1 = h0 if h1 is None else h1
    return [at(s0, h0), at(s1, h1), at(s1, -h1), at(s0, -h0)]

# 펜 그림자(종이 위)
shadow_pen = [at(s, w) + np.array([3.0, 1.6]) for s, w in [(1, 0), (10, 3.4), (38, 3.4), (38, -3.4), (10, -3.4)]]
add(shadow_pen, SHADOW, None, 0, mono=False)

# 펜촉(방패 모양): 끝에서 넓어졌다가 몸통 쪽으로 좁아짐
NIB_L, NIB_W = 10.5, 3.3
def nib_h(s):
    if s <= 7.0: return NIB_W * math.sin(s / 7.0 * math.pi / 2) ** 1.15
    return NIB_W - (NIB_W - 2.8) * ((s - 7.0) / (NIB_L - 7.0)) ** 1.5
ss = np.linspace(0, NIB_L, 30)
nib = [at(s, nib_h(s)) for s in ss] + [at(s, -nib_h(s)) for s in ss[::-1]]
add(nib, BRASS)
add([at(0.8, 0), at(6.0, 0)], None, INK, 0.7, closed=False, mono=False)             # 가운데 틈
add(circle_pts(at(6.6, 0), 0.65, 20), INK, None, 0, mono=False)                       # 숨구멍
add([at(8.0, -2.7), at(8.7, 0), at(8.0, 2.7)], None, INK, 0.45, closed=False, mono=False)  # 새김 무늬
add([at(3.2, 1.2), at(6.0, 2.4)], None, BRASS_HI, 0.6, closed=False, mono=False)     # 금속 빛

# 손잡이(섹션) → 띠 → 몸통 → 띠 → 끝 마개
# (몸통을 먼저, 황동 띠를 나중에 그려야 띠가 이웃 테두리에 묻히지 않는다)
add(band(NIB_L, 16.0, 2.8, 3.2), BODY)
add(band(18.4, 33.6, 3.45), BODY)
add([at(19.8, -1.9), at(32.2, -1.9)], None, BODY_HI, 0.9, closed=False, mono=False)  # 광택
top = [at(36.0, 3.45), at(38.2, 3.45)]
for k in range(1, 16):
    a = math.pi * k / 16
    top.append(tip + 38.2 * d + 3.45 * (math.cos(a) * n + math.sin(a) * d))
top += [at(38.2, -3.45), at(36.0, -3.45)]
add(top, BODY)
add(band(15.8, 18.6, 3.75), BRASS, INK, 0.6)
add(band(33.4, 36.2, 3.75), BRASS, INK, 0.6)
add(circle_pts(at(41.0, 0), 1.0, 20), BRASS, INK, 0.6)                                  # 꼭지 장식
# 클립(황동, 끝에 구슬)
clip = [at(23.5, 3.5), at(36.0, 3.5), at(37.2, 5.3), at(25.0, 5.4), at(23.5, 5.4)]
add(clip, BRASS, INK, 0.7)
add(circle_pts(at(24.3, 4.75), 1.2, 20), BRASS, INK, 0.6)
# 띠의 새김 줄
for s in (17.2, 34.8):
    add([at(s, 3.75), at(s, -3.75)], None, INK, 0.4, closed=False, mono=False)

# ---- 벡터 XML ----
def pd(pts, closed):
    return "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts) + ("Z" if closed else "")

def vector(include_bg, mono=False):
    s = ['<?xml version="1.0" encoding="utf-8"?>',
         '<!-- dev/make_icon.py 로 만든 파일: 고치려면 그 스크립트를 고칠 것 -->',
         '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
         '    android:width="108dp"', '    android:height="108dp"',
         '    android:viewportWidth="108"', '    android:viewportHeight="108">']
    if include_bg:
        s.append(f'    <path android:fillColor="{BG}" android:pathData="M0,0h108v108h-108z" />')
    for fill, stroke, sw, pts, closed, in_mono in shapes:
        if mono and not in_mono: continue
        a = []
        if fill and not (mono and in_mono == "line"): a.append(f'android:fillColor="{"#000000" if mono else fill}"')
        if stroke and sw > 0:
            a.append(f'android:strokeColor="{"#000000" if mono else stroke}" android:strokeWidth="{sw}" '
                     'android:strokeLineCap="round" android:strokeLineJoin="round"')
        if not a: continue
        s.append(f'    <path {" ".join(a)} android:pathData="{pd(pts, closed)}" />')
    s.append('</vector>')
    return "\n".join(s) + "\n"

def write(rel, text):
    p = os.path.join(RES, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8", newline="\n").write(text)

write(os.path.join("drawable", "ic_launcher.xml"), vector(True))          # 옛 기기(API 24~25)
write(os.path.join("drawable", "ic_launcher_fg.xml"), vector(False))
write(os.path.join("drawable", "ic_launcher_mono.xml"), vector(False, mono=True))
write(os.path.join("values", "ic_launcher_colors.xml"),
      '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
      f'    <color name="ic_launcher_bg">{BG}</color>\n</resources>\n')
write(os.path.join("drawable-anydpi-v26", "ic_launcher.xml"),
      '<?xml version="1.0" encoding="utf-8"?>\n'
      '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
      '    <background android:drawable="@color/ic_launcher_bg" />\n'
      '    <foreground android:drawable="@drawable/ic_launcher_fg" />\n'
      '    <monochrome android:drawable="@drawable/ic_launcher_mono" />\n'
      '</adaptive-icon>\n')

# ---- 미리보기 PNG ----
def hexc(h): h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (4, 2, 0))
SC = 10; Z = 108 * SC
def ip(pts): return np.round(np.array(pts) * SC * 16).astype(np.int32)
def render(mono=False):
    img = np.zeros((Z, Z, 3), np.uint8); img[:] = hexc("#FFFFFF" if mono else BG)
    for fill, stroke, sw, pts, closed, in_mono in shapes:
        if mono and not in_mono: continue
        if fill and not (mono and in_mono == "line"): cv2.fillPoly(img, [ip(pts)], hexc("#000000" if mono else fill), cv2.LINE_AA, shift=4)
        if stroke and sw > 0:
            cv2.polylines(img, [ip(pts)], closed, hexc("#000000" if mono else stroke),
                          max(1, int(round(sw * SC))), cv2.LINE_AA, shift=4)
    return img

def masked(img, kind):
    m = np.zeros((Z, Z), np.uint8); c = Z // 2; r = int(36 * SC)
    if kind == "circle": cv2.circle(m, (c, c), r, 255, -1, cv2.LINE_AA)
    else:
        rr = int(r * 0.42)
        cv2.rectangle(m, (c - r + rr, c - r), (c + r - rr, c + r), 255, -1)
        cv2.rectangle(m, (c - r, c - r + rr), (c + r, c + r - rr), 255, -1)
        for dx in (-1, 1):
            for dy in (-1, 1):
                cv2.circle(m, (c + dx * (r - rr), c + dy * (r - rr)), rr, 255, -1, cv2.LINE_AA)
    out = np.full((Z, Z, 3), 70, np.uint8)       # 어두운 홈 화면 위에서 보기
    a = m[..., None] / 255.0
    out = (img * a + out * (1 - a)).astype(np.uint8)
    return out[c - r - 20:c + r + 20, c - r - 20:c + r + 20]

full = render()
sq, ci = masked(full, "squircle"), masked(full, "circle")
mo = masked(render(True), "circle")
h = sq.shape[0]
pad = np.full((h, 170, 3), 70, np.uint8)
pad[30:126, 37:133] = cv2.resize(sq, (96, 96), interpolation=cv2.INTER_AREA)
pad[160:208, 61:109] = cv2.resize(sq, (48, 48), interpolation=cv2.INTER_AREA)
mo = cv2.resize(mo, (h // 2, h // 2), interpolation=cv2.INTER_AREA)
mo = np.vstack([mo, np.full((h - mo.shape[0], mo.shape[1], 3), 70, np.uint8)])
cv2.imwrite(OUT, np.hstack([sq, ci, pad, mo]))
print("ok", OUT)
