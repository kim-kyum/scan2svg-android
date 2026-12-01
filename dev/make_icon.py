# 사용: python dev/make_icon.py [미리보기.png]            → res의 아이콘 파일을 만들고 미리보기를 그린다
#       python dev/make_icon.py --sheet 시안.png          → 색 배합 시안만 모아 그린다(res는 건드리지 않음)
# Scanote 아이콘(1023~): 로우폴리 3톤. 삼각형 그물 종이(오른쪽 아래 귀퉁이 접힘) 위에서 로트링 600 비율 샤프가
# 왼쪽 아래 첫 줄을 쓰기 시작하고, 샤프는 종이를 가로질러 오른쪽 위로 대각선을 채운다.
# 면의 톤은 세 가지: 0(밝음: 종이·샤프 밝은 면) / 0.38(중간: 그림자) / 1(잉크). 아이콘 바탕색은 따로 정한다(배합 SCHEMES).
# 장면(3D → 화면 다각형)은 dev/icon_scene.py의 COMPS["P"]·flat_t를 그대로 쓴다(시안 모음 2판 13번).
import math, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import icon_scene as S

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "src", "main", "res")
POST = (0.0, 0.38, 1.0)
TEXT_W, OUTLINE_W, SEAM_W = 0.6, 0.45, 0.12

def hexmix(a, b, t):
    x = [int(a[i:i + 2], 16) for i in (1, 3, 5)]; y = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x[i] + (y[i] - x[i]) * t):02X}" for i in range(3))

def scheme(bg, paper, ink, mid=None, pshadow=None):
    # bg: 아이콘 바탕 / paper: 톤 0 / mid: 톤 0.38(없으면 paper→ink 38%) / ink: 톤 1 / pshadow: 종이 밑 그림자(없으면 안 그림)
    return dict(bg=bg, paper=paper, ink=ink, mid=mid or hexmix(paper, ink, 0.38), pshadow=pshadow)

# 색 배합 후보(낮, 다크). 지금 쓰는 것은 USE.
SCHEMES = {
    "1. 지금(종이=바탕색)": (scheme("#F7F2E8", "#F7F2E8", "#1A1A1A"), scheme("#1C1C1C", "#1C1C1C", "#E8DDC7")),
    "2. 바탕 진한 베이지 + 밝은 종이": (scheme("#D9CCB0", "#FBF8F2", "#1A1A1A"), scheme("#1C1C1C", "#3B372F", "#E8DDC7")),
    "3. 2번 + 종이 그림자": (scheme("#D9CCB0", "#FBF8F2", "#1A1A1A", pshadow="#B3A585"),
                          scheme("#1C1C1C", "#3B372F", "#E8DDC7", pshadow="#0E0E0E")),
    "4. 바탕 회색(그림자 톤) + 흰 종이": (scheme("#A3A09A", "#FBF8F2", "#1A1A1A", mid="#A3A09A"),
                                scheme("#4A4741", "#1C1C1C", "#E8DDC7", mid="#4A4741")),
    "5. 바탕 잉크색 + 밝은 종이": (scheme("#1A1A1A", "#F7F2E8", "#1A1A1A", mid="#A3A09A"),
                            scheme("#E8DDC7", "#1C1C1C", "#E8DDC7", mid="#6E685E")),
    "6. 흰 종이 + 옅은 베이지 바탕 + 종이 그림자": (scheme("#ECE3D1", "#FFFFFF", "#1A1A1A", pshadow="#D3C7AF"),
                                     scheme("#1C1C1C", "#2E2E2E", "#E8DDC7", pshadow="#0C0C0C")),
}
USE = "2. 바탕 진한 베이지 + 밝은 종이"   # 1025: 사용자가 고름("종이 자체도 배경이랑 대비되면 좋겠다")

# 크기: 1.0 = 동그라미 아이콘의 안전 지대(반지름 33) 안. 1029까지 1.0이었는데 "아이콘에 너무 작게 들어간다"(사용자) →
# 1030에 1.08(샤프 끝이 동그라미 가면 가장자리에 닿음) → 1031부터 1.15("동그라미로는 잘려도 되니까 15%", 사용자):
# 네모(둥근 사각형) 아이콘에서는 다 들어가고, 동그라미 아이콘에서는 샤프 양 끝이 조금 잘린다.
# 1034부터 0.8: 사용자 기준 "보이는 아이콘의 가운데 칸(너비·높이 가운데 약 42%)에 그림의 90%" — 0.7배가 91%, 사용자는 0.8배(81%)를 고름.
FIT = float(os.environ.get("ICON_FIT", "0.8"))
sc = S.project(S.build(dict(S.COMPS["P"], fit=FIT)))

