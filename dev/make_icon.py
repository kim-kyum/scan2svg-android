# 사용: python dev/make_icon.py [미리보기.png]`n# Scanote 아이콘: 비스듬히 놓인 종이 + 그 위에 쓰는 펜.
# 같은 도형으로 벡터 XML(전경·단색·옛 기기용)과 미리보기 PNG를 만든다.
import math, os, sys
import numpy as np, cv2

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "src", "main", "res")
OUT = sys.argv[1] if len(sys.argv) > 1 else "icon_preview.png"

BG = "#2E5BDA"
SHADOW = "#2149B5"
PAPER = "#FFFFFF"
LINE = "#8C9BBF"
PEN = "#F08C00"
PEN_DARK = "#C76F00"
NIB = "#263238"

# 종이(평행사변형): A 왼쪽 아래, u 가로, v 세로
A = np.array([29.0, 76.5]); u = np.array([36.0, -7.0]); v = np.array([10.0, -26.0])
def P(s, t): return A + s * u + t * v
paper = [P(0, 0), P(1, 0), P(1, 1), P(0, 1)]
shadow = [p + np.array([2.0, 3.0]) for p in paper]
lines = [((0.12, 0.72), (0.88, 0.72)), ((0.12, 0.52), (0.88, 0.52)), ((0.12, 0.32), (0.55, 0.32))]

# 펜: 끝이 마지막 줄 끝에 닿고 오른쪽 위로 기울어짐
tip = P(0.55, 0.32)
d = np.array([0.30, -1.0]); d /= np.linalg.norm(d)
n = np.array([-d[1], d[0]])            # 옆 방향
W = 5.0                                 # 몸통 반폭
L_NIB, L_BODY = 9.0, 30.0
def at(a, b): return tip + a * d + b * n
nib = [at(0.6, 0), at(L_NIB, W), at(L_NIB, -W)]
nib_point = [tip, at(2.6, 1.3), at(2.6, -1.3)]  # 아주 끝은 더 진하게(같은 색이면 생략)
body = [at(L_NIB, W), at(L_NIB + L_BODY, W)]
for k in range(1, 12):                  # 둥근 윗머리
    a = math.pi * k / 12
    body.append(tip + (L_NIB + L_BODY) * d + W * (math.cos(a) * n + math.sin(a) * d))
body.append(at(L_NIB + L_BODY, -W)); body.append(at(L_NIB, -W))
grip = [at(L_NIB, W), at(L_NIB + 6, W), at(L_NIB + 6, -W), at(L_NIB, -W)]
clip = [at(L_NIB + 17, -W + 0.2), at(L_NIB + L_BODY + 2, -W + 0.2),
        at(L_NIB + L_BODY + 2, -W + 2.4), at(L_NIB + 17, -W + 2.4)]

def path(pts):
    return "M" + " L".join(f"{p[0]:.2f},{p[1]:.2f}" for p in pts) + "Z"
def line_path(seg):
    a, b = P(*seg[0]), P(*seg[1])
    return f"M{a[0]:.2f},{a[1]:.2f} L{b[0]:.2f},{b[1]:.2f}"

def fills(include_bg):
    out = []
    if include_bg: out.append((BG, "M0,0h108v108h-108z"))
    out += [(SHADOW, path(shadow)), (PAPER, path(paper))]
    return out

def vector(parts, strokes, bg=False, mono=False):
    s = ['<?xml version="1.0" encoding="utf-8"?>',
         '<!-- dev/make_icon.py 로 만든 파일: 고치려면 그 스크립트를 고칠 것 -->',
         '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
         '    android:width="108dp"', '    android:height="108dp"',
         '    android:viewportWidth="108"', '    android:viewportHeight="108">']
    for col, pd in parts:
        s.append(f'    <path android:fillColor="{col}" android:pathData="{pd}" />')
    for col, pd, w in strokes:
        s.append(f'    <path android:strokeColor="{col}" android:strokeWidth="{w}" '
                 f'android:strokeLineCap="round" android:strokeLineJoin="round" android:pathData="{pd}" />')
    s.append('</vector>')
    return "\n".join(s) + "\n"

pen_parts = [(PEN, path(body)), (PEN_DARK, path(grip)), (PEN_DARK, path(clip)), (NIB, path(nib))]
line_strokes = [(LINE, line_path(sg), 2.8) for sg in lines]

