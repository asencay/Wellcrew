"""Kural tabanlı Türkçe ayrıştırıcı: FakeLLM'in "beyni".

Gerçek dil modeli yokken (testler, internetsiz demo) kullanılır. Değerlendirmede de
"LLM'siz temel model" (baseline) olarak LLM ile karşılaştırılır. Bilerek basit tutuldu:
düzenli ifadeler (regex) ve kelime listeleri. Her fonksiyon bir şemanın (schemas.py)
alanlarını sözlük olarak döndürür.
"""
import re
from datetime import date, timedelta

from . import catalog, clock

WORD_NUMBERS = {"bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8,
                "dokuz": 9, "on": 10, "yarım": 0.5}
NUM = r"(\d+(?:[.,]\d+)?)"


def lower(text: str) -> str:
    """Türkçeye uygun küçük harf (İ -> i, I -> ı)."""
    return text.replace("İ", "i").replace("I", "ı").lower().strip()


_ASCII = str.maketrans("ğşıöüçâîû", "gsioucaiu")


def fold(text: str) -> str:
    """Küçük harf ve Türkçe karakterleri sadeleştirir (ğ->g, ş->s, ı->i ...).
    İnsanlar çoğu zaman Türkçe karakter kullanmadan yazar: 'gogsumde baski var'."""
    return lower(text).translate(_ASCII)


def _f(s):
    return float(s.replace(",", "."))


def _num_or_word(s):
    return WORD_NUMBERS[s] if s in WORD_NUMBERS else _f(s)


# --- ortak parçalar --------------------------------------------------------------

FUTURE = re.compile(r"yarın|düşünüyorum|planlıyorum|[ae]ca[ğk]ım|[ae]ce[ğk]im|istiyorum|\?|\b(mı|mi|mu|mü)\b")
FEELING = re.compile(r"hissediyorum|ağrı|ağrıyor|yorgun|uykusuz|stres|moral|bitkin|halsiz|keyifsiz|enerjik")
MEAL_WORDS = re.compile(r"kahvaltı|öğle|akşam yemeği|ara öğün|atıştır|yedim|içtim|yemek|yedik|içtik")
FOOD_HINTS = ["döner", "ayran", "pilav", "köfte", "çorba", "ekmek", "çay", "kahve", "salata", "makarna",
              "tost", "simit", "börek", "pizza", "hamburger", "meyve", "sandviç", "omlet", "lahmacun", "su "]


def coming_day(text: str, today: date) -> date | None:
    """Metinde geçen gün, bugünden ileriye doğru: 'yarın', 'cumartesi günü'. Gün yoksa None."""
    t = fold(text)
    if re.search(r"haftaya|(gelecek|onumuzdeki|sonraki) hafta", t):
        return None
    for days, word in enumerate(("bugun", "yarin")):
        if re.search(rf"\b{word}", t):
            return today + timedelta(days=days)
    for name in sorted(clock.WEEKDAYS, key=len, reverse=True):          # "cumartesi" "cuma"dan önce aranır
        if re.search(rf"\b{fold(name)}", t):
            return today + timedelta(days=(clock.WEEKDAYS.index(name) - today.weekday()) % 7)
    return None


DAY = re.compile(r"\b(bugun|yarin|pazartesi|sali|carsamba|persembe|cumartesi|cuma|pazar)(\w*)"
                 r"(?:\s+(?:gun|sabah|ogle|aksam|gece)(\w*))?(?!\w*\s+(?:kadar|degil))")


def target_day(text: str, today: date) -> date | None:
    """Bir işin alınacağı gün: 'yarınki yürüyüşümü cuma gününe al' -> cuma. Emin olunamazsa None."""
    t, to, source, named = fold(text), set(), set(), set()
    for m in DAY.finditer(t):
        name, ending, second = m[1], m[2], m[3] or ""
        named.add(name)
        if re.match(r"ki|[dt][ae]", ending) or re.match(r"ku|unde|[dt][ae]", second):      # "yarınki", "cuma günkü"
            source.add(name)
        elif re.fullmatch(r"y?[ae]", ending) or re.search(r"[ae]$", second):               # "cumaya", "cuma gününe"
            to.add(name)
    if not to and len(named) == 2 and len(source) == 1:                                    # "yarınki yürüyüşü cuma 8'e al"
        to = named - source
    if len(to) != 1 or named - to != source or re.search(r"\b(baska|farkli)|haftaya|hafta(ki)?\b", t):
        return None                                                                        # birden çok gün ya da iş var
    return coming_day(to.pop(), today)


