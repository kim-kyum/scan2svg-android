"""한국어 문맥 검사: 낱말 사전 + 어절 빈도 + 음절 이음 확률로 'OCR이 읽은 낱말이 말이 되는가'를 본다.

OCR은 닮은 글자(일/일, 묘/요, 했/햇)를 잘못 읽곤 한다. 여기서는
  1) 낱말(어절)을 아는가: 어절 빈도 목록, 또는 사전 낱말 + 조사, 또는 용언 줄기 + 어미로 풀리는가
  2) 모르면, 닮은 글자 하나를 바꾼 후보 가운데 아는 낱말을 찾는다(자모 단위: ㅓ↔ㅕ, ㄷ↔ㄹ, 받침 있음↔없음 …)
  3) 후보는 실제로 그려 원본 잉크와 겹쳐 보고(scan2svg 쪽에서), 겹침이 거의 같거나 더 좋을 때만 바꾼다
자료: ko_lex.txt.gz (ci/build_lexicon.py로 만든다)
"""
import gzip
import math
import os
import re

_LEX = None

# 흔한 조사(긴 것부터 맞춰 본다)
JOSA = sorted(set("""이 가 은 는 을 를 의 에 에서 에게 께 한테 로 으로 와 과 도 만 까지 부터 보다 처럼 마다 이나 나 이든 든
라도 이라도 조차 마저 밖에 이며 며 이고 고 에는 에서는 으로는 로는 와는 과는 에도 에서도 으로도 로도 이랑 랑 이야 야 이다 입니다
이에요 예요 이었다 였다 이었습니다 였습니다 에게서 한테서 으로서 로서 으로써 로써 의해 에의 과의 와의 만의 까지의 부터의 에서의
께서 께서는 이라는 라는 이란 란 이라고 라고 같이 대로 뿐 이랑은 만큼 처럼은""".split()), key=len, reverse=True)

# 흔한 어미(용언 줄기 뒤). 줄여 쓴 꼴(해, 했다)은 어절 빈도 목록이 대신 맡는다
NOUN_SUF = set("당부실별용형적식성자들님씨간내외상중후전권표장층생원비율량값점도")
EOMI = sorted(set("""다 고 며 면 서 니 지 게 기 음 ㅁ ㄴ ㄹ 는 은 을 던 도록 려고 려면 러 자 네 나 냐 죠 지요 어 아 어서 아서 어도 아도
었다 았다 었고 았고 었던 았던 었으며 았으며 습니다 ㅂ니다 습니까 ㅂ니까 십시오 세요 으세요 시오 으며 으면 으니 으려고 으러
는다 ㄴ다 는데 은데 ㄴ데 으나 지만 거나 겠다 겠습니다 았습니다 었습니다 기에 기로 기도 기는 음을 음은 을까 ㄹ까 을지 ㄹ지
는지 은지 ㄴ지 다가 다는 다고 라고 자고 냐고 도록 듯 듯이 므로 으므로 어야 아야 어요 아요 어라 아라 거든 는가 은가""".split()),
              key=len, reverse=True)

# 닮은 자모(인쇄체에서 OCR이 헷갈리는 것)
CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = [""] + list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")


def _pairs(s):
    d = {}
    for grp in s.split():
        a, b = grp.split("-")
        d.setdefault(a, set()).add(b)
        d.setdefault(b, set()).add(a)
    return d


