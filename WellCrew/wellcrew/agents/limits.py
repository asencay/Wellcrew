"""Sakatlık ve zorlanma yolu: "dizim ağrıyor" diyen kullanıcının programını o bölgeyi zorlamayacak hâle getirir.

Teşhis koymaz. Yalnız hangi hareketin hangi bölgeyi zorladığını bilir (catalog.LOADS); o hareketleri takvimdeki
antrenmanlardan çıkarıp yerine aynı kas grubundan başka hareket koyar. Bölge profile yazılır, sonraki haftaların
planı da buna göre yapılır. Kullanıcı "dizim iyileşti" yazınca ya da Ayarlar > Profil'den kaldırınca biter.
"""
import re
from datetime import date, timedelta

from .. import catalog, clock, db
from ..rule_parser import fold
from ..services import learning
from . import training
from .calendar_agent import CalendarAgent

WORDS = {   # sadeleştirilmiş metinde (fold: küçük harf, ğ->g, ı->i) bölgenin adı
    "ayak_bilegi": r"ayak bile[gk]\w*", "el_bilegi": r"(el )?bile[gk]\w*", "diz": r"diz(im|ler|i|de)?\w*",
    "bel": r"bel(im|i|de)?\w*", "omuz": r"om(u)?z\w*"}
MINE = re.compile(r"\b(diz|bel|bileg|omz|omuzlar)[iu]?m|\b(agrim|agrisi|sakatligim|fitigim|problemim|sorunum)\b")
PAIN = re.compile(r"agri|sakat|incin|burk|zorlan|ameliyat|fitig|aciy|problem|sorun|rahatsiz|zedele")
HEALED = re.compile(r"iyiles|duzeldi|\bgecti\b|agrimiyor|agrisi kalmadi|agrim kalmadi")
STOP_NOTE = "Bir harekette ağrın artarsa o hareketi bırak ve bana yaz."


def parse(text: str) -> tuple[str, str] | None:
    """('add', 'diz'): bölge zorlanıyor; ('remove', 'diz'): iyileşmiş; None: mesaj bununla ilgili değil."""
    t = fold(text)
    area = next((a for a, words in WORDS.items() if re.search(r"\b" + words, t)), None)
    if not area or not MINE.search(t):
        return None
    if HEALED.search(t):
        return ("remove", area)
    return ("add", area) if PAIN.search(t) else None


def report(area: str, tb, today: date) -> dict:
    """Bölgeyi profile yazar ve önümüzdeki iki haftanın antrenmanlarını buna göre değiştirir (tek tıkla geri alınır)."""
    profile = db.get_profile()
    db.save_profile({"limitations": sorted({*(profile["limitations"] or []), area})})
    profile, cons = db.get_profile(), learning.constraints()
    calendar = CalendarAgent(tb, "sohbet", today.isoformat())
    edits, swaps = [], {}
    for event in calendar.training_events(today.isoformat(), (today + timedelta(days=14)).isoformat()):
        exercises, changes = training.avoid_risky(event["details"].get("exercises") or [], profile, cons)
        if changes:
            edits.append((event, {"details": {**event["details"], "exercises": exercises}}))
            swaps.update(changes)
    name = catalog.AREAS[area]
    if not edits:
        action = _log(area, f"{name} bölgeni not ettim; planlarında bu bölgeyi zorlamam")
        return {"reply": f"{name} bölgeni not ettim. Takvimindeki antrenmanlarda bu bölgeyi zorlayan bir hareket yok; "
                         f"sonraki planları da buna göre yaparım. {STOP_NOTE}", "action_ids": [action]}
    summary = f"{len(edits)} antrenmandan {name.lower()} bölgeni zorlayan hareketleri çıkardım"
    action = calendar.change_many(edits, summary, f"{name} bölgenin zorlandığını söyledin.", limitation=area)
    lines = "\n".join(f"- {old}: yerine {new}" if new else f"- {old}: çıkarıldı" for old, new in swaps.items())
    return {"reply": f"Geçmiş olsun. {summary[0].upper() + summary[1:]}:\n{lines}\n{STOP_NOTE} "
                     f"İyileşince bana yaz, eski programına dönelim.", "action_ids": [action]}


def healed(area: str) -> dict:
    left = [a for a in db.get_profile()["limitations"] or [] if a != area]
    db.save_profile({"limitations": left})
    action = _log(area, f"{catalog.AREAS[area]} bölgesi için kısıtlamayı kaldırdım", healed=True)
    return {"reply": f"Sevindim! {catalog.AREAS[area]} bölgesi için kısıtlamayı kaldırdım. Gelecek haftanın planında bu "
                     "bölgeyi çalıştıran hareketler yeniden olur; hafif bir ağırlıkla başla.", "action_ids": [action]}


def _log(area: str, summary: str, healed=False) -> int:
    return db.log_action("sohbet", "Antrenman ajanı", "limitation", summary, "Sen söyledin.",
                         {"limitation": area, "healed": healed, "week_of": clock.today().isoformat()})
