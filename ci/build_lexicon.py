#!/usr/bin/env python3
"""한국어 낱말 자료(ko_lex.txt.gz)를 만든다. 문맥 검사(korean_lm.py)가 쓴다.
 - 사전: hunspell-dict-ko의 dict-ko-data.yaml (낱말 + 품사, GPL-3.0+/CC-BY-SA-4.0)
 - 어절 빈도: hermitdave/FrequencyWords 2018 ko_full.txt (OpenSubtitles, CC-BY-SA-4.0)
사용: build_lexicon.py dict-ko-data.yaml ko_full.txt 출력.txt.gz"""
import gzip
import re
import sys

ydic, freq, out = sys.argv[1:4]
POS = {"명사": "N", "대명사": "N", "수사": "N", "고유명사": "N", "부사": "A", "관형사": "D", "감탄사": "I",
       "동사": "V", "형용사": "J", "보조 동사": "V", "보조 형용사": "J", "조사": "P", "어미": "E", "접사": "X",
       "의존 명사": "N", "접두사": "X", "접미사": "X"}
entries = []
pos = None
for line in open(ydic, encoding="utf-8"):
    m = re.match(r"\s*-?\s*pos:\s*(.+)", line)
    if m:
        pos = m.group(1).strip()
        continue
    m = re.match(r"\s*word:\s*(.+)", line)
    if m and pos:
        w = m.group(1).strip().strip("'\"")
        entries.append((POS.get(pos, "O"), w))
        pos = None
hangul = re.compile(r"^[가-힣]+$")
n = 0
with gzip.open(out, "wt", encoding="utf-8") as o:
    o.write("# 사전: hunspell-dict-ko (GPL-3.0+ / CC-BY-SA-4.0), 어절 빈도: FrequencyWords ko 2018 (CC-BY-SA-4.0)\n")
    seen = set()
    for p, w in entries:
        if (p, w) in seen:
            continue
        seen.add((p, w))
        o.write(f"{p}\t{w}\n")
    for line in open(freq, encoding="utf-8"):
        parts = line.split()
        if len(parts) != 2:
            continue
        w, c = parts[0], int(parts[1])
        if c < 3:
            break
        if hangul.match(w):
            o.write(f"F\t{w}\t{c}\n")
            n += 1
print(len(seen), "사전 낱말,", n, "어절")
