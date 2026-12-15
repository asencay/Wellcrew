"""Görsel parçalar: hazırlık halkası, ölçüm kutuları, mini grafikler, adım çubukları ve çizgi grafik.

Her fonksiyon bir HTML/SVG metni döndürür; pages.show ile ekrana basılır. Renkler tokens.py'dan, görünüm style.py'deki
CSS'ten gelir. Animasyon sınıfları (wc-arc, wc-bar, wc-line, wc-pop, wc-refl, wc-fill) yalnız sayfa açılırken
oynar (.wc-anim). Grafiklerde her çubuğun ve noktanın üzerine gelince değerini yazan bir ipucu (title) vardır.
"""
import math
from html import escape

from ..metrics import SLEEP_STAGES, fmt, fmt_hours
from .icons import PATHS, icon as lucide
from .tokens import C, RING, SLEEP, rgba

FONT = "Hanken Grotesk, system-ui, sans-serif"      # SVG yazıları


def esc(text) -> str:
    return escape(str(text))


def ic(name: str, cls: str = "wc-ic") -> str:
    return lucide(name, cls)


def cap(text: str) -> str:
    """İlk harfi büyütür, Türkçeye uygun: 'ısınma' -> 'Isınma', 'iskele' -> 'İskele'."""
    text = str(text or "")
    if not text:
        return text
    first = {"i": "İ", "ı": "I"}.get(text[0], text[0].upper())
    return first + text[1:]


def card(title: str, body: str, right: str = "", icon: str = "", sub: str = "") -> str:
    return f'<div class="wc-card">{card_title(title, right, icon, sub)}{body}</div>'


def card_title(title: str, right: str = "", icon: str = "", sub: str = "") -> str:
    """Kart başlığı. icon bir Lucide ikonunun adıysa ikon çizilir (eski sayfalardaki emoji olduğu gibi yazılır)."""
    mark = lucide(icon) if icon in PATHS else esc(icon) if icon else ""
    small = f" <small>{esc(sub)}</small>" if sub else ""
    r = f'<span class="wc-right">{right}</span>' if right else ""
    return f'<div class="wc-card-title">{mark}<span>{esc(title)}{small}</span>{r}</div>'


def chip(text: str, kind: str = "") -> str:
    return f'<span class="wc-chip {kind}">{text}</span>'


def pair(wide: str, narrow: str, xwide: str = "", xxwide: str = "") -> str:
    """Aynı grafiğin geniş ve dar çizimi; kutunun genişliğine göre biri görünür (telefonda dar olan). xwide
    (kutu 1100px ve üstü) ve xxwide (1600px ve üstü) verilirse büyük ekranda onlar görünür; böylece çizim
    büyütülmez, yazılar iri durmaz."""
    cls = "wc-chartbox" + (" has-x" if xwide else "") + (" has-xx" if xxwide else "")
    extra = (f'<div class="wc-cx">{xwide}</div>' if xwide else "") + (f'<div class="wc-cxx">{xxwide}</div>' if xxwide else "")
    return f'<div class="{cls}"><div class="wc-cw">{wide}</div><div class="wc-cn">{narrow}</div>{extra}</div>'


# ---------------------------------------------------------------------------------------------
# Hazırlık halkası
# ---------------------------------------------------------------------------------------------

