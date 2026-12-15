"""Tasarım token'ları: renk, boşluk, köşe, yazı, gölge ve hareket değerleri tek yerde.

Arayüzün CSS'i (style.py), çizimler (widgets.py) ve grafikler (pages.py) bu değerleri buradan okur; bir rengi
ya da boşluğu değiştirmek için yalnızca bu dosya değişir (Streamlit'in kendi renkleri için .streamlit/config.toml
da aynı değerleri taşır; testler ikisinin aynı olduğunu kontrol eder).

Renk düzenleri (PALETTES): zemin her birinde yumuşak, göz almayan açık bir ton; tek koyu kart koçun kartı.
(22 Kasım'daki Sis düzeni, gri-mavi zemin ve her yerde tek mavi, 24 Kasım'da "her yer mavi, gri ile sıkıcı" diye
bırakıldı; değerleri 24 Kasım yedeğinde duruyor.)
- kum: sıcak kum zemin, koyu kahve koç kartı, kiremit vurgu.
- orman: adaçayı zemin, koyu yeşil koç kartı, zümrüt vurgu.
- murdum: açık pudra zemin, mürdüm koç kartı, mercan vurgu; ölçüm renkleri daha canlı.
Kullanılan düzen DEFAULT_PALETTE (24 Kasım'da Mürdüm seçildi); WELLCREW_PALETTE ortam değişkeniyle başka biri
denenebilir (Streamlit'in kendi renkleri için config.toml'daki [theme] de değişmeli).

Renkler işiyle adlandırılır:
- coach: koç kartı ve seçili öğe (sayfa, gün, hafta, ölçüm düğmesi); üstündeki yazı coach_ink.
- accent: koçun takvimdeki antrenmanları, kayıtlardaki antrenman günleri, Streamlit'in odak ve sekme çizgisi.
  accent_ink onun üstündeki yazı.
- Ölçüm renkleri (hrv, heart, sleep, steps, fuel, body): her ölçümün kimlik rengi, kutusunda ve grafiğinde hep aynı
  (uyku hep mor, adım hep turuncu). Yan yana duran dört kutunun renkleri renk körlüğünde de ayrışır ve yanlarında
  her zaman ad ve ikon olur.
- Durum renkleri (low, mid, good): "low" her yerde düşük durum demektir; hep bir yazı ya da ikonla birlikte.
Kontrast: yazı/kart en az 4.5, ölçüm renkleri/kart en az 3, accent üstündeki yazı en az 4.5 (testlerde).
"""
import os

PALETTES = {
    "kum": {
        "bg": "#E7E2DB", "surface": "#F2EEE9", "inset": "#EAE5DE", "line": "#D9D1C6", "track": "#E0D9CF",
        "ink": "#2B2521", "ink2": "#6A6057",
        "coach": "#2E2521", "coach_hi": "#3E322C", "coach_ink": "#F5EFE9", "coach_ink2": "#C2B5A9", "coach_low": "#EC9478",
        "accent": "#B0502D", "accent_ink": "#FFF6F0", "glow": "#E0784C",
        "hrv": "#23817D", "heart": "#C0434B", "sleep": "#6F5BB5", "steps": "#C25A26", "fuel": "#9E7015", "body": "#8A5878",
        "low": "#B23A34", "mid": "#A97416", "good": "#3E8A5F",
    },
    "orman": {
        "bg": "#DDE5DE", "surface": "#EBF0EB", "inset": "#E2EAE3", "line": "#CCD6CD", "track": "#D5DED6",
        "ink": "#1D2622", "ink2": "#55635B",
        "coach": "#1B3A31", "coach_hi": "#27493F", "coach_ink": "#EEF5F1", "coach_ink2": "#A6BDB2", "coach_low": "#EE957C",
        "accent": "#23785A", "accent_ink": "#F2FBF6", "glow": "#3FB984",
        "hrv": "#1F8079", "heart": "#C4474A", "sleep": "#7458C2", "steps": "#C45E26", "fuel": "#9C7314", "body": "#2E7F86",
        "low": "#B33A35", "mid": "#A87515", "good": "#2E8A5E",
    },
    "murdum": {
        "bg": "#EDE2E3", "surface": "#F7EFEF", "inset": "#F0E4E5", "line": "#E0D1D2", "track": "#E6DADB",
        "ink": "#261F2A", "ink2": "#685E6B",
        "coach": "#2B1F36", "coach_hi": "#3C2B4B", "coach_ink": "#F6F0FA", "coach_ink2": "#C3B5D0", "coach_low": "#F59C84",
        "accent": "#C24B27", "accent_ink": "#FFFFFF", "glow": "#FF7A4D",
        "hrv": "#11867A", "heart": "#D63C56", "sleep": "#7E4DDD", "steps": "#D2581A", "fuel": "#A87A06", "body": "#A8448F",
        "low": "#C2363E", "mid": "#AE7708", "good": "#23905F",
    },
}
DEFAULT_PALETTE = "murdum"
PALETTE = os.environ.get("WELLCREW_PALETTE", DEFAULT_PALETTE)
if PALETTE not in PALETTES:
    PALETTE = DEFAULT_PALETTE
