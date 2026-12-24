"""Beslenme ajanı: kalori ve protein hedefi, haftalık menü, alışveriş listesi, yiyecek kalorisi.

Hesaplar kurallıdır (Mifflin-St Jeor, ISSN protein aralığı); dil modeli burada karar vermez.
Besin değerleri catalog.py'deki yaklaşık tablolardan, bulunamazsa Open Food Facts'ten gelir.
"""
import math
import re

from .. import catalog
from ..rule_parser import fold, lower, parse_foods

ACTIVITY = {"az": 1.375, "orta": 1.55, "cok": 1.725}
KCAL_PER_KG = 7700          # 1 kg vücut ağırlığı yaklaşık 7700 kcal

# Katalogda olmayan sık yiyecekler: (kcal/100 g, protein/100 g, bir porsiyon gram). YAKLAŞIK değerler.
COMMON_FOODS = {
    "pilav": (150, 3.0, 150), "tavuklu pilav": (165, 8.5, 300), "tavuk pilav": (165, 8.5, 300),
    "nohutlu pilav": (165, 4.5, 300), "köfte": (240, 18.0, 150), "döner": (210, 18.0, 150),
    "ayran": (36, 1.7, 200), "çay": (1, 0.0, 100), "kahve": (2, 0.3, 100),
    "mercimek çorbası": (60, 3.5, 250), "çorba": (55, 2.5, 250), "simit": (330, 10.0, 110),
    "tost": (270, 13.0, 150), "salata": (40, 1.5, 200), "lahmacun": (230, 10.0, 150),
    "omlet": (155, 11.0, 120), "haşlanmış yumurta": (143, 12.6, 50),
    "çiğ köfte": (170, 4.5, 200), "dürüm": (220, 13.0, 250), "pide": (260, 11.0, 250), "mantı": (180, 7.5, 250),
    "börek": (300, 8.0, 150), "baklava": (430, 6.0, 80), "pizza": (265, 11.0, 300), "hamburger": (250, 13.0, 220),
    "patates kızartması": (310, 3.4, 150), "kola": (42, 0.0, 330), "çikolata": (540, 7.0, 40),
    "leblebi": (365, 20.0, 50), "tavuk": (165, 31.0, 150), "balık": (180, 22.0, 150), "balık ekmek": (210, 11.0, 250),
    "et": (230, 26.0, 120), "hindi": (150, 29.0, 150), "kıyma": (250, 25.0, 100), "sucuk": (430, 20.0, 40),
    "kebap": (230, 17.0, 200), "iskender": (190, 11.0, 350), "tantuni": (210, 12.0, 200), "gözleme": (250, 9.0, 200),
    "kumpir": (150, 4.5, 400), "menemen": (100, 5.5, 250), "karnıyarık": (130, 5.0, 250), "cacık": (45, 2.3, 200),
    "makarna": (160, 6.0, 250), "nohut": (165, 8.0, 200), "kuru fasulye": (120, 6.5, 250), "mercimek": (116, 9.0, 200),
    "ekmek": (265, 9.0, 50), "poğaça": (350, 8.0, 80), "peynir": (265, 14.0, 30), "yulaf": (380, 13.0, 50),
    "portakal": (47, 0.9, 200), "sütlaç": (130, 3.5, 200), "dondurma": (207, 3.5, 100), "kek": (370, 5.5, 80),
    "bisküvi": (450, 7.0, 30), "cips": (535, 6.5, 50), "protein tozu": (390, 78.0, 30), "whey": (390, 78.0, 30),
    "zeytinyağlı": (85, 2.0, 250), "dolma": (120, 3.5, 200), "sarma": (150, 2.5, 200),
}
# Malzeme tablosundakilerin bir porsiyonu (gram); burada olmayanlar 100 g sayılır
PORTION_GRAMS = {"beyaz peynir": 30, "kaşar peyniri": 30, "zeytin": 30, "bal": 20, "fıstık ezmesi": 30, "ceviz": 30,
                 "badem": 30, "zeytinyağı": 10, "yulaf ezmesi": 50, "yoğurt": 200, "süzme yoğurt": 200, "süt": 200,
                 "kefir": 200}
