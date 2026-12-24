"""Hareket listesi, antrenman şablonları, besin ve yemek tabloları.

Besin değerleri 100 g için, USDA FoodData Central'daki genel değerlere yakın YAKLAŞIK
sayılardır; TürKomp (Ulusal Gıda Kompozisyon Veri Tabanı) ile doğrulanmalıdır.
"""

# --- Hareketler ----------------------------------------------------------------
# equipment: hareketin gerektirdiği en az ekipman. salon > dambil > ekipmansiz
EXERCISES = {
    "bench press": dict(aliases=["bench", "göğüs pres"], group="push", equipment="salon", sets=3, reps=8),
    "dambıl bench press": dict(aliases=["dumbbell bench", "dambıl bench"], group="push", equipment="dambil", sets=3, reps=10),
    "şınav": dict(aliases=["sinav", "push up", "push-up", "şınav çektim"], group="push", equipment="ekipmansiz", sets=3, reps=12),
    "floor press": dict(aliases=["yerde press"], group="push", equipment="dambil", sets=3, reps=10),
    "overhead press": dict(aliases=["omuz press", "ohp", "military press"], group="push", equipment="salon", sets=3, reps=8),
    "dambıl omuz press": dict(aliases=["dumbbell shoulder press"], group="push", equipment="dambil", sets=3, reps=10),
    "lateral raise": dict(aliases=["yana açış"], group="push", equipment="dambil", sets=3, reps=12),
    "triceps pushdown": dict(aliases=["pushdown"], group="push", equipment="salon", sets=3, reps=12),
    "dips": dict(aliases=["dip"], group="push", equipment="salon", sets=3, reps=10),
    "barbell row": dict(aliases=["bent over row"], group="pull", equipment="salon", sets=3, reps=8),
    "lat pulldown": dict(aliases=["lat pull down", "pulldown"], group="pull", equipment="salon", sets=3, reps=10),
    "barfiks": dict(aliases=["pull up", "pull-up"], group="pull", equipment="salon", sets=3, reps=6),
    "dambıl row": dict(aliases=["dumbbell row", "tek kol row"], group="pull", equipment="dambil", sets=3, reps=10),
    "inverted row": dict(aliases=["ters row"], group="pull", equipment="ekipmansiz", sets=3, reps=10),
    "biceps curl": dict(aliases=["curl", "biseps"], group="pull", equipment="dambil", sets=3, reps=12),
    "face pull": dict(aliases=[], group="pull", equipment="salon", sets=3, reps=15),
    "squat": dict(aliases=["back squat", "çömelme"], group="legs", equipment="salon", sets=3, reps=8),
    "goblet squat": dict(aliases=[], group="legs", equipment="dambil", sets=3, reps=10),
    "vücut ağırlığıyla squat": dict(aliases=["air squat", "bodyweight squat"], group="legs", equipment="ekipmansiz", sets=3, reps=15),
    "deadlift": dict(aliases=["ölü kaldırış"], group="legs", equipment="salon", sets=3, reps=5),
    "romanian deadlift": dict(aliases=["rdl", "romen deadlift"], group="legs", equipment="dambil", sets=3, reps=8),
    "leg press": dict(aliases=[], group="legs", equipment="salon", sets=3, reps=10),
    "lunge": dict(aliases=["hamle", "walking lunge"], group="legs", equipment="ekipmansiz", sets=3, reps=10),
    "leg curl": dict(aliases=[], group="legs", equipment="salon", sets=3, reps=12),
    "calf raise": dict(aliases=["baldır"], group="legs", equipment="ekipmansiz", sets=3, reps=15),
    "plank": dict(aliases=[], group="core", equipment="ekipmansiz", sets=3, reps=45, unit="saniye"),
    "crunch": dict(aliases=["mekik"], group="core", equipment="ekipmansiz", sets=3, reps=15),
    # Diz, bel ve omuz dostu hareketler (sakatlık yolunda ve yeni başlayanlarda kullanılır)
    "glute bridge": dict(aliases=["kalça köprüsü", "köprü hareketi"], group="legs", equipment="ekipmansiz", sets=3, reps=12),
    "hip thrust": dict(aliases=["kalça itişi"], group="legs", equipment="dambil", sets=3, reps=10),
    "side plank": dict(aliases=["yan plank"], group="core", equipment="ekipmansiz", sets=3, reps=30, unit="saniye"),
    "dead bug": dict(aliases=["ölü böcek"], group="core", equipment="ekipmansiz", sets=3, reps=10),
    "bird dog": dict(aliases=["kuş köpek"], group="core", equipment="ekipmansiz", sets=3, reps=10),
}