CHO_SIM = _pairs("ㄱ-ㅋ ㄱ-ㄲ ㄷ-ㅌ ㄷ-ㄸ ㄷ-ㄹ ㄹ-ㅌ ㄴ-ㄷ ㅂ-ㅍ ㅂ-ㅃ ㅂ-ㅁ ㅁ-ㅇ ㅅ-ㅈ ㅈ-ㅊ ㅅ-ㅆ ㅈ-ㅉ ㅆ-ㅉ ㅇ-ㅎ ㅊ-ㅎ ㄱ-ㄴ")
JUNG_SIM = _pairs("ㅏ-ㅑ ㅓ-ㅕ ㅗ-ㅛ ㅜ-ㅠ ㅐ-ㅒ ㅔ-ㅖ ㅐ-ㅔ ㅏ-ㅐ ㅓ-ㅔ ㅡ-ㅢ ㅣ-ㅢ ㅘ-ㅙ ㅝ-ㅞ ㅚ-ㅙ ㅗ-ㅚ ㅜ-ㅟ ㅡ-ㅜ ㅡ-ㅗ ㅑ-ㅒ ㅕ-ㅖ ㅏ-ㅣ ㅓ-ㅣ ㅚ-ㅢ ㅟ-ㅢ ㅙ-ㅞ")
JONG_SIM = _pairs("∅-ㄴ ∅-ㄹ ∅-ㅇ ∅-ㄱ ∅-ㅁ ∅-ㅂ ∅-ㅅ ∅-ㄷ ㄴ-ㄹ ㄱ-ㄲ ㅅ-ㅆ ㅁ-ㅇ ㅂ-ㅁ ㄴ-ㄶ ㄹ-ㄺ ㄹ-ㄻ ㄹ-ㄼ ㅂ-ㅄ ㄷ-ㅌ "
                  "ㅈ-ㅊ ㅅ-ㅈ ㄱ-ㅋ ㅇ-ㅎ ㄴ-ㄵ ㄹ-ㅀ ㄴ-ㅁ ㄴ-ㅇ ㄹ-ㅁ")
JONG_SIM = {("" if k == "∅" else k): {("" if v == "∅" else v) for v in vs} for k, vs in JONG_SIM.items()}


def has_jong(ch):
    p = split_syl(ch)
    return bool(p and p[2])


# 앞 낱말의 받침에 따라 꼴이 정해지는 조사: (받침 있을 때, 받침 없을 때)
JOSA_PAIR = [("을", "를"), ("은", "는"), ("과", "와"), ("으로", "로"), ("이라고", "라고"), ("이라는", "라는"),
             ("으로는", "로는"), ("으로도", "로도"), ("과는", "와는"), ("이나", "나"), ("이며", "며"), ("이랑", "랑")]
_JOSA_OF = {}
for _a, _b in JOSA_PAIR:
    _JOSA_OF[_a] = (_a, _b, True)
    _JOSA_OF[_b] = (_a, _b, False)


def josa_ok(stem, j):
    """조사가 앞 낱말의 받침과 맞는가(결과을·학교를 → 틀림). 받침 ㄹ 뒤의 '로'는 맞다(연필로)."""
    k = _JOSA_OF.get(j)
    if k is None or not stem:
        return True
    p = split_syl(stem[-1])
    if not p:
        return True
    jong = p[2]
    if k[0].startswith("으로"):
        need_long = bool(jong) and jong != "ㄹ"
    else:
        need_long = bool(jong)
    return k[2] == need_long


def josa_fixed(w):
    """받침과 안 맞는 조사를 맞는 꼴로 바꾼 낱말(없으면 None): 결과을 → 결과를"""
    for j in sorted(_JOSA_OF, key=len, reverse=True):
        if len(w) > len(j) and w.endswith(j):
            stem = w[:-len(j)]
            if split_syl(stem[-1]) and not josa_ok(stem, j):
                a, b, _ = _JOSA_OF[j]
                return stem + (b if j == a else a)
            return None
    return None


