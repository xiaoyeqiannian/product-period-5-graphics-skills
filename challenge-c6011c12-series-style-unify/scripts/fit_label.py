"""Check enlarged plain horizontal SVG labels in an isolated Chromium page."""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from functools import lru_cache
from html import escape, unescape


@lru_cache(maxsize=128)
def bounds(page):
    browser = shutil.which('chromium') or shutil.which('google-chrome') or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder).resolve() / 'label.html'
        path.write_text('<!doctype html><meta charset="utf-8">' + page + """
        <pre></pre><script>
        const t=document.querySelector('text');
        const boxes=Array.from({length:t.getNumberOfChars()},(_,i)=>{
          const b=t.getExtentOfChar(i); return [b.x,b.y,b.x+b.width,b.y+b.height]});
        document.querySelector('pre').textContent=JSON.stringify(boxes)
        </script>""", encoding='utf-8')
        proc = subprocess.run([browser,'--headless=new','--no-sandbox','--disable-gpu','--disable-dev-shm-usage','--disable-background-networking',
            '--user-data-dir='+folder+'/profile','--dump-dom',path.as_uri()],
            capture_output=True, text=True, check=True, timeout=8)
        boxes = json.loads(proc.stdout.split('<pre>')[1].split('</pre>')[0])
        return min(b[0] for b in boxes), max(b[2] for b in boxes), min(b[1] for b in boxes), max(b[3] for b in boxes)


def fit(svg, tag, content, filename, warnings):
    def attr(s, key):
        match = re.search(r'\s'+key+r'="([^"]*)"', s)
        return match[1] if match else ''
    try:
        root = re.search(r'<svg\b[^>]*>', svg)[0]
        if '<' in content or re.search(r'<(?:style|g|svg)\b|\s(?:transform|style|text-anchor|dx|dy|rotate|letter-spacing|writing-mode|dominant-baseline)=',svg.split(root,1)[1]) or attr(root,'style'):
            raise ValueError
        left,top,w,h = map(float,attr(root,'viewBox').replace(',',' ').split())
        x = float(attr(tag,'x'))
        keys = ('width','height','viewBox','font-family','font-weight','font-style','font-size')
        def attrs(node, names):
            return ''.join(' '+k+'="'+escape(attr(node,k))+'"' for k in names if attr(node,k))
        page = '<svg'+attrs(root,keys)+'><text'+attrs(tag,keys[3:]+('x','y'))+'>'+escape(unescape(content))+'</text></svg>'
        a,b,c,d = bounds(page)
        if b-a > w or c < top or d > top+h:
            warnings.append(f'{filename}: {content} 空间不足，字号放大后可能裁切，需调整布局')
            return tag
        dx = max(left-a, min(0, left+w-b))
        if dx:
            return re.sub(r'\sx="[^"]*"',f' x="{x+dx:.10g}"',tag,count=1)
    except (ValueError, TypeError, IndexError, OSError, subprocess.SubprocessError):
        warnings.append(f'{filename}: 标签边界未核验，请检查放大后的裁切')
    return tag
