"""Bir ölçümün ne demek olduğunu soran mesajlar ("aktif kalorinin anlamı ne?").

Bu sorular eskiden Veri ajanına gidiyor ve koç tanım yerine bugünkü sayıyı okuyordu. Burada cevap koddan gelir:
ölçümün sade bir tanımı, neden önemli olduğu ve varsa kullanıcının son değeri.
"""
import re
from datetime import date, timedelta

from .. import db
from ..metrics import BY_KEY, fmt_metric
from ..integrations.shortcuts_sync import kcal_plausible
from ..rule_parser import fold

ASK = re.compile(r"\banlam|\bne demek|\bnedir\b|\bne ise yarar|\bneye yarar|\bne olcer|\bneyi (olcer|gosterir)|"
                 r"\bnasil hesaplan|\bnasil olcul|\bacikla|\btanim")

PLAIN = {
    "sleep_hours": "Gece gerçekten uyuduğun süre. Yatakta uyanık geçen zaman sayılmaz.",
    "hrv_ms": "Kalp atışlarının arasındaki sürenin ne kadar değiştiği. Yüksek olması genelde vücudun dinlenmiş "
              "olduğunu, kendi ortalamanın altına düşmesi yorgunluk ya da stres olabileceğini gösterir.",
    "resting_hr": "Hiç hareket etmezken kalbinin dakikada kaç kez attığı. Kondisyon arttıkça genelde düşer; "
                  "birden yükselmesi yorgunluğa işaret olabilir.",
    "steps": "Gün içinde attığın adımların toplamı.",
    "active_kcal": "Gün içinde hareket ederek yaktığın enerji: yürüyüş, merdiven, spor. Vücudunun dinlenirken "
                   "harcadığı enerji (nefes, sindirim) buna dahil değildir. Günlük toplam yakımın bir parçasıdır.",
    "exercise_min": "Tempolu yürüyüş kadar ya da daha hızlı hareket ettiğin dakikalar. Saat bunu nabzına ve "
                    "hareketine bakarak sayar.",
    "distance_km": "Gün içinde yürüyerek ve koşarak gittiğin toplam yol.",
    "vo2max": "Vücudunun egzersizde kullanabildiği en fazla oksijen miktarı. Kondisyonunun en iyi "
              "göstergelerinden biridir; yükselmesi formunun arttığını gösterir.",
    "weight_kg": "Vücut ağırlığın. Kalori ve protein hedeflerin buna göre hesaplanır.",
    "walking_hr": "Normal yürürken kalbinin ortalama kaç kez attığı. Aynı tempoda zamanla düşmesi formunun "
                  "arttığını gösterir.",
    "resp_rate": "Uyurken dakikada kaç kez nefes aldığın.",
    "cardio_recovery": "Tempolu bir antrenman bittikten 1 dakika sonra nabzının ne kadar düştüğü. Ne kadar çok "
                       "düşerse kalbin o kadar hızlı toparlanıyor demektir.",
    "body_fat": "Vücut ağırlığının yüzde kaçının yağ olduğu.",
    "flights": "Gün içinde çıktığın kat sayısı (yaklaşık 3 metrelik bir yükselme bir kat sayılır).",
    "stand_min": "Gün içinde ayakta ve hareket hâlinde geçirdiğin dakikalar.",
    "mindful_min": "Nefes egzersizi ya da meditasyonla geçirdiğin dakikalar.",
}


def wants(text: str) -> list[str] | None:
    """Mesaj bir ölçümün anlamını soruyorsa o ölçümlerin anahtarları."""
    from .insight import _metrics_in      # döngüsel içe aktarmayı önler
    t = fold(text)
    if not ASK.search(t):
        return None
    keys = _metrics_in(t)
    return keys[:2] or None


def answer(keys: list[str], today: date) -> str:
    rows = db.without_demo(db.metrics_between((today - timedelta(days=13)).isoformat(), today.isoformat()))
    parts = []
    for key in keys:
        m = BY_KEY[key]
        text = f"{m.name}: {PLAIN[key]}"
        if m.goal:
            text += f" Uygulamadaki günlük hedef {fmt_metric(key, m.goal)}."
        last = next((r for r in sorted(rows, key=lambda r: r["date"], reverse=True) if r.get(key) is not None), None)
        if last and key == "active_kcal" and not kcal_plausible(last[key], last.get("steps"),
                                                                 last.get("exercise_min")):
            last = None                   # adımla uyuşmayan bir sayıyı tekrar okuma
        if last:
            when = "bugün" if last["date"] == today.isoformat() else "son kayıtta"
            text += f" Sende {when} {fmt_metric(key, last[key])}."
        parts.append(text)
    return "\n\n".join(parts)
