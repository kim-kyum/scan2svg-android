"""PC 검사용 가짜 수식 엔진: CI(onnxruntime)에서 실제 모델이 낸 결과(상자·LaTeX)를 그대로 돌려준다."""
import json
import sys

V = "/home/claude/work/vend"
sys.path[:0] = [V + "/ziamath", V + "/ziafont", V + "/latex2mathml"]


class FakeMath:
    font = "/home/claude/work/gf/ofl/stixtwomath/STIXTwoMath-Regular.ttf"

    def __init__(self, report, image):
        r = json.load(open(report))
        self.items = next(im for im in r["images"] if im["image"] == image)["formulas"]
        self.last = None

    def find(self, bgr):
        return [tuple(f["box"]) + (f["score"], f["kind"]) for f in self.items]

    def read(self, crop):
        # 직전 find의 상자 순서와 같은 순서로 불린다는 보장이 없어, 크기가 같은 것을 고른다
        b = self.box
        best = min(self.items, key=lambda f: sum(abs(f["box"][i] - b[i]) for i in range(4)))
        return best["latex"]
