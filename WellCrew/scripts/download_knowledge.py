"""Bilgi tabanına resmi kaynakların tam metnini ekler (isteğe bağlı).

knowledge/ klasöründeki .md dosyaları kısa Türkçe özetlerdir. Bu betik Sağlık Bakanlığı, DSÖ, NHS, CDC ve
ABD rehberlerini kendi resmi adreslerinden indirip düz metne çevirir ve knowledge/sources/ klasörüne yazar.
Sonra 'python -m wellcrew kb' ile bilgi tabanı yeniden oluşturulur. İnternet yoksa ya da bir kaynak
açılmazsa o kaynak atlanır; uygulama yine çalışır. Bakanlık kitaplarının metni (sb-*.txt) depoya konmaz,
bu betikle indirilir.
Çalıştırma: python scripts/download_knowledge.py
"""
import io
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "knowledge" / "sources"
HEADERS = {"User-Agent": "Mozilla/5.0 (WellCrew ogrenci projesi)"}
MAX_CHARS = 2_000_000
HSGM = "https://hsgm.saglik.gov.tr/depo/birimler/saglikli-beslenme-ve-hareketli-hayat-db/Dokumanlar"
KONSEY = "https://hsgm.saglik.gov.tr/media/attachments/2025/08/06/ulusal-beslenme-konseyi-"
# T.C. Sağlık Bakanlığı yayınları: hepsi yetişkin beslenmesi, spor ve sağlıklı yaşam üzerine
BAKANLIK = [
    ("tuber-2022", "Türkiye Beslenme Rehberi (TÜBER 2022)", f"{HSGM}/Rehberler/Turkiye_Beslenme_Rehber_TUBER_2022_min.pdf"),
    ("fiziksel-aktivite-rehberi", "Türkiye Fiziksel Aktivite Rehberi (2014)", f"{HSGM}/Rehberler/Turkiye_Fiziksel_Aktivite_Rehberi.pdf"),
    ("fiziksel-aktivite-raporu", "Fiziksel Aktivite Bilim Komisyonu Raporu (2022)", f"{HSGM}/Kitaplar/Fiziksel_Aktivite_Bilim_Komisyonu_Raporu.pdf"),
    ("seker-raporu", "Şeker Bilim Komisyonu Raporu (2025)", "https://hsgm.saglik.gov.tr/depo/Yayinlarimiz/Raporlar/UBK_Seker_Bilim_Komisyonu_Raporu.pdf"),
    ("seker-rehberi", "Yetişkinler ve Çocuklarda Şeker Tüketimi Rehberi", f"{HSGM}/Rehberler/Yetiskinler-ve-Cocuklarda-Seker-Tuketimi-Rehberi.pdf"),
    ("tuz-raporu", "Tuz Bilim Komisyonu Raporu (2025)", f"{KONSEY}tuz-bilim-komisyonu-raporu.pdf"),
    ("yag-raporu", "Yağ Bilim Komisyonu Raporu (2022)", f"{HSGM}/Kitaplar/UBK_Yag_Bilim_Komisyonu_Raporu.pdf"),
    ("sut-yogurt-raporu", "Süt ve Yoğurt Bilim Komisyonu Raporu (2025)", f"{KONSEY}sut-yogurt-bilim-komisyonu-raporu.pdf"),
    ("ekmek-raporu", "Ekmek Bilim Komisyonu Raporu (2025)", f"{KONSEY}ekmek-bilim-komisyonu-raporu.pdf"),
    ("tavuk-raporu", "Beyaz Et ve Tavuk Bilim Komisyonu Raporu (2025)", f"{KONSEY}beyaz-et---tavuk-bilim-komisyonu-raporu.pdf"),
    ("kurubaklagil-raporu", "Kurubaklagil Bilim Komisyonu Raporu (2022)", f"{HSGM}/Kitaplar/UBK_Kurubaklagil_Bilim_Komisyonu_Raporu.pdf"),
    ("vejetaryen-beslenme", "Vejetaryen Beslenmesi", f"{HSGM}/Kitaplar/vejeteryan-beslenmesi.pdf"),
    ("vitamin-mineral", "Vitamin, Mineral ve Sağlığımız", f"{HSGM}/Kitaplar/Vitamin-Mineral-Sagligimiz.pdf"),
    ("optimal-beslenme", "Optimal Beslenme", f"{HSGM}/Kitaplar/optimal_beslenme.pdf"),
    ("yagli-tohumlar", "Yağlı Tohumların Beslenmemizdeki Yeri", f"{HSGM}/Kitaplar/Yagli-Tohumlarin-Beslenmemizdeki-Yeri.pdf"),
    ("saglikli-yasam", "Fiziksel Aktivite, Beslenme ve Sağlıklı Yaşam", f"{HSGM}/Kitaplar/Fiziksel_Aktivite_Beslenme_ve_Saglikli_Yasam.pdf"),
    ("fiziksel-aktivite-ve-sagligimiz", "Fiziksel Aktivite ve Sağlığımız", f"{HSGM}/Kitaplar/Fiziksel_Aktivite_Ve_Sagligimiz.pdf"),
    ("is-yerinde-fiziksel-aktivite", "İş Yerinde Fiziksel Aktivite", f"{HSGM}/Kitaplar/is_yerinde_fiziksel_aktivite.pdf"),
    ("obezite-ve-egzersiz", "Obezite ve Egzersiz", f"{HSGM}/Kitaplar/obezite_ve_egzersiz.pdf"),
    ("sporcu-beslenmesi", "Sporcu Beslenmesi", f"{HSGM}/Sunumlar/Sporcu_Beslenmesi.pdf"),
    ("beslenme-egitimi", "Beslenme Eğitimi ve Danışmanlığı", f"{HSGM}/Kitaplar/beslenme-egitimive-danis.pdf"),
    ("cay-ve-saglik", "Çay ve Sağlık İlişkisi", f"{HSGM}/Kitaplar/cay-ve-saglik.pdf"),
    ("tuz-tuketimi", "Tuz Tüketimi ve Sağlık", f"{HSGM}/Kitaplar/Tuz-Tuketimi-ve-Saglik.pdf"),
    ("tuz-soru-cevap", "Tuz ve Tuz Kullanımı, Soru ve Cevaplar (2021)", f"{HSGM}/Brosurler/Tuz_sorular_brosur_12_04_2021.pdf"),
    ("tuz-kullanimi", "Tuz ve Tuz Kullanımı", f"{HSGM}/Brosurler/Tuz_ve_tuz_kullanimi.pdf"),
    ("kalsiyum-d-vitamini", "Kalsiyum, D Vitamini ve Osteoporoz", f"{HSGM}/Kitaplar/Kalsiyum_D_vitamini_ve_Osteoporoz.pdf"),
    ("sismanlik", "Şişmanlık (Obezite)", f"{HSGM}/Kitaplar/sismanlik.pdf"),
    ("zayiflama-dogru-yanlis", "Şişmanlığın Tedavi Yöntemleri, Doğrular ve Yanlışlar", f"{HSGM}/Kitaplar/Sismanligin_Tedavi_Yontemleri-Dogrular_Ve_Yanlislar.pdf"),
    ("beslenme-arastirmasi-2017", "Türkiye Beslenme ve Sağlık Araştırması 2017, Özet Bulgular", f"{HSGM}/Kitaplar/TBSA_2017_Ozet_Bulgular.pdf"),
    ("yuruyus-recetesi", "Yürüyüş Reçetesi", f"{HSGM}/Brosurler/yuruyus-recetesi.pdf"),
]
SOURCES = [(f"sb-{slug}", f"T.C. Sağlık Bakanlığı: {title}", url) for slug, title, url in BAKANLIK] + [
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


def page_text(page) -> str:
    """Bir sayfanın metni. Okunamayan sayfa (ör. çok büyük resim) atlanır, kitabın kalanı yine alınır."""
    try:
        text = page.extract_text() or ""
    except Exception:  # noqa: BLE001 - bozuk sayfa
        return ""
    text = re.sub(r"(?<=[A-ZÇĞÖŞÜ])\ufffd|\ufffd(?=[a-zçğışöüA-ZÇĞÖŞÜ])", "İ", text)     # bazı eski kitaplarda İ harfi bozuk
    return text.replace("\ufffd", " ")


def clean_pages(pages: list[str]) -> str:
    """Kitap PDF'inden yalnız okunacak metni bırakır: her sayfada tekrar eden başlıklar, sayfa numaraları,
    içindekiler satırları ve sondaki kaynakça atılır; satır sonunda bölünen kelimeler birleştirilir."""
    lines = [[re.sub(r"\s+", " ", x).strip() for x in p.splitlines()] for p in pages]
    key = lambda x: re.sub(r"\d+", "", x).strip().lower()                       # "12 Beslenme Rehberi" = "Beslenme Rehberi"
    seen = Counter(k for page in lines for k in {key(x) for x in page} if k)
    often = max(4, len(pages) * 0.08)
    out = []
    for n, page in enumerate(lines):
        if n > len(lines) * 0.6 and any(re.fullmatch(r"(\d+\.? )?(KAYNAKLAR|KAYNAKÇA|Kaynaklar|Kaynakça|References)", x)
                                        for x in page[:6]):
            break
        keep = [x for x in page if seen[key(x)] < often and not re.search(r"\.{5,}|(\. ){4,}|…{2,}", x)]
        out.append("\n".join(keep))
    return re.sub(r"(\w)[-\u00ad]\n(\w)", r"\1\2", "\n\n".join(out))


def to_text(content: bytes, url: str) -> str:
    if ".pdf" in url:
        if not content.startswith(b"%PDF"):
            raise ValueError("site PDF yerine bir web sayfası döndürdü")
        from pypdf import PdfReader
        text = clean_pages([page_text(page) for page in PdfReader(io.BytesIO(content)).pages])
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
        if (OUT / f"{slug}.txt").exists():       # yeniden indirmek için dosyayı sil
            ok += 1
            continue
        for url in urls:                         # ilk açılan adres kullanılır
            try:
                r = requests.get(url, headers=HEADERS, timeout=180)
                r.raise_for_status()
                text = to_text(r.content, url)
                (OUT / f"{slug}.txt").write_text(f"# {title}\n\nKaynak: {url}\n\n## Metin\n\n{text}\n",
                                                 encoding="utf-8")
                print(f"İndirildi: {title} ({len(text)} karakter)")
                ok += 1
                break
            except Exception as e:
                print(f"Atlandı: {title} ({e})", file=sys.stderr)
    print(f"{ok}/{len(SOURCES)} kaynak hazır. Şimdi: python -m wellcrew kb")


if __name__ == "__main__":
    main()
