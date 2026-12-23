"""Sağlık ölçümlerinin tek listesi (katalog): telefondan gelen her veri türü burada bir kez tanımlanır.
İlk dokuz tür koçun kararlarında kullanılır; sonrakiler (yürüme nabzı, solunum hızı, kardiyo toparlanma, vücut
yağı, kat, ayakta kalma, farkındalık) gönderen kullanıcının ana ekranında görünür, karar için kullanılmaz.

Kestirme dosyasını okuyan kod, veritabanı, ekrandaki kartlar, Ayarlar > Telefon'daki liste, Veri ajanının
cevapları ve telefona yapıştırılan kestirme metni hep bu listeden okunur. Yeni bir veri türü eklemek için
buraya bir satır ve veritabanına bir sütun eklemek yeter.

Renkler: her ölçümün bir kimlik rengi var (adım hep turuncu, uyku hep mor). Yan yana çizilen renkler
(uyku evreleri) renk körlüğü testinden geçirildi.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    key: str                  # veritabanındaki sütun (daily_metrics)
    code: str                 # kestirme dosyasındaki kod (satırın ilk alanı)
    name: str                 # ekrandaki adı
    health_name: str          # Kestirmeler'deki Sağlık türünün adı
    health_en: str            # telefon İngilizceyse türün adı
    unit: str
    icon: str
    daily: str                # günlük değer: "toplam" (gün boyu toplanır), "ortalama", "son", "uyku" ya da "süre"
                              # ("süre": örneğin farkındalık oturumları; değer yok, başlangıç-bitiş arası toplanır)
    decimals: int
    goal: float | None        # günlük hedef (halka ve hedef çizgisi)
    phone_tip: str            # gelmiyorsa telefonda ne yapılır

    @property
    def group_by_day(self) -> bool:
        """Kestirmede 'Gün'e göre gruplanmalı mı? (Gün boyu toplanan ölçümler.)"""
        return self.daily == "toplam"


METRICS = [
    Metric("sleep_hours", "uyku", "Uyku", "Uyku Analizi", "Sleep Analysis", "saat", "🌙",
           "uyku", 1, 8,
           "Geceleri saati tak. iPhone'da Sağlık > Uyku > Uyku Programı açık olsun; saat uyku evrelerini kendisi "
           "kaydeder."),
    Metric("hrv_ms", "hrv", "HRV", "Kalp Atış Hızı Değişkenliği", "Heart Rate Variability", "ms", "💗",
           "ortalama", 0, None, "Saat HRV'yi çoğunlukla uyurken ölçer. Gece saati takman yeter."),
    Metric("resting_hr", "nabiz", "Dinlenik nabız", "Dinlenik Kalp Atış Hızı", "Resting Heart Rate", "atım/dk", "❤️",
           "ortalama", 0, None, "Saat gün içinde dinlenirken kendisi hesaplar. Saati gün boyu takman yeter."),
    Metric("steps", "adim", "Adım", "Adımlar", "Steps", "adım", "👟",
           "toplam", 0, 8000, "iPhone ve saat kendisi sayar."),
    Metric("active_kcal", "kalori", "Aktif kalori", "Aktif Enerji", "Active Energy", "kcal", "🔥",
           "toplam", 0, 500, "Saat kendisi hesaplar."),
    Metric("exercise_min", "egzersiz", "Egzersiz", "Egzersiz Dakikaları", "Exercise Minutes", "dk", "⏱️",
           "toplam", 0, 30, "Saat tempolu yürüyüşü ve antrenmanları kendisi sayar."),
    Metric("distance_km", "mesafe", "Mesafe", "Yürüme + Koşu Mesafesi", "Walking + Running Distance", "km", "📍",
           "toplam", 1, None, "iPhone ve saat kendisi ölçer."),
    Metric("vo2max", "vo2", "VO2max", "VO2 Maks (Kardiyo Formu)", "Cardio Fitness (VO2 Max)", "ml/kg/dk", "🫁",
           "son", 1, None,
           "Saatle dışarıda en az 20 dakikalık tempolu yürüyüş ya da koşu antrenmanı başlat; ölçümü saat yapar."),
    Metric("weight_kg", "kilo", "Kilo", "Kilo", "Weight (Body Mass)", "kg", "⚖️",
           "son", 1, None, "Tartıldığında Sağlık > Kilo > Veri Ekle ile gir ya da akıllı tartını Sağlık'a bağla."),
    # Aşağıdakiler ekranda gösterilir; koç kararlarında (hazırlık skoru, plan) kullanılmaz.
    Metric("walking_hr", "yurume_nabiz", "Yürüme nabzı", "Yürüme Kalp Atış Hızı Ortalaması",
           "Walking Heart Rate Average", "atım/dk", "🚶",
           "ortalama", 0, None, "Saat gün içindeki yürüyüşlerde kendisi hesaplar. Saati gün boyu takman yeter."),
    Metric("resp_rate", "solunum", "Solunum hızı", "Solunum Hızı", "Respiratory Rate", "nefes/dk", "🌬️",
           "ortalama", 1, None, "Saat uyurken ölçer. Geceleri saati tak; iPhone'da Uyku Programı açık olsun."),
    Metric("cardio_recovery", "kardiyo_toparlanma", "Kardiyo toparlanma", "Kardiyo Toparlanma",
           "Cardio Recovery", "atım/dk", "💓",
           "son", 0, None, "Saat bunu tempolu bir antrenman bitince ölçer. Antrenmanı saatte başlat ve bitir."),
    Metric("body_fat", "yag", "Vücut yağı", "Vücut Yağ Yüzdesi", "Body Fat Percentage", "%", "📏",
           "son", 1, None,
           "Akıllı tartın varsa Sağlık'a bağla ya da Sağlık > Vücut Ölçüleri > Vücut Yağ Yüzdesi'nden elle gir."),
    Metric("flights", "kat", "Kat çıkma", "Çıkılan Kat", "Flights Climbed", "kat", "🪜",
           "toplam", 0, None, "iPhone ve saat kendisi sayar."),
    Metric("stand_min", "ayakta", "Ayakta kalma", "Ayakta Kalma Süresi", "Stand Time", "dk", "🧍",
           "toplam", 0, None, "Saat kendisi sayar. Saati gün boyu takman yeter."),
    Metric("mindful_min", "farkindalik", "Farkındalık", "Farkındalık Dakikaları", "Mindful Minutes", "dk", "🧘",
           "süre", 0, None,
           "Saatteki Farkındalık uygulamasıyla bir nefes egzersizi yap ya da meditasyon uygulamanı Sağlık'a bağla."),
]
BY_KEY = {m.key: m for m in METRICS}
COLUMNS = [m.key for m in METRICS] + ["sleep_stages"]      # daily_metrics'teki ölçüm sütunları

# Uyku evreleri: hafiften derine (renkler tek tonun açıktan koyuya adımları). "uyku" evresiz uyku kaydıdır
# (eski saatler ve bazı uygulamalar evre yazmaz); "yatakta" uyku sayılmaz ve çubukta çizilmez.
SLEEP_STAGES = [("uyanik", "Uyanık", "#C9C2FF"), ("rem", "REM", "#A08FF5"), ("cekirdek", "Çekirdek", "#7A63E8"),
                ("derin", "Derin", "#5338C9"), ("uyku", "Evresiz", "#6B6F8A")]
ASLEEP_STAGES = {"rem", "cekirdek", "derin", "uyku"}


def fmt(value, decimals: int = 0) -> str:
    """Türkçe sayı yazımı: 8432 -> '8.432', 6.75 -> '6,8' (decimals=1)."""
    if value is None:
        return "-"
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_metric(key: str, value) -> str:
    """8432 adım -> '8.432 adım'; yüzde Türkçedeki gibi başa yazılır: '%21,5'."""
    m = BY_KEY[key]
    return f"%{fmt(value, m.decimals)}" if m.unit == "%" else f"{fmt(value, m.decimals)} {m.unit}"


def fmt_hours(hours) -> str:
    """6.75 -> '6 sa 45 dk'"""
    if hours is None:
        return "-"
    total = round(hours * 60)
    h, mi = divmod(total, 60)
    return f"{h} sa {mi:02d} dk" if h else f"{mi} dk"


SHORTCUT_NAME = "WellCrew"           # web sürümündeki kestirmenin adı: "Dene" düğmesi onu bu adla açar
# Web kestirmesinin en üstündeki Metin kutusu. Paylaşılan kestirmede bu yazı durur; her kullanıcı kendi adresini
# (Ayarlar > Hesap) bir kez buraya yapıştırır. Adres telefonda dosyaya yazılmaz: iCloud Drive gerekmez.
SHORTCUT_PLACEHOLDER = "ADRESİNİ BURAYA YAPIŞTIR"


def _health_lines(metrics) -> str:
    lines = []
    for m in metrics:
        grouping = ", günlere göre gruplanmış" if m.group_by_day else ""
        lines.append(f"- {m.health_name} ({m.health_en}){grouping}, kod: {m.code}")
    return "\n".join(lines)


_ROWS = ("Bulunan her örnek için şu biçimde bir metin satırı oluştur:\n"
         "kod;başlangıç tarihi;bitiş tarihi;değer;birim;kaynak\n"
         "Tarihleri saatiyle birlikte ISO 8601 biçiminde yaz. Bütün satırları yeni satırlarla tek bir metinde "
         "birleştir.")


SHORTCUT_HISTORY_INPUT = "gecmis"       # kestirme bu girdiyle çalışınca son 90 günü gönderir
SHORTCUT_HISTORY_DAYS = 90


def shortcut_description() -> str:
    """iPhone Kestirmeler'deki 'yazarak kestirme oluşturma' kutusuna yapıştırılacak metin.

    Kestirme verileri kişiye özel web adresine gönderir. Adres kestirmenin en üstündeki Metin kutusunda durur; metinde
    kimsenin adresi yoktur, kutuda SHORTCUT_PLACEHOLDER yazar. Kullanıcı kendi adresini oraya bir kez yapıştırır.
    Böylece aynı kestirme herkesle paylaşılabilir ve telefonda hiçbir dosya (iCloud Drive) gerekmez.
    Girdi "gecmis" ise son 90 gün gönderilir. Solunum hızı gece boyunca çok sık ölçülür; 90 günü binlerce satır olur ve
    kestirmeyi dakikalarca uzatır, o yüzden hep son 3 gün."""
    return (f"{SHORTCUT_NAME} adında, Sağlık uygulamasından son 3 günün (girdi \"{SHORTCUT_HISTORY_INPUT}\" ise son "
            f"{SHORTCUT_HISTORY_DAYS} günün) verilerini okuyup bir sunucuya gönderen bir kestirme yap.\n"
            f"En başta içinde yalnız \"{SHORTCUT_PLACEHOLDER}\" yazan bir Metin eylemi olsun; bu sunucu adresidir. "
            "Bu metin \"/api/saglik/\" içermiyorsa \"Önce adresini yapıştır: Kestirmeler'de WellCrew'u aç ve en "
            "üstteki kutuya WellCrew'daki Ayarlar > Hesap > Apple Sağlık adresini yapıştır.\" uyarısını göster ve "
            "kestirmeyi durdur.\n"
            f"Sonra Gün sayısı adında bir değişken yap: kestirmenin girdisi \"{SHORTCUT_HISTORY_INPUT}\" ise "
            f"{SHORTCUT_HISTORY_DAYS}, değilse 3.\n"
            "Her veri türü için ayrı bir Sağlık Örneklerini Bul eylemi kullan; başlangıç tarihi son Gün sayısı "
            f"gün içinde olsun (Solunum Hızı için her zaman son 3 gün):\n{_health_lines(METRICS)}\n{_ROWS} "
            "Bu metni URL İçeriğini Al eylemiyle en baştaki adrese gönder: yöntem POST, istek gövdesi "
            "Dosya, dosya olarak birleştirilmiş metin. Kestirmeye girdi geldiyse sunucunun cevabını göster; "
            "gelmediyse hiçbir şey gösterme.")
