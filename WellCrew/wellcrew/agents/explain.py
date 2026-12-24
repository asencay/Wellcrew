"""Koçun kendi kararını açıklaması (explainability): "Neden taşıdın?", "Bu hafta ne değiştirdin?", "Bugün antrenman
yapmalı mıyım?" gibi sorular.
Cevaplar ölçümlerden, takvimden ve eylem kaydından kodla yazılır; dil modeli kullanılmaz."""
import re
from datetime import date, timedelta

from .. import clock, db, rule_parser
from ..services import actions, learning
from . import recovery
from .calendar_agent import CalendarAgent
from .checks import capitalize, first_sentences

WHY = re.compile(r"\b(neden|niye|niçin|ne diye)\b.*\b(taşı|ertele|kaydır|değiştir|hafiflet|iptal et|ekle|koy|sil|kaldır|"
                 r"yap|ver)(d|t)[ıiuü]n|"
                 r"\b(neden|niye|niçin) (pazar|salı|çarşamba|perşembe|cuma)\w*( günü)?( değil)?\s*\?*$")
# "Bu hafta ne değiştirdin?", "Benim için neler yaptın?" (fold edilmiş metinde)
CHANGES = re.compile(r"\b(ne(ler\w*|yi)?|bir ?sey\w*)\b.*\b(degistir|yap|tasi|ekle)(d|t)in\b|\bhangi degisiklik")
WHY_KIND = [(re.compile(r"taşı|ertele|kaydır"), "move_event"), (re.compile(r"değiştir|hafiflet|iptal"), "change_events"),
            (re.compile(r"ekle|koy"), "create_event")]
PRIMARY_ORDER = ["move_event", "change_events", "create_event", "create_tasks"]
# "Bugün antrenman yapmalı mıyım?", "Bugün spora gideyim mi?" (fold edilmiş metinde); yemek ve sayı soruları değil
TRAIN_TODAY = re.compile(r"^(?=.*\bbugun\b)(?=.*\b(antrenman|spor|idman|salon|calis|agirlik))"
                         r"(?!.*\b(kac|ne kadar|once|oncesi|sonra|sonrasi)\b)"
                         r".*\b(yap|git|gid|calis|kaldir)\w*(mali|meli|ayim|eyim|sam|sem|bilir)(yim)?\b|"
                         r"^(sence |simdi )?(antrenman|spor|idman|salon)\w* (yap|git|gid)\w*(mali|meli|ayim|eyim|bilir) mi|"
                         r"\bbugun ne yap(maliyim|ayim|sam)\b")


def _lower_first(text: str) -> str:
    """Cümle ortasına giren özetin baştaki 'Bugün', 'Yarın' gibi kelimesini küçültür (ad ise dokunmaz)."""
    first = text.split(" ", 1)[0]
    return text if first not in ("Bugün", "Yarın", "Bu", "Haftanın") else first.lower() + text[len(first):]


def changes(text: str, today: date) -> str:
    """"Bu hafta (ya da bugün) ne değiştirdin?": haftanın planı (önceki pazar yapılır) ve koçun sonraki işleri,
    eylem kaydından."""
    when = "Bugün" if "bugün" in rule_parser.lower(text) else "Bu hafta"
    since = (today if when == "Bugün" else clock.monday_of(today) - timedelta(days=1)).isoformat()
    acts = [a for a in reversed(db.list_actions(300)) if a["ts"] >= since]
    planned = [a for a in acts if a["routine"] == "pazar" and a["action_type"] == "create_event" and a["status"] == "done"]
    lines = [f"Haftanın planını yaptım: takvime {len(planned)} etkinlik koydum"] if planned else []
    for a in acts:
        if a["routine"] != "pazar" and a["action_type"] in learning.PLAN_ACTIONS:
            summary = actions.current(a)["summary"] if a["status"] == "done" else a["summary"]
            lines.append(capitalize(clock.relative(summary, today)) + (" (geri alındı)" if a["status"] != "done" else ""))
    if not lines:
        return f"{when} planında bir değişiklik yapmadım."
    return f"{when} yaptıklarım:\n" + "\n".join(f"- {line}" for line in dict.fromkeys(lines))


def explain_last(text: str, today: date) -> str:
    """"Neden taşıdın?" gibi sorulara cevap: koçun son değişikliği ve gerekçesi. Gerekçe eylem kaydında hesaplanan
    değerlerle saklı (hazırlık skoru, HRV, nabız, uyku); dil modeli kullanılmaz, böylece sayı uydurulamaz."""
    notes = db.list_notifications(1)
    note = notes[0] if notes else None
    acts = [a for a in (db.get_action(i) for i in (note or {}).get("action_ids", [])) if a]
    clash = next((a for a in db.list_actions(30) if a["routine"] == "takvim"), None)
    if clash and (not note or clash["ts"] > note["ts"]):      # son iş: takvime eklenen etkinlikle çakışan antrenman
        acts = [clash]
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
    done = [actions.current(a) for a in acts if a["status"] == "done"]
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


def train_today(today: date, tb) -> str:
    """"Bugün antrenman yapmalı mıyım?": bugünün hazırlık skoru ve takvimdeki plan."""
    r = recovery.readiness(today, tb, learning.constraints()["readiness_offset"])
    events = [e for e in CalendarAgent(tb, "sohbet", today.isoformat()).training_events(
        today.isoformat(), (today + timedelta(days=7)).isoformat()) if e["end"] > clock.now().isoformat()[:16]]
    names = [(e["start"], e["title"].replace("WellCrew · ", "").split(":")[0]) for e in events]
    todays = [f"{name}, {start[11:16]}" for start, name in names if start[:10] == today.isoformat()]
    if r["low"]:
        out = [f"Bugün ağır antrenman yapma: hazırlık skorun {r['score']}/100, sınır {r['threshold']}."]
        out += [f"{capitalize(clock.relative(actions.current(a)['summary'], today))}." for a in db.list_actions(50)
                if a["action_type"] == "move_event" and a["routine"] == "sabah" and a["status"] == "done"
                and a["payload"].get("week_of") == today.isoformat()]
    elif r["score"] is None:
        out = ["Bugün için hazırlık skorun yok."]
    elif todays:
        out = [f"Evet, hazırsın: hazırlık skorun {r['score']}/100."]
    else:
        out = [f"Hazırsın, hazırlık skorun {r['score']}/100; ama bugün planında antrenman yok."]
    if todays:
        out.append(f"Bugünkü planın: {'; '.join(todays)}.")
    elif names:
        out.append(f"Sıradaki antrenmanın: {names[0][1]}, {clock.relative(clock.nice_time(names[0][0]), today)}.")
    return " ".join(out)
