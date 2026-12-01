"""입체 펴기(3차원 모델): 찍힌 종이를 '한 방향으로만 휜 판'으로 보고, 카메라와 종이의 자세·초점거리·휜 모양을 함께 맞춘다.

종이 좌표 (X, Y) — 종이 위의 점. 휜 종이는 Z = g(X) (가로로 휨) 또는 Z = g(Y) (세로로 휨)인 면이다.
  g(t) = c2·t² + c3·t³ + c4·t⁴   (1차·상수 항은 종이 자세(기울기·위치)가 대신한다)
카메라: 점 P(종이 좌표) → 카메라 좌표 R·P + T → 화면 (f·x/z + cx, f·y/z + cy).

맞추는 근거(모두 '종이 위에서 곧고 가로·세로'인 것):
  - 종이 테두리 네 변: 위 변의 점들은 Y가 같고, 아래 변도 Y가 같고, 왼쪽·오른쪽 변은 X가 같다.
  - 글자 줄·가로 괘선: 한 줄의 점들은 Y가 같다.  세로 괘선: X가 같다.
화면의 점마다 그 점을 지나는 빛줄기가 모델 면과 만나는 곳(X, Y)을 구해(뉴턴법), 위 조건이 어긋난 정도를 줄인다
(레벤버그-마쿼트 최소제곱, 크게 벗어난 점은 가볍게). 이렇게 휜 모양 g를 알면, 휜 면을 따라 잰 길이(호의 길이)로
가로를 다시 놓아 종이를 '완전히' 편다. 테두리 네 변이 출력의 네 변이 되므로 종이 모서리에 딱 맞게 잘린다.
"""
import math

import cv2
import numpy as np

NSH = 3  # 휜 모양 계수 수(c2, c3, c4)


def _rot(rv):
    R, _ = cv2.Rodrigues(np.asarray(rv, np.float64).reshape(3, 1))
    return R


def _g(c, t):  # 호너 방식(거듭제곱보다 훨씬 빠르다)
    return t * t * (c[0] + t * (c[1] + t * c[2]))


def _dg(c, t):
    return t * (2 * c[0] + t * (3 * c[1] + t * (4 * c[2])))


class Model:
    """p = [rx, ry, rz, tx, ty, log f, c2, c3, c4],  tz는 고정(크기 맞춤의 기준)"""

    def __init__(self, p, tz, cx, cy, axis):
        self.p = np.asarray(p, np.float64)
        self.tz, self.cx, self.cy, self.axis = tz, cx, cy, axis

    def parts(self, p=None):
        p = self.p if p is None else p
        return _rot(p[0:3]), np.array([p[3], p[4], self.tz]), math.exp(p[5]), p[6:6 + NSH]

    def backproject(self, uv, p=None):
        """화면 점들 → 모델 면 위의 (X, Y). 빛줄기가 면을 못 만나면 nan."""
        R, T, f, c = self.parts(p)
        d = np.stack([(uv[:, 0] - self.cx) / f, (uv[:, 1] - self.cy) / f, np.ones(len(uv))], 1)
        a = d @ R          # = Rᵀ d  (줄마다)
        b = R.T @ T
        # 평면(Z=0)과 만나는 곳에서 시작해 Z = g(·) 면으로 뉴턴법
        lam = b[2] / np.where(np.abs(a[:, 2]) < 1e-9, 1e-9, a[:, 2])
        k = 0 if self.axis == 0 else 1
        for _ in range(6):
            t = lam * a[:, k] - b[k]
            F = lam * a[:, 2] - b[2] - _g(c, t)
            dF = a[:, 2] - _dg(c, t) * a[:, k]
            lam = lam - F / np.where(np.abs(dF) < 1e-9, 1e-9, dF)
        X = lam * a[:, 0] - b[0]
        Y = lam * a[:, 1] - b[1]
        bad = ~np.isfinite(X) | ~np.isfinite(Y) | (lam <= 0)
        X[bad] = np.nan
        Y[bad] = np.nan
        return X, Y

    def project(self, X, Y, p=None):
        R, T, f, c = self.parts(p)
        Z = _g(c, X if self.axis == 0 else Y)
        P = np.stack([X, Y, Z], -1) @ R.T + T
        return f * P[..., 0] / P[..., 2] + self.cx, f * P[..., 1] / P[..., 2] + self.cy


