# 로고 장면(3D 종이·샤프 → 화면 다각형)과 시안 모음. dev/make_icon.py가 이 파일의 build/project/flat_t를 쓴다.
# 시안 모음 그리기: python dev/icon_scene.py out_dir [번호…]
# 종이·샤프를 3D 다각형으로 만들고(종이는 삼각형 그물, 샤프는 육각·팔각 기둥), 위에서 비스듬히 내려다본 모습을
# 여러 방식(선화 / 선 따라가는 그림자 / 입체 그림자 / 폴리곤 선 / 단색 삼각형 면 …)으로 그린다.
import math, os, sys
import numpy as np, cv2

DAY = ((0xF7, 0xF2, 0xE8), (0x1A, 0x1A, 0x1A))      # (바탕, 잉크) RGB
NIGHT = ((0x1C, 0x1C, 0x1C), (0xE8, 0xDD, 0xC7))
SC = 10; Z = 108 * SC

def nz(v): v = np.asarray(v, float); return v / (np.linalg.norm(v) + 1e-12)

# ====================== 장면(3D) ======================
def build(comp):
    el = math.radians(comp["el"])
    D = np.array([0, math.cos(el), -math.sin(el)])          # 시선(장면 안쪽으로)
    U = np.array([0, math.sin(el), math.cos(el)])           # 화면 위
    R = np.array([1.0, 0, 0])
    L = nz(comp.get("light", (-0.55, 0.45, 0.8)))            # 빛 쪽(왼쪽 위)
    rng = np.random.default_rng(comp.get("seed", 3))
    faces = []     # dict(P(3D k×3), grp, part, two)
    lines = []     # dict(P(3D), kind)

    # ---- 종이 ----
    W, H = comp["paper"]
    ps = math.radians(comp["paper_rot"])
    cps, sps = math.cos(ps), math.sin(ps)
    def paper3(s, t, lift=0.0):
        x, y = (s - 0.5) * W, (t - 0.5) * H
        z = comp["bow"] * math.sin(math.pi * s) * (0.5 + 0.5 * t) + lift
        return np.array([x * cps - y * sps, x * sps + y * cps, z])
    C0, C1 = (0.74, 0.0), (1.0, 0.34)
    poly_st = [(0, 0), C0, C1, (1, 1), (0, 1)]
    # 삼각형 그물: 테두리 점 + 안쪽 점(살짝 흔든 격자) → 들로네
    pts = []
    def edge_pts(a, b, n):
        for k in range(n): pts.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    for a, b, n in zip(poly_st, poly_st[1:] + poly_st[:1], comp.get("edge_n", (3, 2, 3, 3, 4))):
        edge_pts(a, b, n)
    gx, gy = comp.get("grid", (3, 4))
    for i in range(1, gx):
        for j in range(1, gy):
            s = i / gx + rng.uniform(-0.07, 0.07); t = j / gy + rng.uniform(-0.05, 0.05)
            if s - 0.74 > (t / 0.34) * 0.26 - 0.02 and t < 0.36: continue   # 접힌 귀퉁이 너머
            pts.append((s, t))
    pts = np.array(pts)
    zj = {i: rng.uniform(-1, 1) * comp.get("facet", 1.6) for i in range(len(pts))}
    for i, p in enumerate(pts):        # 테두리는 덜 흔들기
        if min(p[0], 1 - p[0], p[1], 1 - p[1]) < 1e-6: zj[i] *= 0.4
    sub = cv2.Subdiv2D((-1, -1, 1003, 1003))
    for p in pts: sub.insert((float(p[0] * 1000), float(p[1] * 1000)))
    polyc = np.array(poly_st, np.float32) * 1000
    def idx_of(q):
        return int(np.argmin(np.linalg.norm(pts * 1000 - q, axis=1)))
    for tri in sub.getTriangleList():
        q = tri.reshape(3, 2)
        if np.any(q < -0.5) or np.any(q > 1000.5): continue
        cen = q.mean(0)
        if cv2.pointPolygonTest(polyc, (float(cen[0]), float(cen[1])), False) <= 0: continue
        ids = [idx_of(x) for x in q]
        P = np.array([paper3(*pts[i], zj[i]) for i in ids])
        faces.append(dict(P=P, grp="paper", part="paper", two=True))
    paper_outline = [paper3(s, t) for s, t in resamp_st(poly_st, 60)]
    # 접힌 귀퉁이: 삼각형(C0, (1,0), C1)을 접힌 선으로 160° 넘겨 종이 위에 얹음
    a0, a1 = paper3(*C0), paper3(*C1)
    ax = nz(a1 - a0)
    def fold(p, ang):
        v = p - a0; k = ax
        return a0 + v * math.cos(ang) + np.cross(k, v) * math.sin(ang) + k * np.dot(k, v) * (1 - math.cos(ang))
    ang = math.radians(comp.get("fold", 158))
    corner = paper3(1, 0)
    mid = paper3(0.9, 0.12)
    if comp.get("smooth"):
        # 부드럽게 말린 귀퉁이: 접힌 자리에서 원통(반지름 rc)을 따라 감겨 올라감
        def loc(s, t): return np.array([(s - 0.5) * W, (t - 0.5) * H])
        p0, p1, pc = loc(*C0), loc(*C1), loc(1, 0)
        dl = nz(p1 - p0); nr = np.array([dl[1], -dl[0]])
        if (pc - p0) @ nr < 0: nr = -nr
        # 접힌 자리 가까이는 둥글게 감기고(호), 그 너머는 종이 위로 넘어와 거의 평평하게 눕는다
        dmax = (pc - p0) @ nr
        PHM = math.radians(comp.get("curl_deg", 168)); rc = comp.get("curl_frac", 0.3) * dmax / PHM
        arc_len = rc * PHM
        def curl3(s, t):
            p = loc(s, t); d = max(0.0, (p - p0) @ nr); foot = p - d * nr
            if d <= arc_len:
                ph = d / rc; h = rc * math.sin(ph); zz = rc * (1 - math.cos(ph))
            else:
                h = rc * math.sin(PHM) + (d - arc_len) * math.cos(PHM)
                zz = rc * (1 - math.cos(PHM)) + (d - arc_len) * math.sin(PHM)
            q = foot + nr * h
            fs, ft = foot[0] / W + 0.5, foot[1] / H + 0.5
            base = paper3(fs, ft)
            return np.array([q[0] * cps - q[1] * sps, q[0] * sps + q[1] * cps, base[2] + zz + 0.3])
        A_, B_, C_ = np.array(C0), np.array([1.0, 0.0]), np.array(C1)
        nn = 14; grid = {}
        for i in range(nn + 1):
            for j in range(nn + 1 - i):
                u_, v_ = i / nn, j / nn
                st_ = A_ + (B_ - A_) * u_ + (C_ - A_) * v_
                grid[(i, j)] = curl3(*st_)
        for i in range(nn):
            for j in range(nn - i):
                faces.append(dict(P=np.array([grid[(i, j)], grid[(i + 1, j)], grid[(i, j + 1)]]), grp="flap", part="flap", two=True))
                if i + j + 1 < nn:
                    faces.append(dict(P=np.array([grid[(i + 1, j)], grid[(i + 1, j + 1)], grid[(i, j + 1)]]), grp="flap", part="flap", two=True))
        flap_outline = [grid[(i, 0)] for i in range(nn + 1)] + [grid[(nn - j, j)] for j in range(1, nn + 1)]
    else:
        fl = [fold(p, -ang) for p in (a0, corner, a1, mid)]
        if fl[1][2] < 0: fl = [fold(p, ang) for p in (a0, corner, a1, mid)]
        fl = [p + np.array([0, 0, 0.6]) for p in fl]
        faces.append(dict(P=np.array([fl[0], fl[1], fl[3]]), grp="flap", part="flap", two=True))
        faces.append(dict(P=np.array([fl[3], fl[1], fl[2]]), grp="flap", part="flap", two=True))
        faces.append(dict(P=np.array([fl[0], fl[3], fl[2]]), grp="flap", part="flap", two=True))
        flap_outline = [fl[0], fl[1], fl[2]]
    crease = [a0, a1]

    # ---- 글줄 ----
    TIP_S, TIP_T = comp["tip"]
    def cursive(t0, s0, s1, seed, h=0.03):
        r_ = np.random.default_rng(seed); out = []; piece = []
        n_loops = max(2, int((s1 - s0) * 22)); step = (s1 - s0) / (n_loops * 2 * math.pi)
        words = set(r_.integers(0, n_loops, max(1, n_loops // 5)).tolist())
        th = 0.0
        while th <= n_loops * 2 * math.pi:
            loop = int(th // (2 * math.pi))
            amp = (0.55 + 0.45 * math.sin(loop * 1.7 + seed)) * (1.6 if loop % 5 == 2 else 1.0)
            rr = step * (1.6 if loop % 3 else 0.7)
            s = s0 + step * th - rr * math.sin(th); t = t0 + h * amp * (1 - math.cos(th)) / 2
            if loop in words and (th % (2 * math.pi)) > 4.4:
                if len(piece) > 2: out.append(piece)
                piece = []
            else: piece.append((s, t))
            th += 0.25
        if len(piece) > 2: out.append(piece)
        return out
    text_rows = [(0.84, 0.14, 0.48, 7, 0.045, "title")] + [(TIP_T + k * comp.get("lstep", 0.14), 0.14, (TIP_S if k == 0 else 0.84 - 0.05 * (k % 2)), k + 1, 0.03, "text")
                                                         for k in range(comp.get("rows", 3))]
    for t0, s0, s1, sd, h, kind in text_rows:
        for pc in cursive(t0, s0, s1, sd, h):
            lines.append(dict(P=np.array([paper3(s, t, 0.3) for s, t in pc]), kind="cursive_" + kind))
        # 폴리곤판 글줄: 낱말 토막 직선
        r_ = np.random.default_rng(sd + 50); s = s0
        while s < s1 - 0.03:
            w_ = r_.uniform(0.06, 0.16); e_ = min(s1, s + w_)
            lines.append(dict(P=np.array([paper3(s, t0 + h * 0.4, 0.3), paper3(e_, t0 + h * 0.4, 0.3)]), kind="dash_" + kind))
            s = e_ + 0.035

    # ---- 샤프(로트링 600 비율, mm) ----
    tip = paper3(TIP_S, TIP_T, 0.3)
    phi, th = math.radians(comp["pen_az"]), math.radians(comp["pen_rise"])
    a = np.array([math.cos(th) * math.cos(phi), math.cos(th) * math.sin(phi), math.sin(th)])
    b = nz(np.cross([0, 0, 1.0], a)); c = np.cross(a, b)
    k_w = comp.get("pen_fat", 1.0)
    roll = math.radians(comp.get("roll", 0))
    def ring(s, r, n, off=0.0):
        return [tip + s * a + r * (math.cos(2 * math.pi * i / n + off + roll) * b + math.sin(2 * math.pi * i / n + off + roll) * c) for i in range(n)]
    parts = [  # (이름, s0, s1, r0, r1, 변 수, 길이 나눔)
        ("lead", 0.0, 3.1, 0.18, 0.3, 6, 1),
        ("sleeve", 3.1, 7.2, 0.65, 0.65, 8, 1),
        ("cone", 7.2, 22.7, 1.2, 4.0, 8, 1),
        ("grip", 22.7, 53.0, 4.0, 4.0, 8, 2),
        ("body", 53.0, 54.8, 4.0, 4.6, 6, 1),
        ("body", 54.8, 124.0, 4.6, 4.6, 6, 3),
        ("cap", 124.0, 131.8, 4.6, 4.6, 6, 1),
        ("cap", 131.8, 133.0, 4.6, 3.6, 6, 1),
        ("knock", 133.0, 136.2, 2.1, 2.1, 8, 1),
        ("knock", 136.2, 137.0, 2.1, 1.6, 8, 1),
    ]
    pen_axis = (tip, a)
    stations = []
    for name, s0, s1, r0, r1, n, segs in parts:
        r0 *= k_w if name not in ("lead",) else 1; r1 *= k_w if name not in ("lead",) else 1
        if comp.get("smooth"): n = 10 if name == "lead" else 36; segs = 1
        off = math.pi / n if n == 6 else 0.0
        rings = [ring(s0 + (s1 - s0) * j / segs, r0 + (r1 - r0) * j / segs, n, off) for j in range(segs + 1)]
        for j in range(segs):
            A_, B_ = rings[j], rings[j + 1]
            for i in range(n):
                i2 = (i + 1) % n
                faces.append(dict(P=np.array([A_[i], A_[i2], B_[i2]]), grp="pen", part=name, two=False))
                faces.append(dict(P=np.array([A_[i], B_[i2], B_[i]]), grp="pen", part=name, two=False))
        for rg, sgn in ((rings[0], -1), (rings[-1], 1)):          # 마개(단차 면)
            cen = np.mean(rg, 0)
            for i in range(n):
                faces.append(dict(P=np.array([cen, rg[i], rg[(i + 1) % n]]), grp="pen", part=name, two=False, cap=True))
        stations.append((name, s0, s1, r0, r1, n))
    # 클립: 몸통에서 띄운 납작한 판 + 위끝 다리
    CL0, CL1, GAP, TH, CW = 88.0, 123.0, 2.4 * k_w, 1.8, 1.7 * k_w
    e = c if comp.get("clip_side", 1) > 0 else -c
    # 화면에서 몸통 옆으로 보이게: e를 b-c 평면에서 화면 법선 쪽으로
    def proj2(P): return np.array([P @ R, -(P @ U)])
    ax2 = nz(proj2(tip + a) - proj2(tip)); n2 = np.array([-ax2[1], ax2[0]]) * comp.get("clip_side", 1)
    if n2[1] > 0: n2 = -n2       # 화면 위쪽으로
    e = nz(b * ((proj2(tip + b) - proj2(tip)) @ n2) + c * ((proj2(tip + c) - proj2(tip)) @ n2))
    f = np.cross(a, e)
    RB = 4.6 * k_w * math.cos(math.pi / 6)
    def box(s0, s1, h0, h1, w):
        V = [tip + s * a + h * e + ww * f for s in (s0, s1) for h in (h0, h1) for ww in (-w, w)]
        Q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        for q in Q:
            faces.append(dict(P=np.array([V[q[0]], V[q[1]], V[q[2]]]), grp="clip", part="clip", two=False, box=np.mean(V, 0)))
            faces.append(dict(P=np.array([V[q[0]], V[q[2]], V[q[3]]]), grp="clip", part="clip", two=False, box=np.mean(V, 0)))
        return V
    box(CL0, CL1, RB + GAP, RB + GAP + TH, CW)
    box(CL1 - 3.5, CL1, RB - 0.3, RB + GAP + 0.1, CW * 0.9)

    # 바깥쪽 법선 맞추기(기둥은 축에서 멀어지는 쪽, 상자는 상자 가운데에서 멀어지는 쪽)
    for fc in faces:
        P = fc["P"]; n_ = np.cross(P[1] - P[0], P[2] - P[0]); n_ = nz(n_)
        cen = P.mean(0)
        if fc["grp"] == "pen":
            sa = (cen - tip) @ a
            if fc.get("cap"):
                ref = cen - (tip + sa * a) if False else None
                axis_pt = tip + sa * a
                out = cen - axis_pt
                # 마개: 축 방향(앞뒤)으로 — 마개 면의 법선은 축과 나란함
                if abs(n_ @ a) > 0.9:
                    # 어느 쪽이 바깥인지: 이웃 부품과의 단차. 반지름이 큰 쪽에서 작은 쪽으로 향하는 면만 보임 → 둘 다 두고 뒷면 제거
                    pass
            else:
                axis_pt = tip + sa * a
                if n_ @ (cen - axis_pt) < 0: n_ = -n_
        elif fc["grp"] == "clip":
            if n_ @ (cen - fc["box"]) < 0: n_ = -n_
        else:
            if n_[2] < 0: n_ = -n_
        fc["n"] = n_
    # 마개 면 방향: 부품의 첫 고리는 −a, 끝 고리는 +a
    for fc in faces:
        if fc.get("cap"):
            P = fc["P"]; sa = (P[0] - tip) @ a
            fc["n"] = -a if any(abs(sa - st[1]) < 1e-6 for st in stations) and not any(abs(sa - st[2]) < 1e-6 for st in stations) else a
            # 같은 위치에 앞 부품 끝과 뒷 부품 시작이 겹치면 둘 다 있음: 시작 고리는 −a
    # 위 규칙을 고리별로 정확히: 면을 만든 순서대로 다시 매김
    k = 0
    for name, s0, s1, r0, r1, n in stations:
        pass
    return dict(faces=faces, lines=lines, D=D, U=U, R=R, L=L, tip=tip, a=a, paper_outline=paper_outline,
                flap_outline=flap_outline, crease=crease, stations=stations, ring=ring, comp=comp)

def resamp_st(poly, n):
    out = []
    P = poly + poly[:1]
    for p, q in zip(P[:-1], P[1:]):
        m = max(2, int(n * math.hypot(q[0] - p[0], q[1] - p[1])))
        for k in range(m): out.append((p[0] + (q[0] - p[0]) * k / m, p[1] + (q[1] - p[1]) * k / m))
    return out

# ====================== 화면으로 ======================
def project(sc):
    D, U, R, L = sc["D"], sc["U"], sc["R"], sc["L"]
    def p2(P): P = np.atleast_2d(P); return np.stack([P @ R, -(P @ U)], 1)
    allp = np.vstack([p2(f["P"]) for f in sc["faces"]])
    # 크기 맞춤(동그라미 반지름 33, 네모 |x|^4+|y|^4 ≤ 32.5^4)
    (cx, cy), Rr = cv2.minEnclosingCircle(allp.astype(np.float32))
    cc = np.array([cx, cy]); rel = allp - cc
    M = np.max((np.abs(rel[:, 0]) ** 4 + np.abs(rel[:, 1]) ** 4) ** 0.25)
    fit = sc["comp"].get("fit", 1.0)
    k = min(33.0 / Rr, 32.5 / M) * fit
    def to_icon(P): return (p2(P) - cc) * k + 54.0
    sc["to_icon"] = to_icon; sc["k"] = k
    view = -D
    out = []
    for f in sc["faces"]:
        n_ = f["n"]
        facing = n_ @ view
        if not f["two"] and facing <= 1e-6: continue
        if f["two"] and facing < 0: n_ = -n_        # 종이: 보이는 쪽 면
        lam = max(0.0, n_ @ L)
        out.append(dict(q=to_icon(f["P"]), depth=float(np.mean(f["P"] @ D)), grp=f["grp"], part=f["part"], lam=lam,
                        back=(f["grp"] == "flap"), cap=f.get("cap", False)))
    order = {"paper": 0, "flap": 1, "pen": 2, "clip": 2}
    out.sort(key=lambda o: (order[o["grp"]], -o["depth"]))
    sc["vis"] = out
    # 그림자(샤프를 빛 반대로 책상 z=0에 눕힘)
    pv = np.vstack([f["P"] for f in sc["faces"] if f["grp"] in ("pen", "clip")])
    Q = pv - L[None, :] * (pv[:, 2:3] / L[2])
    hull = cv2.convexHull(to_icon(Q).astype(np.float32)).reshape(-1, 2)
    sc["cast"] = hull
    # 2D 빛 방향(화면): 그림자 쪽 판단용
    sc["L2"] = nz(p2(L)[0] * np.array([1, 1]))
    return sc

# ====================== 그리기 도구 ======================
def ip(pts): return np.round(np.asarray(pts) * SC * 16).astype(np.int32)
class Canvas:
    def __init__(s, bg, ink):
        s.bg = np.array(bg, np.float32); s.ink = np.array(ink, np.float32)
        s.img = np.zeros((Z, Z, 3), np.float32); s.img[:] = s.bg
    def tone(s, t):                     # t: 0=바탕 … 1=잉크
        return s.bg + (s.ink - s.bg) * t
    def mask_poly(s, q):
        m = np.zeros((Z, Z), np.uint8); cv2.fillPoly(m, [ip(q)], 255, cv2.LINE_AA, shift=4); return m
    def mask_line(s, q, w, closed=False):
        m = np.zeros((Z, Z), np.uint8)
        cv2.polylines(m, [ip(q)], closed, 255, max(1, int(round(w * SC))), cv2.LINE_AA, shift=4); return m
    def put(s, m, t, alpha=1.0, box=None):
        if box is None:
            ys, xs = np.nonzero(m.any(1))[0], np.nonzero(m.any(0))[0]
            if len(ys) == 0: return
            box = (ys[0], ys[-1] + 1, xs[0], xs[-1] + 1)
        y0, y1, x0, x1 = box
        al = (m[y0:y1, x0:x1].astype(np.float32) / 255 * alpha)[..., None]
        s.img[y0:y1, x0:x1] = s.img[y0:y1, x0:x1] * (1 - al) + s.tone(t) * al
    def _small(s, q, pad):
        q = np.asarray(q, float)
        x0 = max(0, int((q[:, 0].min() - pad) * SC)); y0 = max(0, int((q[:, 1].min() - pad) * SC))
        x1 = min(Z, int((q[:, 0].max() + pad) * SC) + 2); y1 = min(Z, int((q[:, 1].max() + pad) * SC) + 2)
        return x0, y0, x1, y1
    def fill(s, q, t, alpha=1.0):
        x0, y0, x1, y1 = s._small(q, 1)
        if x1 <= x0 or y1 <= y0: return
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillPoly(m, [ip(np.asarray(q) - [x0 / SC, y0 / SC])], 255, cv2.LINE_AA, shift=4)
        full = np.zeros((Z, Z), np.uint8) if False else None
        al = (m.astype(np.float32) / 255 * alpha)[..., None]
        s.img[y0:y1, x0:x1] = s.img[y0:y1, x0:x1] * (1 - al) + s.tone(t) * al
    def line(s, q, w, t=1.0, alpha=1.0, closed=False):
        x0, y0, x1, y1 = s._small(q, w + 1)
        if x1 <= x0 or y1 <= y0: return
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.polylines(m, [ip(np.asarray(q) - [x0 / SC, y0 / SC])], closed, 255, max(1, int(round(w * SC))), cv2.LINE_AA, shift=4)
        al = (m.astype(np.float32) / 255 * alpha)[..., None]
        s.img[y0:y1, x0:x1] = s.img[y0:y1, x0:x1] * (1 - al) + s.tone(t) * al

# 펜 획(휙 그은 스케치) — make_icon.py의 gesture와 같은 방식
def resample(P, closed, step):
    P = np.array(P, float)
    if closed: P = np.vstack([P, P[:1]])
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    Lc = np.concatenate([[0], np.cumsum(seg)])
    if Lc[-1] < 1e-6: return P, Lc
    m = max(3, int(Lc[-1] / step) + 1); q = np.linspace(0, Lc[-1], m)
    return np.stack([np.interp(q, Lc, P[:, 0]), np.interp(q, Lc, P[:, 1])], 1), q
def normals(P):
    t = np.gradient(P, axis=0); t /= np.linalg.norm(t, axis=1, keepdims=True) + 1e-9
    return np.stack([-t[:, 1], t[:, 0]], 1), t
def gesture(rng, P, w, wob=0.12, jit=0.04, over=0.9):
    P = np.array(P, float)
    if len(P) < 2: return []
    _, T = normals(P)
    e0 = over * rng.uniform(0.15, 0.6); e1 = over * rng.uniform(0.6, 1.6)
    P = np.vstack([P[0] - T[0] * e0, P, P[-1] + T[-1] * e1])
    P, q = resample(P, False, 0.3)
    if len(P) < 4: return []
    N, _ = normals(P); a = np.zeros_like(q)
    for wl, amp in ((11.0, wob), (4.5, wob * 0.45), (1.6, jit), (0.75, jit * 0.55)):
        a += amp * np.sin(q * 2 * math.pi / wl + rng.uniform(0, 6.3))
    P = P + N * a[:, None]
    Lq = q[-1]; segs = []
    i_s = int(np.searchsorted(q, min(0.4, Lq * 0.15))); i_e = int(np.searchsorted(q, max(Lq - 0.8, Lq * 0.8)))
    if i_s >= 1: segs.append((P[:i_s + 1], w * 0.8))
    k0 = i_s
    while k0 < i_e:
        k1 = min(i_e, int(np.searchsorted(q, q[k0] + 2.5)))
        if k1 <= k0: k1 = i_e
        segs.append((P[k0:k1 + 1], w * (1.0 + rng.uniform(-0.06, 0.06)))); k0 = k1
    if i_e < len(P) - 1: segs.append((P[i_e:], w * 0.55))
    return [s_ for s_ in segs if len(s_[0]) >= 2]
def split_corners(P, closed, ang=38):
    P2, _ = resample(P, closed, 0.4)
    if closed: P2 = P2[:-1]
    n_ = len(P2); cut = []
    for i in range(n_):
        if not closed and (i == 0 or i == n_ - 1): continue
        a = P2[i] - P2[i - 1]; b = P2[(i + 1) % n_] - P2[i]
        c_ = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
        if math.degrees(math.acos(max(-1, min(1, c_)))) > ang: cut.append(i)
    # 붙어 있는 꺾임은 하나로
    cut2 = []
    for i in cut:
        if not cut2 or i - cut2[-1] > 2: cut2.append(i)
    cut = cut2
    if not cut: return [np.vstack([P2, P2[:1]]) if closed else P2]
    pieces = []
    if closed:
        for j, i0 in enumerate(cut):
            i1 = cut[(j + 1) % len(cut)]
            idx = list(range(i0, i1 + 1)) if i1 > i0 else list(range(i0, n_)) + list(range(0, i1 + 1))
            pieces.append(P2[idx])
    else:
        bnd = [0] + cut + [n_ - 1]
        for i0, i1 in zip(bnd[:-1], bnd[1:]): pieces.append(P2[i0:i1 + 1])
    return [p for p in pieces if len(p) > 2]
def sketch(cv, rng, pts, closed, w, wob, jit, over, passes, off, ang=38, full=True, t=1.0):
    for piece in split_corners(pts, closed, ang):
        Lp = float(np.sum(np.linalg.norm(np.diff(piece, axis=0), axis=1)))
        ov = min(over, 0.3 * Lp); wb = wob * min(1.0, Lp / 6.0)
        for P, ww in gesture(rng, piece, w * (0.8 if Lp < 2 else 1.0), wb, jit * min(1.0, Lp / 3.0), ov):
            cv.line(P, ww, t, 0.95)
        if Lp < 4: continue
        for kk in range(1, passes):
            if len(piece) < 7: break
            n_ = len(piece); cut_ = max(1, n_ // (12 if full else 3))
            a0 = rng.integers(0, cut_); a1 = n_ - rng.integers(0, cut_)
            g = gesture(rng, piece[a0:a1] + rng.normal(0, off, 2), w * (0.62 - 0.12 * kk), wob * 1.3, jit * 1.2, over * 1.2)
            if g:
                P = np.vstack([s_[0] for s_ in g])
                cv.line(P, w * (0.62 - 0.12 * kk), t, 0.92 * (0.62 - 0.12 * kk))

def contours_of(mask, eps=0.6):
    cs, _ = cv2.findContours((mask > 127).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    out = []
    for c_ in cs:
        if len(c_) < 8: continue
        c_ = cv2.approxPolyDP(c_, eps * SC, True).reshape(-1, 2).astype(float) / SC
        out.append(c_)
    return out

# ====================== 부분 그리기 ======================
def group_mask(cv, sc, grps):
    m = np.zeros((Z, Z), np.uint8)
    for o in sc["vis"]:
        if o["grp"] in grps: cv2.fillPoly(m, [ip(o["q"])], 255, cv2.LINE_AA, shift=4)
    return m

def shade_mask(cv, sc, thr=0.45, cast=True, cast_on=("paper", "flap")):
    # 빛을 덜 받는 면 + 샤프가 종이에 드리운 그림자(샤프에 가린 곳 제외)
    m = np.zeros((Z, Z), np.uint8)
    for o in sc["vis"]:
        if o["lam"] < thr and o["grp"] in ("pen", "clip"):
            cv2.fillPoly(m, [ip(o["q"])], 255, cv2.LINE_AA, shift=4)
        elif o["grp"] in ("pen", "clip"):
            cv2.fillPoly(m, [ip(o["q"])], 0, cv2.LINE_AA, shift=4)
        elif o["grp"] == "flap" and o["lam"] < thr + 0.25:
            cv2.fillPoly(m, [ip(o["q"])], 255, cv2.LINE_AA, shift=4)
    if cast:
        sh = cv.mask_poly(sc["cast"])
        sh = cv2.bitwise_and(sh, group_mask(cv, sc, cast_on))
        sh = cv2.bitwise_and(sh, 255 - group_mask(cv, sc, ("pen", "clip")))
        m = np.maximum(m, sh)
    return m

def draw_text(cv, sc, rng, kind, w=0.5, t=1.0, alpha=0.95, sketchy=True):
    for ln in sc["lines"]:
        if not ln["kind"].startswith(kind): continue
        q = sc["to_icon"](ln["P"])
        ww = w * (1.3 if ln["kind"].endswith("title") else 1.0)
        if sketchy:
            for P, w2 in gesture(rng, q, ww, 0.05, 0.035, 0.35): cv.line(P, w2, t, alpha)
        else: cv.line(q, ww, t, alpha)

def ring_arc(sc, s, r, n=24):
    # 부품 경계: 고리 중 카메라 쪽 반만
    tip, a, D = sc["tip"], sc["a"], sc["D"]
    b = nz(np.cross([0, 0, 1.0], a)); c = np.cross(a, b)
    pts = []
    for i in range(n + 1):
        th = 2 * math.pi * i / n
        rad = math.cos(th) * b + math.sin(th) * c
        pts.append((rad @ -D, tip + s * a + r * rad))
    vis = [p for v, p in pts if v >= -0.05]
    # 이어진 순서로(보이는 반원)
    seq = []; best = []
    for v, p in pts + pts:
        if v >= -0.05: seq.append(p)
        else:
            if len(seq) > len(best): best = seq
            seq = []
    if len(seq) > len(best): best = seq
    return sc["to_icon"](np.array(best[:n + 1])) if len(best) > 1 else None

BOUNDS = [(22.7, 4.0), (53.0, 4.0), (124.0, 4.6), (133.0, 3.6)]

def lineart(cv, sc, seed, style):
    rng = np.random.default_rng(seed)
    st = style
    k_w = sc["comp"].get("pen_fat", 1.0)
    # 종이
    sketch(cv, rng, sc["to_icon"](np.array(sc["paper_outline"])), True, st["pw"], 0.26, 0.025, 1.6, 3, 0.4)
    # 귀퉁이 조각: 바탕으로 가리고 윤곽
    flap_q = sc["to_icon"](np.array(sc["flap_outline"]))
    cv.fill(flap_q, st.get("flap_t", 0.0))
    sketch(cv, rng, flap_q, True, st["pw"] * 0.8, 0.15, 0.025, 1.0, 2, 0.3)
    if st.get("text", True): draw_text(cv, sc, rng, "cursive", st["tw"])
    # 샤프: 실루엣 속을 바탕으로 덮고 윤곽만
    pm = group_mask(cv, sc, ("pen",))
    cm = group_mask(cv, sc, ("clip",))
    cv.put(np.maximum(pm, cm), 0.0)
    if st.get("fills") is not None: st["fills"](cv, sc)
    for c_ in contours_of(pm, 0.35):
        sketch(cv, rng, c_, True, st["penw"], 0.07, 0.035, 0.9, 2, 0.16, ang=28)
    for c_ in contours_of(cm, 0.3):
        sketch(cv, rng, c_, True, st["penw"] * 0.85, 0.05, 0.03, 0.5, 1, 0.0, ang=28)
    for s_, r_ in BOUNDS:
        q = ring_arc(sc, s_, r_ * k_w * (1.0 if r_ < 4.5 else 0.93))
        if q is not None:
            for P, w2 in gesture(rng, q, st["penw"] * 0.8, 0.02, 0.02, 0.05): cv.line(P, w2, 1.0, 0.95)

# ====================== 스타일들 ======================
def S_line(cv, sc):            # 1 선화
    lineart(cv, sc, 5, dict(pw=1.0, tw=0.5, penw=0.62))

def S_line_shadow(cv, sc):     # 2 선을 따라가는 그림자
    def fills(cv, sc):
        sm = shade_mask(cv, sc, 0.5)
        ol = np.zeros((Z, Z), np.uint8)
        for c_ in contours_of(group_mask(cv, sc, ("pen", "clip")), 0.3) + contours_of(group_mask(cv, sc, ("paper", "flap")), 0.3):
            cv2.polylines(ol, [ip(c_)], True, 255, 1, cv2.LINE_AA, shift=4)
        for s_, r_ in BOUNDS:
            q = ring_arc(sc, s_, r_ * sc["comp"].get("pen_fat", 1.0))
            if q is not None: cv2.polylines(ol, [ip(q)], False, 255, 1, cv2.LINE_AA, shift=4)
        band = cv2.dilate(ol, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(2.4 * SC), int(2.4 * SC))))
        # 붓 자국처럼 거칠게: 경계에 얼룩
        rng = np.random.default_rng(9)
        noise = cv2.GaussianBlur(rng.random((Z // 8, Z // 8)).astype(np.float32), (0, 0), 1.2)
        noise = cv2.resize(noise, (Z, Z)); band = (band * (noise > 0.42)).astype(np.uint8)
        band = cv2.GaussianBlur(band, (0, 0), 0.8)
        cv.put(cv2.bitwise_and(sm, band), 0.55)
    lineart(cv, sc, 5, dict(pw=1.0, tw=0.5, penw=0.62, fills=fills))

def S_line_volume(cv, sc):     # 3 입체를 인식한 그림자
    def fills(cv, sc):
        cv.put(shade_mask(cv, sc, 0.5), 0.5)
    lineart(cv, sc, 5, dict(pw=1.0, tw=0.5, penw=0.62, fills=fills))

def S_line_volume_dark(cv, sc):   # 3b 입체 그림자, 진하게 + 샤프 몸통 검게
    def fills(cv, sc):
        cv.put(shade_mask(cv, sc, 0.5, cast=True), 0.42)
        for o in sc["vis"]:
            if o["grp"] == "pen" and o["part"] in ("body", "cap", "grip"):
                cv.fill(o["q"], 0.85 if o["lam"] < 0.5 else 0.62)
    lineart(cv, sc, 5, dict(pw=1.0, tw=0.5, penw=0.62, fills=fills))

def wire(cv, sc, w=0.32, sketchy=False, seed=7, fill_fn=None, edge_t=1.0, text=True):
    rng = np.random.default_rng(seed)
    for o in sc["vis"]:
        if o["grp"] in ("pen", "clip") and text and not hasattr(wire, "_t"):
            pass
    drawn_text = False
    for o in sc["vis"]:
        if o["grp"] in ("pen", "clip") and not drawn_text and text:
            # 종이 다음, 샤프 앞에 글줄
            draw_text(cv, sc, rng, "dash", max(0.38, w * 1.6), 1.0, 0.9, sketchy=sketchy); drawn_text = True
            if fill_fn == "cast": cv.put(shade_mask(cv, sc, -1, cast=True), 0.45)
        t_fill = 0.0 if fill_fn in (None, "cast") else fill_fn(o)
        cv.fill(o["q"], t_fill)
        q = o["q"]
        if sketchy:
            for i in range(3):
                seg = np.array([q[i], q[(i + 1) % 3]])
                seg = np.vstack([seg[0] + (seg[1] - seg[0]) * u for u in np.linspace(0, 1, 6)])
                for P, w2 in gesture(rng, seg, w * 1.4, 0.04, 0.02, 0.5): cv.line(P, w2, edge_t, 0.85)
        elif o.get("cap"):            # 마개는 부채꼴 안쪽 선 없이 테두리만
            cv.line(q[1:3], w, edge_t, 1.0)
        else:
            cv.line(q, w, edge_t, 1.0, closed=True)

def S_wire(cv, sc): wire(cv, sc, 0.34)
def S_wire_sketch(cv, sc): wire(cv, sc, 0.42, sketchy=True)
def S_wire_cast(cv, sc): wire(cv, sc, 0.34, fill_fn="cast")

def flat_t(o, posterize=None):
    lam = o["lam"]
    if o["grp"] == "paper": t = 0.02 + (1 - lam) ** 1.3 * 0.55
    elif o["grp"] == "flap": t = 0.22 + (1 - lam) * 0.3
    elif o["part"] in ("body", "cap", "grip", "clip"): t = 0.55 + (1 - lam) * 0.42
    elif o["part"] == "lead": t = 0.95
    else: t = 0.18 + (1 - lam) * 0.6        # 금속(원뿔·슬리브·노크)
    if posterize: t = min(posterize, key=lambda v: abs(v - t))
    return t

def flat(cv, sc, posterize=None, edges=None, cast=True, seed=11):
    rng = np.random.default_rng(seed)
    done_text = False
    for o in sc["vis"]:
        if o["grp"] in ("pen", "clip") and not done_text:
            draw_text(cv, sc, rng, "dash", 0.6, 0.85 if not posterize else 1.0, 0.9, sketchy=False); done_text = True
            if cast:
                sm = cv.mask_poly(sc["cast"]); sm = cv2.bitwise_and(sm, group_mask(cv, sc, ("paper", "flap")))
                cv.put(sm, 0.5 if not posterize else posterize[1], 0.55 if not posterize else 1.0)
        cv.fill(o["q"], flat_t(o, posterize))
        if edges: cv.line(o["q"], edges[0], edges[1], edges[2], closed=True)
    if posterize:   # 톤을 줄이면 종이가 바탕에 묻히니 종이 윤곽만 가늘게
        pm = group_mask(cv, sc, ("paper", "flap"))
        pm = cv2.bitwise_and(pm, 255 - group_mask(cv, sc, ("pen", "clip")))
        for c_ in contours_of(pm, 0.3): cv.line(c_, 0.45, 1.0, 1.0, closed=True)

def S_flat(cv, sc): flat(cv, sc)
def S_flat_edges(cv, sc): flat(cv, sc, edges=(0.22, 0.0, 0.55))           # 면 + 흰 이음선(유리 같은 로우폴리)
def S_flat_ink(cv, sc): flat(cv, sc, edges=(0.3, 1.0, 0.9))               # 면 + 검은 선
def S_poster(cv, sc): flat(cv, sc, posterize=(0.0, 0.38, 1.0))            # 3톤
def S_poster2(cv, sc): flat(cv, sc, posterize=(0.0, 1.0), cast=False)    # 2톤(판화)

def S_mix(cv, sc):             # 종이는 선만, 샤프는 면
    rng = np.random.default_rng(3); done = False
    for o in sc["vis"]:
        if o["grp"] in ("pen", "clip"):
            if not done:
                draw_text(cv, sc, rng, "dash", 0.55, 1.0, 0.9, sketchy=False); done = True
                sm = cv.mask_poly(sc["cast"]); sm = cv2.bitwise_and(sm, group_mask(cv, sc, ("paper", "flap")))
                cv.put(sm, 0.35)
            cv.fill(o["q"], flat_t(o))
        else:
            cv.fill(o["q"], 0.0); cv.line(o["q"], 0.2, 1.0, 1.0, closed=True)

def shadow_font(cv, sc, dx=1.1, dy=1.1, outline=0.0, text_t=1.0, cut_lit=True, pen_only_shadow=False):
    # 그림자 글꼴 느낌: 물체는 바탕색(테두리 없음), 오른쪽 아래로 밀린 검은 그림자만 보임.
    # 그림자 = (밀린 모양) − (원래 모양). 겹친 물체(종이 위 샤프)도 각자 그림자를 떨굼.
    rng = np.random.default_rng(4)
    sh = int(round(dx * SC)), int(round(dy * SC))
    def shift(m): return np.roll(np.roll(m, sh[1], 0), sh[0], 1)
    layers = [("paper",), ("flap",), ("pen", "clip")]
    for li, g in enumerate(layers):
        m = group_mask(cv, sc, g)
        if g == ("flap",):
            m = cv.mask_poly(sc["to_icon"](np.array(sc["flap_outline"])))
        if pen_only_shadow and g != ("pen", "clip"):
            cv.put(m, 0.0)
            if outline: cv.put(cv2.subtract(cv2.dilate(m, np.ones((3, 3), np.uint8)), m), 1.0)
        else:
            s_ = cv2.subtract(shift(m), m)
            cv.put(m, 0.0)
            cv.put(s_, 1.0)
        if g == ("flap",) or (g == ("paper",) and False): pass
        if g == ("paper",):
            draw_text(cv, sc, rng, "dash", 0.55, text_t, 0.95, sketchy=False)
        if outline > 0:
            # 그림자 쪽 테두리만 가늘게(빛 쪽은 비움)
            edge = cv2.subtract(cv2.dilate(m, np.ones((int(outline * SC), int(outline * SC)), np.uint8)), m)
            edge = cv2.bitwise_and(edge, shift(cv2.dilate(m, np.ones((3, 3), np.uint8))))
            cv.put(edge, 1.0)
    # 샤프 부품 경계: 짧은 그림자 조각(빛 반대쪽 반만)
    k_w = sc["comp"].get("pen_fat", 1.0)
    for s_, r_ in BOUNDS:
        q = ring_arc(sc, s_, r_ * k_w * 0.93)
        if q is not None:
            cv.line(q[len(q) // 2:], 0.5, 1.0, 1.0)

def clean_art(cv, sc, mode="line", lw=0.36, thr=0.5, band_w=2.0):
    # 손그림 느낌 없이 깔끔한 선화 + 채색(mode: line / follow 선 따라가는 그림자 / volume 입체 그림자 /
    # volume2 두 단계 / dark 검은 몸통). 그림자는 잉크 쪽으로 반투명하게 덮어 글씨가 비쳐 보이게.
    k_w = sc["comp"].get("pen_fat", 1.0)
    paper_m = group_mask(cv, sc, ("paper", "flap")); flap_m = group_mask(cv, sc, ("flap",))
    pen_m = group_mask(cv, sc, ("pen",)); clip_m = group_mask(cv, sc, ("clip",))
    pen_all = np.maximum(pen_m, clip_m)
    arcs = [q for q in (ring_arc(sc, s_, r_ * k_w) for s_, r_ in BOUNDS) if q is not None]
    band = None
    if mode == "follow":
        ol = np.zeros((Z, Z), np.uint8)
        for m in (paper_m, flap_m, pen_m, clip_m):
            for c_ in contours_of(m, 0.25): cv2.polylines(ol, [ip(c_)], True, 255, 1, cv2.LINE_AA, shift=4)
        for q in arcs: cv2.polylines(ol, [ip(q)], False, 255, 1, cv2.LINE_AA, shift=4)
        r_ = int(band_w * SC) | 1
        band = cv2.dilate(ol, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r_, r_)))
        band = cv2.GaussianBlur(band, (0, 0), 0.6)
    def lim(m): return m if band is None else cv2.bitwise_and(m, band)
    def faces_mask(grps, cond):
        m = np.zeros((Z, Z), np.uint8)
        for o in sc["vis"]:
            if o["grp"] in grps:
                cv2.fillPoly(m, [ip(o["q"])], 255 if cond(o) else 0, cv2.LINE_AA, shift=4)
        return m
    shade = mode != "line"
    # 종이
    for c_ in contours_of(cv2.subtract(paper_m, flap_m) if False else paper_m, 0.25): cv.line(c_, lw, 1.0, 1.0, closed=True)
    draw_text(cv, sc, None, "cursive", 0.27, 1.0, 0.95, sketchy=False)
    if shade:
        cast = cv2.bitwise_and(cv.mask_poly(sc["cast"]), cv2.subtract(paper_m, flap_m))
        cv.put(lim(cast), 1.0, 0.4)
    cv.put(flap_m, 0.0)
    if shade:
        fd = faces_mask(("flap",), lambda o: o["lam"] < thr + 0.2)
        cv.put(lim(fd), 1.0, 0.4)
        cast2 = cv2.bitwise_and(cv.mask_poly(sc["cast"]), flap_m)
        cv.put(lim(cast2), 1.0, 0.3)
    for c_ in contours_of(flap_m, 0.25): cv.line(c_, lw * 0.9, 1.0, 1.0, closed=True)
    # 샤프
    cv.put(pen_all, 0.0)
    if mode == "dark":
        body = faces_mask(("pen",), lambda o: o["part"] in ("body", "cap", "grip"))
        cv.put(body, 1.0, 0.78)
    if shade:
        sm = faces_mask(("pen", "clip"), lambda o: o["lam"] < thr)
        cv.put(lim(sm), 1.0, 0.42)
        if mode == "volume2":
            cv.put(faces_mask(("pen", "clip"), lambda o: o["lam"] < 0.2), 1.0, 0.35)
            cv.put(faces_mask(("pen", "clip"), lambda o: o["lam"] > 0.93), 0.0, 0.8)    # 반짝이는 띠
    for c_ in contours_of(pen_m, 0.2): cv.line(c_, lw, 1.0, 1.0, closed=True)
    for c_ in contours_of(clip_m, 0.2): cv.line(c_, lw * 0.85, 1.0, 1.0, closed=True)
    for q in arcs: cv.line(q, lw * 0.75, 1.0, 1.0)

def R_line(cv, sc): clean_art(cv, sc, "line")
def R_follow(cv, sc): clean_art(cv, sc, "follow")
def R_volume(cv, sc): clean_art(cv, sc, "volume")
def R_volume2(cv, sc): clean_art(cv, sc, "volume2")
def R_dark(cv, sc): clean_art(cv, sc, "dark")
def R_shadowfont(cv, sc): shadow_font2(cv, sc, 1.3, 2.6, line_w=0.34)

def shadow_font2(cv, sc, d_paper=1.2, d_pen=2.4, line_w=0.38, gaps=10.0, sketchy=False, text_w=0.55):
    # 그림자 글꼴: 가는 윤곽선(빛 받는 왼쪽 위 변은 끊김) + 오른쪽 아래로 밀린 굵은 검은 그림자.
    # 샤프는 종이보다 높이 떠 있으니 그림자를 더 멀리.
    rng = np.random.default_rng(6)
    ld = nz(np.array([1.0, 1.0]))
    def shift(m, d):
        sx, sy = int(round(ld[0] * d * SC)), int(round(ld[1] * d * SC))
        return np.roll(np.roll(m, sy, 0), sx, 1)
    def outline(m):
        for c_ in contours_of(m, 0.25):
            P, _ = resample(c_, True, 0.3)
            N, _ = normals(P)
            # 바깥 법선(윤곽 방향에 따라 부호): 가운데에서 멀어지는 쪽
            if np.mean(np.sum(N * (P - P.mean(0)), 1)) < 0: N = -N
            lit = (N @ ld) < -0.25
            k_ = np.ones(len(P), bool)
            if gaps:   # 빛 받는 변에만 스텐실처럼 짧게 끊김(약 10 간격마다 2.4 길이)
                lit = np.convolve(lit.astype(float), np.ones(9) / 9, mode="same") > 0.5
                pos = np.arange(len(P)) * 0.3 + rng.uniform(0, 6)
                k_ = ~(lit & ((pos % gaps) < 2.4))
            run = []
            for p, kp in zip(P, k_):
                if kp: run.append(p)
                elif len(run) > 2:
                    seg = np.array(run); run = []
                    if sketchy:
                        for Q, w2 in gesture(rng, seg, line_w * 1.3, 0.05, 0.02, 0.4): cv.line(Q, w2, 1.0, 0.95)
                    else: cv.line(seg, line_w, 1.0)
                else: run = []
            if len(run) > 2:
                if sketchy:
                    for Q, w2 in gesture(rng, np.array(run), line_w * 1.3, 0.05, 0.02, 0.4): cv.line(Q, w2, 1.0, 0.95)
                else: cv.line(np.array(run), line_w, 1.0)
    pm = group_mask(cv, sc, ("paper",))
    fm = group_mask(cv, sc, ("flap",))
    sm = group_mask(cv, sc, ("pen", "clip"))
    cv.put(cv2.subtract(shift(pm, d_paper), pm), 1.0)
    outline(pm)
    draw_text(cv, sc, rng, "dash", text_w, 1.0, 0.95, sketchy=False)
    cv.put(fm, 0.0); cv.put(cv2.subtract(shift(fm, 0.7), fm), 1.0); outline(fm)
    cv.put(cv2.subtract(shift(sm, d_pen), sm), 1.0)
    cv.put(sm, 0.0)
    outline(sm)
    k_w = sc["comp"].get("pen_fat", 1.0)
    for s_, r_ in BOUNDS:
        q = ring_arc(sc, s_, r_ * k_w * 0.93)
        if q is not None: cv.line(q[len(q) // 2:], line_w * 0.9, 1.0)

def S_shadow(cv, sc): shadow_font2(cv, sc)
def S_shadow_thin(cv, sc): shadow_font2(cv, sc, 0.9, 1.7, line_w=0.3, gaps=0)
def S_shadow_pen(cv, sc): shadow_font2(cv, sc, 1.4, 3.0, line_w=0.45, sketchy=True)

# ====================== 구도 ======================
# 펜이 한 대각선(왼쪽 아래 → 오른쪽 위)을 꽉 채우고, 종이는 다른 대각선으로 눕혀 X자 구도
# 종이는 가운데, 펜 끝은 종이 왼쪽 아래에서 쓰기 시작하고 펜은 종이를 가로질러 오른쪽 위로 삐져나감(대각선 꽉 채움)
BASE = dict(el=62, paper=(64, 90), paper_rot=-8, bow=3.0, tip=(0.26, 0.17), pen_az=47, pen_rise=14, roll=8,
            facet=2.6, seed=3, grid=(3, 4), rows=4, lstep=0.15, fold=158, pen_fat=1.45)
# 두 번째 판: 종이 키움(64×90 → 80×113, 더 크게 92×130), 덜 비스듬히 내려다봐서(62° → 70°) 종이가 덜 짜리몽땅
BIG = dict(BASE, el=70, paper=(80, 113), tip=(0.22, 0.15), rows=5, lstep=0.14, grid=(3, 5), edge_n=(3, 2, 3, 3, 5))
COMPS = {
    "R": dict(BIG, smooth=True, bow=1.2, facet=0.0, grid=(8, 11), edge_n=(10, 6, 10, 10, 14), pen_fat=1.2, roll=0,
              light=(-0.5, 0.4, 1.4)),  # 부드럽고 현실적
    "W": dict(BIG, pen_fat=1.0),                                                    # 빈 폴리곤: 펜 실제 굵기
    "P": dict(BIG),                                                                 # 채운 폴리곤
    "Q": dict(BIG, paper=(92, 130), tip=(0.2, 0.14), rows=6, grid=(3, 5)),          # 종이 더 크게
    "RQ": dict(BIG, paper=(92, 130), tip=(0.2, 0.14), rows=6, smooth=True, bow=1.2, facet=0.0, grid=(8, 11),
               edge_n=(10, 6, 10, 10, 14), pen_fat=1.2, roll=0, light=(-0.5, 0.4, 1.4)),
}
def W_thin(cv, sc): wire(cv, sc, 0.17)
def W_thin_cast(cv, sc): wire(cv, sc, 0.17, fill_fn="cast")
def W_ink_thin(cv, sc): flat(cv, sc, edges=(0.16, 1.0, 0.9))
STYLES = [
    ("R", R_line, "선화(부드럽게)"),
    ("R", R_follow, "선 따라가는 그림자"),
    ("R", R_volume, "입체 그림자"),
    ("R", R_volume2, "입체 그림자 2단 + 반짝임"),
    ("R", R_dark, "입체 그림자 + 검은 몸통"),
    ("RQ", R_volume, "입체 그림자 · 종이 더 크게"),
    ("W", W_thin, "빈 폴리곤(가는 선)"),
    ("W", W_thin_cast, "빈 폴리곤 + 그림자"),
    ("W", S_mix, "종이는 빈 폴리곤, 샤프는 면"),
    ("P", S_flat, "삼각형 면"),
    ("P", S_flat_edges, "삼각형 면 + 흰 이음선"),
    ("P", W_ink_thin, "삼각형 면 + 가는 검은 선"),
    ("P", S_poster, "삼각형 면 3톤"),
    ("P", S_poster2, "2톤(판화)"),
    ("Q", S_poster2, "2톤(판화) · 종이 더 크게"),
    ("Q", S_flat, "삼각형 면 · 종이 더 크게"),
    ("P", S_shadow_pen, "그림자 글꼴(스케치 선)"),
    ("Q", S_shadow_pen, "그림자 글꼴(스케치 선) · 종이 더 크게"),
    ("R", R_shadowfont, "그림자 글꼴(깔끔한 선)"),
]

def masked(img, kind, bgdark=70):
    m = np.zeros((Z, Z), np.uint8); c = Z // 2; r = int(36 * SC)
    if kind == "circle": cv2.circle(m, (c, c), r, 255, -1, cv2.LINE_AA)
    else:
        rr = int(r * 0.42)
        cv2.rectangle(m, (c - r + rr, c - r), (c + r - rr, c + r), 255, -1)
        cv2.rectangle(m, (c - r, c - r + rr), (c + r, c + r - rr), 255, -1)
        for dx in (-1, 1):
            for dy in (-1, 1): cv2.circle(m, (c + dx * (r - rr), c + dy * (r - rr)), rr, 255, -1, cv2.LINE_AA)
    out = np.full((Z, Z, 3), bgdark, np.float32); a = m[..., None] / 255.0
    out = img * a + out * (1 - a)
    return out[c - r - 20:c + r + 20, c - r - 20:c + r + 20].clip(0, 255).astype(np.uint8)

if __name__ == "__main__":
    from PIL import Image, ImageDraw, ImageFont
    OUT = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(OUT, exist_ok=True)
    only = sys.argv[2:] if len(sys.argv) > 2 else None
    scenes = {k: project(build(v)) for k, v in COMPS.items()}
    font = ImageFont.truetype(r"C:\Windows\Fonts\malgunbd.ttf", 22)
    fsm = ImageFont.truetype(r"C:\Windows\Fonts\malgun.ttf", 17)
    cells = []
    for i, (ck, fn, name) in enumerate(STYLES, 1):
        if only and str(i) not in only: continue
        sc = scenes[ck]
        imgs = {}
        for mode, (bg, ink) in (("day", DAY), ("night", NIGHT)):
            cv = Canvas(bg[::-1], ink[::-1]); fn(cv, sc); imgs[mode] = cv.img   # cv2는 BGR
        sq = masked(imgs["day"], "sq"); ci = masked(imgs["day"], "circle"); ni = masked(imgs["night"], "sq")
        S = 250
        cell = np.full((S + 70, S + S // 2 + 110, 3), 70, np.uint8)
        cell[10:10 + S, 10:10 + S] = cv2.resize(sq, (S, S), interpolation=cv2.INTER_AREA)
        cell[10:10 + S // 2, S + 20:S + 20 + S // 2] = cv2.resize(ci, (S // 2, S // 2), interpolation=cv2.INTER_AREA)
        cell[10 + S // 2 + 5:10 + S + 5, S + 20:S + 20 + S // 2] = cv2.resize(ni, (S // 2, S // 2), interpolation=cv2.INTER_AREA)
        small = cv2.resize(sq, (48, 48), interpolation=cv2.INTER_AREA)
        cell[30:78, S + 30 + S // 2:S + 78 + S // 2] = small
        small2 = cv2.resize(ni, (48, 48), interpolation=cv2.INTER_AREA)
        cell[100:148, S + 30 + S // 2:S + 78 + S // 2] = small2
        pil = Image.fromarray(cell[..., ::-1].copy()); d = ImageDraw.Draw(pil)
        d.text((14, S + 22), f"{i}. {name}", font=font, fill=(240, 236, 226))
        cell = np.array(pil)[..., ::-1]
        cells.append(cell)
        cv2.imwrite(os.path.join(OUT, f"v{i:02d}.png"), np.hstack([sq, ni]))
    cols = 3
    h, w = cells[0].shape[:2]
    rows = [np.hstack(cells[r * cols:(r + 1) * cols] + [np.full((h, w, 3), 70, np.uint8)] * (cols - len(cells[r * cols:(r + 1) * cols])))
            for r in range((len(cells) + cols - 1) // cols)]
    sheet = np.vstack(rows)
    cv2.imwrite(os.path.join(OUT, "sheet.png"), sheet)
    print("ok", len(cells))

