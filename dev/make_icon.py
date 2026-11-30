# 사용: python dev/make_icon.py [미리보기.png]
# Scanote 아이콘: 연한 베이지 바탕에 살짝 휜 종이(오른쪽 아래 귀퉁이가 말려 올라감)와
# 그 위에서 비스듬히 누워 쓰는 가는 만년필. 1960년대 인쇄물처럼 거의 한 가지 색(베이지·세피아·바랜 황동),
# 모든 도형에 진한 갈색 테두리(바깥은 굵게, 안쪽은 가늘게), 말린 귀퉁이는 판화처럼 빗금.
# 같은 도형으로 벡터 XML(전경·단색·옛 기기용)과 미리보기 PNG를 만든다. 색은 Ui.kt·themes.xml과 맞출 것.
import math, os, sys
import numpy as np, cv2

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "src", "main", "res")
OUT = sys.argv[1] if len(sys.argv) > 1 else "icon_preview.png"

# ---- 색 ----
BG = "#E9DFCB"        # 바탕: 연한 베이지
RING = "#C9BA9C"      # 바탕의 가는 원
INK = "#3B3024"       # 테두리·글씨: 진한 세피아
PAPER = "#F7F1E3"     # 종이: 상아색
PAPER_BACK = "#E6DAC2"  # 말린 귀퉁이 뒷면
SHADOW = "#D3C5A9"    # 그림자
RULE = "#BFAE8D"      # 여백선
SCRIPT = "#4E4134"    # 손글씨
BODY = "#3A2F27"      # 펜 몸통(진한 갈색 에보나이트)
BODY_HI = "#6E5E4F"   # 몸통 광택
BRASS = "#CDB98F"     # 금속(바랜 황동)
BRASS_HI = "#EADDBD"
W_OUT, W_IN, W_FINE = 1.25, 0.75, 0.45   # 선 굵기: 바깥 테두리 / 안쪽 / 아주 가는 선

shapes = []  # dict(fill, stroke, sw, pts, closed, mono, fit)
def add(pts, fill=None, stroke=INK, sw=W_OUT, closed=True, mono=True):
    # mono: True = 단색 아이콘에 그대로, "line" = 단색에서는 테두리만, False = 단색에서 뺌
    shapes.append(dict(fill=fill, stroke=stroke, sw=sw, pts=np.array(pts, float), closed=closed, mono=mono))

def circle_pts(c, r, n=48):
    return [(c[0] + r * math.cos(2 * math.pi * k / n), c[1] + r * math.sin(2 * math.pi * k / n)) for k in range(n)]

# ================= 종이: 휜 면 F(s,t) =================
A = np.array([26.0, 79.0]); u = np.array([38.0, -8.0]); v = np.array([10.5, -27.0])
def F(s, t):
    bow = 2.8 * math.sin(math.pi * s) * (0.5 + 0.5 * t)       # 가운데가 살짝 들림(아래 변이 휨)
    sag = 1.3 * math.sin(math.pi * t) * (1 - 0.6 * s)          # 왼쪽 변도 살짝 휨
    return A + s * u + t * v + np.array([-sag, -bow])
def curve(st):   # (s,t) 목록 → 화면 점
    return [F(s, t) for s, t in st]
def seg(s0, t0, s1, t1, n=24):
    return [(s0 + (s1 - s0) * k / n, t0 + (t1 - t0) * k / n) for k in range(n + 1)]

# 말린 귀퉁이(오른쪽 아래): 접힌 자리(곡선) C0→C1, 그 너머가 위로 말려 뒷면이 보인다
C0, C1 = (0.74, 0.0), (1.0, 0.34)
def crease(n=24, bulge=0.05):
    out = []
    for k in range(n + 1):
        a = k / n
        s = C0[0] + (C1[0] - C0[0]) * a + bulge * math.sin(math.pi * a)
        t = C0[1] + (C1[1] - C0[1]) * a - bulge * math.sin(math.pi * a)
        out.append((s, t))
    return out
paper_st = seg(0, 0, *C0) + crease()[1:] + seg(*C1, 1, 1)[1:] + seg(1, 1, 0, 1)[1:] + seg(0, 1, 0, 0)[1:-1]
paper = curve(paper_st)