SLICE_GRAMS = {"ekmek": 25, "pizza": 110, "pide": 80, "börek": 100, "baklava": 30}     # bir dilim
UNIT_GRAMS = {"g": 1, "ml": 1, "litre": 1000, "kase": 200, "bardak": 200, "tabak": 250, "porsiyon": 250,
              "yemek kaşığı": 15, "tatlı kaşığı": 5, "kaşık": 10, "avuç": 30, "fincan": 70, "paket": 100}


def targets(profile: dict, fixes: dict | None = None) -> dict:
    """Günlük kalori ve protein hedefi. fixes: Güvenlik denetçisinin istediği düzeltmeler."""
    fixes = fixes or {}
    w, h, age = profile["weight_kg"], profile["height_cm"], profile["age"]
    bmr = 10 * w + 6.25 * h - 5 * age + (5 if profile.get("sex", "male") == "male" else -161)
    tdee = bmr * ACTIVITY.get(profile.get("activity", "orta"), 1.55)
    goal = profile.get("goal", "koru")
    notes = [f"Dinlenme enerjisi (Mifflin-St Jeor) {bmr:.0f} kcal x hareket katsayısı "
             f"{ACTIVITY.get(profile.get('activity', 'orta'), 1.55)} = {tdee:.0f} kcal."]
    if goal == "kilo_ver":
        deficit = 500
        if profile.get("target_weight_kg") and profile.get("weeks_to_target"):
            weekly = (w - profile["target_weight_kg"]) / profile["weeks_to_target"]
            deficit = max(0, weekly * KCAL_PER_KG / 7)
            notes.append(f"Hedefin haftada {weekly:.1f} kg vermek; bu günde {deficit:.0f} kcal açık demek.")
        if "max_deficit" in fixes and deficit > fixes["max_deficit"]:
            deficit = fixes["max_deficit"]
            notes.append(f"Güvenlik için açığı günde {deficit} kcal ile sınırladım.")
        kcal = tdee - deficit
    elif goal == "kilo_al":
        surplus = 300
        if profile.get("target_weight_kg") and profile.get("weeks_to_target"):
            weekly = (profile["target_weight_kg"] - w) / profile["weeks_to_target"]
            surplus = min(500, max(150, weekly * KCAL_PER_KG / 7))
            notes.append(f"Hedefin haftada {weekly:.2f} kg almak; bu günde {surplus:.0f} kcal fazla demek "
                         "(150-500 kcal arasında tutulur).")
        kcal = tdee + surplus
    elif goal == "kas":
        kcal = tdee + 250
        notes.append("Kas kazanmak için ihtiyacının 250 kcal üstü.")
    else:
        kcal = tdee
    if "min_kcal" in fixes and kcal < fixes["min_kcal"]:
        kcal = fixes["min_kcal"]
        notes.append(f"Güvenlik için kaloriyi en az {kcal} kcal'ye çıkardım.")
    per_kg = fixes.get("protein_per_kg") or (1.8 if goal == "kilo_ver" else 1.6)
    kcal = int(round(kcal / 10) * 10)
    return {"bmr": round(bmr), "tdee": round(tdee), "kcal": kcal, "protein_g": round(per_kg * w),
            "protein_per_kg": per_kg, "weekly_change_kg": round((kcal - tdee) * 7 / KCAL_PER_KG, 2), "notes": notes}


def _word(word: str) -> re.Pattern:
    """Kelimeyi Türkçe ekleriyle bulur: "balık" -> balığı, balıklı; "süt" -> sütlü (ama "bal", balıkta bulunmaz)."""
    w = fold(word)
    return re.compile(rf"\b{w}(l?[iu]|[ys][iu])?\b" if len(w) < 5 else rf"\b{w[:-1]}")


def _has(text: str, food: str) -> bool:
    """Yiyeceğin bütün kelimeleri metinde geçiyor mu?"""
    return all(_word(w).search(fold(text)) for w in re.findall(r"\w+", food) if w != "ve")


def dish_allowed(name: str, excluded: set) -> bool:
    """Yemek, kullanıcının istemediği yiyeceklerden birini içeriyor mu? Bir yemeğin tam adı yalnız o yemeği yasaklar."""
    items = [ing for ing, _ in catalog.DISHES.get(name, {"items": []})["items"]]
    text = " ".join([name, *items, *(catalog.GROUPS.get(ing, "") for ing in items)])
    return not any(food.lower() == name.lower() if any(food.lower() == n.lower() for n in catalog.DISHES)
                   else _has(text, food) for food in excluded)


