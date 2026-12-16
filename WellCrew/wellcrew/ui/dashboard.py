"""Bugün sayfasının verisi: ölçüm listesinden kartlarda gösterilecek sayıları hesaplar. Çizim yapmaz; bu yüzden
arayüz açılmadan test edilebilir. Ölçümler sağlık MCP sunucusundan gelir (örnek veri modu kapalıyken örnek
kayıtlar zaten gelmez)."""
from datetime import date, timedelta
from statistics import mean, pstdev

from .. import clock, db
from ..agents.recovery import HRV_SD_FLOOR, MIN_HISTORY, RHR_SD_FLOOR, WEIGHTS
from ..metrics import BY_KEY

DAY_NAMES = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]

# Ajanların adı (izdeki satırlar bu adla başlar), Ayarlar > Ajanlar'daki kısa adı ve ikonu.
AGENTS = [("Baş Koç", "Baş Koç", "sparkles"), ("Kayıt ajanı", "Kayıt", "notebook-pen"),
          ("Toparlanma ajanı", "Toparlanma", "heart-pulse"), ("Takvim ajanı", "Takvim", "calendar"),
          ("Antrenman ajanı", "Antrenman", "dumbbell"), ("Beslenme ajanı", "Beslenme", "salad"),
          ("Veri ajanı", "Veri", "chart-line"), ("Güvenlik denetçisi", "Güvenlik", "shield-check")]


def agent_of(line: str) -> tuple[int | None, str]:
    """İzdeki satırın hangi ajana ait olduğunu bulur: (AGENTS içindeki sırası, satırın geri kalanı)."""
    for i, (name, _, _) in enumerate(AGENTS):
        if line.startswith(name):
            return i, line[len(name):].lstrip(" :")
    return None, line


def remember(what: str, trace: list[str], text: str = ""):
    """Ajanların son işini saklar; Ayarlar > Ajanlar bunu gösterir (sayfa yenilense de kalır). Gün ve saat
    clock'tan gelir (örnek veri modunda örnek gün), böylece "Bugünün kaydı" sabah kontrolüyle aynı saati kullanır."""
    db.set_setting("last_run", {"what": what, "text": text[:90], "day": clock.today().isoformat(),
                                "time": clock.now().strftime("%H:%M"), "trace": list(trace or [])})


relative = clock.relative     # "25 Kasım Çarşamba 16:30" -> "yarın 16:30" (web arayüzü dash.relative diye kullanır)


def by_day(rows: list[dict]) -> dict:
    return {r["date"]: r for r in rows}


def latest(rows: list[dict], key: str, until: date) -> tuple[str, float] | None:
    """En son değer ve günü (until dahil)."""
    for r in reversed(rows):
        if r["date"] <= until.isoformat() and r.get(key) is not None:
            return r["date"], r[key]
    return None


def series(rows: list[dict], key: str, end: date, days: int) -> list[tuple[str, float | None]]:
    """Son `days` günün değerleri, eski günden yeniye (veri olmayan gün None)."""
    m = by_day(rows)
    out = []
    for i in range(days):
        d = (end - timedelta(days=days - 1 - i)).isoformat()
        out.append((d, (m.get(d) or {}).get(key)))
    return out


def change(rows: list[dict], key: str, until: date) -> tuple[float, str] | None:
    """En son değerin farkı: anlık ölçümlerde (HRV, nabız) önceki 7 günün ortalamasına, seyrek ölçümlerde
    (VO2max, kilo) bir önceki ölçüme göre."""
    last = latest(rows, key, until)
    if not last:
        return None
    day, value = last
    earlier = [r for r in rows if r.get(key) is not None and r["date"] < day]
    if BY_KEY[key].daily == "son":
        return (value - earlier[-1][key], "önceki ölçüme göre") if earlier else None
    start = (date.fromisoformat(day) - timedelta(days=7)).isoformat()
    week = [r[key] for r in earlier if r["date"] >= start]
    return (value - mean(week), "7 günlük ortalamana göre") if week else None


def direction(key: str, diff: float) -> str:
    """Farkın rengi için: 'good', 'bad' ya da '' (iyi mi kötü mü belli değilse, örneğin kilo)."""
    better = BY_KEY[key].higher_is_better
    if better is None or abs(diff) < 1e-9:
        return ""
    return "good" if (diff > 0) == better else "bad"


def week(rows: list[dict], key: str, today: date) -> list[tuple[str, float | None, str]]:
    """Bu haftanın (pazartesi-pazar) değerleri: (gün adı, değer, tarih)."""
    monday = today - timedelta(days=today.weekday())
    m = by_day(rows)
    out = []
    for i in range(7):
        d = (monday + timedelta(days=i)).isoformat()
        out.append((DAY_NAMES[i], (m.get(d) or {}).get(key), d))
    return out


def last_night(rows: list[dict], today: date) -> dict | None:
    """En son uyku kaydı (uyanılan gün). Bu sabahınki yoksa önceki gecelerden en yenisi."""
    for r in reversed(rows):
        if r["date"] <= today.isoformat() and r.get("sleep_hours") is not None:
            return r
    return None


def average(rows: list[dict], key: str, end: date, days: int) -> tuple[float, int] | None:
    start = (end - timedelta(days=days - 1)).isoformat()
    values = [r[key] for r in rows if start <= r["date"] <= end.isoformat() and r.get(key) is not None]
    return (mean(values), len(values)) if values else None