def split_syl(ch):
    c = ord(ch) - 0xAC00
    if not (0 <= c < 11172):
        return None
    return CHO[c // 588], JUNG[(c % 588) // 28], JONG[c % 28]


def join_syl(cho, jung, jong):
    return chr(0xAC00 + CHO.index(cho) * 588 + JUNG.index(jung) * 28 + JONG.index(jong))


def confusable(ch):
    """닮은 음절들(자모 하나만 바뀐 것)."""
    p = split_syl(ch)
    if not p:
        return []
    cho, jung, jong = p
    out = []
    for c in CHO_SIM.get(cho, ()):
        out.append(join_syl(c, jung, jong))
    for j in JUNG_SIM.get(jung, ()):
        out.append(join_syl(cho, j, jong))
    for k in JONG_SIM.get(jong, ()):
        out.append(join_syl(cho, jung, k))
    return out


class Lexicon:
    def __init__(self, path=None):
        path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "ko_lex.txt.gz")
        self.freq, self.noun, self.stem, self.other = {}, set(), set(), set()
        self.big, self.uni = {}, {}
        self._kcache = {}
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                p = line.rstrip("\n").split("\t")
                if p[0] == "F":
                    self.freq[p[1]] = int(p[2])
                elif p[0] == "N":
                    self.noun.add(p[1])
                elif p[0] in ("V", "J"):
                    if p[1].endswith("다") and len(p[1]) > 1:
                        self.stem.add(p[1][:-1])
                else:
                    self.other.add(p[1])
        # 음절 이음(앞 음절 → 뒤 음절) 횟수: 어절 빈도로 무게를 준다(로그로 눌러서)
        for w, c in self.freq.items():
            k = 1.0 + math.log(c)
            s = "^" + w + "$"
            for a, b in zip(s, s[1:]):
                self.big[a + b] = self.big.get(a + b, 0.0) + k
                self.uni[a] = self.uni.get(a, 0.0) + k
        for w in self.noun | self.other:
            s = "^" + w + "$"
            for a, b in zip(s, s[1:]):
                self.big[a + b] = self.big.get(a + b, 0.0) + 2.0
                self.uni[a] = self.uni.get(a, 0.0) + 2.0
        self.V = max(1, len(self.uni))

    # ── 아는 낱말인가
    def _stem_ok(self, s):
        if s in self.noun or s in self.other or s in self.freq:
            return True
        # 명사 + 하다/되다/시키다 꼴의 줄기
        for suf in ("하", "되", "시키", "스럽", "롭", "답", "적이", "화하", "화되"):
            if s.endswith(suf) and s[:-len(suf)] in self.noun:
                return True
        return s in self.stem

    def known(self, w):
        k = self._kcache.get(w)
        if k is None:
            k = self._known(w)
            if len(self._kcache) > 200000:
                self._kcache.clear()
            self._kcache[w] = k
        return k

    def _known(self, w):
        if not w:
            return True
        if w in self.freq or w in self.noun or w in self.other:
            return True
        # 체언 뒤 조사의 꼴이 받침과 안 맞으면(결과을, 학교은) 모르는 낱말로 본다 → 고칠 후보를 찾게
        for j in sorted(_JOSA_OF, key=len, reverse=True):
            if len(w) > len(j) and w.endswith(j):
                s = w[:-len(j)]
                if not josa_ok(s, j) and (s in self.noun or s in self.freq):
                    return False
                break
        if len(w) >= 2 and w[-1] in NOUN_SUF and w[:-1] in self.noun and len(w[:-1]) >= 1 + (w[-1] in "도점값"):
            return True
        # 체언 + 조사(조사 꼴이 받침과 맞아야: 결과을 ✗)
        for j in JOSA:
            if len(w) > len(j) and w.endswith(j) and self._noun_like(w[:-len(j)]):
                if not josa_ok(w[:-len(j)], j):
                    continue
                return True
        # 용언 줄기 + 어미 (받침 어미 ㄴ/ㄹ/ㅁ/ㅂ은 줄기 끝 음절에 붙는다)
        for e in EOMI:
            if e[0] in "ㄴㄹㅁㅂ":
                tail = e[1:]
                if tail and not w.endswith(tail):
                    continue
                core = w[:len(w) - len(tail)] if tail else w
                if not core:
                    continue
                p = split_syl(core[-1])
                if p and p[2] == e[0]:
                    stem = core[:-1] + join_syl(p[0], p[1], "")
                    if self._stem_ok(stem):
                        return True
                continue
            if len(w) > len(e) and w.endswith(e) and self._stem_ok(w[:-len(e)]):
                return True
        # 합성어: 아는 체언 둘로 나뉘는가
        for i in range(2, len(w) - 1):
            if w[:i] in self.noun and (w[i:] in self.noun or self.known_short(w[i:])):
                return True
        return False

    def known_short(self, w):
        if w in self.freq or w in self.noun:
            return True
        for j in JOSA:
            if len(w) > len(j) and w.endswith(j) and w[:-len(j)] in self.noun:
                return True
        return False

    def _noun_like(self, s):
        if len(s) >= 2 and s[-1] in NOUN_SUF and s[:-1] in self.noun:  # 명사 + 접미사(팀당, 과학부, 실험실 …)
            return True
        return s in self.noun or s in self.freq or (len(s) >= 2 and any(
            s[:i] in self.noun and s[i:] in self.noun for i in range(1, len(s))))

    # ── 그럴듯함(음절 이음 로그 확률의 평균)
    def plaus(self, w):
        s = "^" + w + "$"
        lp = 0.0
        for a, b in zip(s, s[1:]):
            lp += math.log((self.big.get(a + b, 0.0) + 0.1) / (self.uni.get(a, 0.0) + 0.1 * self.V))
        return lp / (len(s) - 1)

    def score(self, w):
        """낱말 점수: 알면 크게 +, 빈도가 높을수록 조금 더 +, 이음 확률은 보조로."""
        k = 0.0
        if self.known(w):
            k += 3.0 + 0.15 * math.log(1 + self.freq.get(w, 0))
        return k + 0.5 * self.plaus(w)

    def candidates(self, w, extra=None, limit=40):
        """w(한글 어절)의 고친 꼴 후보: 닮은 음절 하나를 바꾼 것 가운데 아는 낱말. extra: 글자 자리별 OCR 대안 {i: [글자…]}"""
        out = []
        jf = josa_fixed(w)
        if jf and self.known(jf):
            out.append((self.score(jf) + 1.0, jf, len(w) - 1))
        for i, ch in enumerate(w):
            alts = list(confusable(ch)) + list((extra or {}).get(i, []))
            for a in alts:
                if a == ch:
                    continue
                c = w[:i] + a + w[i + 1:]
                if self.known(c):
                    out.append((self.score(c), c, i))
        out.sort(reverse=True)
        return out[:limit]


    def count(self, w):
        """낱말이 얼마나 흔한가: 어절 빈도, 없으면 '사전의 체언 + 받침에 맞는 조사'로 풀릴 때 그 체언 빈도의 1/3."""
        c = self.freq.get(w, 0)
        for j in JOSA:
            if len(w) > len(j) and w.endswith(j):
                s = w[:-len(j)]
                if s in self.noun and josa_ok(s, j):
                    c = max(c, self.freq.get(s, 0) // 3)
        return c

    def rivals(self, w, limit=6):
        """아는 낱말 w와 자모 하나만 다른, 훨씬 흔한 아는 낱말들(대양 → 태양, 지기고 → 지키고): [(c, 흔한 정도 비)]"""
        cw = self.count(w)
        out = []
        for i, ch in enumerate(w):
            for a in confusable(ch):
                c = w[:i] + a + w[i + 1:]
                if c == w or not self.known(c):
                    continue
                cc = self.count(c)
                if cc > 0:
                    out.append((c, (cc + 1.0) / (cw + 1.0)))
        out.sort(key=lambda t: -t[1])
        return out[:limit]


def lexicon():
    global _LEX
    if _LEX is None:
        _LEX = Lexicon()
    return _LEX


HANGUL_RUN = re.compile(r"[가-힣]+")


def words_of(text):
    """줄에서 한글 어절과 그 위치(글자 번호): [(시작, 끝, 낱말)]"""
    return [(m.start(), m.end(), m.group(0)) for m in HANGUL_RUN.finditer(text)]