COLOR = PALETTES[PALETTE]

# Her ölçümün kimlik rengi (yukarıdaki ölçüm renklerinden biri).
METRIC_COLOR = {"hrv_ms": "hrv", "resting_hr": "heart", "sleep_hours": "sleep", "steps": "steps",
                "exercise_min": "steps", "distance_km": "steps", "active_kcal": "fuel", "weight_kg": "body",
                "vo2max": "body"}
DATA_SOFT_ALPHA = 0.16        # hedefin altında kalan çubukların dolgusu

# 4 piksellik adımlar. Kart içi boşluk 20-24, kartlar arası 16.
SPACE = {"1": 4, "2": 8, "3": 12, "4": 16, "5": 20, "6": 24, "8": 32, "10": 40, "12": 48}

# Köşeler: küçük düğme ve etiket 8, kart içi alan 12, kutucuk 18, büyük kart 22, hap biçimi 999.
RADIUS = {"sm": 8, "md": 12, "lg": 18, "xl": 22, "pill": 999}

FONT = {
    "display": "'Bricolage Grotesque', system-ui, sans-serif",  # başlıklar ve büyük sayılar
    "text": "'Hanken Grotesk', system-ui, -apple-system, 'Segoe UI', sans-serif",  # metin, etiket, düğme
}
# Yazı tipi dosyaları uygulamayla gelir (static/fonts, config.toml'daki fontFaces); internetten indirilmez.
# Yazı ölçeği (px): 12 eksen ve küçük not, 14 ikincil, 16 metin, 18 kart başlığı, 28 karar ve kutucuk sayısı,
# 36 selam, 80 hazırlık skoru.
TYPE = {"xs": 12, "sm": 14, "md": 16, "lg": 18, "xl": 28, "2xl": 36, "hero": 80}
WEIGHT = {"regular": 400, "medium": 500, "semibold": 600, "bold": 650}

# Hareket: kartlar kayarak girer, halka dolar, skor sayarak gelir. Sayfa her açıldığında bir kez oynar; aynı
# sayfada bir düğmeye basınca tekrar oynamaz. Bilgisayarda "hareketi azalt" açıksa hiçbiri oynamaz.
MOTION = {
    "fast_ms": 160, "enter_ms": 600, "ring_ms": 1100, "count_ms": 1000, "bar_stagger_ms": 32,
    "ease": "cubic-bezier(.2,.7,.2,1)", "ease_ring": "cubic-bezier(.3,.6,.2,1)",
}

# Hazırlık halkası: yuvarlak uçlu dilimler, aralarında 8 px boşluk.
RING = {"size": 230, "stroke": 16, "gap_px": 8}