def normal_band(rows: list[dict], key: str, day: str) -> tuple[float, float, float, int] | None:
    """Toparlanma ajanının 'normal' dediği aralık (alt, üst, ortalama, gün sayısı): o günden önceki 30 günün
    ortalaması ± bir standart sapma; sapma en az ajanın kullandığı taban değer kadar. Ajan bu aralığın altını
    'normalin altında', üstünü 'normalin üstünde' sayar. En az MIN_HISTORY günlük geçmiş yoksa None."""
    start = (date.fromisoformat(day) - timedelta(days=30)).isoformat()
    history = [r[key] for r in rows if start <= r["date"] < day and r.get(key)]
    if len(history) < MIN_HISTORY:
        return None
    mu = mean(history)
    sd = max(pstdev(history), {"hrv_ms": HRV_SD_FLOOR, "resting_hr": RHR_SD_FLOOR}.get(key, 0.0))
    return mu - sd, mu + sd, mu, len(history)


def ring_segments(parts: dict) -> list[tuple[str, float, float]]:
    """Hazırlık halkasının dilimleri: (parça, skordaki payı, puanı). Pay, skora giren parçaların ağırlıklarından
    gelir (eksik parça varsa diğerlerinin payı büyür; skor da böyle hesaplanır)."""
    present = [k for k in ("hrv", "sleep", "rhr", "checkin") if k in parts]
    total = sum(WEIGHTS[k] for k in present)
    return [(k, WEIGHTS[k] / total, parts[k]) for k in present]


# Kararın başlığına konan kısa neden: hazırlığı en çok düşüren parça, kendi eşiğinin altındaysa.
# Eşikler Toparlanma ajanının hesabından: HRV ve nabızda 50 puan bir standart sapmaya, uykuda 75 puan 7 saate denk.
LEADS = {"hrv": (50, "HRV'n normalin altında."), "rhr": (50, "Dinlenik nabzın normalin üstünde."),
         "sleep": (75, "Uykun 7 saatin altında kaldı."), "checkin": (50, "Durum bildirimin düşük.")}
PRIMARY_ORDER = ["move_event", "change_events", "create_event", "create_tasks"]


def lead(readiness: dict) -> tuple[str, str] | None:
    """(parça, cümle): hazırlık düşükse en düşük parçanın kısa açıklaması."""
    if not readiness.get("low"):
        return None
    below = [(v, k) for k, v in readiness["parts"].items() if k in LEADS and v < LEADS[k][0]]
    if not below:
        return ("", "Hazırlığın düşük.")
    k = min(below)[1]
    return k, LEADS[k][1]


def decision(note: dict | None, acts: list[dict]) -> dict | None:
    """Koçun son kararı: en yeni bildirim ve onun eylemleri. Ana eylem taşıma ya da değiştirme (yoksa ekleme);
    diğerleri onun yanında 'ayrıca' diye yazılır. state: 'done' (yapıldı), 'undone' (hepsi geri alındı), 'none'
    (bildirim var ama değişiklik yok)."""
    if not note:
        return None
    acts = [a for a in acts if a]
    if not acts:
        return {"note": note, "routine": None, "primary": None, "others": [], "state": "none"}
    done = [a for a in acts if a["status"] == "done"]
    pool = done or acts
    primary = min(pool, key=lambda a: (PRIMARY_ORDER.index(a["action_type"]) if a["action_type"] in PRIMARY_ORDER
                                       else len(PRIMARY_ORDER), a["id"]))
    others = [a for a in pool if a["id"] != primary["id"]]
    return {"note": note, "routine": primary["routine"], "primary": primary, "others": others,
            "state": "done" if done else "undone"}


# --- takvim (Streamlit ve web arayüzü ortak) ---------------------------------------------------

def week_moves(monday: date) -> dict[str, dict]:
    """O haftada koçun taşıdığı (geri alınmamış) etkinlikler: etkinlik kimliği -> eski ve yeni saat."""
    first, last = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    out = {}
    for a in db.list_actions(120):                      # en yeniden eskiye
        pl = a["payload"]
        if a["action_type"] != "move_event" or a["status"] != "done" or "old_start" not in pl:
            continue
        if first <= pl["old_start"][:10] <= last or first <= pl["new_start"][:10] <= last:
            out.setdefault(pl["event_id"], pl)
    return out


def lanes(spans: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """Aynı saate denk gelen etkinlikleri yan yana koyar: her etkinlik için (sütun, o gruptaki sütun sayısı)."""
    order = sorted(range(len(spans)), key=lambda i: (spans[i][0], -spans[i][1]))
    out: list = [None] * len(spans)
    group, ends, group_end = [], [], 0.0

    def close():
        n = len(ends)
        for i, lane in group:
            out[i] = (lane, n)

    for i in order:
        s, e = spans[i]
        if group and s >= group_end:
            close()
            group, ends = [], []
        if not group:
            group_end = e
        lane = next((k for k, end in enumerate(ends) if end <= s), None)
        if lane is None:
            lane = len(ends)
            ends.append(e)
        else:
            ends[lane] = e
        group.append((i, lane))
        group_end = max(group_end, e)
    if group:
        close()
    return out