def dishes(slot: str, excluded: set) -> list[str]:
    return [n for n, d in catalog.DISHES.items() if d["slot"] == slot and dish_allowed(n, excluded)]


def weekly_menu(tg: dict, cons: dict, week_start: str, offset: int = 0) -> list[dict]:
    """7 günlük menü. Yemekler sırayla döner; porsiyonlar kalori hedefine göre ölçeklenir."""
    from datetime import date, timedelta
    start = date.fromisoformat(week_start)
    by_slot = {slot: dishes(slot, cons["exclude_foods"]) for slot in catalog.MEAL_SLOTS}
    days = []
    for i in range(7):
        meals = {}
        for slot, options in by_slot.items():
            if options:
                meals[slot] = {"dish": options[(i + offset) % len(options)]}
        base = sum(catalog.dish_nutrition(m["dish"])[0] for m in meals.values()) or 1
        scale = min(1.6, max(0.7, tg["kcal"] / base))
        for m in meals.values():
            k, p = catalog.dish_nutrition(m["dish"], scale)
            m.update(scale=round(scale, 2), kcal=k, protein_g=p)
        days.append(_total({"date": (start + timedelta(days=i)).isoformat(), "meals": meals}))
    return days


def _total(day: dict) -> dict:
    return {**day, "kcal": round(sum(m["kcal"] for m in day["meals"].values())),
            "protein_g": round(sum(m["protein_g"] for m in day["meals"].values()))}


# --- menüden bir yemeği değiştirme (services/plan_edits.py) ---

def other_dish(menu: list[dict], day_index: int, slot: str, excluded: set, rejected=()) -> str | None:
    """O öğün için başka bir yemek: bugün reddedilmemiş, bu hafta en az çıkan."""
    today = {m["dish"] for m in menu[day_index]["meals"].values()}
    week = [m["dish"] for d in menu for m in d["meals"].values()]
    options = [n for n in dishes(slot, excluded) if n not in today]
    return min(options, key=lambda n: (n in rejected, week.count(n)), default=None)


def find_dish(wish: str, slot: str) -> str | None:
    """Kullanıcının istediği yemek: önce o öğünün yemekleri, sonra bütün yemekler, sonra hazır yiyecekler (lahmacun)."""
    hits = [n for n in catalog.DISHES if _has(n, wish)]
    hits.sort(key=lambda n: catalog.DISHES[n]["slot"] != slot)
    ready = [k for k in COMMON_FOODS if fold(k) == fold(wish.strip())]
    return next(iter([*hits, *(k[:1].upper() + k[1:] for k in ready)]), None)


def meal(dish: str, kcal: float) -> dict:
    """Yemeğin menüdeki kaydı. Porsiyon, yerine geçtiği yemeğin kalorisine göre ölçeklenir."""
    if dish not in catalog.DISHES:                       # hazır yiyecek: bir porsiyon
        info = lookup_food(dish, online=False)
        return {"dish": dish, "scale": 1, "kcal": info["kcal"], "protein_g": info["protein_g"], "grams": info["grams"]}
    scale = round(min(1.6, max(0.7, kcal / catalog.dish_nutrition(dish)[0])), 2)
    k, p = catalog.dish_nutrition(dish, scale)
    return {"dish": dish, "scale": scale, "kcal": k, "protein_g": p}


def set_meal(day: dict, slot: str, new: dict):
    """Günün bir öğününe yeni yemeği koyar ve günün toplamını yeniler."""
    day["meals"][slot] = new
    day.update(_total(day))


def shopping_list(menu: list[dict]) -> list[dict]:
    """Menüdeki malzemeleri toplar; reyona göre sıralı alışveriş maddeleri döndürür."""
    grams, ready = {}, []
    for day in menu:
        for m in day["meals"].values():
            if m["dish"] not in catalog.DISHES:
                ready.append({"title": f"{m['dish']} ({m['grams']} g)", "notes": "Hazır yemek"})
                continue
            for ing, g in catalog.DISHES[m["dish"]]["items"]:
                grams[ing] = grams.get(ing, 0) + g * m["scale"]
    items = ready
    for ing, g in grams.items():
        info = catalog.INGREDIENTS[ing]
        if info.get("piece_g"):
            amount = f"{math.ceil(g / info['piece_g'])} {info['unit']}"
        elif g >= 1000:
            amount = f"{math.ceil(g / 100) / 10:g} kg"
        else:
            amount = f"{math.ceil(g / 50) * 50} g"
        items.append({"title": f"{ing.capitalize()} ({amount})", "notes": info["category"]})
    return sorted(items, key=lambda x: (x["notes"], x["title"]))