class Groups:
    """근거 묶음을 한 배열로 모아 둔 것(묶음마다 따로 계산하면 느리다)"""

    def __init__(self, groups, quad):
        self.pts = np.vstack([np.asarray(quad, np.float64)] + [g[0] for g in groups])
        self.gid = np.concatenate([np.full(len(g[0]), k) for k, g in enumerate(groups)])
        self.useY = np.concatenate([np.full(len(g[0]), g[1] == 0) for g in groups])
        self.w = np.concatenate([np.full(len(g[0]), float(g[2])) for g in groups])
        self.G = len(groups)
        self.n = len(self.gid)


def _residuals(model, p, gr, scale):
    """gr: Groups. 한 묶음의 점들은 Y(또는 X)가 같아야 한다. 돌려주는 값: 잔차 벡터(대략 px)."""
    X, Y = model.backproject(gr.pts, p)
    # 크기 기준: 네 꼭짓점을 모델 면에 올린 종이 폭. 잔차를 이것으로 나눠, 종이를 한 점으로 쪼그라뜨려 오차를 없애는 꼼수를 막는다
    Xq, Yq, X, Y = X[:4], Y[:4], X[4:], Y[4:]
    wq = 0.5 * (math.hypot(Xq[1] - Xq[0], Yq[1] - Yq[0]) + math.hypot(Xq[2] - Xq[3], Yq[2] - Yq[3]))
    if not np.isfinite(wq) or wq < 1e-6:
        return np.full(gr.n, 40.0)
    v = np.where(gr.useY, Y, X)
    ok = np.isfinite(v)
    v0 = np.where(ok, v, 0.0)
    cnt = np.bincount(gr.gid, weights=ok.astype(np.float64), minlength=gr.G)
    mean = np.bincount(gr.gid, weights=v0, minlength=gr.G) / np.maximum(cnt, 1)
    # 빛줄기가 면을 못 만나는 점은 크게 틀린 것으로(0으로 두면 맞춤이 그쪽으로 도망간다)
    return np.where(ok, (v0 - mean[gr.gid]) * (scale / wq), 40.0) * gr.w


def _lm(model, groups, scale, free, prior, iters=40):
    """레벤버그-마쿼트(수치 미분) + 휴버 무게. free: 바꿀 수 있는 계수 번호. prior: [(번호, 중심, 무게)]"""
    p = model.p.copy()

    def full_res(pp):
        r = _residuals(model, pp, groups, scale)
        pr = [w_ * (pp[i] - c0) for i, c0, w_ in prior]
        return r, np.array(pr)

    r, pr = full_res(p)
    mu = 1e-2
    hub = None
    for _ in range(iters):
        med = float(np.median(np.abs(r))) + 0.3
        hub = 2.5 * med
        wts = np.where(np.abs(r) <= hub, 1.0, hub / np.maximum(np.abs(r), 1e-9))
        sw = np.sqrt(wts)
        rr = np.concatenate([r * sw, pr])
        J = np.zeros((len(rr), len(free)))
        for j, i in enumerate(free):
            h = 1e-5 * max(1.0, abs(p[i]))
            q = p.copy()
            q[i] += h
            r2, pr2 = full_res(q)
            J[:, j] = (np.concatenate([r2 * sw, pr2]) - rr) / h
        A = J.T @ J
        g = J.T @ rr
        improved = False
        for _ in range(8):
            try:
                # 거의 영향이 없는 계수(대각이 0에 가까움)가 터무니없이 크게 움직이지 않게 바닥값을 둔다
                dA = np.diag(A)
                step = -np.linalg.solve(A + mu * np.diag(np.maximum(dA, 1e-6 * dA.max() + 1e-9)), g)
            except np.linalg.LinAlgError:
                mu *= 10
                continue
            q = p.copy()
            q[free] += step
            r2, pr2 = full_res(q)
            c_old = float(np.sum((r * sw) ** 2) + np.sum(pr ** 2))
            c_new = float(np.sum((r2 * sw) ** 2) + np.sum(pr2 ** 2))
            if np.isfinite(c_new) and c_new < c_old:
                p, r, pr = q, r2, pr2
                mu = max(mu / 3, 1e-6)
                improved = True
                break
            mu *= 4
        if not improved or np.max(np.abs(step)) < 1e-7:
            break
    model.p = p
    return r


