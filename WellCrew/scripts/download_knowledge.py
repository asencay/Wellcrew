"""Bilgi tabanına resmi kaynakların tam metnini ekler (isteğe bağlı).

knowledge/ klasöründeki .md dosyaları kısa Türkçe özetlerdir. Bu betik DSÖ kılavuzunu ve bilgi
notlarını internetten indirip düz metne çevirir ve knowledge/sources/ klasörüne yazar. Sonra
'python -m wellcrew kb' ile bilgi tabanı yeniden oluşturulur. İnternet yoksa ya da bir kaynak
açılmazsa o kaynak atlanır; uygulama yine çalışır.
Çalıştırma: python scripts/download_knowledge.py
"""
import io
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "knowledge" / "sources"
HEADERS = {"User-Agent": "Mozilla/5.0 (WellCrew ogrenci projesi)"}
MAX_CHARS = 600_000
SOURCES = [
    ("who-fiziksel-aktivite-kilavuzu-2020", "WHO guidelines on physical activity and sedentary behaviour (2020)",
     ("https://iris.who.int/bitstream/handle/10665/336656/9789240015128-eng.pdf?sequence=1&isAllowed=y",
      "https://iris.who.int/bitstream/handle/10665/336656/9789240015128-eng.pdf")),
    ("who-fiziksel-aktivite-bilgi-notu", "WHO fact sheet: Physical activity",
     "https://www.who.int/news-room/fact-sheets/detail/physical-activity"),
    ("who-saglikli-beslenme-bilgi-notu", "WHO fact sheet: Healthy diet",
     "https://www.who.int/news-room/fact-sheets/detail/healthy-diet"),
    ("who-obezite-bilgi-notu", "WHO fact sheet: Obesity and overweight",
     "https://www.who.int/news-room/fact-sheets/detail/obesity-and-overweight"),
    ("who-diyabet-bilgi-notu", "WHO fact sheet: Diabetes",
     "https://www.who.int/news-room/fact-sheets/detail/diabetes"),
    ("who-hipertansiyon-bilgi-notu", "WHO fact sheet: Hypertension",
     "https://www.who.int/news-room/fact-sheets/detail/hypertension"),
    ("abd-fiziksel-aktivite-kilavuzu", "Physical Activity Guidelines for Americans, 2nd edition (HHS, 2018)",
     ("https://health.gov/sites/default/files/2019-09/Physical_Activity_Guidelines_2nd_edition.pdf",
      "https://odphp.health.gov/sites/default/files/2019-09/Physical_Activity_Guidelines_2nd_edition.pdf")),
    ("abd-beslenme-kilavuzu", "Dietary Guidelines for Americans 2020-2025 (USDA/HHS)",
     "https://www.dietaryguidelines.gov/sites/default/files/2021-03/Dietary_Guidelines_for_Americans-2020-2025.pdf"),
    ("nhs-yetiskin-egzersiz", "NHS: Physical activity guidelines for adults aged 19 to 64",
     "https://www.nhs.uk/live-well/exercise/exercise-guidelines/physical-activity-guidelines-for-adults-aged-19-to-64/"),
    ("cdc-uyku", "CDC: About sleep", "https://www.cdc.gov/sleep/about/index.html"),
]


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "header", "footer"):
            self.skip += 1
        if tag in ("p", "li", "h1", "h2", "h3", "br"):
            self.parts.append("\n\n" if tag != "li" else "\n- ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "header", "footer") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def to_text(content: bytes, url: str) -> str:
    if ".pdf" in url:
        if not content.startswith(b"%PDF"):
            raise ValueError("site PDF yerine bir web sayfası döndürdü")
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(content))
        text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        p = _Text()
        p.feed(content.decode("utf-8", errors="ignore"))
        text = "".join(p.parts)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:MAX_CHARS]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ok = 0
    for slug, title, urls in SOURCES:
        urls = (urls,) if isinstance(urls, str) else urls
        for url in urls:                         # ilk açılan adres kullanılır
            try:
                r = requests.get(url, headers=HEADERS, timeout=60)
                r.raise_for_status()
                text = to_text(r.content, url)
                (OUT / f"{slug}.txt").write_text(f"# {title}\n\nKaynak: {url}\n\n## Metin\n\n{text}\n",
                                                 encoding="utf-8")
                print(f"İndirildi: {title} ({len(text)} karakter)")
                ok += 1
                break
            except Exception as e:
                print(f"Atlandı: {title} ({e})", file=sys.stderr)
    print(f"{ok}/{len(SOURCES)} kaynak indirildi. Şimdi: python -m wellcrew kb")


if __name__ == "__main__":
    main()