def full(bg):
    # 종이 → 줄 → 펜 순서로 그리기 위해 줄을 채움 도형 사이에 넣음
    s = vector(fills(bg), [], bg).replace('</vector>\n', '')
    for col, pd, w in line_strokes:
        s += (f'    <path android:strokeColor="{col}" android:strokeWidth="{w}" '
              f'android:strokeLineCap="round" android:pathData="{pd}" />\n')
    for col, pd in pen_parts:
        s += f'    <path android:fillColor="{col}" android:pathData="{pd}" />\n'
    return s + '</vector>\n'

# 단색(테마 아이콘): 종이 테두리 + 줄 + 펜 실루엣
def mono():
    s = vector([], [("#000000", path(paper), 3.0)]).replace('</vector>\n', '')
    for _, pd, w in line_strokes:
        s += (f'    <path android:strokeColor="#000000" android:strokeWidth="{w}" '
              f'android:strokeLineCap="round" android:pathData="{pd}" />\n')
    s += f'    <path android:fillColor="#000000" android:pathData="{path(body)}" />\n'
    s += f'    <path android:fillColor="#000000" android:pathData="{path(nib)}" />\n'
    return s + '</vector>\n'

def write(rel, text):
    p = os.path.join(RES, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8", newline="\n").write(text)

write(r"drawable\ic_launcher.xml", full(True))            # 옛 기기(API 24~25)
write(r"drawable\ic_launcher_fg.xml", full(False))
write(r"drawable\ic_launcher_mono.xml", mono())
write(r"values\ic_launcher_colors.xml",
      '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
      f'    <color name="ic_launcher_bg">{BG}</color>\n</resources>\n')
write(r"drawable-anydpi-v26\ic_launcher.xml",
      '<?xml version="1.0" encoding="utf-8"?>\n'
      '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
      '    <background android:drawable="@color/ic_launcher_bg" />\n'
      '    <foreground android:drawable="@drawable/ic_launcher_fg" />\n'
      '    <monochrome android:drawable="@drawable/ic_launcher_mono" />\n'
      '</adaptive-icon>\n')

# ---- 미리보기 PNG: 둥근 사각형·원 마스크, 큰 것·작은 것 ----
def hexc(h): h = h.lstrip("#"); return tuple(int(h[i:i+2], 16) for i in (4, 2, 0))
SC = 8; Z = 108 * SC
def poly(img, pts, col):
    cv2.fillPoly(img, [np.round(np.array(pts) * SC * 16).astype(np.int32)], hexc(col), cv2.LINE_AA, shift=4)
def seg(img, sg, col, w):
    a, b = P(*sg[0]), P(*sg[1])
    cv2.line(img, tuple(np.round(a * SC * 16).astype(int)), tuple(np.round(b * SC * 16).astype(int)),
             hexc(col), int(w * SC), cv2.LINE_AA, shift=4)
img = np.zeros((Z, Z, 3), np.uint8); img[:] = hexc(BG)
poly(img, shadow, SHADOW); poly(img, paper, PAPER)
for sg in lines: seg(img, sg, LINE, 2.8)
for col, pts in [(PEN, body), (PEN_DARK, grip), (PEN_DARK, clip), (NIB, nib)]: poly(img, pts, col)

def masked(kind):
    m = np.zeros((Z, Z), np.uint8)
    c = Z // 2; r = int(36 * SC)         # 보이는 영역 72dp
    if kind == "circle": cv2.circle(m, (c, c), r, 255, -1, cv2.LINE_AA)
    else:
        rr = int(r * 0.42)
        cv2.rectangle(m, (c - r + rr, c - r), (c + r - rr, c + r), 255, -1)
        cv2.rectangle(m, (c - r, c - r + rr), (c + r, c + r - rr), 255, -1)
        for dx in (-1, 1):
            for dy in (-1, 1):
                cv2.circle(m, (c + dx * (r - rr), c + dy * (r - rr)), rr, 255, -1, cv2.LINE_AA)
    out = np.full((Z, Z, 3), 245, np.uint8)
    a = (m[..., None] / 255.0)
    out = (img * a + out * (1 - a)).astype(np.uint8)
    return out[c - r - 20:c + r + 20, c - r - 20:c + r + 20]

sq, ci = masked("squircle"), masked("circle")
h = sq.shape[0]
small = cv2.resize(sq, (96, 96), interpolation=cv2.INTER_AREA)
pad = np.full((h, 140, 3), 245, np.uint8); pad[20:116, 22:118] = small
cv2.imwrite(OUT, np.hstack([sq, ci, pad]))
print("ok", OUT)