def edge_points(gray, quad, n=90, rfrac=0.035):
    """종이 네 변(위·오른쪽·아래·왼쪽) 각각의 실제 경계점들(휘었으면 휜 대로). 변이 사진 밖이면 빈 배열.
    꼭짓점을 이은 곧은 선에 수직으로 밝기 단면을 떠, 안쪽으로 밝아지는 가장 센 곳을 경계로 본다."""
    H, W = gray.shape[:2]
    ctr = quad.mean(0)
    R = max(14, int(rfrac * max(H, W)))
    ts = np.arange(-R, R + 1, dtype=np.float32)
    out = []
    for i in range(4):
        a, b = quad[i].astype(np.float32), quad[(i + 1) % 4].astype(np.float32)
        L = float(np.linalg.norm(b - a))
        d = (b - a) / max(L, 1e-6)
        nrm = np.array([-d[1], d[0]], np.float32)
        if (ctr - a) @ nrm < 0:
            nrm = -nrm
        tt = np.linspace(0.04, 0.96, n, dtype=np.float32)
        base = a[None] + tt[:, None] * (b - a)[None]
        gx = base[:, None, 0] + ts[None] * nrm[0]
        gy = base[:, None, 1] + ts[None] * nrm[1]
        prof = cv2.remap(gray, gx, gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        # 종이 경계는 '계단'(바깥은 계속 어둡고 안은 계속 밝음)이고, 상자 선·글자는 '골짜기'(양쪽 다 밝음)다.
        # 그래서 몇 px 떨어진 안쪽 평균 − 바깥쪽 평균이 가장 큰 곳을 찾고, 그 둘레에서 기울기가 가장 센 곳으로 다듬는다
        cs = np.concatenate([np.zeros((len(prof), 1), np.float32), np.cumsum(prof, 1)], 1)
        a0, a1 = 3, 13
        nT = prof.shape[1]
        jj = np.arange(a1, nT - a1)
        inner = (cs[:, jj + a1 + 1] - cs[:, jj + a0]) / (a1 - a0 + 1)
        outer = (cs[:, jj - a0 + 1] - cs[:, jj - a1]) / (a1 - a0 + 1)
        step = inner - outer
        js = jj[step.argmax(1)]
        ok = step.max(1) > 15
        g = np.zeros_like(prof)
        g[:, 1:-1] = prof[:, 2:] - prof[:, :-2]
        j = np.array([js[k] - 3 + int(np.argmax(g[k, js[k] - 3:js[k] + 4])) for k in range(len(js))])
        off = ts[j]
        pts = base + off[:, None] * nrm[None]
        inside = (pts[:, 0] > 4) & (pts[:, 0] < W - 5) & (pts[:, 1] > 4) & (pts[:, 1] < H - 5)
        ok &= inside
        # 매끈한 곡선(3차)에서 크게 벗어난 점(그림자·옆 물건)을 뺀다
        for _ in range(3):
            if ok.sum() < 12:
                break
            cf = np.polyfit(tt[ok], off[ok], 3)
            res = np.abs(np.polyval(cf, tt) - off)
            mad = float(np.median(res[ok])) + 0.7
            ok &= res < max(3.0 * mad, 2.0)
        out.append(pts[ok] if ok.sum() >= 12 else np.zeros((0, 2), np.float32))
    return out


def fit(img_shape, quad, edges, htr, vtr, f0=None, log=print, c0=None, full_max=None):
    """모델을 맞춘다. 돌려주는 값: dict(model, ext=(Xl, Xr, Yt, Yb), curved=휜 정도(종이 폭 대비), cost들) 또는 None.
    c0: 광축 위치(px, 잘라 낸 원본이면 원래 사진의 가운데). full_max: 잘라 내기 전 사진의 긴 변(초점거리 어림용)."""
    H, W = img_shape[:2]
    cx, cy = c0 if c0 is not None else (W / 2.0, H / 2.0)
    f0 = f0 or 0.8 * (full_max or max(W, H))
    tl, tr, br, bl = [np.asarray(q, np.float64) for q in quad]
    wA = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    hA = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    r = hA / wA
    obj = np.array([[-0.5, -r / 2, 0], [0.5, -r / 2, 0], [0.5, r / 2, 0], [-0.5, r / 2, 0]], np.float64)
    K = np.array([[f0, 0, cx], [0, f0, cy], [0, 0, 1]])
    ok, rv, tv = cv2.solvePnP(obj, np.asarray(quad, np.float64), K, None, flags=cv2.SOLVEPNP_IPPE)
    if not ok:
        return None
    rv, tv = rv.ravel(), tv.ravel()
    if tv[2] <= 0:
        return None
    scale = wA  # 종이 폭 1 = wA px 쯤
    # 근거 묶음: 변(무게 크게 — 종이 모양 그 자체), 글자 줄, 세로 선
    groups = []
    names = ("위", "오른쪽", "아래", "왼쪽")
    for i, e in enumerate(edges):
        if len(e) >= 12:
            groups.append((e.astype(np.float64), 0 if i in (0, 2) else 1, 1.5))
    n_edge = len(groups)
    def thin(t, k=10):  # 줄마다 점은 많아야 k개(골고루) — 계산을 가볍게
        t = np.asarray(t, np.float64)
        return t if len(t) <= k else t[np.linspace(0, len(t) - 1, k).round().astype(int)]
    for t in htr:
        if len(t) >= 3:
            groups.append((thin(t), 0, 1.0))
    for t in vtr:
        if len(t) >= 3:
            groups.append((thin(t), 1, 1.0))
    if len(groups) < 3:
        return None
    groups = Groups(groups, quad)
    best = None
    prior = [(5, math.log(f0), 0.6 * scale / 10)]  # 초점거리는 어림값 둘레로(약하게)
    # 1) 평면으로 자세·초점만(휜 방향과 상관없어 한 번만)  2) 가로·세로 휨을 각각 맞춰 더 잘 맞는 쪽
    m0 = Model(np.r_[rv, tv[:2], math.log(f0), np.zeros(NSH)], tv[2], cx, cy, 0)
    m0.quad = np.asarray(quad, np.float64)
    r_plane = _lm(m0, groups, scale, free=list(range(6)), prior=prior, iters=20)
    p_plane = m0.p.copy()
    for axis in (0, 1):
        m = Model(p_plane.copy(), tv[2], cx, cy, axis)
        m.quad = m0.quad
        prior2 = prior + [(6 + k, 0.0, 0.02 * scale) for k in range(NSH)]  # 휜 모양은 근거가 있을 때만
        r_curv = _lm(m, groups, scale, free=list(range(6 + NSH)), prior=prior2, iters=40)
        c_plane = float(np.sqrt(np.mean(np.minimum(np.abs(r_plane), 8.0) ** 2)))
        c_curv = float(np.sqrt(np.mean(np.minimum(np.abs(r_curv), 8.0) ** 2)))
        if best is None or c_curv < best["cost"]:
            best = dict(model=m, cost=c_curv, cost_plane=c_plane, p_plane=p_plane, axis=axis)
    m = best["model"]
    # 종이 테두리(모델 좌표): 변의 점들의 평균 위치. 변이 없으면(사진 밖) 꼭짓점 사각형으로
    Xc, Yc = m.backproject(np.asarray(quad, np.float64))
    ext = [np.nanmin(Xc[[0, 3]]), np.nanmax(Xc[[1, 2]]), np.nanmin(Yc[[0, 1]]), np.nanmax(Yc[[2, 3]])]
    for i, e in enumerate(edges):
        if len(e) >= 12:
            X, Y = m.backproject(e.astype(np.float64))
            v = np.nanmedian(Y if i in (0, 2) else X)
            ext[{0: 2, 1: 1, 2: 3, 3: 0}[i]] = float(v)
    Xl, Xr, Yt, Yb = ext
    if not all(np.isfinite(ext)) or Xr - Xl <= 0 or Yb - Yt <= 0:
        return None
    # 경계 바로 바깥(책상)이 실처럼 남지 않게 폭의 0.25%만큼 안쪽으로
    ins = 0.0025 * (Xr - Xl)
    Xl, Xr, Yt, Yb = Xl + ins, Xr - ins, Yt + ins, Yb - ins
    # 휜 정도: 펼친 길이 방향으로 g의 '활꼴 높이'(양 끝을 이은 직선에서 가장 먼 곳) / 종이 폭
    lo, hi = (Xl, Xr) if m.axis == 0 else (Yt, Yb)
    c = m.parts()[3]
    tt = np.linspace(lo, hi, 101)
    gg = _g(c, tt)
    chord = gg[0] + (gg[-1] - gg[0]) * (tt - lo) / (hi - lo)
    sag = float(np.max(np.abs(gg - chord))) / (Xr - Xl)
    log(f"    (입체 모델: {'가로' if m.axis == 0 else '세로'}로 휨, 활꼴 높이 {100 * sag:.2f}%, 오차 평면 {best['cost_plane']:.2f}"
        f"→휨 {best['cost']:.2f}px, 초점 {math.exp(m.p[5]) / max(W, H):.2f}×긴변, 변 {n_edge}개·줄 {groups.G - n_edge}개)")
    return dict(model=m, ext=(Xl, Xr, Yt, Yb), curved=sag, cost=best["cost"], cost_plane=best["cost_plane"], scale=scale,
                n_edge=n_edge)


def unwarp(img, res, max_side=2400, st=8):
    """맞춘 모델로 종이를 편다(휜 면을 따라 잰 길이로). 돌려주는 값: (편 그림, (가로, 세로) 비율 근거 길이)."""
    m = res["model"]
    Xl, Xr, Yt, Yb = res["ext"]
    c = m.parts()[3]
    # 휜 방향의 호의 길이 표
    lo, hi = (Xl, Xr) if m.axis == 0 else (Yt, Yb)
    tt = np.linspace(lo, hi, 2001)
    ds = np.sqrt(1 + _dg(c, tt) ** 2)
    S = np.concatenate([[0], np.cumsum((ds[1:] + ds[:-1]) / 2 * np.diff(tt))])
    if m.axis == 0:
        Wu, Hu = S[-1], Yb - Yt
    else:
        Wu, Hu = Xr - Xl, S[-1]
    k = res["scale"] / (Xr - Xl)            # 출력 px / 종이 단위 (폭을 찍힌 폭쯤으로)
    if max(Wu, Hu) * k > max_side:
        k = max_side / max(Wu, Hu)
    Wo, Ho = int(round(Wu * k)), int(round(Hu * k))
    gxo = np.arange(0, Wo + st, st, dtype=np.float64)
    gyo = np.arange(0, Ho + st, st, dtype=np.float64)
    if m.axis == 0:
        X = np.interp(gxo / k, S, tt)
        Y = Yt + gyo / k
    else:
        X = Xl + gxo / k
        Y = np.interp(gyo / k, S, tt)
    XX, YY = np.meshgrid(X, Y)
    U, V = m.project(XX, YY)
    xs = np.arange(Wo, dtype=np.float32) / st
    ys = np.arange(Ho, dtype=np.float32) / st
    Xg, Yg = np.meshgrid(xs, ys)
    mx = cv2.remap(U.astype(np.float32), Xg, Yg, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    my = cv2.remap(V.astype(np.float32), Xg, Yg, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    shrink = k < 0.9 * res["scale"] / (Xr - Xl)
    out = cv2.remap(img, mx, my, cv2.INTER_AREA if shrink else cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out, (Wu, Hu)
