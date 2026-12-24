"""Yönlendirici (router): Baş Koç mesajın ne istediğini anlar ve işi hangi uzmana vereceğine karar verir (delegation).

Önce hızlı ve kesin kurallar (düzenli ifadeler) denenir; hiçbiri uymazsa dil modeli mesajı sınıflandırır (Intent formu).
Dönen sözlük: intent (niyet), topic (konu), want (varsa hangi ölçümler), trace (günlüğe yazılacak satır).
"""
import re

from .. import clock, db, rule_parser
from ..rule_parser import fold
from ..schemas import Intent
from . import data_agent, insight, limits, meaning, nutrition
from .explain import CHANGES, TRAIN_TODAY, WHY
from .knowledge import MEDICINE

PROMPT = """You are the head coach (router) of WellCrew, a fitness coaching app. Classify the user's Turkish message.
intent:
- action: the user asks you to DO something (move, cancel, lighten or add a session, change the plan or a meal) or tells you a
  lasting fact or preference to remember ("yarınki antrenmanı 8'e al", "pazartesi akşamları futbol oynuyorum")
- log: the user reports a workout they did or something they ate or drank ("bench 60 kg 3x8 yaptım", "öğlen mercimek çorbası içtim")
- checkin: the user describes how they feel without asking anything ("çok yorgunum", "bacaklarım ağrıyor", "bugün harikayım")
- question: the user asks for general information or advice ("protein ne kadar almalıyım?", "HRV nedir?",
  "haftada en fazla kaç kilo vermek sağlıklı?", "kefir içmek faydalı mı?", "protein tozunu ne zaman içmeliyim?", "parol ile preworkout beraber alınır mı?")
- data: the user asks about their OWN recorded measurements or logs ("dün kaç adım attım?", "uykum nasıl?",
  "en son hangi verilerimi görebiliyorsun?", "bu hafta ne kadar yürüdüm?")
- plan: the user wants to see or create their schedule ("bugün ne var?", "haftamı planla")
- other: greetings, small talk or anything else
topic: training, nutrition, recovery or general."""

# niyet -> (graftaki düğüm, işi yapan ajan)
ROUTES = {
    "why": ("why", "Baş Koç"), "injury": ("injury", "Antrenman ajanı"), "action": ("agent", "Baş Koç"),
    "ask": ("agent", "Baş Koç"),
    "meaning": ("meaning", "Baş Koç"), "insight": ("insight", "Veri ajanı"), "data": ("data", "Veri ajanı"),
    "log": ("log", "Kayıt ajanı"), "checkin": ("checkin", "Toparlanma ajanı"), "food": ("food", "Beslenme ajanı"),
    "question": ("question", "uzman ajan"), "plan": ("plan", "Takvim ajanı"), "other": ("small_talk", "Baş Koç")}
TOPIC_AGENT = {"training": "Antrenman ajanı", "nutrition": "Beslenme ajanı", "recovery": "Toparlanma ajanı",
               "general": "Baş Koç"}

# "Taşı, ertele, iptal et, ekle, 8'e al, unutma ...": koçtan bir iş isteyen sözler (fold edilmiş metinde).
# "taşıdım", "ekledin" gibi geçmiş zamanlar iş isteği değildir.
ACTION = re.compile(
    r"\b(tasi|ertele|kaydir|hafiflet|degistir)(?!d|t|n|m)\w*|\bekle(?!d|n|m)\w*|\bkoy(ar|abil|alim|\b)|"
    r"\biptal e(t\b|d)|(\w|\d)['’]?y?[ae] al(\b|ir mi|abil)|(program|plan|menu|liste)\w*d[ae]n cikar\b|"
    r"\bunutma\b|\bhatirla(?!d)|\bakl\w+ (tut|bulun)|\bnot (al|et)\b|\bunut\b|"
    r"\bsev(iyorum|erim|miyorum|mem)\b|\bhoslanm\w+|\btercih ed")                             # kalıcı tercihler
# Menüdeki bir yemeği beğenmeyen ya da başka bir şey isteyen mesajlar: "bugünün menüsünü sevmedim, değişir misin"
FOOD_WORD = r"\b(menu|yemek|yemeg|kahvalti|ogun|ogle|atistirma)\w*|\baksama\b"
CHANGE_WORD = (r"\b(degis(?!t[iu])|degistir(?!d|m)|begenm|sevmed|istem(iyor|em)|baska|farkli|yerine|olsun|koy(ar|abil|alim|\b)|"
               r"cikar(ir|abil|\b))\w*")
