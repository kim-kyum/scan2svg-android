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
def add(pts, fill=None, stroke=INK, sw=W_OUT, closed=True, mono=True, tag=None):
    # mono: True = 단색 아이콘에 그대로, "line" = 단색에서는 테두리만, False = 단색에서 뺌
    shapes.append(dict(fill=fill, stroke=stroke, sw=sw, pts=np.array(pts, float), closed=closed, mono=mono, tag=tag))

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
# 글줄을 종이 위쪽으로 올려(= 펜에 대해 종이를 내린 것) 종이 윗변이 펜의 클립이 아닌 아래쪽과 겹치게 한다.
TIP_T = 0.35
cursive(0.86, 0.17, 0.50, 7, h=0.05, w=W_IN - 0.1)
cursive(TIP_T + 0.28, 0.17, 0.86, 1)
cursive(TIP_T + 0.14, 0.17, 0.80, 2)
TIP_S = 0.56
cursive(TIP_T, 0.17, TIP_S, 3)

# 말린 조각(종이 위에 얹힘): 그림자 → 조각 → 빗금
add([p + np.array([-1.2, 1.4]) for p in flap], SHADOW, None, 0, mono=False)
add(flap, PAPER_BACK, sw=W_IN, mono="line")
for a in (0.10, 0.2, 0.3, 0.42):                      # 접힌 자리 가까이 빗금(판화 느낌)
    i = int(a * (len(e1) - 1))
    p, q = F(*e1[i]), F(*e2[i])
    m = 0.08
    add([p + (q - p) * m, q + (p - q) * m], None, INK, W_FINE * (1.15 - a), closed=False, mono=False)

# ================= 샤프(끝이 뾰족한 샤프펜슬) =================
tip = F(TIP_S, TIP_T)
d = np.array([0.52, -1.0]); d /= np.linalg.norm(d)
n = np.array([-d[1], d[0]])
def at(s, w): return tip + s * d + w * n
def band(s0, s1, h0, h1=None):
    h1 = h0 if h1 is None else h1
    return [at(s0, h0), at(s1, h1), at(s1, -h1), at(s0, -h0)]
# 실제 제도 샤프 비율을 따름(유니 552: 길이 141mm·굵기 약 9mm, 4mm 고정 슬리브, 0.5mm 심).
# 길이 41 → 1mm ≈ 0.29. 슬리브·심은 아이콘에서 보이도록 조금만 과장.
# 사용자 규칙: 샤프 안쪽에는 아무 무늬(흰 줄·홈·광택)도 넣지 않는다 — 실루엣만으로 샤프답게.
HW = 1.3                      # 몸통 반폭(지름 2.6 : 길이 41 ≈ 9 : 141)
PW = W_FINE                   # 몸통 테두리(흑백판에선 굵기에 더해진다)
LEAD, SLEEVE, CONE, BODY_END, CAP_END = 0.9, 2.5, 7.4, 36.4, 39.4
CHAMF = 0.5                   # 뒤끝 모서리를 비스듬히 깎은 길이(둥글지 않고 적당히 각지게)
LEAD_W, SLEEVE_W, CONE_W0 = 0.07, 0.19, 0.42
def cone_w(s):                # 원뿔: 슬리브 끝에서 몸통까지 살짝 오목하게 넓어짐
    a = (s - SLEEVE) / (CONE - SLEEVE)
    return CONE_W0 + (HW - CONE_W0) * a ** 1.35
cone_s = np.linspace(SLEEVE, CONE, 14)
CAP_W = HW                    # 끝마개도 몸통과 같은 굵기(굵기가 중간에 바뀌지 않게)
outline_half = ([(0, LEAD_W * 0.6), (LEAD, LEAD_W), (LEAD, SLEEVE_W), (SLEEVE, SLEEVE_W)]
                + [(s, cone_w(s)) for s in cone_s]
                + [(BODY_END, HW), (BODY_END, CAP_W), (CAP_END - CHAMF, CAP_W), (CAP_END, CAP_W - CHAMF)])
