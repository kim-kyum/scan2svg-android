import sys, asyncio, re, pathlib
from playwright.sync_api import sync_playwright
svg, out = sys.argv[1], sys.argv[2]
s = open(svg, encoding='utf-8').read()
m = re.search(r'viewBox="0 0 (\d+) (\d+)"', s)
W, H = int(m.group(1)), int(m.group(2))
html = f'<html><body style="margin:0;background:#fff"><img src="file://{pathlib.Path(svg).resolve()}" style="width:{W}px;height:{H}px;display:block"></body></html>'
# inline svg so fonts resolve the same as <img>; use inline to be safe
s2 = re.sub(r'<\?xml[^>]*\?>', '', s)
s2 = re.sub(r'width="[^"]*mm" height="[^"]*mm"', f'width="{W}" height="{H}"', s2, count=1)
html = f'<html><body style="margin:0;background:#fff">{s2}</body></html>'
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={'width': W, 'height': H}, device_scale_factor=1)
    pg.set_content(html)
    pg.wait_for_timeout(500)
    pg.screenshot(path=out, clip={'x':0,'y':0,'width':W,'height':H})
    b.close()
print('ok', W, H)
