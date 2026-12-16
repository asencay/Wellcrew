"""Sayfaları verisiyle birlikte vermek (bütün web sayfaları bunu kullanır: server.py ve auth.py)."""
import json
import re
from pathlib import Path

from fastapi.responses import HTMLResponse

HERE = Path(__file__).parent
STATIC = HERE / "static"
PAGES = HERE / "pages"


def static_version() -> str:
    """Statik dosyaların en son değişme zamanı: adreslere ?v= olarak eklenir; güncellemeden sonra tarayıcı eski
    CSS/JS'yi önbellekten kullanmaz."""
    return str(int(max(p.stat().st_mtime for p in STATIC.rglob("*") if p.is_file())))


VERSION = static_version()


def mark() -> str:
    """Sitenin logosu (static/img/logo.svg) her sayfanın başlığına gömülür; logoyu değiştirmek için yalnız o
    dosya değişir. class adları silinir (sayfanın CSS'indeki .wl gibi adlarla çakışmasın diye)."""
    svg = (STATIC / "img" / "logo.svg").read_text(encoding="utf-8")
    svg = re.sub(r"<metadata>.*?</metadata>", "", svg, flags=re.S)
    svg = re.sub(r'\s(?:class|xmlns(?::\w+)?)="[^"]*"', "", svg)
    return svg.strip().replace("<svg", '<svg width="32" height="32" aria-hidden="true" focusable="false"', 1)


MARK = mark()
# Tarayıcı sekmesi, iPhone ana ekranı ("Ana Ekrana Ekle") ve Android için simgeler
ICONS = ('<link rel="icon" href="/favicon.ico" sizes="32x32">\n'
         '<link rel="icon" href="/static/img/favicon.svg?v=__V__" type="image/svg+xml">\n'
         '<link rel="apple-touch-icon" href="/static/img/apple-touch-icon.png?v=__V__">\n'
         '<link rel="manifest" href="/static/site.webmanifest?v=__V__">\n'
         '<meta name="apple-mobile-web-app-title" content="WellCrew">\n'
         '<meta name="theme-color" content="#F7F6FA">')


def page(name: str, data: dict, status_code: int = 200, fill: dict | None = None) -> HTMLResponse:
    """pages/<name>.html'i verisiyle birlikte verir. Veri <script type="application/json"> içinde gider ('<'
    karakteri kaçırılır, böylece veri içindeki bir metin HTML'i bozamaz). fill: sayfadaki __AD__ gibi yer
    tutucuların yerine yazılacak, önceden HTML'e uygun hâle getirilmiş metinler."""
    html = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = html.replace("<!--DATA-->", f'<script id="wc-data" type="application/json">{blob}</script>')
    for key, value in (fill or {}).items():
        html = html.replace(key, value)
    html = html.replace("<!--ICONS-->", ICONS).replace("<!--MARK-->", MARK)
    return HTMLResponse(html.replace("__V__", VERSION), status_code=status_code)