# Hangi hareket hangi bölgeyi zorlar? Kullanıcının "zorlanan bölge" dediği yere yük bindiren hareketler programa
# girmez, yerine aynı kas grubundan başka bir hareket konur (agents/training.py).
LOADS = {
    "diz": ["squat", "goblet squat", "vücut ağırlığıyla squat", "leg press", "lunge", "leg curl"],
    "bel": ["squat", "deadlift", "romanian deadlift", "barbell row", "overhead press", "crunch", "hip thrust"],
    "omuz": ["bench press", "dambıl bench press", "şınav", "overhead press", "dambıl omuz press", "lateral raise",
             "dips", "barfiks", "side plank"],
    "el_bilegi": ["bench press", "şınav", "overhead press", "dips", "barfiks", "deadlift", "bird dog"],
    "ayak_bilegi": ["squat", "vücut ağırlığıyla squat", "lunge", "calf raise"],
}
AREAS = {"diz": "Diz", "bel": "Bel", "omuz": "Omuz", "el_bilegi": "El bileği", "ayak_bilegi": "Ayak bileği"}


def risky(areas) -> set[str]:
    """Verilen bölgeleri zorlayan hareketler."""
    return {name for area in areas or [] for name in LOADS.get(area, [])}


HOW = {   # yeni başlayanlar için: hareketin tek cümlelik tarifi
    "bench press": "Sırtüstü yat, barı göğsüne kontrollü indir, sonra yukarı it.",
    "dambıl bench press": "Sırtüstü yat, dambılları göğüs hizasına indir ve yukarı it.",
    "şınav": "Vücudun düz bir çizgi; göğsünü yere yaklaştır ve it. Zor gelirse dizlerinin üstünde yap.",
    "overhead press": "Ayakta, barı omuz hizasından başının üstüne it; karnını sıkı tut.",
    "dambıl omuz press": "Otururken dambılları omuz hizasından yukarı it.",
    "lateral raise": "Hafif dambıllarla kollarını yana, omuz hizasına kadar kaldır.",
    "triceps pushdown": "Dirseklerin gövdene yapışık; kabloyu aşağı it.",
    "dips": "Paralel barda dirseklerini bükerek alçal ve yüksel.",
    "barbell row": "Kalçadan öne eğil, sırtın düz; barı karnına çek.",
    "lat pulldown": "Barı göğsünün üstüne çek, yavaşça bırak.",
    "barfiks": "Barı omuz genişliğinde tut, çenen barı geçene kadar kendini çek.",
    "dambıl row": "Bir elinle sehpaya dayan, diğer elinle dambılı beline doğru çek.",
    "inverted row": "Sağlam bir masa ya da barın altına uzan, göğsünü bara doğru çek.",
    "biceps curl": "Dirseklerin sabit; dambılları omzuna doğru kaldır.",
    "face pull": "Kabloyu yüzüne doğru çek, dirseklerini yanlara aç.",
    "squat": "Bar sırtında, sandalyeye oturur gibi kalçanı geriye ver; dizlerin ayak uçlarınla aynı yönde.",
    "goblet squat": "Dambılı göğsünde tut, sandalyeye oturur gibi çömel ve kalk.",
    "vücut ağırlığıyla squat": "Kollarını öne uzat, sandalyeye oturur gibi çömel ve kalk.",
    "deadlift": "Bar ayaklarının üstünde, sırtın düz; bacaklarınla iterek doğrul.",
    "romanian deadlift": "Dizlerin hafif bükük; kalçanı geriye iterek ağırlığı indir, sırtın düz.",
    "leg press": "Ayakların platformda omuz genişliğinde; dizlerini 90 dereceye kadar bük ve it.",
    "lunge": "Öne uzun bir adım at, iki dizini de bük, sonra geri dön.",
    "leg curl": "Makinede topuklarını kalçana doğru çek.",
    "calf raise": "Parmak uçlarında yüksel, bir saniye bekle, yavaşça in.",
    "plank": "Dirseklerin ve parmak uçların yerde; vücudunu düz tut ve bekle.",
    "crunch": "Sırtüstü yat, omuzlarını yerden hafifçe kaldır; boynunu çekme.",
    "glute bridge": "Sırtüstü yat, dizlerin bükük; kalçanı yukarı kaldır ve bir saniye sık.",
    "hip thrust": "Sırtın sehpada, dambıl kalçanda; kalçanı yukarı it.",
    "floor press": "Yerde sırtüstü yat, dambılları yukarı it; dirseklerin yere değince dur.",
    "side plank": "Yan yat, dirseğinin üstünde yüksel; vücudunu düz tut.",
    "dead bug": "Sırtüstü yat; karşı kolunla bacağını uzat, belin yerden kalkmasın.",
    "bird dog": "Dört ayak üstünde karşı kolunu ve bacağını uzat, iki saniye bekle.",
}

