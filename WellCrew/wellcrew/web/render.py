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


def _logo() -> str:
    """static/img/logo.svg (Kurdele: pembeden mercana geçen W; 16 Aralık 2026'da Ahmet seçti). <metadata>, class
    ve xmlns silinir (class adları sayfanın CSS'indeki .wl gibi adlarla çakışmasın diye)."""
    svg = (STATIC / "img" / "logo.svg").read_text(encoding="utf-8")
    svg = re.sub(r"<metadata>.*?</metadata>", "", svg, flags=re.S)
    return re.sub(r'\s(?:class|xmlns(?::\w+)?)="[^"]*"', "", svg).strip()


LOGO = _logo()


def _own_ids(svg: str, n: int) -> str:
    """Logodaki renk geçişinin id'si her kopyada farklı olur (aynı sayfada birkaç logo olabilir)."""
    for old in sorted(set(re.findall(r'id="([^"]+)"', svg))):
        svg = svg.replace(f'id="{old}"', f'id="{old}-{n}"').replace(f"url(#{old})", f"url(#{old}-{n})")
    return svg


def mark(size: int = 32, n: int = 0) -> str:
    """Sitenin logosu, sayfadaki <!--MARK--> (32 px) ya da <!--MARK:22--> gibi yer tutucuların yerine gömülür.
    Logoyu değiştirmek için yalnız static/img/logo.svg değişir."""
    svg = LOGO.replace("<svg", f'<svg width="{size}" height="{size}" aria-hidden="true" focusable="false"', 1)
    return _own_ids(svg, n)


def orb_mark(n: int = 0) -> str:
    """Giriş sayfasındaki kürenin ortasındaki logo (<!--ORBW-->). Her çizgisi sırayla çizilir (giris.css .wl);
    logonun 64'lük kutusu kürenin 200'lük kutusunun ortasına büyütülerek konur."""
    inner = re.sub(r"^<svg[^>]*>|</svg>$", "", LOGO)
    k = iter(range(1000))
    inner = re.sub(r"<path ", lambda _m: f'<path class="wl" pathLength="100" style="--i: {next(k)}" ', inner)
    return f'<g transform="translate(53.6 52.875) scale(1.45)">{_own_ids(inner, n)}</g>'


def _place(html: str) -> str:
    """Sayfa şablonundaki logo ve simge yer tutucuları (veri eklenmeden önce, veri içindeki metin yer tutucu
    sanılmasın diye)."""
    n = iter(range(1000))
    html = re.sub(r"<!--MARK(?::(\d+))?-->", lambda m: mark(int(m.group(1) or 32), next(n)), html)
    return html.replace("<!--ORBW-->", orb_mark(next(n))).replace("<!--ICONS-->", ICONS)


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
    html = _place((PAGES / f"{name}.html").read_text(encoding="utf-8"))
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = html.replace("<!--DATA-->", f'<script id="wc-data" type="application/json">{blob}</script>')
    for key, value in (fill or {}).items():
        html = html.replace(key, value)
    return HTMLResponse(html.replace("__V__", VERSION), status_code=status_code)