# 말린 조각: 접힌 자리에서 종이 안쪽으로 넘어온 끝(뒷면), 가장자리는 둥글게
cr = crease()
tip_st = (0.80, 0.27)
def flap_edge(p0, p1, tip, k_bend, n=20):
    pts = []
    for k in range(n + 1):
        a = k / n
        s = p0[0] + (tip[0] - p0[0]) * a
        t = p0[1] + (tip[1] - p0[1]) * a
        # 바깥으로 불룩(말린 느낌)
        s += k_bend * math.sin(math.pi * a) * (p1[1] - p0[1])
        t -= k_bend * math.sin(math.pi * a) * (p1[0] - p0[0])
        pts.append((s, t))
    return pts
e1 = flap_edge(C0, C1, tip_st, 0.10)                # 접힌 자리 왼쪽 끝 → 끝
e2 = flap_edge(C1, C0, tip_st, -0.10)               # 접힌 자리 오른쪽 끝 → 끝
flap_st = cr + e2[1:] + e1[::-1][1:-1]
flap = curve(flap_st)

add([p + np.array([2.4, 3.0]) for p in paper], SHADOW, None, 0, mono=False)          # 종이 그림자
add(paper, PAPER, mono="line")
# 여백선
add(curve(seg(0.105, 0.06, 0.105, 0.94)), None, RULE, W_FINE, closed=False, mono=False)