CARDIO = {
    "koşu": ["koştum", "koşu", "koşuya", "jogging"],
    "yürüyüş": ["yürüdüm", "yürüyüş", "yürüyüşe"],
    "bisiklet": ["bisiklet", "bisiklete", "pedal"],
    "yüzme": ["yüzdüm", "yüzme", "yüzmeye"],
    "eliptik": ["eliptik"],
    "ip atlama": ["ip atladım", "ip atlama"],
}

EQUIPMENT_LEVEL = {"ekipmansiz": 0, "dambil": 1, "salon": 2}

# Antrenman günleri. heavy=True olan günler sabah kontrolünde taşınabilecek "ağır" günlerdir.
SESSIONS = {
    "full_a": dict(title="Tüm vücut A", heavy=True, slots=[
        ["squat", "goblet squat", "vücut ağırlığıyla squat"], ["bench press", "dambıl bench press", "şınav"],
        ["barbell row", "dambıl row", "inverted row"], ["plank"]]),
    "full_b": dict(title="Tüm vücut B", heavy=True, slots=[
        ["deadlift", "romanian deadlift", "lunge"], ["overhead press", "dambıl omuz press", "şınav"],
        ["lat pulldown", "barfiks", "dambıl row", "inverted row"], ["crunch"]]),
    "upper_a": dict(title="Üst vücut A", heavy=False, slots=[
        ["bench press", "dambıl bench press", "şınav"], ["barbell row", "dambıl row", "inverted row"],
        ["overhead press", "dambıl omuz press", "şınav"], ["biceps curl", "inverted row"],
        ["triceps pushdown", "dips", "şınav"]]),
    "lower_a": dict(title="Alt vücut A", heavy=True, slots=[
        ["squat", "goblet squat", "vücut ağırlığıyla squat"], ["romanian deadlift", "lunge"],
        ["leg curl", "lunge"], ["calf raise"], ["plank"]]),
    "upper_b": dict(title="Üst vücut B", heavy=False, slots=[
        ["dambıl bench press", "şınav"], ["lat pulldown", "barfiks", "dambıl row", "inverted row"],
        ["lateral raise", "dambıl omuz press", "şınav"], ["face pull", "dambıl row", "inverted row"], ["crunch"]]),
    "lower_b": dict(title="Alt vücut B", heavy=True, slots=[
        ["deadlift", "romanian deadlift", "lunge"], ["leg press", "goblet squat", "vücut ağırlığıyla squat"],
        ["lunge"], ["calf raise"], ["plank"]]),
    "push": dict(title="İtiş günü", heavy=False, slots=[
        ["bench press", "dambıl bench press", "şınav"], ["overhead press", "dambıl omuz press", "şınav"],
        ["lateral raise"], ["triceps pushdown", "dips", "şınav"]]),
    "pull": dict(title="Çekiş günü", heavy=False, slots=[
        ["barbell row", "dambıl row", "inverted row"], ["lat pulldown", "barfiks", "inverted row"],
        ["face pull", "dambıl row", "inverted row"], ["biceps curl", "inverted row"]]),
    "legs": dict(title="Bacak günü", heavy=True, slots=[
        ["squat", "goblet squat", "vücut ağırlığıyla squat"], ["romanian deadlift", "lunge"],
        ["leg press", "lunge"], ["leg curl", "lunge"], ["calf raise"]]),
    "chest": dict(title="Göğüs günü", heavy=False, slots=[
        ["bench press", "floor press", "şınav"], ["dambıl bench press", "şınav"], ["dips", "şınav"],
        ["triceps pushdown", "şınav"]]),
    "core": dict(title="Karın", heavy=False, slots=[["plank"], ["crunch"], ["side plank"], ["dead bug"]]),
    # Yeni başlayanlar: öğrenmesi kolay hareketler, 2 set
    "start_a": dict(title="Başlangıç A", heavy=True, slots=[
        ["goblet squat", "vücut ağırlığıyla squat", "glute bridge"], ["dambıl bench press", "şınav", "floor press"],
        ["lat pulldown", "dambıl row", "inverted row"], ["plank", "dead bug"]]),
    "start_b": dict(title="Başlangıç B", heavy=True, slots=[
        ["glute bridge"], ["leg press", "vücut ağırlığıyla squat", "hip thrust"], ["dambıl omuz press", "şınav"],
        ["dambıl row", "inverted row"], ["dead bug", "bird dog"]]),
}

