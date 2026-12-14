"""Check the teleported market dialog against MoviePilot theme colors in Chrome."""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
CSS = ROOT / 'plugins.v3/mtcardmanager/dist/assets/Workbench-eMOfdwFg.css'
CHROME = next((p for p in (
    shutil.which('google-chrome'), shutil.which('chromium'),
    str(Path(os.environ.get('PROGRAMFILES', 'C:/Program Files')) / 'Google/Chrome/Application/chrome.exe'),
) if p and Path(p).is_file()), None)


@pytest.mark.skipif(not CHROME, reason='Chrome/Chromium is not installed')
@pytest.mark.parametrize(('theme', 'surface', 'ink', 'dark'), [
    ('glass', '22, 29, 44', '231, 227, 252', True),
    ('plain', '255, 255, 255', '58, 53, 65', False),
])
@pytest.mark.parametrize('width', [500, 1280])
def test_detail_contrast_and_size(theme, surface, ink, dark, width):
    # Deliberately use MoviePilot's theme names, not synthetic v-theme--dark.
    html = '''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <link rel="stylesheet" href="CSS_URL"><style>body { margin: 0; }</style>
    <body class="v-theme--THEME" style="--v-theme-surface:SURFACE;--v-theme-on-surface:INK;--v-theme-primary:110,102,237">
      <div class="v-overlay__content"><div class="mt-card mt-detail v-card">
        <div class="mt-detail-stats"><div><strong>1,516</strong><span>最低卖价</span></div></div>
        <div class="mt-detail-books"><section class="mt-detail-section"><div>卖盘</div>
        <div class="v-table"><table><tr><td>1,516</td></tr></table></div></section></div>
      </div></div><pre id="result"></pre><script>
      let q=s=>document.querySelector(s), c=e=>getComputedStyle(e), d=q('.mt-detail');
      document.querySelector('#result').textContent=JSON.stringify({
        bg:c(q('.mt-detail-stats > div')).backgroundColor,
        ink:c(q('.mt-detail-stats strong')).color,
        label:c(q('.mt-detail-stats span')).color,
        section:c(q('.mt-detail-section')).backgroundColor,
        width:d.getBoundingClientRect().width, viewport:innerWidth,
        grid:c(q('.mt-detail-books')).gridTemplateColumns
      });</script></body>'''
    html = html.replace('CSS_URL', CSS.as_uri()).replace('THEME', theme).replace('SURFACE', surface).replace('INK', ink)
    with tempfile.TemporaryDirectory(prefix='mtcard-detail-') as folder:
        path = Path(folder) / 'fixture.html'
        path.write_text(html, encoding='utf-8')
        result = subprocess.run([
            CHROME, '--headless=new', '--disable-gpu', '--no-first-run',
            f'--window-size={width},900', f'--user-data-dir={folder}/chrome',
            '--dump-dom', path.as_uri(),
        ], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        assert result.returncode == 0, result.stderr
        match = re.search(r'<pre id="result">(.*?)</pre>', result.stdout)
        assert match, result.stdout
        data = json.loads(match.group(1))
    rgb = lambda text: [float(x) for x in re.findall(r'[\d.]+', text)]
    bg, fg, section = rgb(data['bg']), rgb(data['ink']), rgb(data['section'])
    if dark:
        assert max(bg[:3]) < 100 and min(fg[:3]) > 180, data
        assert max(section[:3]) < 100, data
    else:
        assert min(bg[:3]) > 180 and max(fg[:3]) < 100, data
        assert min(section[:3]) > 180, data
    assert data['width'] <= data['viewport'], data
    assert data['width'] <= 760, data
    if data['viewport'] < 600:
        assert len(data['grid'].split()) == 1, data