# ---- 손글씨(고리가 있는 필기체 흉내): 종이 면을 따라 ----
def cursive(t0, s0, s1, seed, h=0.036, w=W_FINE - 0.05):
    rng = np.random.default_rng(seed)
    st = []
    n_loops = int((s1 - s0) * 24)
    step = (s1 - s0) / (n_loops * 2 * math.pi)
    words = rng.integers(0, n_loops, max(1, n_loops // 6))      # 낱말 사이 띄어쓰기
    th = 0.0; piece = []
    while th <= n_loops * 2 * math.pi:
        loop = int(th // (2 * math.pi))
        r = rng.uniform(0.6, 1.5) if abs(math.sin(th / 2)) < 0.05 else None
        amp = (0.55 + 0.45 * math.sin(loop * 1.7 + seed)) * (1.6 if loop % 5 == 2 else 1.0)
        rr = step * (1.6 if loop % 3 else 0.7)
        s = s0 + step * th - rr * math.sin(th)
        t = t0 + h * amp * (1 - math.cos(th)) / 2
        if loop in words and (th % (2 * math.pi)) > 4.4:
            if len(piece) > 2: st.append(piece)
            piece = []
        else:
            piece.append((s, t))
        th += 0.22
    if len(piece) > 2: st.append(piece)
    for p in st: add(curve(p), None, SCRIPT, w, closed=False)
# 제목 줄은 굵게, 아래 줄들은 가늘게. 마지막 줄은 펜 끝에서 끝난다.
cursive(0.80, 0.17, 0.50, 7, h=0.05, w=W_IN - 0.1)
cursive(0.63, 0.17, 0.86, 1)
cursive(0.48, 0.17, 0.80, 2)
TIP_S = 0.56
cursive(0.33, 0.17, TIP_S, 3)

# 말린 조각(종이 위에 얹힘): 그림자 → 조각 → 빗금
add([p + np.array([-1.2, 1.4]) for p in flap], SHADOW, None, 0, mono=False)
add(flap, PAPER_BACK, sw=W_IN, mono="line")
for a in (0.10, 0.2, 0.3, 0.42):                      # 접힌 자리 가까이 빗금(판화 느낌)
    i = int(a * (len(e1) - 1))
    p, q = F(*e1[i]), F(*e2[i])
    m = 0.08
    add([p + (q - p) * m, q + (p - q) * m], None, INK, W_FINE * (1.15 - a), closed=False, mono=False)

# ================= 만년필 =================
tip = F(TIP_S, 0.33)
d = np.array([0.52, -1.0]); d /= np.linalg.norm(d)   # 예전보다 더 눕힘
n = np.array([-d[1], d[0]])
def at(s, w): return tip + s * d + w * n
def band(s0, s1, h0, h1=None):
    h1 = h0 if h1 is None else h1
    return [at(s0, h0), at(s1, h1), at(s1, -h1), at(s0, -h0)]
HW = 1.3                      # 몸통 반폭(아주 가늘게 — 흑백판에서 펜이 가는 선처럼 보이게)
L_NIB = 8.5
PW = W_FINE                   # 펜 테두리(가늘게: 흑백판에선 테두리도 굵기에 더해진다)
# 그림자(왼쪽 위 빛 → 오른쪽 아래로)
sh = [at(0.8, 0), at(L_NIB, HW), at(43, HW), at(43, -HW), at(L_NIB, -HW)]
add([p + np.array([3.0, 1.0]) for p in sh], SHADOW, None, 0, mono=False)

NIB_W = HW * 1.12
def nib_h(s):
    if s <= 5.6: return NIB_W * math.sin(s / 5.6 * math.pi / 2) ** 1.2
    return NIB_W - (NIB_W - HW * 0.82) * ((s - 5.6) / (L_NIB - 5.6)) ** 1.4
# 흑백판에서만: 펜 둘레에 흰 틈(옛 인쇄물처럼 펜이 글씨 줄과 붙어 보이지 않게)
halo = [at(0, 0), at(3, nib_h(3)), at(5.6, NIB_W), at(L_NIB, HW), at(40.4, HW)]
for k in range(1, 12):
    a = math.pi * k / 12
    halo.append(tip + 40.4 * d + HW * (math.cos(a) * n + math.sin(a) * d))
halo += [at(40.4, -HW), at(L_NIB, -HW), at(5.6, -NIB_W), at(3, -nib_h(3))]
add(halo, None, "HALO", 1.5, mono="halo")
ss = np.linspace(0, L_NIB, 30)
add([at(s, nib_h(s)) for s in ss] + [at(s, -nib_h(s)) for s in ss[::-1]], BRASS, sw=PW)
add([at(0.7, 0), at(4.8, 0)], None, INK, 0.3, closed=False, mono=False)              # 가운데 틈
add(circle_pts(at(5.3, 0), 0.32, 12), INK, None, 0, mono=False)                       # 숨구멍
add([at(1.8, 0.35), at(4.4, 0.8)], None, BRASS_HI, 0.3, closed=False, mono=False)
# 손잡이 → 몸통 → 끝
add(band(L_NIB, 14.0, HW * 0.82, HW * 0.95), BODY, sw=PW)
add(band(15.6, 36.0, HW), BODY, sw=PW)
END0, END1 = 37.6, 40.4
top = [at(END0, HW), at(END1, HW)]
for k in range(1, 16):
    a = math.pi * k / 16
    top.append(tip + END1 * d + HW * (math.cos(a) * n + math.sin(a) * d))
top += [at(END1, -HW), at(END0, -HW)]
add(top, BODY, sw=PW)
add([at(17.0, -HW * 0.45), at(34.8, -HW * 0.45)], None, BODY_HI, 0.35, closed=False, mono=False)  # 광택
BW_ = HW * 1.12
add(band(13.8, 15.8, BW_), BRASS, INK, 0.3)
add(band(35.8, 37.8, BW_), BRASS, INK, 0.3)
add(circle_pts(at(END1 + HW + 0.35, 0), 0.45, 12), BRASS, INK, 0.3)                 # 꼭지 장식
clip = [at(24.0, HW), at(36.6, HW), at(37.4, HW + 0.55), at(25.2, HW + 0.65), at(24.0, HW + 0.65)]
add(clip, BRASS, INK, 0.3)
add(circle_pts(at(24.5, HW + 0.4), 0.55, 12), BRASS, INK, 0.3)
# ---- 전체를 아이콘 안전 영역 안쪽에 넉넉히 맞춤 ----
# 안드로이드가 늘 보여 주는 건 가운데 지름 66(반지름 33)뿐이고, 갤럭시 홈 화면은 그보다 더 잘라 낼 때가 있다
# (1013에서 종이 귀퉁이가 삐져나감) → 그림 전체를 감싸는 가장 작은 원을 반지름 R_FIT으로, 가운데에.
R_FIT = 28.5
main = np.vstack([s["pts"] for s in shapes]).astype(np.float32)
(cx, cy), R = cv2.minEnclosingCircle(main)
k = R_FIT / R
for s in shapes:
    s["pts"] = (s["pts"] - np.array([cx, cy])) * k + np.array([54.0, 54.0])
    s["sw"] *= 0.94          # 선 굵기는 그림 크기와 상관없이 1013과 같게(작게 줄여도 선이 흐려지지 않게)
shapes.insert(0, dict(fill=None, stroke=RING, sw=0.6, pts=np.array(circle_pts((54, 54), 35.4, 96)), closed=True, mono=False))
print(f"scale {k:.3f}")

# ---- 벡터 XML ----
def pd(pts, closed):
    return "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts) + ("Z" if closed else "")

BW_BG, BW_INK = "#FFFFFF", "#111111"   # 기본 아이콘: 흰 바탕에 검은 선(사용자가 고른 흑백판)

def vector(include_bg, mono=False, bw=False):
    # bw: 흑백판(색 아이콘의 "단색에 들어가는 도형"만, 검은색으로)
    ink = "#000000" if mono else BW_INK
    one = mono or bw
    s = ['<?xml version="1.0" encoding="utf-8"?>',
         '<!-- dev/make_icon.py 로 만든 파일: 고치려면 그 스크립트를 고칠 것 -->',
         '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
         '    android:width="108dp"', '    android:height="108dp"',
         '    android:viewportWidth="108"', '    android:viewportHeight="108">']
    if include_bg:
        s.append(f'    <path android:fillColor="{BW_BG if bw else BG}" android:pathData="M0,0h108v108h-108z" />')
    for sh in shapes:
        if sh["mono"] == "halo":
            if bw: s.append(f'    <path android:strokeColor="{BW_BG}" android:strokeWidth="{sh["sw"]:.2f}" android:strokeLineJoin="round" android:pathData="{pd(sh["pts"], True)}" />')
            continue
        if one and not sh["mono"]: continue
        a = []
        if sh["fill"] and not (one and sh["mono"] == "line"):
            a.append(f'android:fillColor="{ink if one else sh["fill"]}"')
        if sh["stroke"] and sh["sw"] > 0:
            a.append(f'android:strokeColor="{ink if one else sh["stroke"]}" android:strokeWidth="{sh["sw"]:.2f}" '
                     'android:strokeLineCap="round" android:strokeLineJoin="round"')
        if not a: continue
        s.append(f'    <path {" ".join(a)} android:pathData="{pd(sh["pts"], sh["closed"])}" />')
    s.append('</vector>')
    return "\n".join(s) + "\n"

def write(rel, text):
    p = os.path.join(RES, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8", newline="\n").write(text)

write(os.path.join("drawable", "ic_launcher.xml"), vector(True, bw=True))  # 옛 기기(API 24~25)
write(os.path.join("drawable", "ic_launcher_fg.xml"), vector(False, bw=True))
write(os.path.join("drawable", "ic_launcher_mono.xml"), vector(False, mono=True))
write(os.path.join("values", "ic_launcher_colors.xml"),
      '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
      f'    <color name="ic_launcher_bg">{BW_BG}</color>\n</resources>\n')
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
def render(mono=False):     # mono=True: 흑백판(기본 아이콘)
    img = np.zeros((Z, Z, 3), np.uint8); img[:] = hexc(BW_BG if mono else BG)
    for sh in shapes:
        if sh["mono"] == "halo":
            if mono: cv2.polylines(img, [ip(sh["pts"])], True, hexc(BW_BG), int(round(sh["sw"] * SC)), cv2.LINE_AA, shift=4)
            continue
        if mono and not sh["mono"]: continue
        if sh["fill"] and not (mono and sh["mono"] == "line"):
            cv2.fillPoly(img, [ip(sh["pts"])], hexc(BW_INK if mono else sh["fill"]), cv2.LINE_AA, shift=4)
        if sh["stroke"] and sh["sw"] > 0:
            cv2.polylines(img, [ip(sh["pts"])], sh["closed"], hexc(BW_INK if mono else sh["stroke"]),
                          max(1, int(round(sh["sw"] * SC))), cv2.LINE_AA, shift=4)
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

full = render(True)                              # 기본: 흑백판
sq, ci = masked(full, "squircle"), masked(full, "circle")
mo = masked(render(), "circle")                  # 비교용: 베이지 색판
h = sq.shape[0]
pad = np.full((h, 170, 3), 70, np.uint8)
pad[30:126, 37:133] = cv2.resize(sq, (96, 96), interpolation=cv2.INTER_AREA)
pad[160:208, 61:109] = cv2.resize(sq, (48, 48), interpolation=cv2.INTER_AREA)
mo = cv2.resize(mo, (h // 2, h // 2), interpolation=cv2.INTER_AREA)
mo = np.vstack([mo, np.full((h - mo.shape[0], mo.shape[1], 3), 70, np.uint8)])
cv2.imwrite(OUT, np.hstack([sq, ci, pad, mo]))
print("ok", OUT)