# --- kaydedilen yiyeceğin kalorisi -------------------------------------------------------

def _grams(amount, unit, piece_g, portion_g):
    if amount is None:
        return piece_g or portion_g
    if unit in UNIT_GRAMS:
        return amount * UNIT_GRAMS[unit]
    return amount * (piece_g or portion_g)        # adet, dilim, kutu ...


def lookup_food(name: str, amount=None, unit=None, online=True) -> dict | None:
    """Yiyeceğin yaklaşık kalori ve proteini. Bilinmiyorsa None."""
    # Adı metinde geçen en uzun yiyecek: "tavuklu makarna" makarna sayılır; "balık" içindeki "bal" sayılmaz
    foods = sorted([*COMMON_FOODS, *catalog.INGREDIENTS], key=len, reverse=True)
    key = next((k for k in foods if _has(name, k)), None)
    if key:
        if key in COMMON_FOODS:
            kcal, protein, portion = COMMON_FOODS[key]
            piece = SLICE_GRAMS.get(key) if unit == "dilim" else None
        else:
            info = catalog.INGREDIENTS[key]
            kcal, protein, portion, piece = info["kcal"], info["protein"], PORTION_GRAMS.get(key, 100), info.get("piece_g")
        g = _grams(amount, unit, piece, portion)
        return {"name": key, "kcal": round(kcal * g / 100), "protein_g": round(protein * g / 100, 1),
                "grams": round(g), "source": "WellCrew tablosu (yaklaşık)"}
    if online:
        from ..integrations import openfoodfacts
        info = openfoodfacts.lookup(fold(name))
        if info:
            g = _grams(amount, unit, None, 100)
            return {"name": name, "kcal": round(info["kcal_100g"] * g / 100),
                    "protein_g": round(info["protein_100g"] * g / 100, 1),
                    "grams": round(g), "source": f"Open Food Facts: {info['product']}"}
    return None


# --- "X yesem mi?" sorusu ------------------------------------------------------------------

FOOD_QUESTION = re.compile(r"^(?P<food>.+?)\s+(yesem mi|yiyebilir miyim|yiyeyim mi|yiyim mi|yemeli miyim|icsem mi|icebilir miyim|"
                           r"iceyim mi|kac kalori|kalorisi ne kadar|kac kcal)")
FILLER = {"bu", "bugun", "simdi", "aksam", "oglen", "ogle", "sabah", "gece", "biraz", "acaba", "ya", "sence"}


def food_question(text: str) -> str | None:
    """'Akşam çiğ köfte yesem mi?' -> 'çiğ köfte'. Yiyecek sorusu değilse None."""
    m = FOOD_QUESTION.search(fold(text))
    if not m:
        return None
    # fold() harf sayısını değiştirmez; bulunan yeri asıl (Türkçe karakterli) metinden alırız
    words = [w for w in lower(text)[m.start("food"):m.end("food")].split() if fold(w) not in FILLER]
    return " ".join(words) or None