silhouette = [at(s, w) for s, w in outline_half] + [at(s, -w) for s, w in outline_half[::-1]]
add([p + np.array([3.0, 1.0]) for p in silhouette], SHADOW, None, 0, mono=False)     # 그림자(색판)
# 흑백판에서만: 둘레에 아주 가는 흰 틈(종이 테두리·글씨 줄과 붙어 보이지 않을 만큼만)
add(silhouette, None, "HALO", 0.75, mono="halo")
# 심 → 슬리브 → 원뿔 → 몸통 → 각진 끝(안쪽 무늬 없음)
add(band(0.0, LEAD, LEAD_W * 0.6, LEAD_W), INK, INK, 0.1)
add(band(LEAD, SLEEVE + 0.1, SLEEVE_W), BRASS, INK, 0.1)
add([at(s, cone_w(s)) for s in cone_s] + [at(s, -cone_w(s)) for s in cone_s[::-1]], BRASS, sw=0.3)
add(band(CONE, BODY_END, HW), BODY, sw=PW)
add([at(BODY_END, CAP_W), at(CAP_END - CHAMF, CAP_W), at(CAP_END, CAP_W - CHAMF),
     at(CAP_END, -(CAP_W - CHAMF)), at(CAP_END - CHAMF, -CAP_W), at(BODY_END, -CAP_W)], BODY, sw=PW)
# 클립: 몸통에서 띄운 가는 판. 위끝(뒤끝 가까이)만 몸통에 붙고, 나머지는 몸통과 틈을 둔다.
# 몸통 굵기는 클립 앞뒤로 그대로(클립은 몸통 밖에 따로 그린다).
CLIP0, CLIP1, CLIP_GAP, CLIP_T = 27.0, CAP_END - CHAMF - 0.4, 0.95, 0.5
CW0, CW1 = HW + CLIP_GAP, HW + CLIP_GAP + CLIP_T
clip = [at(CLIP0 + 0.3, CW0), at(CLIP1 - 1.0, CW0), at(CLIP1 - 1.0, HW - 0.1), at(CLIP1, HW - 0.1),
        at(CLIP1, CW1), at(CLIP0 + 0.4, CW1), at(CLIP0, CW0 + CLIP_T * 0.5)]
add(clip, BRASS, INK, 0.3, tag="clip")

# 종이 윗변이 펜과 겹치는 곳(펜 끝에서 얼마나): 클립과 겹치지 않는지 확인용
pp = np.array(paper, np.float32)
cross = next(s for s in np.arange(0, 45, 0.1) if cv2.pointPolygonTest(pp, tuple(map(float, at(s, 0))), False) < 0)
print(f"paper edge crosses pen at s={cross:.1f} (clip starts {CLIP0})")

# ---- 크기 맞춤: 동그라미 아이콘에서 잘리지 않으면서, 네모(둥근 사각형) 아이콘에서도 최대한 꽉 차게 ----
# 동그라미: 안드로이드가 늘 보여 주는 반지름 33 안. 네모: |x|^4+|y|^4 ≤ 32.5^4(모서리 여유).
R_FIT, SQ_FIT = 33.0, 32.5
main = np.vstack([s["pts"] for s in shapes])
(cx, cy), R = cv2.minEnclosingCircle(main.astype(np.float32))
c = np.array([cx, cy])
rel = main - c
M = np.max((np.abs(rel[:, 0]) ** 4 + np.abs(rel[:, 1]) ** 4) ** 0.25)
k = min(R_FIT / R, SQ_FIT / M)
for s in shapes:
    s["pts"] = (s["pts"] - c) * k + np.array([54.0, 54.0])
    s["sw"] *= min(k, 1.0)
shapes.insert(0, dict(fill=None, stroke=RING, sw=0.6, pts=np.array(circle_pts((54, 54), 35.4, 96)), closed=True, mono=False))
print(f"scale {k:.3f} (circle {R_FIT / R:.3f}, square {SQ_FIT / M:.3f})")
# ---- 벡터 XML ----
def pd(pts, closed):
    return "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts) + ("Z" if closed else "")

BW_BG, BW_INK = "#FFFFFF", "#111111"   # 기본 아이콘: 흰 바탕에 검은 선(사용자가 고른 흑백판)