def _pol(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def _arc(cx, cy, r, a0, a1):
    (x0, y0), (x1, y1) = _pol(cx, cy, r, a0), _pol(cx, cy, r, a1)
    large = 1 if (a1 - a0) % 360 > 180 else 0
    return f"M{x0:.2f} {y0:.2f}A{r:.2f} {r:.2f} 0 {large} 1 {x1:.2f} {y1:.2f}"


def soft_ring(segments: list[tuple[str, float, float | None, str]], label: str = "",
              track: str | None = None) -> str:
    """Hazırlık halkası. segments: (ad, pay, puan 0-100, renk); paylar toplamı 1.

    Her dilim skordaki payı kadar yer kaplar ve o ölçümün puanı kadar dolar; dolu kısımlar birlikte skoru verir.
    Uçlar yuvarlak; dilimler arasında RING['gap_px'] piksel boşluk kalır (yuvarlak uç boşluğa taştığı için açı
    buna göre hesaplanır). Ölçüm yoksa boş bir iz çizilir. track: izin rengi (koyu kartta açık bir ton)."""
    size, stroke = RING["size"], RING["stroke"]
    track = track or C["track"]
    cx = cy = size / 2
    r = size / 2 - stroke / 2 - 2
    out = [f'<svg class="wc-ring" viewBox="0 0 {size} {size}" role="img" aria-label="{esc(label)}">']
    if not segments:
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{r:.2f}" fill="none" stroke="{track}" '
                   f'stroke-width="{stroke}"/>')
        return "".join(out) + "</svg>"
    gap = math.degrees((RING["gap_px"] + stroke) / r) if len(segments) > 1 else 0
    a = -90.0
    for k, (name, share, score, color) in enumerate(segments):
        sweep = 360 * share
        a0, a1 = a + gap / 2, a + sweep - gap / 2
        a += sweep
        if a1 - a0 < 0.5:
            continue
        if len(segments) == 1:
            a1 = a0 + 359.9
            track = (f'<circle cx="{cx}" cy="{cy}" r="{r:.2f}" fill="none" stroke="{track}" '
                     f'stroke-width="{stroke}"/>')
        else:
            track = (f'<path d="{_arc(cx, cy, r, a0, a1)}" fill="none" stroke="{track}" '
                     f'stroke-width="{stroke}" stroke-linecap="round"/>')
        fill = ""
        if score:
            af = a0 + (a1 - a0) * min(score, 100) / 100
            fill = (f'<path class="wc-arc" style="--d:{.25 + .35 * k:.2f}s" pathLength="100" '
                    f'd="{_arc(cx, cy, r, a0, af)}" fill="none" stroke="{color}" stroke-width="{stroke}" '
                    f'stroke-linecap="round"/>')
        shown = "-" if score is None else f"{score:.0f}/100"
        out.append(f'<g><title>{esc(name)}: {shown}, skordaki payı %{100 * share:.0f}</title>{track}{fill}</g>')
    return "".join(out) + "</svg>"


# ---------------------------------------------------------------------------------------------
# Ölçüm kutuları
# ---------------------------------------------------------------------------------------------

def stat_tile(icon_name: str, name: str, value_html: str = "", note_html: str = "", extra: str = "",
              when: str = "", empty: str = "", delay: float = 0, color: str = "") -> str:
    """Ölçüm kutusu: ikon ve ad, en son değer, kısa not ve mini grafik. Veri yoksa ne yapılacağını yazar.
    color: ölçümün kimlik rengi; ikon o renkte küçük bir rozetin içinde durur."""
    mark = (f'<span class="wc-tchip" style="--c:{color}">{lucide(icon_name)}</span>' if color
            else lucide(icon_name))
    head = (f'<div class="wc-tn">{mark}<span>{esc(name)}</span>'
            f'<span>{esc(when)}</span></div>')
    style = f' style="--d:{delay:.2f}s"'
    if empty:
        return (f'<div class="wc-t wc-up"{style}>{head}<div class="wc-tv wc-none">-</div>'
                f'<div class="wc-t-empty">{empty}</div></div>')
    return (f'<div class="wc-t wc-up"{style}>{head}<div class="wc-tv">{value_html}</div>'
            f'<div class="wc-tnote">{note_html}</div>{extra}</div>')


def spark(values: list, color: str, *, band: tuple | None = None, last_color: str | None = None,
          titles: list[str] | None = None, w: int = 140, h: int = 38) -> str:
    """Mini çizgi grafik. values: günlere göre değerler (None = o gün veri yok); band: (alt, üst) normal aralık,
    açık gri bir şerit olarak çizilir. Son nokta last_color renginde (örneğin normalin altındaysa 'düşük')."""
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(pts) < 2:
        return ""
    vals = [v for _, v in pts] + (list(band) if band else [])
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    n = max(len(values) - 1, 1)

    def xy(i, v):
        return 3 + (w - 8) * i / n, 4 + (h - 8) * (hi - v) / span

    out = [f'<svg class="wc-spark2" viewBox="0 0 {w} {h}" aria-hidden="true">']
    if band:
        y1, y0 = xy(0, band[1])[1], xy(0, band[0])[1]
        out.append(f'<rect x="0" y="{y1:.1f}" width="{w}" height="{max(y0 - y1, 1):.1f}" rx="3" fill="{C["band"]}"/>')
    coords = [xy(i, v) for i, v in pts]
    d = " ".join(f"{'M' if k == 0 else 'L'}{x:.1f} {y:.1f}" for k, (x, y) in enumerate(coords))
    out.append(f'<path class="wc-line" pathLength="100" d="{d}" fill="none" stroke="{color}" stroke-width="1.75" '
               f'stroke-linejoin="round" stroke-linecap="round"/>')
    lx, ly = coords[-1]
    out.append(f'<circle class="wc-pop" cx="{lx:.1f}" cy="{ly:.1f}" r="3" fill="{last_color or color}"/>')
    if titles:
        out += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="transparent"><title>{esc(titles[i])}</title></circle>'
                for (x, y), (i, _) in zip(coords, pts) if titles[i]]
    return "".join(out) + "</svg>"


