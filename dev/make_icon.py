# 사용: python dev/make_icon.py [미리보기.png]
# Scanote 아이콘(1023~): 로우폴리 3톤. 삼각형 그물 종이(오른쪽 아래 귀퉁이 접힘) 위에서 로트링 600 비율 샤프가
# 왼쪽 아래 첫 줄을 쓰기 시작하고, 샤프는 종이를 가로질러 오른쪽 위로 대각선을 채운다.
# 색은 세 가지뿐: 바탕(0) / 중간(0.38) / 잉크(1). 낮: 아주 옅은 베이지 바탕에 검정, 다크 모드: 아주 짙은 회색 바탕에 베이지.
# 장면(3D → 화면 다각형)은 dev/icon_scene.py의 COMPS["P"]·flat_t를 그대로 쓴다(시안 모음 2판 13번).
import math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import icon_scene as S

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "src", "main", "res")
OUT = sys.argv[1] if len(sys.argv) > 1 else "icon_preview.png"
POST = (0.0, 0.38, 1.0)
DAY_BG, DAY_INK = "#F7F2E8", "#1A1A1A"
NIGHT_BG, NIGHT_INK = "#1C1C1C", "#E8DDC7"
TEXT_W, OUTLINE_W, SEAM_W = 0.6, 0.45, 0.12

sc = S.project(S.build(S.COMPS["P"]))

# ---- 그릴 것 목록(그리는 순서 그대로) ----
# ("fill", tone, [다각형…]) / ("line", tone, alpha, width, pts, closed) / ("clip_fill", tone, [자를 다각형…], [다각형…])
items = []
def add_fill(tone, poly):
    if items and items[-1][0] == "fill" and items[-1][1] == tone: items[-1][2].append(poly)   # 같은 톤이 이어지면 한 path로(이음새 없게)
    else: items.append(("fill", tone, [poly]))