# ---- 흑백판: 흐릿한 펜으로 휙휙 그은 스케치 ----
# 모든 선(종이·귀퉁이·손글씨·샤프 윤곽)을 빠르게 그은 펜 획으로: 가늘고, 굵기가 고르지 않고(누르기 시작 → 가운데 → 끝을 휙 빼며 가늘어짐),
# 모서리에서 조금 삐져나가고, 잉크가 반쯤 비쳐(겹친 곳만 진함) 흐릿하다. 칠한 덩어리는 없다.
# 샤프는 윤곽만 긋고 속은 흰색(뒤의 글줄·종이 테두리를 가림). 샤프 안쪽에는 아무 선도 넣지 않는다.
SK = np.random.default_rng(11)
INK_A = 0.78                  # 첫 획 잉크 진하기(겹치면 더 진해짐)
def resample(pts, closed, step):
    P = np.array(pts, float)
    if closed: P = np.vstack([P, P[:1]])
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    L = np.concatenate([[0], np.cumsum(seg)])
    if L[-1] < 1e-6: return P, L
    m = max(3, int(L[-1] / step) + 1)
    q = np.linspace(0, L[-1], m)
    return np.stack([np.interp(q, L, P[:, 0]), np.interp(q, L, P[:, 1])], 1), q

def normals(P):
    t = np.gradient(P, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
    return np.stack([-t[:, 1], t[:, 0]], 1), t

def wobble(q, amp_lo, amp_hi):
    a = np.zeros_like(q)
    for wl, amp in ((7.0, amp_lo), (3.1, amp_lo * 0.6), (1.1, amp_hi), (0.55, amp_hi * 0.7)):
        a += amp * np.sin(q * 2 * math.pi / wl + SK.uniform(0, 6.3))
    return a

def ribbon(P, q, w, amp_lo, amp_hi, over=0.0, taper=1.2):
    # 끝을 접선 방향으로 늘려(삐져나감) 흔들고, 필압에 따라 굵기를 바꾼 띠
    if over > 0:
        N0, T0 = normals(P)
        e0 = over * SK.uniform(0.5, 1.2); e1 = over * SK.uniform(0.5, 1.2)
        P = np.vstack([P[0] - T0[0] * e0, P, P[-1] + T0[-1] * e1])
        P, q = resample(P, False, 0.4)
    N, _ = normals(P)
    P = P + N * wobble(q, amp_lo, amp_hi)[:, None]
    N, _ = normals(P)
    L = q[-1]
    press = 0.78 + 0.3 * np.sin(q * 2 * math.pi / SK.uniform(5, 9) + SK.uniform(0, 6.3))
    end = np.clip(np.minimum(q, L - q) / taper, 0.25, 1.0)
    half = w * press * end / 2
    return np.vstack([P + N * half[:, None], (P - N * half[:, None])[::-1]])

def split_corners(P, closed, ang=38):
    # 모서리(꺾임이 큰 곳)마다 끊어서 한 획씩
    P2, _ = resample(P, closed, 0.4)
    if closed: P2 = P2[:-1]
    n_ = len(P2); cut = []
    for i in range(n_):
        if not closed and (i == 0 or i == n_ - 1): continue
        a = P2[i] - P2[i - 1]; b = P2[(i + 1) % n_] - P2[i]
        c_ = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
        if math.degrees(math.acos(max(-1, min(1, c_)))) > ang: cut.append(i)
    if not cut: return [np.vstack([P2, P2[:1]]) if closed else P2]
    pieces = []
    if closed:
        for j, i0 in enumerate(cut):
            i1 = cut[(j + 1) % len(cut)]
            idx = list(range(i0, i1 + 1)) if i1 > i0 else list(range(i0, n_)) + list(range(0, i1 + 1))
            pieces.append(P2[idx])
    else:
        b = [0] + cut + [n_ - 1]
        for i0, i1 in zip(b[:-1], b[1:]): pieces.append(P2[i0:i1 + 1])
    return [p for p in pieces if len(p) > 2]

def gesture(P, w, wob=0.12, over=0.9):
    # 한 번에 휙 그은 획: 시작은 살짝 눌러 짧게, 끝은 길게 빼며 가늘어짐. 흔들림은 느리고 작게.
    P = np.array(P, float)
    if len(P) < 2: return None
    _, T = normals(P)
    e0 = over * SK.uniform(0.15, 0.6); e1 = over * SK.uniform(0.6, 1.6)
    P = np.vstack([P[0] - T[0] * e0, P, P[-1] + T[-1] * e1])
    P, q = resample(P, False, 0.35)
    if len(P) < 4: return None
    N, _ = normals(P)
    a = np.zeros_like(q)
    for wl in (11.0, 4.5):
        a += wob * (1 if wl > 5 else 0.45) * np.sin(q * 2 * math.pi / wl + SK.uniform(0, 6.3))
    P = P + N * a[:, None]
    N, _ = normals(P)
    u = q / q[-1]
    start = np.clip(u / 0.1, 0.35, 1.0)
    end = np.clip((1 - u) / 0.32, 0.06, 1.0) ** 0.8
    press = 0.8 + 0.25 * np.sin(q * 2 * math.pi / SK.uniform(6, 12) + SK.uniform(0, 6.3))
    half = w * start * end * press / 2
    return np.vstack([P + N * half[:, None], (P - N * half[:, None])[::-1]])

sk_shapes = []
def sk_add(poly, alpha=INK_A):
    if poly is None: return
    sk_shapes.append(dict(fill=BW_INK, stroke=None, sw=0, pts=np.array(poly), closed=True, mono=True, alpha=alpha))
def sk_white(poly):
    sk_shapes.append(dict(fill=BW_BG, stroke=None, sw=0, pts=np.array(poly), closed=True, mono="white"))

def sketch_outline(pts, closed, w, passes=2, ang=38):
    for piece in split_corners(pts, closed, ang):
        sk_add(gesture(piece, w))
        if passes > 1 and len(piece) > 6:              # 두 번째 획: 살짝 어긋나게, 더 가늘고 흐리게, 일부만
            n_ = len(piece); a0 = SK.integers(0, max(1, n_ // 4)); a1 = n_ - SK.integers(0, max(1, n_ // 4))
            sk_add(gesture(piece[a0:a1] + SK.normal(0, 0.28, 2), w * 0.6, wob=0.18), INK_A * 0.6)

for sh in shapes:
    if sh["mono"] == "halo":                            # 샤프 실루엣: 속을 희게 + 윤곽만 휙휙
        sk_white(sh["pts"])
        sketch_outline(sh["pts"], True, 0.5, passes=2, ang=30)
        continue
    if sh.get("tag") == "clip":
        sk_white(sh["pts"])
        sketch_outline(sh["pts"], True, 0.38, passes=1, ang=30)
        continue
    if not sh["mono"]: continue
    if sh["fill"] and sh["mono"] is True: continue      # 샤프 부품(채움)은 그리지 않는다 — 실루엣 윤곽으로 대신
    if not (sh["stroke"] and sh["sw"] > 0): continue
    if sh["closed"] or sh["sw"] >= W_OUT * 0.9:          # 종이·말린 귀퉁이
        sketch_outline(sh["pts"], sh["closed"], 0.78, passes=2)
    else:                                               # 손글씨: 한 번, 가늘게
        sk_add(gesture(sh["pts"], 0.42, wob=0.04, over=0.25))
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
    for sh in (sk_shapes if one else shapes):
        if sh["mono"] == "halo":
            if bw: s.append(f'    <path android:strokeColor="{BW_BG}" android:strokeWidth="{sh["sw"]:.2f}" android:strokeLineJoin="round" android:strokeLineCap="round" android:pathData="{pd(sh["pts"], sh["closed"])}" />')
            continue
        if sh["mono"] == "white":
            if bw: s.append(f'    <path android:fillColor="{BW_BG}" android:pathData="{pd(sh["pts"], True)}" />')
            continue
        if one and not sh["mono"]: continue
        a = []
        if sh["fill"] and not (one and sh["mono"] == "line"):
            a.append(f'android:fillColor="{ink if one else sh["fill"]}"')
            if one and sh.get("alpha"): a.append(f'android:fillAlpha="{sh["alpha"]:.2f}"')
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
    for sh in (sk_shapes if mono else shapes):
        if sh["mono"] == "halo":
            if mono: cv2.polylines(img, [ip(sh["pts"])], sh["closed"], hexc(BW_BG), max(1, int(round(sh["sw"] * SC))), cv2.LINE_AA, shift=4)
            continue
        if sh["mono"] == "white":
            if mono: cv2.fillPoly(img, [ip(sh["pts"])], hexc(BW_BG), cv2.LINE_AA, shift=4)
            continue
        if mono and not sh["mono"]: continue
        if mono and sh.get("alpha"):
            m = np.zeros(img.shape[:2], np.uint8); cv2.fillPoly(m, [ip(sh["pts"])], 255, cv2.LINE_AA, shift=4)
            al = (m.astype(np.float32) / 255 * sh["alpha"])[..., None]
            img[:] = (img * (1 - al) + np.array(hexc(BW_INK), np.float32) * al).astype(np.uint8)
            continue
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