def day_offset(t: str) -> int:
    if re.search(r"önceki gün|evvelsi gün|dünden önce", t):
        return -2
    if re.search(r"\bdün", t):
        return -1
    return 0


def meal_slot(t: str):
    if "kahvaltı" in t or re.search(r"\bsabah", t):
        return "breakfast"
    if re.search(r"ara öğün|atıştır", t):
        return "snack"
    if re.search(r"\böğle", t):
        return "lunch"
    if re.search(r"\bakşam", t):
        return "dinner"
    return None


# --- hareketler ----------------------------------------------------------------------

def _find_cardio(seg):
    for name, aliases in catalog.CARDIO.items():
        for a in aliases:
            if a in seg:
                return name, a
    return None, None


def _find_any_exercise(seg):
    """(standart ad, metinde geçen hâli) döndürür."""
    name = catalog.find_exercise(seg)
    if name:
        info = catalog.EXERCISES[name]
        alias = max((a for a in [name] + info["aliases"] if a in seg), key=len)
        return name, alias
    return _find_cardio(seg)


def _numbers(seg, alias=None) -> dict:
    out = {}
    m = re.search(NUM + r"\s*(kg|kilo(?!metre))", seg)
    if m:
        out["weight_kg"] = _f(m.group(1))
    m = re.search(r"(\d+)\s*[x×]\s*(\d+)", seg)
    if m:
        out["sets"], out["reps"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+)\s*set\s*(\d+)\s*tekrar", seg)
    if m:
        out["sets"], out["reps"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+)\s*['’]?\s*l[ıiuü]k?\s*(\d+)\s*set", seg)
    if m:
        out["reps"], out["sets"] = int(m.group(1)), int(m.group(2))
    if "sets" not in out:
        m = re.search(r"(\d+)\s*set", seg)
        if m:
            out["sets"] = int(m.group(1))
    if "reps" not in out:
        m = re.search(r"(\d+)\s*tekrar", seg)
        if m:
            out["reps"] = int(m.group(1))
        elif alias and "sets" in out:
            m = re.search(r"(\d+)\s+" + re.escape(alias), seg)      # "20 şınav 3 set"
            if m:
                out["reps"] = int(m.group(1))
    m = re.search(NUM + r"\s*(dakika|dk)", seg)
    if m:
        out["duration_min"] = _f(m.group(1))
    elif "yarım saat" in seg:
        out["duration_min"] = 30.0
    elif "bir buçuk saat" in seg:
        out["duration_min"] = 90.0
    else:
        m = re.search(r"(\d+(?:[.,]\d+)?|bir|iki|üç)\s*saat", seg)
        if m:
            out["duration_min"] = _num_or_word(m.group(1)) * 60
    m = re.search(NUM + r"\s*(km|kilometre)", seg)
    if m:
        out["distance_km"] = _f(m.group(1))
    else:
        m = re.search(r"(\d+)\s*(metre|m)\b", seg)
        if m:
            out["distance_km"] = int(m.group(1)) / 1000
    return out


def _segments(t):
    parts = re.split(r"[,;:]|\b(?:ve|sonra|ardından|ayrıca)\b", t)
    return [p.strip() for p in parts if p and p.strip()]


def parse_exercises(t):
    exercises = []
    for seg in _segments(t):
        name, alias = _find_any_exercise(seg)
        nums = _numbers(seg, alias)
        if name:
            ex = {"name": name, "weight_kg": None, "sets": None, "reps": None,
                  "duration_min": None, "distance_km": None}
            ex.update(nums)
            exercises.append(ex)
        elif exercises and nums:          # "28 dakika sürdü" gibi parça önceki harekete ait
            for k, v in nums.items():
                if exercises[-1][k] is None:
                    exercises[-1][k] = v
    return exercises


# --- yiyecekler ------------------------------------------------------------------------

STRIP = [r"\bönceki gün\b", r"\bevvelsi gün\b", r"\bbugün\b", r"\bdün\b",
         r"\b(öğle|akşam) yemeğinde\b", r"\b(öğle|akşam) yemeği olarak\b", r"\b(öğle|akşam) yemeği\b",
         r"\bkahvaltıda\b", r"\bkahvaltı olarak\b", r"\bkahvaltı\b", r"\bara öğünde\b", r"\bara öğün olarak\b",
         r"\bara öğün\b", r"\batıştırmalık olarak\b", r"\bsabah\b", r"\böğlen\b", r"\böğle\b", r"\bakşam\b",
         r"\b(yedim|içtim|yedik|içtik|vardı|aldım|tükettim|yiyorum|içiyorum)\b", r"\byemeğinde\b"]
UNITS = {"gram": "g", "gr": "g", "g": "g", "dilim": "dilim", "kase": "kase", "bardak": "bardak", "adet": "adet",
         "tane": "adet", "tabak": "tabak", "porsiyon": "porsiyon", "yemek kaşığı": "yemek kaşığı",
         "tatlı kaşığı": "tatlı kaşığı", "kaşık": "kaşık", "avuç": "avuç", "fincan": "fincan", "kutu": "kutu",
         "paket": "paket", "ml": "ml", "litre": "litre"}
QTY = re.compile(r"^(\d+(?:[.,]\d+)?|bir|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on|yarım)\s+(?:("
                 + "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True)) + r")\s+)?(.+)$")