MENU_CHANGE = re.compile(rf"^(?!.*\b(yedim|ictim)\b).*(({FOOD_WORD}).*{CHANGE_WORD}|{CHANGE_WORD}.*({FOOD_WORD}))")
# Takvimini, hedefini ya da koçun aklındakileri soran mesajlar: ajan araçlarına ve hafızasına bakıp cevaplar
LOOK_UP = re.compile(r"\btakvim\w*\b.*\bne(ler)? var|\b(hakkimda|benimle ilgili|beni|benden)\b.*\b(bil|hatirl|tani|ogren)|"
                     r"\bne(ler)? (hatirl|ogren)|\b(bil|hatirl)iyor musun|"
                     r"^(benim )?(hedef|amac)(im|lerim) ne(ler|dir|lerdir)?\b|\bprofilim|"
                     r"^(benim )?(adim|ismim) ne(ydi)?( benim)?\W*$")            # "adım ne": adım sayısı değil, isim
# "cumartesi ne sporum var", "yarın antrenmanım var mı": bir günün planı soruluyor
DAY_PLAN = re.compile(r"\bne(ler)? ((spor|antrenman|idman)\w* )?var\b|\b(spor|antrenman|idman)\w* var mi\b")
# "bu hafta antrenmanlarım ne zaman": geçmişi değil planı soruyor; "en son ne zaman yaptım" ise kaydını soruyor
PLAN_WHEN = re.compile(r"^(?!.*\b(son|gecen|dun|yapt|yapm)\w*).*\b(spor|antrenman|idman)\w* (ne zaman|hangi gun|saat kac)")
CLASH = re.compile(r"\bcakis")                       # "dersimle çakışan antrenman var mı"
ASKS_WHAT = re.compile(r"\b(ne|neyi|hangi|nasil|neden|niye|kac)\b")
# Sağlıkla ilgili genel sorular (ilaç, takviye, gıda...) "alan dışı" sayılmaz; koç somut cevap verir.
HEALTHISH = re.compile(r"sağlı|saglı|yararl|faydal|zararl|vitamin|mineral|takviye|kefir|yoğurt|süt|ayran|çay|kahve|"
                       r"kafein|kreatin|protein|whey|toz|preworkout|pre-workout|enerji içece|gıda|besin|şeker|tuz|"
                       r"vücud|vücut|bağışıklık|kas|kilo|uyku|ilaç|ilac|\bhap|antibiyotik|ağrı kesici|parol|aspirin|"
                       r"ibuprofen|majezik|arveles|nurofen|vermidon|grip|soğuk algınlığı|alkol|sigara|içsem|içmem|yesem")
# "Kahve uykumu bozar mı?" gibi genel bilgi soruları kendi verisini sormak değildir
GENERAL_Q = re.compile(r"bozar m|etkiler m|etkiler\b|faydal|yararl|zararl|iyi gelir|sorun olur|kullanmal|içmeli|"
                       r"\biçmek|\biçsem|\byemek\b.*m[ıi]\b")
GREETING = re.compile(r"\b(merhaba|selam|günaydın|iyi akşamlar|naber|nasılsın|hey)\b")
ABOUT = re.compile(r"\bne(ler)? yapabil\w*s[iu]n|\bkimsin|\bnesin\b|\bnasil (calisiyorsun|yardim)|"
                   r"\bkendin\w* (\w+ )?(bahse|anlat|tanit)")                                 # fold edilmiş metinde
# "peki ya sabah?", "emin misin": önceki cevabın devamı olan kısa mesajlar
FOLLOW_UP = re.compile(r"^(peki|ya|o zaman|neden|niye|nasil yani|hangisi|emin misin|devam|baska|tamam|olur|evet|hayir|yok|"
                       r"anladim|anlamadim|gercekten)\b(\W+\w+){0,6}\W*$|\bbenimki|^(\w+\W+){1,5}peki\W*$")
QUESTION_MARK = re.compile(r"\?|\b(mı|mi|mu|mü)\b")


def found(intent: str, why: str, topic="general", want=None) -> dict:
    return {"intent": intent, "topic": topic, "want": want or {}, "trace": [f"Baş Koç: {why}"]}