def food_advice(text: str, toolbox, today: str) -> dict | None:
    """Yiyecek sorusuna hesapla cevap verir: yiyeceğin kalorisi, bugün yenen ve günlük hedef.
    Sayıların hepsi koddan gelir; dil modeli kullanılmaz (uydurma olmasın)."""
    phrase = food_question(text)
    if not phrase:
        return None
    food = (parse_foods(phrase) or [{"name": phrase, "amount": None, "unit": None}])[0]
    info = lookup_food(food["name"], food["amount"], food["unit"])
    label = info["name"] if info else food["name"]
    if not info:
        return {"reply": f"'{label}' için kalori bilgisi bulamadım, o yüzden hedefine uyar mı hesaplayamıyorum. "
                         f"Yersen '{label} yedim' diye yaz, kaydedeyim.", "found": False}
    tg = targets(toolbox.call("health", "get_profile"))
    meals = toolbox.call("health", "get_meals", start=today, end=today)["items"]
    eaten = round(sum(m.get("kcal") or 0 for m in meals))
    left = tg["kcal"] - eaten - info["kcal"]
    name = ("İ" if label[:1] == "i" else label[:1].upper()) + label[1:]
    lines = [f"{name} (yaklaşık {info['grams']} g): {info['kcal']} kcal ve {info['protein_g']:g} g protein."]
    lines.append(f"Bugün şimdiye kadar {eaten} kcal kaydettin; günlük hedefin {tg['kcal']} kcal.")
    if left >= 0:
        lines.append(f"Yersen gün sonuna {left} kcal kalır, hedefine sığıyor.")
    else:
        lines.append(f"Yersen hedefini {-left} kcal aşarsın; porsiyonu küçült ya da sonraki öğünü hafif tut.")
    if info["kcal"] and info["protein_g"] * 100 / info["kcal"] < 4:
        lines.append("Proteini az; yanına ayran ya da yoğurt eklersen protein hedefine yardımcı olur.")
    source = info["source"].replace(" (yaklaşık)", "")
    lines.append(f"Yersen '{label} yedim' yaz, kaydedeyim. (Değerler yaklaşık, kaynak: {source}.)")
    return {"reply": " ".join(lines), "found": True}


# --- "protein için ne yesem?" sorusu --------------------------------------------------------

# Marketten alınıp pişirmeden (yumurtada 10 dakikalık haşlamayla) yenebilen, protein oranı yüksek ve genelde ucuz
# yiyecekler: (tablodaki ad, gösterilen ad, porsiyon, gram, not). Besin değerleri tablodan hesaplanır.
QUICK_PROTEIN = [
    ("süzme yoğurt", "Süzme yoğurt", "1 kase", 200, ""),
    ("haşlanmış yumurta", "Yumurta", "2 adet", 100, "haşlaması 10 dakika"),
    ("lor peyniri", "Lor peyniri", "1 küçük kase", 100, ""),
    ("leblebi", "Leblebi", "1 avuç", 50, ""),
    ("beyaz peynir", "Beyaz peynir", "2 dilim", 60, ""),
    ("süt", "Süt", "1 büyük bardak", 250, ""),
]
SUGGEST_FOOD = re.compile(r"ne yesem|ne yiyeyim|ne yiyebilirim|ne yemeliyim|ne alayim|ne alabilirim|neler yiye|"
                          r"\boner|tavsiye|hangi (yiyecek|besin|urun|gida)|atistirmalik|marketten|kaynak|kaynag")


ABOUT_PROTEIN = re.compile(r"ne kadar|ne zaman|nasil|hangi saat|kac (kez|kere|gram|olcek)|\btoz|\bwhey|\bshake|takviye")


def protein_question(text: str) -> bool:
    """'Protein için marketten ne önerirsin?' gibi yiyecek önerisi isteyen mesajlar. 'Günde ne kadar protein
    almalıyım?' ve 'Protein tozunu ne zaman içmemi önerirsin?' gibi bilgi soruları buraya girmez; onları bilgi
    tabanı (RAG) cevaplar."""
    t = fold(text)
    return "protein" in t and not ABOUT_PROTEIN.search(t) and bool(SUGGEST_FOOD.search(t))