SPLITS = {
    1: ["full_a"],
    2: ["full_a", "full_b"],
    3: ["full_a", "full_b", "full_a"],
    4: ["upper_a", "lower_a", "upper_b", "lower_b"],
    5: ["push", "pull", "legs", "upper_a", "lower_b"],
    6: ["push", "pull", "legs", "push", "pull", "legs"],
}
# Koçtan istenen antrenmanın adındaki sözcük (sadeleştirilmiş: ğ->g, ı->i) hangi programı seçer?
FOCUS = {"chest": r"gogus", "legs": r"bacak|alt vucut|kalca", "push": r"omuz|itis", "pull": r"\bsirt|cekis",
         "upper_a": r"ust vucut|\bkol(lar)?\b", "core": r"\bkarin",
         "full_a": r"kuvvet|agirlik|tum vucut|^(ek |ekstra )?antrenmani?$"}
NOT_STRENGTH = r"yuru|kosu|bisiklet|yuzme|eliptik|ip atla|esne|yoga|pilates|\bmac"      # "bacak esnetme" kuvvet değildir

BEGINNER_SPLITS = {1: ["start_a"], 2: ["start_a", "start_b"], 3: ["start_a", "start_b", "start_a"]}

# --- Besinler (100 g için yaklaşık değerler) -------------------------------------
# piece_g: 1 adet / 1 dilim kaç gram. category: alışveriş listesindeki reyon.
INGREDIENTS = {
    "yumurta": dict(kcal=143, protein=12.6, piece_g=50, unit="adet", category="Süt ürünleri ve yumurta"),
    "tavuk göğsü": dict(kcal=120, protein=22.5, category="Et, tavuk, balık"),
    "dana kıyma": dict(kcal=215, protein=18.6, category="Et, tavuk, balık"),
    "ton balığı (suda)": dict(kcal=116, protein=25.5, piece_g=160, unit="kutu", category="Et, tavuk, balık"),
    "somon": dict(kcal=208, protein=20.0, category="Et, tavuk, balık"),
    "beyaz peynir": dict(kcal=264, protein=14.2, category="Süt ürünleri ve yumurta"),
    "lor peyniri": dict(kcal=98, protein=11.1, category="Süt ürünleri ve yumurta"),
    "yoğurt": dict(kcal=61, protein=3.5, category="Süt ürünleri ve yumurta"),
    "süzme yoğurt": dict(kcal=97, protein=9.0, category="Süt ürünleri ve yumurta"),
    "süt": dict(kcal=61, protein=3.2, category="Süt ürünleri ve yumurta"),
    "yulaf ezmesi": dict(kcal=379, protein=13.2, category="Bakliyat ve tahıl"),
    "tam buğday ekmeği": dict(kcal=252, protein=12.4, piece_g=30, unit="dilim", category="Fırın"),
    "pirinç": dict(kcal=365, protein=7.1, category="Bakliyat ve tahıl"),
    "bulgur": dict(kcal=342, protein=12.3, category="Bakliyat ve tahıl"),
    "kırmızı mercimek": dict(kcal=352, protein=24.6, category="Bakliyat ve tahıl"),
    "nohut": dict(kcal=378, protein=20.5, category="Bakliyat ve tahıl"),
    "kuru fasulye": dict(kcal=333, protein=23.4, category="Bakliyat ve tahıl"),
    "makarna": dict(kcal=371, protein=13.0, category="Bakliyat ve tahıl"),
    "patates": dict(kcal=77, protein=2.0, category="Meyve ve sebze"),
    "domates": dict(kcal=18, protein=0.9, category="Meyve ve sebze"),
    "salatalık": dict(kcal=15, protein=0.7, category="Meyve ve sebze"),
    "biber": dict(kcal=20, protein=0.9, category="Meyve ve sebze"),
    "soğan": dict(kcal=40, protein=1.1, category="Meyve ve sebze"),
    "ıspanak": dict(kcal=23, protein=2.9, category="Meyve ve sebze"),
    "muz": dict(kcal=89, protein=1.1, piece_g=120, unit="adet", category="Meyve ve sebze"),
    "elma": dict(kcal=52, protein=0.3, piece_g=180, unit="adet", category="Meyve ve sebze"),
    "ceviz": dict(kcal=654, protein=15.2, category="Kuruyemiş"),
    "fıstık ezmesi": dict(kcal=588, protein=25.0, category="Kuruyemiş"),
    "zeytin": dict(kcal=115, protein=0.8, category="Kahvaltılık"),
    "bal": dict(kcal=304, protein=0.3, category="Kahvaltılık"),
    "zeytinyağı": dict(kcal=884, protein=0.0, category="Yağ ve sos"),
    "hindi göğsü": dict(kcal=114, protein=23.7, category="Et, tavuk, balık"),
    "levrek": dict(kcal=97, protein=18.4, category="Et, tavuk, balık"),
    "kaşar peyniri": dict(kcal=390, protein=25.0, category="Süt ürünleri ve yumurta"),
    "kefir": dict(kcal=55, protein=3.4, category="Süt ürünleri ve yumurta"),
    "patlıcan": dict(kcal=25, protein=1.0, category="Meyve ve sebze"),
    "taze fasulye": dict(kcal=31, protein=1.8, category="Meyve ve sebze"),
    "avokado": dict(kcal=160, protein=2.0, piece_g=150, unit="adet", category="Meyve ve sebze"),
    "çilek": dict(kcal=32, protein=0.7, category="Meyve ve sebze"),
    "badem": dict(kcal=579, protein=21.2, category="Kuruyemiş"),
    "leblebi": dict(kcal=365, protein=20.0, category="Kuruyemiş"),
}

