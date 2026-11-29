"""run dir: compare report vs truth (if any), chromium render vs flat & preview"""
import sys, json, subprocess, os, cv2, numpy as np
d = sys.argv[1]; SP = os.path.dirname(os.path.abspath(__file__))
r = json.load(open(d + '/result_report.json'))
print({k: v for k, v in r.items() if k not in ('texts', 'palette', 'source')})
tp = [f for f in os.listdir(d) if f.endswith('_truth.json')]
if tp:
    t = json.load(open(d + '/' + tp[0])); truth = {x['text']: x for x in t['texts']}
    sx = r['size'][0] / t.get('page_w', 1654)
    okt = okf = 0
    got = [x['text'] for x in r['texts'] if x['accepted']]
    for x in r['texts']:
        tr = truth.get(x['text']); fam = bool(tr and x['font'] and (tr['family'] + ' ') in (x['font'] + ' ') and (tr.get('style') is None or tr['style'] in x['font']))
        okt += bool(tr); okf += fam
        flag = ('T' if tr else 'x') + ('F' if fam else 'x') + ('' if x['accepted'] else ' REJ')
        if len(sys.argv) > 2 or not (tr and fam and x['accepted']):
            print(flag, repr(x['text']), '|', x['font'], x['score'], 'size', x['size_px'], ('(truth %s %s %.1f)' % (tr['family'], tr.get('style', tr.get('weight')), tr['size'] * sx)) if tr else '', x.get('weak_words'), x.get('alternatives', [])[:3] if not fam else '')
    print('text exact %d/%d, font ok %d/%d, truth lines %d, missing:' % (okt, len(r['texts']), okf, len(r['texts']), len(truth)), [k for k in truth if k not in got])
subprocess.run([sys.executable, SP + '/render_svg.py', d + '/result.svg', d + '/chromium.png'], check=True, stdout=subprocess.DEVNULL)
a = cv2.imread(d + '/chromium.png'); b = cv2.imread(d + '/result_preview.png'); f = cv2.imread(d + '/debug/1_flat.png')
def df(x, y):
    q = cv2.absdiff(cv2.GaussianBlur(x, (0, 0), 1.5), cv2.GaussianBlur(y, (0, 0), 1.5)).max(2)
    return q
for nm, x, y in (('chromium vs preview', a, b), ('chromium vs scan', a, f), ('preview vs scan', b, f)):
    q = df(x, y); print('%-20s mean %.2f  off>60: %.3f%%' % (nm, q.mean(), (q > 60).mean() * 100))
q = df(a, f)
heat = cv2.applyColorMap(np.clip(q.astype(np.float32) * 2, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
cv2.imwrite(d + '/chk.jpg', np.hstack([f, a, heat]), [cv2.IMWRITE_JPEG_QUALITY, 85])
