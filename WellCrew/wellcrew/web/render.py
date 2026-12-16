"""Sayfaları verisiyle birlikte vermek (bütün web sayfaları bunu kullanır: server.py ve auth.py)."""
import json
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


def page(name: str, data: dict, status_code: int = 200, fill: dict | None = None) -> HTMLResponse:
    """pages/<name>.html'i verisiyle birlikte verir. Veri <script type="application/json"> içinde gider ('<'
    karakteri kaçırılır, böylece veri içindeki bir metin HTML'i bozamaz). fill: sayfadaki __AD__ gibi yer
    tutucuların yerine yazılacak, önceden HTML'e uygun hâle getirilmiş metinler."""
    html = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = html.replace("<!--DATA-->", f'<script id="wc-data" type="application/json">{blob}</script>')
    for key, value in (fill or {}).items():
        html = html.replace(key, value)
    return HTMLResponse(html.replace("__V__", VERSION), status_code=status_code)