# Yemekler: (malzeme, gram). slot: hangi öğünde önerilebilir.
DISHES = {
    "Menemen ve tam buğday ekmeği": dict(slot="breakfast", items=[
        ("yumurta", 100), ("domates", 150), ("biber", 50), ("zeytinyağı", 5), ("tam buğday ekmeği", 60)]),
    "Peynirli yumurtalı kahvaltı": dict(slot="breakfast", items=[
        ("beyaz peynir", 50), ("yumurta", 100), ("zeytin", 30), ("domates", 100), ("salatalık", 100),
        ("tam buğday ekmeği", 60)]),
    "Sütlü yulaf, muz ve ceviz": dict(slot="breakfast", items=[
        ("yulaf ezmesi", 60), ("süt", 250), ("muz", 120), ("ceviz", 15)]),
    "Süzme yoğurt, bal ve ceviz": dict(slot="breakfast", items=[
        ("süzme yoğurt", 200), ("bal", 15), ("ceviz", 20), ("elma", 180)]),
    "Tavuklu bulgur pilavı ve salata": dict(slot="lunch", items=[
        ("tavuk göğsü", 150), ("bulgur", 80), ("domates", 100), ("salatalık", 100), ("zeytinyağı", 10)]),
    "Mercimek çorbası, ekmek ve yoğurt": dict(slot="lunch", items=[
        ("kırmızı mercimek", 70), ("soğan", 50), ("zeytinyağı", 10), ("tam buğday ekmeği", 60), ("yoğurt", 150)]),
    "Ton balıklı makarna salatası": dict(slot="lunch", items=[
        ("ton balığı (suda)", 120), ("makarna", 80), ("domates", 100), ("biber", 50), ("zeytinyağı", 10)]),
    "Nohutlu pilav ve yoğurt": dict(slot="lunch", items=[
        ("nohut", 60), ("pirinç", 70), ("yoğurt", 200), ("zeytinyağı", 5)]),
    "Izgara köfte, fırın patates ve salata": dict(slot="dinner", items=[
        ("dana kıyma", 150), ("soğan", 30), ("patates", 200), ("domates", 100), ("salatalık", 100),
        ("zeytinyağı", 5)]),
    "Kuru fasulye, pilav ve yoğurt": dict(slot="dinner", items=[
        ("kuru fasulye", 80), ("pirinç", 60), ("soğan", 40), ("domates", 50), ("zeytinyağı", 10), ("yoğurt", 150)]),
    "Fırında somon ve sebze": dict(slot="dinner", items=[
        ("somon", 150), ("patates", 150), ("biber", 80), ("zeytinyağı", 10)]),
    "Ispanaklı yumurta ve yoğurt": dict(slot="dinner", items=[
        ("ıspanak", 250), ("yumurta", 100), ("soğan", 40), ("zeytinyağı", 10), ("yoğurt", 150),
        ("tam buğday ekmeği", 40)]),
    "Tavuk sote ve bulgur": dict(slot="dinner", items=[
        ("tavuk göğsü", 150), ("biber", 80), ("domates", 80), ("soğan", 40), ("zeytinyağı", 10), ("bulgur", 70)]),
    "Muz ve fıstık ezmesi": dict(slot="snack", items=[("muz", 120), ("fıstık ezmesi", 20)]),
    "Lor peyniri ve ceviz": dict(slot="snack", items=[("lor peyniri", 150), ("ceviz", 15)]),
    "Elma ve ceviz": dict(slot="snack", items=[("elma", 180), ("ceviz", 20)]),
    "Ayran ve ceviz": dict(slot="snack", items=[("yoğurt", 200), ("ceviz", 15)]),
    "Kaşarlı omlet ve domates": dict(slot="breakfast", items=[
        ("yumurta", 150), ("kaşar peyniri", 30), ("domates", 100), ("tam buğday ekmeği", 60)]),
    "Avokadolu yumurtalı ekmek": dict(slot="breakfast", items=[
        ("tam buğday ekmeği", 60), ("avokado", 75), ("yumurta", 100)]),
    "Kefirli yulaf ve çilek": dict(slot="breakfast", items=[
        ("yulaf ezmesi", 60), ("kefir", 250), ("çilek", 100), ("badem", 15)]),
    "Hindili sandviç ve ayran": dict(slot="lunch", items=[
        ("tam buğday ekmeği", 90), ("hindi göğsü", 100), ("domates", 50), ("kaşar peyniri", 20), ("yoğurt", 100)]),
    "Köfteli bulgur pilavı ve cacık": dict(slot="lunch", items=[
        ("dana kıyma", 120), ("bulgur", 70), ("yoğurt", 150), ("salatalık", 80)]),
    "Tavuklu makarna": dict(slot="lunch", items=[
        ("makarna", 80), ("tavuk göğsü", 130), ("biber", 50), ("zeytinyağı", 10)]),
    "Karnıyarık, pilav ve cacık": dict(slot="dinner", items=[
        ("patlıcan", 250), ("dana kıyma", 100), ("domates", 80), ("soğan", 40), ("pirinç", 50), ("yoğurt", 100),
        ("zeytinyağı", 10)]),
    "Fırında levrek ve salata": dict(slot="dinner", items=[
        ("levrek", 200), ("patates", 150), ("domates", 100), ("salatalık", 80), ("zeytinyağı", 10)]),
    "Etli taze fasulye ve bulgur": dict(slot="dinner", items=[
        ("taze fasulye", 250), ("dana kıyma", 100), ("domates", 80), ("soğan", 40), ("bulgur", 60), ("zeytinyağı", 10)]),
    "Süzme yoğurt ve çilek": dict(slot="snack", items=[("süzme yoğurt", 200), ("çilek", 150)]),
    "Kefir ve badem": dict(slot="snack", items=[("kefir", 250), ("badem", 20)]),
    "Leblebi ve elma": dict(slot="snack", items=[("leblebi", 40), ("elma", 180)]),
}

MEAL_SLOTS = {"breakfast": "Kahvaltı", "lunch": "Öğle", "dinner": "Akşam", "snack": "Ara öğün"}


# "Balık sevmiyorum" diyen kullanıcıya somonlu yemek de çıkmasın diye malzemenin genel adı
GROUPS = {"somon": "balık", "levrek": "balık", "dana kıyma": "et"}


def dish_nutrition(name, scale=1.0):
    kcal = protein = 0.0
    for ing, grams in DISHES[name]["items"]:
        info = INGREDIENTS[ing]
        kcal += info["kcal"] * grams * scale / 100
        protein += info["protein"] * grams * scale / 100
    return round(kcal), round(protein, 1)


def find_exercise(text):
    """Metindeki hareketin standart adını bulur (en uzun eşleşme)."""
    t = text.lower()
    best = None
    for name, info in EXERCISES.items():
        for alias in [name] + info["aliases"]:
            if alias in t and (best is None or len(alias) > best[1]):
                best = (name, len(alias))
    return best[0] if best else None
