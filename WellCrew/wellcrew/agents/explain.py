"""Koçun kendi kararını açıklaması (explainability): "Neden taşıdın?", "bugün ne yaptın?" gibi sorular."""
import re
from datetime import date

from .. import clock, db, rule_parser
from .checks import first_sentences

WHY = re.compile(r"\b(neden|niye|niçin|ne diye)\b.*\b(taşı|ertele|kaydır|değiştir|hafiflet|iptal et|ekle|koy|sil|kaldır|"
                 r"yap|ver)(d|t)[ıiuü]n|\bne yaptın")
WHY_KIND = [(re.compile(r"taşı|ertele|kaydır"), "move_event"), (re.compile(r"değiştir|hafiflet|iptal"), "change_events"),
            (re.compile(r"ekle|koy"), "create_event")]
PRIMARY_ORDER = ["move_event", "change_events", "create_event", "create_tasks"]


def _lower_first(text: str) -> str:
    """Cümle ortasına giren özetin baştaki 'Bugün', 'Yarın' gibi kelimesini küçültür (ad ise dokunmaz)."""
    first = text.split(" ", 1)[0]
    return text if first not in ("Bugün", "Yarın", "Bu", "Haftanın") else first.lower() + text[len(first):]


def explain_last(text: str, today: date) -> str:
    """"Neden taşıdın?" gibi sorulara cevap: koçun son değişikliği ve gerekçesi. Gerekçe eylem kaydında hesaplanan
    değerlerle saklı (hazırlık skoru, HRV, nabız, uyku); dil modeli kullanılmaz, böylece sayı uydurulamaz."""
    notes = db.list_notifications(1)
    note = notes[0] if notes else None
    acts = [a for a in (db.get_action(i) for i in (note or {}).get("action_ids", [])) if a]
    morning_today = db.get_setting("last_morning") == today.isoformat()
    if not acts or acts[0]["routine"] == "pazar":
        if note and morning_today and not acts:
            head = note["text"].split("\n")[0].replace("Günaydın! ", "")
            return f"Bu sabah planında bir değişiklik yapmadım. {head}".strip()
        if acts:
            return "Bu hafta planında bir değişiklik yapmadım; takvimin pazar günü hazırladığım plandaki gibi."
        return "Henüz planında bir değişiklik yapmadım."
    t = rule_parser.lower(text)
    asked = next((kind for pattern, kind in WHY_KIND if pattern.search(t)), None)
    order = ([asked] if asked else []) + PRIMARY_ORDER
    acts.sort(key=lambda a: (order.index(a["action_type"]) if a["action_type"] in order else len(order), a["id"]))
    when = "Bu sabah" if acts[0]["routine"] == "sabah" and morning_today else "Son kontrolde"
    done = [a for a in acts if a["status"] == "done"]
    if not done:
        p = acts[0]
        return (f"{when} {_lower_first(clock.relative(p['summary'], today))}; sen geri aldın ve planın eski hâline "
                "döndü. Nedenini not ettim; bir dahakine buna göre karar veririm.")
    p, others = done[0], done[1:]
    parts = [p["reason"].strip(), f"Bu yüzden {_lower_first(clock.relative(p['summary'], today))}."]
    for a in others[:2]:
        why = first_sentences(a["reason"].strip(), 1).rstrip(".")
        parts.append(f"Ayrıca {_lower_first(clock.relative(a['summary'], today))}"
                     + (f": {why[:1].lower() + why[1:]}." if why else "."))
    parts.append("Beğenmezsen ana sayfadaki “Geri al” ile eski hâline döndürebilirsin.")
    return " ".join(x for x in parts if x)