def rgba(hex_color: str, alpha: float) -> str:
    """'#RRGGBB' rengini saydamlıkla yazar: rgba(r,g,b,a)."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha:g})"


def mix(a: str, b: str, t: float) -> str:
    """İki rengin arası: t=0 a, t=1 b."""
    x, y = (tuple(int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for h in (a, b))
    return "#" + "".join(f"{round(p + (q - p) * t):02X}" for p, q in zip(x, y))


# "data" eski ad (grafiklerin varsayılan rengi); accent ile aynı.
C = dict(COLOR, data=COLOR["accent"], data_soft=rgba(COLOR["accent"], DATA_SOFT_ALPHA),
         data_soft_line=rgba(COLOR["accent"], .55), band=rgba(COLOR["ink"], .06),
         accent_shadow=rgba(COLOR["accent"], .28), glow_soft=rgba(COLOR["glow"], .26),
         coach_track=rgba(COLOR["coach_ink"], .14))

SHADOW = {
    "card": f"0 1px 2px {rgba(COLOR['ink'], .06)}, 0 8px 24px {rgba(COLOR['ink'], .06)}",
    "raised": f"0 12px 32px {rgba(COLOR['ink'], .2)}",
}

# Uyku evreleri: uyku renginin koyudan açığa adımları (derin en koyu). Evresiz uyku gri.
SLEEP = {"derin": C["sleep"], "cekirdek": mix(C["sleep"], C["surface"], .3), "rem": mix(C["sleep"], C["surface"], .5),
         "uyanik": mix(C["sleep"], C["surface"], .66), "uyku": mix(C["ink2"], C["surface"], .45)}


def metric_color(key: str) -> str:
    """Bir ölçümün kimlik rengi (HRV yeşil, nabız kırmızı, uyku mor, adım turuncu...). Bilinmeyen ölçüm: accent."""
    return C[METRIC_COLOR.get(key, "accent")]


def streamlit_theme(palette: str | None = None) -> dict:
    """.streamlit/config.toml'daki [theme] renkleri: Streamlit'in kendi parçaları (sekmeler, giriş kutuları,
    seçim düğmeleri) bu renkleri kullanır. Testler config.toml'un bununla aynı olduğunu kontrol eder."""
    p = PALETTES[palette or PALETTE]
    return {"primaryColor": p["accent"], "backgroundColor": p["bg"], "secondaryBackgroundColor": p["inset"],
            "textColor": p["ink"], "borderColor": p["line"], "linkColor": p["accent"]}


# Koç kartı koyu olduğu için oradaki hazırlık halkası durum renklerinin açık tonlarını kullanır (koyu zeminde okunsun).
COACH_STATUS = {"low": C["coach_low"], "mid": mix(C["mid"], "#FFFFFF", .22), "good": mix(C["good"], "#FFFFFF", .3),
                "track": rgba(C["coach_ink"], .14)}


def status_kind(score) -> str | None:
    """Bir skorun (0-100) durumu: eşiğin altı 'low', 65'in altı 'mid', üstü 'good'."""
    from .. import config
    if score is None:
        return None
    return "low" if score < config.READINESS_LOW else "mid" if score < 65 else "good"


def status_color(score, dark: bool = False) -> str:
    """Bir skorun durum rengi (dark=True: koç kartının koyu zemini için açık tonlar)."""
    kind = status_kind(score)
    if dark:
        return COACH_STATUS[kind or "track"]
    return C[kind] if kind else C["track"]


def css_vars() -> str:
    """Token'ları CSS değişkenlerine çevirir: --wc-bg, --wc-space-4, --wc-radius-xl ..."""
    out = [f"--wc-{k.replace('_', '-')}:{v};" for k, v in C.items()]
    out += [f"--wc-shadow-{k}:{v};" for k, v in SHADOW.items()]
    out += [f"--wc-space-{k}:{v}px;" for k, v in SPACE.items()]
    out += [f"--wc-radius-{k}:{v}px;" for k, v in RADIUS.items()]
    out += [f"--wc-font-{k}:{v};" for k, v in FONT.items()]
    out += [f"--wc-text-{k}:{v}px;" for k, v in TYPE.items()]
    out += [f"--wc-weight-{k}:{v};" for k, v in WEIGHT.items()]
    out += [f"--wc-{k.replace('_ms', '').replace('_', '-')}:{v}{'ms' if k.endswith('_ms') else ''};"
            for k, v in MOTION.items()]
    return "".join(out)