def protein_suggestions(toolbox, today: str, excluded=()) -> dict:
    """Bugün kaydedilen proteini günlük hedefle karşılaştırır ve hazır, protein yüksek yiyecekler önerir.
    Sayıların hepsi tablodan ve koddan gelir; dil modeli kullanılmaz (uydurma olmasın). Fiyat bilgisi yoktur."""
    excluded = {lower(e) for e in excluded}
    profile = toolbox.call("health", "get_profile")
    tg = targets(profile)
    meals = toolbox.call("health", "get_meals", start=today, end=today)["items"]
    eaten = round(sum(m.get("protein_g") or 0 for m in meals))
    options = []
    for name, label, portion, grams, note in QUICK_PROTEIN:
        info = lookup_food(name, grams, "g", online=False)
        if info and not {name, lower(label)} & excluded:
            options.append({**info, "label": label, "portion": portion, "note": note})
    if profile.get("goal") == "kilo_ver":       # kilo verirken önce kalorisine göre en çok protein veren
        options.sort(key=lambda o: -o["protein_g"] / max(o["kcal"], 1))
    else:
        options.sort(key=lambda o: -o["protein_g"])
    options = options[:5]
    if meals and eaten >= tg["protein_g"]:
        intro = (f"Bugün kaydettiğin öğünlerde {eaten} g protein var; günlük hedefin {tg['protein_g']} g, "
                 "hedefe ulaşmışsın. Yine de istersen")
    elif meals:
        intro = (f"Bugün kaydettiğin öğünlerde {eaten} g protein var; günlük hedefin {tg['protein_g']} g, "
                 f"{tg['protein_g'] - eaten} g kaldı.")
    else:
        intro = f"Bugün henüz öğün kaydetmemişsin; günlük protein hedefin {tg['protein_g']} g."
    items = [f"- {o['label']}, {o['portion']} ({o['grams']} g{'; ' + o['note'] if o['note'] else ''}): "
             f"{round(o['protein_g'])} g protein, {o['kcal']} kcal" for o in options]
    outro = []
    if len(options) >= 2:
        a, b = options[:2]
        outro.append(f"Örneğin {lower(a['label'])} ve {lower(b['label'])} birlikte yaklaşık "
                     f"{round(a['protein_g'] + b['protein_g'])} g protein eder.")
    if options:
        outro.append(f"Yersen '{lower(options[0]['label'])} yedim' diye yaz, kaydedeyim. "
                     "(Değerler yaklaşık; fiyatları bilmiyorum, markete göre değişir.)")
    # Listeden sonra boş satır: yoksa Markdown son cümleyi listenin son maddesine ekler
    header = (" marketten alıp hemen yiyebileceğin" if intro.endswith("istersen")
              else " Marketten alıp hemen yiyebileceğin") + ", genelde ucuz protein kaynakları:\n"
    reply = (intro + header + "\n".join(items)
             + "\n\n" + " ".join(outro))
    return {"reply": reply.strip(), "options": options, "eaten_g": eaten, "target_g": tg["protein_g"]}


# --- "bugün ne yesem?" sorusu -----------------------------------------------------------------

MEAL_ASK = re.compile(r"\bne (yesem|yiyeyim|yiyebilirim|yemeliyim|yiyelim|pisireyim|pisirsem)\b|"
                      r"\bne yemek (yapsam|yapayim|yesem|yiyeyim|yiyelim)\b|\byemek oner|"
                      r"\bmenu\w*\s+(ne|neler|nedir)\b|\bbugunku menu|"
                      r"\b(kahvalti|atistirmalik|yeme[gk])(?!dan|ten)\w* (\w+ ){0,3}(fikir|fikr|oner|tarif)")
SLOT_WORDS = {"breakfast": ("kahvalti",), "lunch": ("ogle",), "dinner": ("aksam",), "snack": ("ara ogun", "atistir")}
SLOT_END_HOUR = {"breakfast": 11, "lunch": 16, "dinner": 22, "snack": 24}   # bu saatten sonra öğün geçmiş sayılır
SLOT_ALIASES = {"kahvalti": "breakfast", "ogle": "lunch", "aksam": "dinner", "ara ogun": "snack"}


def meal_question(text: str) -> bool:
    """'Bugün ne yesem?', 'Akşama ne yemek yapsam?' gibi öğün önerisi isteyen mesajlar. Belli bir yiyeceği soran
    ('Lahmacun yesem mi?') ya da protein kaynağı isteyen mesajların kendi cevabı var; onlar buraya girmez."""
    return bool(MEAL_ASK.search(fold(text))) and not food_question(text) and not protein_question(text)