def stage_bar(stages: dict) -> str:
    """Uyku evreleri: derinden hafife ince, parçalı bir çubuk ve altında derin uyku ile REM'in süresi."""
    names = {k: label for k, label, _ in SLEEP_STAGES}
    order = ["derin", "cekirdek", "rem", "uyanik", "uyku"]
    total = sum(stages.get(k) or 0 for k in order)
    if not total:
        return ""
    parts = [f'<i style="flex:{stages[k]:.3f};background:{SLEEP[k]}" title="{esc(names[k])}: {fmt_hours(stages[k])}">'
             f'</i>' for k in order if stages.get(k)]
    legend = "".join(f'<span><i style="background:{SLEEP[k]}"></i>{esc(names[k])} {hm(stages[k])}</span>'
                     for k in ("derin", "rem") if stages.get(k))
    aria = ", ".join(f"{names[k]} {fmt_hours(stages[k])}" for k in order if stages.get(k))
    return (f'<div class="wc-stagebar" role="img" aria-label="Uyku evreleri: {esc(aria)}">{"".join(parts)}</div>'
            f'<div class="wc-stagelegend">{legend}</div>')


def hm(hours: float) -> str:
    """1.05 -> '1:03'"""
    h, m = divmod(round(hours * 60), 60)
    return f"{h}:{m:02d}"


def meter(name: str, value: str, goal: str, pct: float, color: str | None = None, delay: float = 0,
          done_text: str = "") -> str:
    """Hedefe ilerleme çubuğu. Yazılar yazı renginde, renk sadece çubukta."""
    width = max(0.0, min(100.0, pct))
    done = f' <span class="wc-done">{lucide("circle-check")}{done_text}</span>' if done_text else ""
    goal_html = f" / {goal}" if goal else ""
    return (f'<div class="wc-meter"><div class="wc-meter-head"><span class="wc-meter-name">{name}</span>{done}'
            f'<span class="wc-meter-val"><b>{value}</b>{goal_html}</span></div>'
            f'<div class="wc-track"><div class="wc-fill" style="width:{width:.1f}%;background:{color or C["data"]};'
            f'--d:{.2 + delay:.2f}s"></div></div></div>')


# ---------------------------------------------------------------------------------------------
# Grafikler
# ---------------------------------------------------------------------------------------------

LIGHT = {"axis": C["line"], "above": C["data"], "below": C["data_soft"], "below_line": C["data_soft_line"],
         "target": C["ink"], "avg": C["ink2"], "label": C["ink"], "label2": C["ink2"], "band": C["band"],
         "line": C["data"], "dot": C["data"], "ring": C["surface"]}


def chart_colors(color: str) -> dict:
    """Grafik renkleri, verilen renkte (bir ölçümün kimlik rengi): çizgi, nokta ve çubuklar o renkte;
    hedefin altındaki çubuklar onun açık tonu."""
    return dict(LIGHT, above=color, below=rgba(color, .28), below_line=rgba(color, .8), line=color, dot=color)


def _bar_path(x, base, bw, top, r):
    r = max(0.0, min(r, bw / 2, base - top))
    return (f"M{x:.2f} {base:.2f}V{top + r:.2f}Q{x:.2f} {top:.2f} {x + r:.2f} {top:.2f}"
            f"H{x + bw - r:.2f}Q{x + bw:.2f} {top:.2f} {x + bw:.2f} {top + r:.2f}V{base:.2f}Z")


def _ref_labels(pw, fs, lines, c):
    """Hedef ve ortalama çizgilerinin yazıları, grafiğin sağındaki boşlukta. Üstteki çizginin yazısı çizginin
    üstüne, alttakinin yazısı altına konur; böylece iki yazı üst üste binmez."""
    out = []
    lines = sorted(lines, key=lambda x: x[0])                    # y'si küçük olan (yukarıdaki) önce
    for k, (y, text, color, weight) in enumerate(lines):
        ty = y - 5 if k == 0 else y + fs + 3
        out.append(f'<text x="{pw + 10:.1f}" y="{ty:.1f}" fill="{color}" font-family="{FONT}" font-size="{fs}" '
                   f'font-weight="{weight}">{esc(text)}</text>')
    return out