def parse_foods(t):
    for p in STRIP:
        t = re.sub(p, " ", t)
    foods = []
    for piece in re.split(r"[,;:.]|\b(?:ve|ile|bir de|yanında)\b", t):
        piece = " ".join((piece or "").split())
        if not piece:
            continue
        m = QTY.match(piece)
        if m:
            amount = _num_or_word(m.group(1))
            unit = UNITS[m.group(2)] if m.group(2) else "adet"
            name = m.group(3)
        else:
            amount, unit, name = None, None, piece
        foods.append({"name": name.strip(), "amount": amount, "unit": unit})
    return foods


def fake_Entry(text, messages=None) -> dict:
    t = lower(text)
    entry = {"type": "other", "day_offset": day_offset(t), "meal": None, "exercises": [], "foods": []}
    if FUTURE.search(t) or FEELING.search(t):
        return entry
    exercises = parse_exercises(t)
    if exercises:
        entry.update(type="workout", exercises=exercises)
        return entry
    if MEAL_WORDS.search(t) or any(h in t + " " for h in FOOD_HINTS) or any(i in t for i in catalog.INGREDIENTS):
        foods = parse_foods(t)
        if foods:
            entry.update(type="meal", meal=meal_slot(t), foods=foods)
    return entry


# --- Baş Koç: niyet --------------------------------------------------------------------

QUESTION = re.compile(r"\?|\b(nasıl|neden|niye|ne kadar|kaç|nedir|ne yap|ne yemeliyim|öner|önerir|mı|mi|mu|mü)\b")
PLAN = re.compile(r"planla|plan yap|programımı (yap|hazırla|çıkar)|bugün ne var|programım ne|haftam nasıl|planım")
TOPICS = {
    "nutrition": r"protein|kalori|yemek|beslen|öğün|kilo ver|diyet|karbonhidrat|yağ|su iç|menü|alışveriş|"
                 r"kefir|yoğurt|takviye|kreatin|kafein|kahve|vitamin|whey|preworkout|pre-workout|gıda|besin",
    "recovery": r"uyku|uyu|hrv|nabız|toparlan|dinlen|yorgun|ağrı|stres|deload",
    "training": r"antrenman|set|tekrar|kas|squat|bench|deadlift|koşu|kardiyo|egzersiz|spor|ağırlık|program",
}