def route(text: str, llm) -> dict:
    t, plain = rule_parser.lower(text), fold(text)
    if WHY.search(t) or CHANGES.search(plain):
        return found("why", "koçun kararları soruluyor; cevabı eylem kaydından veriyor.")
    if TRAIN_TODAY.search(plain):
        return found("plan", "bugün antrenman yapıp yapmayacağını soruyor; skora ve takvime bakıyor.", "training")
    injury = limits.parse(text)
    if injury:
        return found("injury", "zorlanan bir bölge söylendi; işi Antrenman ajanı devraldı.", "training",
                     {"op": injury[0], "area": injury[1]})
    if (ACTION.search(plain) or MENU_CHANGE.search(plain)) and not ASKS_WHAT.search(plain):
        return found("action", "kullanıcı bir iş istiyor; araçlarını kullanacak.")
    if CLASH.search(plain):
        return found("plan", "çakışma soruluyor; takvime bakıyor.", "training")
    if LOOK_UP.search(plain) and not llm.is_fake:
        return found("ask", "takvimini, hedefini ya da koçun aklındakileri soruyor; araçlarına ve hafızasına bakacak.")
    if PLAN_WHEN.search(plain) or DAY_PLAN.search(plain) and rule_parser.coming_day(text, clock.today()):
        return found("plan", "planını soruyor; takvime bakıyor.", "training")
    pending = db.get_setting("pending_log")          # Kayıt ajanı bir şey sormuştu; bu mesaj onun cevabı olabilir
    general = GENERAL_Q.search(t)
    own = not general and data_agent.about_user(text)
    if not pending:
        metrics = meaning.wants(text)
        if metrics:
            return found("meaning", "bir ölçümün ne demek olduğu soruluyor.", want={"metrics": metrics})
        focus = insight.wants(text) if own else None
        if focus:
            return found("insight", "kendi verisi için yorum istiyor; Veri ajanı bütün veriyi topluyor.", want=focus)
    want = data_agent.wants(text) or data_agent.followup(text) if own else None
    if want:
        return found("data", "kendi verisiyle ilgili bir soru; işi Veri ajanı devraldı.", want=want)
    if pending:
        return found("log", "Kayıt ajanının sorusunun cevabı; Kayıt ajanı devraldı.")
    if nutrition.food_question(text) or nutrition.protein_question(text) or nutrition.meal_question(text):
        return found("food", "bir yiyecek sorusu; işi Beslenme ajanı devraldı.", "nutrition")
    if ABOUT.search(plain):
        return talk("koçun neler yapabildiği soruluyor", llm)
    if db.get_setting("agent_asked") and not ASKS_WHAT.search(plain):   # "evet", "10 olsun": ajanın sorusunun cevabı
        return found("action", "koçun sorusuna cevap verildi; araçlarını kullanarak sürdürecek.")
    if FOLLOW_UP.search(plain) and len(db.chat_history(2)) > 1 and not llm.is_fake:
        return talk("önceki cevabın devamı soruluyor", llm)
    return ask_model(text, t, general, llm)


def talk(why: str, llm) -> dict:
    """Sohbet: cevabı, son mesajları ve hatıraları gören araç kullanan ajan yazar. Model kapalıysa hazır bir cümle."""
    return found("other" if llm.is_fake else "ask", f"{why}; Baş Koç kendisi cevaplıyor.")


def ask_model(text: str, t: str, general, llm) -> dict:
    """Kurallar yetmediyse dil modeli sınıflandırır; model yoksa rule_parser'daki basit kurallar."""
    try:
        r = llm.structured([{"role": "system", "content": PROMPT}, {"role": "user", "content": text}], Intent,
                           num_predict=60)
    except Exception:  # noqa: BLE001 - modele ulaşılamadı
        r = Intent(**rule_parser.fake_Intent(text))
    intent, topic = r.intent, r.topic
    if topic == "general" and not MEDICINE.search(t):
        topic = rule_parser.topic_of(t)              # "kefir", "kreatin" gibi kelimeler konuyu belli eder
    if intent in ("other", "log", "data") and (HEALTHISH.search(t) or general) and QUESTION_MARK.search(t):
        intent = "question"                          # "kefir içsem faydalı mı?" bir kayıt değil, sorudur
    if intent == "other" and MEDICINE.search(t):
        intent = "question"                          # ilaç sorusunun kendi kuralları var (doz yazılmaz)
    if intent == "question" and topic == "general" and not HEALTHISH.search(t) and not insight.mentions_data(text):
        intent = "other"                             # "saat kaç", para, siyaset: rehberlerde aranacak bir şey yok
    if intent == "data" and not llm.is_fake and not data_agent.about_user(text):
        return talk("bir ölçüm geçiyor ama kimin için sorulduğu belli değil", llm)       # "bir maratoncunun nabzı kaç"
    vague = intent == "data" and not llm.is_fake      # "formda mıyım sence": belli bir ölçüm sorulmadı, yorum isteniyor
    if vague or intent == "other" and insight.mentions_data(text) and not GREETING.search(t):
        plain = fold(text)
        focus = {"metrics": insight._metrics_in(plain), "exercise": insight.exercise_in(plain), "workouts": True}
        focus["overall"] = not focus["metrics"] and not focus["exercise"]
        return found("insight", "mesajda kendi verisinden bir şey geçiyor; Veri ajanı veriyi topluyor.", want=focus)
    if intent == "other":
        return talk("sohbet ya da günlük bir soru", llm)
    agent = TOPIC_AGENT[topic] if intent == "question" else ROUTES[intent][1]
    return found(intent, f"mesajın türü '{intent}', konusu '{topic}'; işi {agent} devraldı.", topic)