paper_polys = []
done_text = False
for o in sc["vis"]:
    if o["grp"] in ("pen", "clip") and not done_text:
        done_text = True
        for ln in sc["lines"]:                                     # 글줄(낱말 토막)
            if not ln["kind"].startswith("dash"): continue
            w = TEXT_W * (1.3 if ln["kind"].endswith("title") else 1.0)
            items.append(("line", 1.0, 0.9, w, sc["to_icon"](ln["P"]), False))
        items.append(("clip_fill", POST[1], paper_polys, [sc["cast"]]))   # 샤프 그림자(종이 위에만)
        # 종이 윤곽(샤프 아래에 깔림)
        m = np.zeros((S.Z, S.Z), np.uint8)
        for q in paper_polys: cv2.fillPoly(m, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
        for c_ in S.contours_of(m, 0.3): items.append(("line", 1.0, 1.0, OUTLINE_W, c_, True))
    if o["grp"] in ("paper", "flap"): paper_polys.append(o["q"])
    add_fill(S.flat_t(o, POST), o["q"])

# ---- 벡터 XML ----
def hexmix(bg, ink, t):
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]; k = [int(ink[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(b[i] + (k[i] - b[i]) * t):02X}" for i in range(3))
def pd(polys, closed=True):
    out = []
    for P in polys:
        out.append("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in P) + ("Z" if closed else ""))
    return "".join(out)

def vector(bg, ink, with_bg, mono=False):
    s = ['<?xml version="1.0" encoding="utf-8"?>',
         '<!-- dev/make_icon.py 로 만든 파일: 고치려면 그 스크립트를 고칠 것 -->',
         '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
         '    android:width="108dp"', '    android:height="108dp"',
         '    android:viewportWidth="108"', '    android:viewportHeight="108">']
    if with_bg: s.append(f'    <path android:fillColor="{bg}" android:pathData="M0,0h108v108h-108z" />')
    def col(t): return "#000000" if mono else hexmix(bg, ink, t)
    def alpha(t, a=1.0): return f' android:fillAlpha="{t * a:.2f}"' if mono else (f' android:fillAlpha="{a:.2f}"' if a < 1 else "")
    for it in items:
        if it[0] == "fill":
            _, t, polys = it
            if mono and t <= 0: continue        # 단색(테마) 아이콘: 바탕색 면은 비움
            c = col(t)
            sa = f' android:strokeAlpha="{t:.2f}"' if mono else ""
            s.append(f'    <path android:fillColor="{c}"{alpha(t)} android:strokeColor="{c}"'
                     f'{sa} android:strokeWidth="{SEAM_W}"'
                     f' android:strokeLineJoin="round" android:pathData="{pd(polys)}" />')
        elif it[0] == "line":
            _, t, a, w, P, closed = it
            c = col(t)
            s.append(f'    <path android:strokeColor="{c}" android:strokeAlpha="{(t * a if mono else a):.2f}" android:strokeWidth="{w:.2f}"'
                     f' android:strokeLineCap="round" android:strokeLineJoin="round" android:pathData="{pd([P], closed)}" />')
        else:
            _, t, clip, polys = it
            c = col(t)
            s.append('    <group>')
            s.append(f'        <clip-path android:pathData="{pd(clip)}" />')
            s.append(f'        <path android:fillColor="{c}"{alpha(t)} android:pathData="{pd(polys)}" />')
            s.append('    </group>')
    s.append('</vector>')
    return "\n".join(s) + "\n"

def write(rel, text):
    p = os.path.join(RES, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8", newline="\n").write(text)

write(os.path.join("drawable", "ic_launcher.xml"), vector(DAY_BG, DAY_INK, True))          # 옛 기기(API 24~25)
write(os.path.join("drawable", "ic_launcher_fg.xml"), vector(DAY_BG, DAY_INK, False))
write(os.path.join("drawable", "ic_launcher_mono.xml"), vector(DAY_BG, DAY_INK, False, mono=True))
write(os.path.join("values", "ic_launcher_colors.xml"),
      f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_bg">{DAY_BG}</color>\n</resources>\n')
write(os.path.join("drawable-anydpi-v26", "ic_launcher.xml"),
      '<?xml version="1.0" encoding="utf-8"?>\n'
      '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
      '    <background android:drawable="@color/ic_launcher_bg" />\n'
      '    <foreground android:drawable="@drawable/ic_launcher_fg" />\n'
      '    <monochrome android:drawable="@drawable/ic_launcher_mono" />\n'
      '</adaptive-icon>\n')
write(os.path.join("drawable-night", "ic_launcher.xml"), vector(NIGHT_BG, NIGHT_INK, True))
write(os.path.join("drawable-night", "ic_launcher_fg.xml"), vector(NIGHT_BG, NIGHT_INK, False))
write(os.path.join("values-night", "ic_launcher_colors.xml"),
      f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_bg">{NIGHT_BG}</color>\n</resources>\n')

# ---- 미리보기: 위 목록을 그대로 그려 본다(벡터와 같은 순서·두께) ----
def render(bg, ink):
    def bgr(h): return np.array([int(h[i:i + 2], 16) for i in (5, 3, 1)], np.float32)
    B, K = bgr(bg), bgr(ink)
    img = np.zeros((S.Z, S.Z, 3), np.float32); img[:] = B
    def put(m, t, a=1.0):
        al = (m.astype(np.float32) / 255 * a)[..., None]
        img[:] = img * (1 - al) + (B + (K - B) * t) * al
    for it in items:
        m = np.zeros((S.Z, S.Z), np.uint8)
        if it[0] == "fill":
            for q in it[2]: cv2.fillPoly(m, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
            cv2.polylines(m, [S.ip(q) for q in it[2]], True, 255, max(1, int(SEAM_W * S.SC)), cv2.LINE_AA, shift=4)
            put(m, it[1])
        elif it[0] == "line":
            _, t, a, w, P, closed = it
            cv2.polylines(m, [S.ip(P)], closed, 255, max(1, int(round(w * S.SC))), cv2.LINE_AA, shift=4); put(m, t, a)
        else:
            cm = np.zeros_like(m)
            for q in it[2]: cv2.fillPoly(cm, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
            for q in it[3]: cv2.fillPoly(m, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
            put(cv2.bitwise_and(m, cm), it[1])
    return img
day, night = render(DAY_BG, DAY_INK), render(NIGHT_BG, NIGHT_INK)
sq, ci, ni = S.masked(day, "sq"), S.masked(day, "circle"), S.masked(night, "sq")
h = sq.shape[0]
pad = np.full((h, 170, 3), 70, np.uint8)
pad[30:126, 37:133] = cv2.resize(sq, (96, 96), interpolation=cv2.INTER_AREA)
pad[160:208, 61:109] = cv2.resize(sq, (48, 48), interpolation=cv2.INTER_AREA)
pad[240:288, 61:109] = cv2.resize(ni, (48, 48), interpolation=cv2.INTER_AREA)
cv2.imwrite(OUT, np.hstack([sq, ci, ni, pad]))
n_paths = sum(1 for it in items)
print("ok", OUT, "items", n_paths)