# ---- 그릴 것 목록(그리는 순서 그대로) ----
# ("fill", tone, [다각형…]) / ("line", tone, alpha, width, pts, closed) / ("clip_fill", tone, [자를 다각형…], [다각형…])
# tone: 0·0.38·1 또는 "pshadow"(종이 그림자)
items = []
def add_fill(tone, poly):
    if items and items[-1][0] == "fill" and items[-1][1] == tone: items[-1][2].append(poly)   # 같은 톤이 이어지면 한 path로(이음새 없게)
    else: items.append(("fill", tone, [poly]))

# 종이 밑 그림자: 종이(+귀퉁이) 윤곽을 오른쪽 아래로 민 것(배합에 pshadow가 있을 때만 그림)
_pm = np.zeros((S.Z, S.Z), np.uint8)
for o in sc["vis"]:
    if o["grp"] in ("paper", "flap"): cv2.fillPoly(_pm, [S.ip(o["q"])], 255, cv2.LINE_AA, shift=4)
PAPER_SHADOW = [c_ + np.array([1.0, 1.3]) for c_ in S.contours_of(_pm, 0.3)]
items.append(("fill", "pshadow", PAPER_SHADOW))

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
        for c_ in S.contours_of(_pm, 0.3): items.append(("line", 1.0, 1.0, OUTLINE_W, c_, True))
    if o["grp"] in ("paper", "flap"): paper_polys.append(o["q"])
    add_fill(S.flat_t(o, POST), o["q"])

def color(sch, t):
    if t == "pshadow": return sch["pshadow"]
    return sch["paper"] if t <= 0 else (sch["ink"] if t >= 1 else sch["mid"])