def _x_labels(n, cw, bw, labels, h, fs, c):
    out = []
    for i in sorted({0, n // 2, n - 1}):
        if i == 0:
            x, anchor = (cw - bw) / 2, "start"
        elif i == n - 1:
            x, anchor = i * cw + (cw + bw) / 2, "end"
        else:
            x, anchor = i * cw + cw / 2, "middle"
        out.append(f'<text x="{x:.1f}" y="{h - 6}" fill="{c["label2"]}" font-family="{FONT}" font-size="{fs}" '
                   f'text-anchor="{anchor}">{esc(labels[i])}</text>')
    return out


def step_bars(values: list, labels: list[str], titles: list[str], target: float | None, avg: float | None,
              vfmt=fmt, w: int = 640, h: int = 210, gutter: int = 92, fs: int = 12, c: dict = LIGHT,
              aria: str = "") -> str:
    """Günlük çubuklar. Hedefin üstündeki günler dolu, altındakiler soluk (açık dolgu ve ince çizgi); hedef yoksa
    hepsi dolu. Hedef (kesikli) ve ortalama (noktalı) çizgisi grafiğin içinde, değerleri sağ uçta.
    labels: x eksenindeki gün adları (ilk, orta ve son yazılır), titles: her çubuğun ipucu."""
    pt, pb = 12, 24
    n = len(values)
    pw = w - gutter
    present = [v for v in values if v is not None]
    ymax = max(present + [target or 0, avg or 0, 1]) * 1.08
    cw = pw / n
    bw = cw * (0.58 if n <= 31 else 0.7)
    base = h - pb
    ph = base - pt

    def y(v):
        return base - ph * v / ymax

    out = [f'<svg class="wc-chart" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(aria)}">',
           f'<line x1="0" x2="{pw:.1f}" y1="{base}" y2="{base}" stroke="{c["axis"]}" stroke-width="1"/>']
    radius = 4 if n <= 31 else 2
    for i, v in enumerate(values):
        if v is None:
            continue
        x = i * cw + (cw - bw) / 2
        top = min(y(v), base - 2)
        if target is None or v >= target:
            d, attrs = _bar_path(x, base, bw, top, radius), f'fill="{c["above"]}"'
        else:
            d = _bar_path(x + .5, base, bw - 1, top + .5, radius)
            attrs = f'fill="{c["below"]}" stroke="{c["below_line"]}" stroke-width="1"'
        out.append(f'<path class="wc-bar" style="--i:{i if n <= 31 else i // 3}" d="{d}" {attrs}>'
                   f'<title>{esc(titles[i])}</title></path>')
    refs = []
    if target is not None:
        yt = y(target)
        out.append(f'<line class="wc-refl" x1="0" x2="{pw + 6:.1f}" y1="{yt:.2f}" y2="{yt:.2f}" stroke="{c["target"]}" '
                   f'stroke-width="1.5" stroke-dasharray="5 4"/>')
        refs.append((yt, f"Hedef {vfmt(target)}", c["label"], 600))
    if avg is not None:
        ya = y(avg)
        out.append(f'<line class="wc-refl" x1="0" x2="{pw + 6:.1f}" y1="{ya:.2f}" y2="{ya:.2f}" stroke="{c["avg"]}" '
                   f'stroke-width="1.5" stroke-dasharray="1.5 3.5" stroke-linecap="round"/>')
        refs.append((ya, f"Ort. {vfmt(avg)}", c["label2"], 500))
    out += _ref_labels(pw, fs, refs, c)
    out += _x_labels(n, cw, bw, labels, h, fs, c)
    return "".join(out) + "</svg>"


def line_chart(values: list, labels: list[str], titles: list[str], avg: float | None, vfmt=fmt,
               unit: str = "", band: tuple | None = None, band_label: str = "", w: int = 640, h: int = 210,
               gutter: int = 92, fs: int = 12, c: dict = LIGHT, aria: str = "") -> str:
    """Günlük çizgi grafik: değerler, varsa normal aralık şeridi, noktalı ortalama çizgisi ve son değer.
    values'ta None olan günler atlanır (çizgi bir sonraki ölçüme bağlanır)."""
    pt, pb = 26 if band_label else 16, 24
    n = len(values)
    pw = w - gutter
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    vals = [v for _, v in pts] + (list(band) if band else []) + ([avg] if avg is not None else [])
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.12 or max(abs(hi) * 0.05, 1)
    lo, hi = lo - pad, hi + pad
    cw = pw / max(n, 1)

    def xy(i, v):
        return i * cw + cw / 2, pt + (h - pt - pb) * (hi - v) / (hi - lo)

    out = [f'<svg class="wc-chart" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(aria)}">']
    if band:
        y1, y0 = xy(0, band[1])[1], xy(0, band[0])[1]
        out.append(f'<rect x="0" y="{y1:.1f}" width="{pw:.1f}" height="{max(y0 - y1, 1):.1f}" rx="4" fill="{c["band"]}"/>')
        if band_label:
            out.append(f'<text x="0" y="{y1 - 7:.1f}" fill="{c["label2"]}" font-family="{FONT}" font-size="{fs}">'
                       f'{esc(band_label)}</text>')
    refs = []
    if avg is not None:
        ya = xy(0, avg)[1]
        out.append(f'<line class="wc-refl" x1="0" x2="{pw + 6:.1f}" y1="{ya:.1f}" y2="{ya:.1f}" stroke="{c["avg"]}" '
                   f'stroke-width="1.5" stroke-dasharray="1.5 3.5" stroke-linecap="round"/>')
        refs.append((ya, f"Ort. {vfmt(avg)}", c["label2"], 500))
    coords = [xy(i, v) for i, v in pts]
    if len(coords) > 1:
        d = " ".join(f"{'M' if k == 0 else 'L'}{x:.1f} {y:.1f}" for k, (x, y) in enumerate(coords))
        out.append(f'<path class="wc-line" pathLength="100" d="{d}" fill="none" stroke="{c["line"]}" stroke-width="2" '
                   f'stroke-linejoin="round" stroke-linecap="round"/>')
    sparse = len(pts) <= 12                      # az ölçüm varsa (VO2max, kilo) her ölçüm nokta olarak görünsün
    for (x, y), (i, v) in zip(coords, pts):
        if i == pts[-1][0]:
            out.append(f'<circle class="wc-pop" cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{c["dot"]}" stroke="{c["ring"]}" '
                       f'stroke-width="2.5"/>')
        elif sparse:
            out.append(f'<circle class="wc-refl" cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{c["line"]}" '
                       f'stroke="{c["ring"]}" stroke-width="1.5"/>')
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{max(6, cw / 2):.1f}" fill="transparent">'
                   f'<title>{esc(titles[i])}</title></circle>')
    if pts:
        # Son değer sağdaki boşlukta, noktanın hizasında. Ortalama yazısı çizginin son noktadan uzak yanına konur;
        # nokta çizgiye çok yakınsa son değer yazısı biraz kaydırılır (iki yazı üst üste binmesin).
        ly, lv = coords[-1][1], pts[-1][1]
        ty = ly + fs / 2 - 1
        if refs:
            ya, text, color, weight = refs.pop()
            if ly >= ya:
                ay, ty = ya - 5, max(ty, ya + fs - 2)
            else:
                ay, ty = ya + fs + 3, min(ty, ya - 1)
            out.append(f'<text x="{pw + 10:.1f}" y="{ay:.1f}" fill="{color}" font-family="{FONT}" font-size="{fs}" '
                       f'font-weight="{weight}">{esc(text)}</text>')
        out.append(f'<text class="wc-pop" x="{pw + 10:.1f}" y="{ty:.1f}" fill="{c["label"]}" font-family="{FONT}" '
                   f'font-size="{fs + 1}" font-weight="700">{esc(vfmt(lv))}{" " + esc(unit) if unit else ""}</text>')
    out += _ref_labels(pw, fs, refs, c)
    out += _x_labels(n, cw, cw * 0.0, labels, h, fs, c) if n > 1 else []
    return "".join(out) + "</svg>"


# ---------------------------------------------------------------------------------------------
# Liste satırları ve Ayarlar > Telefon bölümündeki akış
# ---------------------------------------------------------------------------------------------

def rows(items: list[tuple[str, str, str]]) -> str:
    """Liste satırları: (saat ya da simge, metin, etiket)."""
    return "".join(f'<div class="wc-row"><span class="wc-time">{a}</span><span>{b}</span>'
                   + (f'<span class="wc-tag">{esc(c)}</span>' if c else "") + "</div>" for a, b, c in items)


def flow(steps: list[tuple[str, str, str]]) -> str:
    """Verinin yolu: (simge, başlık, açıklama) adımları soldan sağa."""
    return '<div class="wc-flow">' + "".join(
        f'<div class="wc-step" style="animation-delay:{0.08 * i:.2f}s"><div class="wc-icon">{icon}</div>'
        f'<b>{esc(title)}</b><p>{text}</p></div>' for i, (icon, title, text) in enumerate(steps)) + "</div>"