def meal_suggestions(text: str, toolbox, today: str, excluded=(), plan: dict | None = None,
                     hour: int | None = None) -> dict:
    """Kalan öğünler için yemek önerir: önce haftalık plandaki bugünün menüsü, plan yoksa yemek tablosu.
    Bugün kaydedilen kalori ve protein günlük hedefle karşılaştırılır; sayıların hepsi koddan gelir."""
    excluded = {lower(e) for e in excluded}
    tg = targets(toolbox.call("health", "get_profile"))
    meals = toolbox.call("health", "get_meals", start=today, end=today)["items"]
    eaten_k = round(sum(m.get("kcal") or 0 for m in meals))
    eaten_p = round(sum(m.get("protein_g") or 0 for m in meals))
    left_k = tg["kcal"] - eaten_k
    t = fold(text)
    asked = [slot for slot, words in SLOT_WORDS.items() if any(w in t for w in words)]
    logged = {SLOT_ALIASES.get(fold(m.get("meal") or ""), m.get("meal")) for m in meals}
    hour = 0 if hour is None else hour
    slots = asked or [x for x in ("breakfast", "lunch", "dinner", "snack")
                      if x not in logged and hour < SLOT_END_HOUR[x]]
    if left_k <= 150 and not asked:
        slots = ["snack"]               # hedef doldu: en fazla hafif bir ara öğün
    slots = slots or ["snack"]
    day = next((d for d in ((plan or {}).get("nutrition") or {}).get("menu", []) if d.get("date") == today), None)
    picks, from_plan = [], day is not None
    for slot in slots:
        planned = ((day or {}).get("meals") or {}).get(slot)
        if day is not None and not planned and not asked:
            continue                    # plan bugün bu öğünü koymamış
        if planned and dish_allowed(planned["dish"], excluded):
            picks.append({"slot": slot, "dish": planned["dish"], "kcal": round(planned["kcal"]),
                          "protein_g": round(planned["protein_g"])})
            continue
        from_plan = False               # plan yok ya da plandaki yemek artık istenmiyor: tablodan seçilir
        options = dishes(slot, excluded)
        if options:
            picks.append({"slot": slot, "dish": options[date_number(today) % len(options)]})
    # Plan dışı seçilen yemeklerin porsiyonu kalan kaloriye göre ölçeklenir (plandaki gibi 0,7 ile 1,6 kat)
    fresh = [x for x in picks if "kcal" not in x]
    if fresh:
        budget = left_k - sum(x["kcal"] for x in picks if "kcal" in x)
        base = sum(catalog.dish_nutrition(x["dish"])[0] for x in fresh) or 1
        scale = min(1.6, max(0.7, budget / base))
        for x in fresh:
            k, pr = catalog.dish_nutrition(x["dish"], scale)
            x.update(kcal=round(k), protein_g=round(pr))
    if meals:
        intro = (f"Bugün şimdiye kadar {eaten_k} kcal ve {eaten_p} g protein kaydettin; günlük hedefin "
                 f"{tg['kcal']} kcal ve {tg['protein_g']} g protein.")
    else:
        intro = f"Bugün henüz öğün kaydetmemişsin; günlük hedefin {tg['kcal']} kcal ve {tg['protein_g']} g protein."
    if not picks:
        return {"reply": intro + " Yasakladığın yiyecekler yüzünden bu öğün için önerecek yemek bulamadım.",
                "picks": [], "from_plan": False}
    if slots == ["snack"] and left_k <= 150 and not asked:
        head = " Kalori hedefine ulaşmışsın; acıktıysan hafif bir ara öğün:"
    else:
        head = " Bugünkü menünden önerim:" if from_plan else " Önerim:"
    items = [f"- {catalog.MEAL_SLOTS[x['slot']]}: {x['dish']} ({x['kcal']} kcal, {x['protein_g']} g protein)"
             for x in picks]
    sum_k, sum_p = sum(x["kcal"] for x in picks), sum(x["protein_g"] for x in picks)
    if not asked:
        outro = [f"Bunlarla günü yaklaşık {eaten_k + sum_k} kcal ve {eaten_p + sum_p} g proteinle kapatırsın."]
    elif left_k > 0:
        outro = [f"Kayıtlarına göre bugün hedefine {left_k} kcal kalmıştı; bu öğün {sum_k} kcal."]
    else:
        outro = [f"Kayıtlarına göre bugün hedefini {-left_k} kcal aşmışsın; porsiyonu küçük tut."]
    if from_plan:
        outro.append("Beğenmediğin yemeği yaz, menünü hemen değiştireyim.")
    outro.append("(Değerler yaklaşık.)")
    # Listeden sonra boş satır: yoksa Markdown son cümleyi listenin son maddesine ekler
    reply = intro + head + "\n" + "\n".join(items) + "\n\n" + " ".join(outro)
    return {"reply": reply, "picks": picks, "from_plan": from_plan}


def date_number(day: str) -> int:
    """Her gün farklı yemek seçilsin diye tarihten bir sayı (aynı gün hep aynı sayı)."""
    from datetime import date
    return date.fromisoformat(day).toordinal()