def topic_of(t):
    for topic, pattern in TOPICS.items():
        if re.search(pattern, t):
            return topic
    return "general"


def fake_Intent(text, messages=None) -> dict:
    from .agents import data_agent
    t = lower(text)
    if PLAN.search(t):
        intent = "plan"
    elif data_agent.wants(text):
        intent = "data"
    elif QUESTION.search(t):
        intent = "question"
    elif FEELING.search(t) or re.search(r"iyi hissediyorum|zindeyim|dinçim", t):
        intent = "checkin"
    elif fake_Entry(text)["type"] != "other":
        intent = "log"
    else:
        intent = "other"
    return {"intent": intent, "topic": topic_of(t)}


# --- Toparlanma: check-in ---------------------------------------------------------------

def _level(t, pattern, base=4):
    """Kelime bulunursa 4; önündeki iki kelimede 'çok' varsa 5, 'biraz' varsa 3."""
    m = re.search(pattern, t)
    if not m:
        return None
    before = t[:m.start()].split()[-2:]
    if any(w in ("çok", "aşırı", "fena", "berbat") for w in before):
        return 5
    if any(w in ("biraz", "hafif", "az") for w in before):
        return 3
    return base


def fake_CheckinParse(text, messages=None) -> dict:
    t = lower(text)
    soreness = _level(t, r"ağrı\w*|tutuldu\w*|sızl\w*")
    stress = _level(t, r"stres\w*|gergin\w*|endişe\w*")
    mood = None
    if re.search(r"çok iyi|harika|süper|enerjik|zinde|dinç", t):
        mood = 5
    elif re.search(r"\biyi\w*", t) and "iyi değil" not in t:
        mood = 4
    if re.search(r"yorgun|bitkin|halsiz|uykusuz|moralim bozuk|kötü|mutsuz|keyifsiz|iyi değil", t):
        mood = 1 if re.search(r"çok (yorgun|bitkin|kötü)|berbat", t) else 2
    return {"soreness": soreness, "stress": stress, "mood": mood}


# --- Öğrenme: "Diğer" sebebini kurala çevir ----------------------------------------------

WEEKDAY_WORDS = [("cumartesi", 5), ("pazartesi", 0), ("salı", 1), ("çarşamba", 2), ("perşembe", 3),
                 ("cuma", 4), ("pazar", 6)]
SLOT_WORDS = [("sabah", "morning"), ("öğle", "afternoon"), ("akşam", "evening")]


def fake_FeedbackRule(text, messages=None) -> dict:
    t = lower(text)
    m = re.search(r"(\d{1,2})(?:[:.]\d{2})?\s*['’]?\s*(?:den|dan|ten|tan)\s*önce", t)
    if m:
        return _rule("earliest_hour", m.group(1))
    m = re.search(r"(\d{1,2})(?:[:.]\d{2})?\s*['’]?\s*(?:den|dan|ten|tan)\s*sonra", t)
    if m:
        return _rule("latest_start_hour", m.group(1))
    day = next((day for word, day in WEEKDAY_WORDS if re.search(r"\b" + word, t)), None)
    slot = next((slot for word, slot in SLOT_WORDS if re.search(r"\b" + word, t)), None)
    if slot:
        return _rule("avoid_slot", slot, day)
    if day is not None:
        return _rule("avoid_weekday", str(day))
    exercise = catalog.find_exercise(t)
    if exercise:
        return _rule("exclude_exercise", exercise)
    food = next((food for food in sorted(catalog.INGREDIENTS, key=len, reverse=True) if food in t), None)
    return _rule("exclude_food", food) if food else _rule("none", None)


def _rule(rule_type: str, value: str | None, weekday: int | None = None) -> dict:
    return {"rule_type": rule_type, "value": value, "weekday": weekday}


# --- Güvenlik ------------------------------------------------------------------------------

def fake_SafetyReview(text, messages=None) -> dict:
    from .agents import safety
    reason = safety.rule_red_flag(text)
    return {"red_flag": reason is not None, "reason": reason}