# ---- 벡터 XML ----
def pd(polys, closed=True):
    out = []
    for P in polys:
        out.append("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in P) + ("Z" if closed else ""))
    return "".join(out)

def vector(sch, with_bg, mono=False):
    s = ['<?xml version="1.0" encoding="utf-8"?>',
         '<!-- dev/make_icon.py 로 만든 파일: 고치려면 그 스크립트를 고칠 것 -->',
         '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
         '    android:width="108dp"', '    android:height="108dp"',
         '    android:viewportWidth="108"', '    android:viewportHeight="108">']
    if with_bg: s.append(f'    <path android:fillColor="{sch["bg"]}" android:pathData="M0,0h108v108h-108z" />')
    # 단색(테마) 아이콘: 톤을 불투명도로(잉크 1, 중간 0.38). 종이·밝은 면(톤 0)은 0.12로 살짝 보이게, 종이 그림자는 뺀다
    def mono_a(t): return 0.12 if t == 0 else float(t)
    for it in items:
        if it[0] == "fill":
            _, t, polys = it
            if t == "pshadow" and (mono or not sch["pshadow"]): continue
            c = "#000000" if mono else color(sch, t)
            a = f' android:fillAlpha="{mono_a(t):.2f}" android:strokeAlpha="{mono_a(t):.2f}"' if mono else ""
            s.append(f'    <path android:fillColor="{c}" android:strokeColor="{c}"{a} android:strokeWidth="{SEAM_W}"'
                     f' android:strokeLineJoin="round" android:pathData="{pd(polys)}" />')
        elif it[0] == "line":
            _, t, al, w, P, closed = it
            c = "#000000" if mono else color(sch, t)
            s.append(f'    <path android:strokeColor="{c}" android:strokeAlpha="{(t * al if mono else al):.2f}" android:strokeWidth="{w:.2f}"'
                     f' android:strokeLineCap="round" android:strokeLineJoin="round" android:pathData="{pd([P], closed)}" />')
        else:
            _, t, clip, polys = it
            c = "#000000" if mono else color(sch, t)
            a = f' android:fillAlpha="{t:.2f}"' if mono else ""
            s.append('    <group>')
            s.append(f'        <clip-path android:pathData="{pd(clip)}" />')
            s.append(f'        <path android:fillColor="{c}"{a} android:pathData="{pd(polys)}" />')
            s.append('    </group>')
    s.append('</vector>')
    return "\n".join(s) + "\n"

def write(rel, text):
    p = os.path.join(RES, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8", newline="\n").write(text)

def write_res(day, night):
    write(os.path.join("drawable", "ic_launcher.xml"), vector(day, True))          # 옛 기기(API 24~25)
    write(os.path.join("drawable", "ic_launcher_fg.xml"), vector(day, False))
    write(os.path.join("drawable", "ic_launcher_mono.xml"), vector(day, False, mono=True))
    write(os.path.join("values", "ic_launcher_colors.xml"),
          f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_bg">{day["bg"]}</color>\n</resources>\n')
    write(os.path.join("drawable-anydpi-v26", "ic_launcher.xml"),
          '<?xml version="1.0" encoding="utf-8"?>\n'
          '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
          '    <background android:drawable="@color/ic_launcher_bg" />\n'
          '    <foreground android:drawable="@drawable/ic_launcher_fg" />\n'
          '    <monochrome android:drawable="@drawable/ic_launcher_mono" />\n'
          '</adaptive-icon>\n')
    # 다크 모드판은 전경(fg)과 바탕색만. drawable-night/ic_launcher.xml(바탕까지 그린 옛 기기용)을 두면 안드로이드가 '밤' 한정자를
    # drawable-anydpi-v26보다 먼저 골라 적응형 아이콘 대신 그것을 쓰고, 런처가 작게 줄여 틀 안에 넣는다(1031 태블릿에서 그림이 작게 보임).
    old = os.path.join(RES, "drawable-night", "ic_launcher.xml")
    if os.path.exists(old):
        os.remove(old)
    write(os.path.join("drawable-night", "ic_launcher_fg.xml"), vector(night, False))
    write(os.path.join("values-night", "ic_launcher_colors.xml"),
          f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_bg">{night["bg"]}</color>\n</resources>\n')

# ---- 미리보기: 위 목록을 그대로 그려 본다(벡터와 같은 순서·두께) ----
def render(sch):
    def bgr(h): return np.array([int(h[i:i + 2], 16) for i in (5, 3, 1)], np.float32)
    img = np.zeros((S.Z, S.Z, 3), np.float32); img[:] = bgr(sch["bg"])
    def put(m, col, a=1.0):
        al = (m.astype(np.float32) / 255 * a)[..., None]
        img[:] = img * (1 - al) + bgr(col) * al
    for it in items:
        m = np.zeros((S.Z, S.Z), np.uint8)
        if it[0] == "fill":
            if it[1] == "pshadow" and not sch["pshadow"]: continue
            for q in it[2]: cv2.fillPoly(m, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
            cv2.polylines(m, [S.ip(q) for q in it[2]], True, 255, max(1, int(SEAM_W * S.SC)), cv2.LINE_AA, shift=4)
            put(m, color(sch, it[1]))
        elif it[0] == "line":
            _, t, a, w, P, closed = it
            cv2.polylines(m, [S.ip(P)], closed, 255, max(1, int(round(w * S.SC))), cv2.LINE_AA, shift=4); put(m, color(sch, t), a)
        else:
            cm = np.zeros_like(m)
            for q in it[2]: cv2.fillPoly(cm, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
            for q in it[3]: cv2.fillPoly(m, [S.ip(q)], 255, cv2.LINE_AA, shift=4)
            put(cv2.bitwise_and(m, cm), color(sch, it[1]))
    return img

def strip(day, night):
    sq, ci, ni = S.masked(render(day), "sq"), S.masked(render(day), "circle"), S.masked(render(night), "sq")
    h = sq.shape[0]
    pad = np.full((h, 170, 3), 70, np.uint8)
    pad[30:126, 37:133] = cv2.resize(sq, (96, 96), interpolation=cv2.INTER_AREA)
    pad[160:208, 61:109] = cv2.resize(sq, (48, 48), interpolation=cv2.INTER_AREA)
    pad[240:288, 61:109] = cv2.resize(ni, (48, 48), interpolation=cv2.INTER_AREA)
    return np.hstack([sq, ci, ni, pad])

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--sheet":
        from PIL import Image, ImageDraw, ImageFont
        font = ImageFont.truetype(r"C:\Windows\Fonts\malgunbd.ttf", 40)
        rows = []
        for name, (d, n) in SCHEMES.items():
            st = strip(d, n)
            st = cv2.resize(st, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            lab = np.full((60, st.shape[1], 3), 70, np.uint8)
            pil = Image.fromarray(lab[..., ::-1].copy()); ImageDraw.Draw(pil).text((12, 6), name, font=font, fill=(240, 236, 226))
            rows += [np.array(pil)[..., ::-1], st]
        cv2.imwrite(sys.argv[2], np.vstack(rows))
        print("ok sheet", sys.argv[2])
    else:
        OUT = sys.argv[1] if len(sys.argv) > 1 else "icon_preview.png"
        day, night = SCHEMES[USE]
        write_res(day, night)
        cv2.imwrite(OUT, strip(day, night))
        print("ok", OUT, "items", len(items))
