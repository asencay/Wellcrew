"""Baş Koç: diğer ajanları yöneten orkestra şefi. Üç iş akışı LangGraph grafı olarak tanımlı.

LangGraph: ajanların sırasını ve aralarındaki kararları bir graf (düğümler + oklar) olarak
yazmamızı sağlayan kütüphane. Her düğüm (node) bir ajanın bir adımıdır; ortak bir durum (state)
sözlüğünü okuyup günceller.

1. Sohbet (chat): Güvenlik taraması -> Baş Koç mesajı anlar -> uygun uzmana devreder
   (delegation) -> Güvenlik denetçisi cevabı kontrol eder. Kullanıcının kendi verisiyle ilgili soruları
   ("dün kaç adım attım?") Veri ajanı gerçek ölçümlerle cevaplar.
2. Sabah kontrolü (morning): Toparlanma ajanı hazırlık skorunu hesaplar -> Baş Koç karar verir ->
   Takvim ajanı takvimi değiştirir -> Güvenlik denetçisi sonucu kontrol eder -> bildirim.
   Ajanlar birlikte çalışır (coordination) ve adımlar zincir hâlindedir (chaining).
3. Pazar planlaması (weekly): 7 adım. Güvenlik denetçisi planı reddederse plan düzeltilmek üzere
   geri gönderilir (reflection / yansıtma döngüsü).
"""
import json
import operator
import re
from datetime import date, timedelta
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import clock, config, db, rule_parser
from ..clock import nice_date, nice_time
from ..llm import get_llm
from ..rag import format_context, get_kb, keyword_overlap, references
from ..schemas import Intent
from ..services import actions, learning
from ..toolbox import get_toolbox
from . import data_agent, insight, log_agent, meaning, nutrition, recovery, safety, training
from .calendar_agent import CalendarAgent

PERSONA = ("Sen WellCrew'un Baş Koçusun: kullanıcının antrenman, beslenme ve toparlanmasını planlayan bir "
           "ekibin yöneticisisin. Doğal, akıcı Türkçe yaz; kullanıcıya 'sen' diye hitap et, kısa ve samimi ol. "
           "Sadece sana verilen bilgileri kullan; sayı, olay ya da plan uydurma. Başlık ya da madde işareti kullanma. "
           "Tanı koyma, hastalık yorumu yapma, doktordan bahsetme. Acil bir belirti varsa 112'yi aramasını söyle.")


NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def grounded(text: str, facts: dict) -> bool:
    """Uydurma kontrolü: metindeki her sayı modele verilen bilgilerde de geçmeli."""
    source = json.dumps(facts, ensure_ascii=False, default=str)
    known = {n.replace(",", ".") for n in NUMBER.findall(source)}
    return all(n.replace(",", ".") in known for n in NUMBER.findall(text))


HIGH_WORDS = re.compile(r"yüksel|yüksek|üstünde|üzerinde|\bart(tı|mış|ış)")
LOW_WORDS = re.compile(r"düşük|düştü|düşmüş|düşüş|altında|azal")


def direction_slip(text: str, explain: list[str]) -> bool:
    """Yön kontrolü: model HRV'yi ya da dinlenik nabzı ölçümlerin tersine anlatıyor mu?
    Örnek: HRV normalin altındayken "HRV'n ve dinlenik nabzın yüksek" yazmak. Sayı kontrolü (grounded)
    bunu yakalayamaz, çünkü cümlede sayı yoktur."""
    expected = {}
    for line in explain:
        line = rule_parser.lower(line)
        state = line.rsplit("(", 1)[-1] if "(" in line else ""
        if line.startswith("hrv bugün") and state:
            expected[r"\bhrv"] = "low" if "altında" in state else "high" if "üstünde" in state else "normal"
        elif line.startswith("dinlenik nabız") and state:
            expected[r"nab[ıi]z|nabz|kalp at"] = "high" if "yüksek" in state else "low" if "düşük" in state else "normal"
    for clause in re.split(r"[.,;:!?]| ama | fakat | ancak ", rule_parser.lower(text)):
        high, low = bool(HIGH_WORDS.search(clause)), bool(LOW_WORDS.search(clause))
        for pattern, want in expected.items():
            if re.search(pattern, clause) and ((want == "low" and high and not low) or
                                               (want == "high" and low and not high) or
                                               (want == "normal" and high != low)):
                return True
    return False


def first_sentences(text: str, n: int) -> str:
    """İlk n cümleyi bırakır; yarım kalan son cümleyi atar."""
    # "5.8 saat" gibi ondalıklarda bölmez; cümle sonundaki [1] gibi kaynak işaretini cümleyle birlikte tutar
    sentences = re.findall(r"(?:[^.!?]|\.(?=\d))+[.!?]+(?:\s*\[\d\])*", text.replace("\n", " "))
    return " ".join(x.strip() for x in sentences[:n])


def cited_sources(text: str, hits: list[dict]) -> str:
    """Cevabın altına sadece cevapta [n] ile kullanılan kaynakları yazar."""
    used = sorted({int(n) for n in re.findall(r"\[(\d)\]", text) if 1 <= int(n) <= len(hits)}) or [1]
    return "Kaynak: " + "; ".join(f"{hits[i - 1]['title']} ({hits[i - 1]['section']})" for i in used)


def clean_citations(text: str) -> str:
    """Modelin bazen yazdığı bozuk kaynak işaretlerini temizler: '[g2]' ve '[Kullanıcı Verisi]' silinir,
    '[2, Kullanıcı Verisi]' '[2]' olur; [1], [2] gibi olanlar kalır."""
    text = re.sub(r"\[(\d)\s*,[^\]\d]*\]", r"[\1]", text)
    return re.sub(r"\s?\[(?:[^\]\d\s][^\]]{0,5}|[^\]\d]{6,40})\]", "", text)


def _say(llm, instruction: str, facts: dict, fallback: str, num_predict=300, max_sentences=None,
         forbid=None) -> str:
    """Dil modeline verilen bilgilerden kısa bir Türkçe metin yazdırır. Model yoksa, metin bilgilerde olmayan
    bir sayı içeriyorsa ya da yasak bir ifade (forbid) geçiyorsa hazır metni (fallback) kullanır."""
    if llm.is_fake:
        return fallback
    try:
        text = llm.chat([{"role": "system", "content": PERSONA + " " + instruction},
                         {"role": "user", "content": json.dumps(facts, ensure_ascii=False, default=str)}],
                        profile="aciklama", num_predict=num_predict)
    except Exception:
        return fallback
    if max_sentences:
        text = first_sentences(text, max_sentences)
    if not text or not grounded(text, facts) or (forbid and re.search(forbid, rule_parser.lower(text))):
        return fallback
    return safety.review_reply(text)


def _capitalize(text: str) -> str:
    """Türkçeye uygun ilk harf büyütme (i -> İ)."""
    return ("İ" if text[:1] == "i" else text[:1].upper()) + text[1:]


def _iso(d) -> str:
    return d if isinstance(d, str) else d.isoformat()


# =============================================================================================
# 1. SOHBET
# =============================================================================================

ROUTER_PROMPT = """You are the head coach (router) of WellCrew, a fitness coaching app. Classify the user's Turkish message.
intent:
- log: the user reports a workout they did or something they ate or drank ("bench 60 kg 3x8 yaptım", "öğlen mercimek çorbası içtim")
- checkin: the user describes how they feel without asking anything ("çok yorgunum", "bacaklarım ağrıyor", "bugün harikayım")
- question: the user asks for general information or advice ("protein ne kadar almalıyım?", "HRV nedir?",
  "kefir içmek faydalı mı?", "protein tozu kullanmalı mıyım?", "parol ile preworkout beraber alınır mı?")
- data: the user asks about their OWN recorded measurements or logs ("dün kaç adım attım?", "uykum nasıl?",
  "en son hangi verilerimi görebiliyorsun?", "bu hafta ne kadar yürüdüm?")
- plan: the user wants to see or create their schedule ("bugün ne var?", "haftamı planla")
- other: greetings or anything else
topic: training, nutrition, recovery or general."""
INTENT_AGENT = {"yorum": "Veri ajanı ve Baş Koç", "log": "Kayıt ajanı", "checkin": "Toparlanma ajanı",
                "question": "uzman ajan", "plan": "Takvim ajanı",
                "food": "Beslenme ajanı", "data": "Veri ajanı", "why": "Baş Koç",
                "anlam": "Baş Koç", "other": "Baş Koç"}
TOPIC_AGENT = {"training": "Antrenman ajanı", "nutrition": "Beslenme ajanı", "recovery": "Toparlanma ajanı",
               "general": "Baş Koç"}
HELP = ("Kendi verilerini sorabilirsin ('dün kaç adım attım?', 'bu hafta nasıl uyudum?', 'en son hangi "
        "verilerimi görebiliyorsun?'), yaptığın antrenmanı ya da yediğini yazabilirsin ('squat 80 kg 5x5 yaptım', "
        "'öğlen mercimek çorbası içtim'), nasıl hissettiğini söyleyebilirsin ('bacaklarım çok ağrıyor') ya da "
        "soru sorabilirsin ('günde ne kadar protein almalıyım?', 'çiğ köfte yesem mi?'). 'Haftamı planla' dersen "
        "haftalık planı hazırlarım.")
# Sağlıkla ilgili genel sorular (ilaç, takviye, gıda...) "alan dışı" sayılmaz; koç somut cevap verir.
HEALTHISH = re.compile(r"sağlı|saglı|yararl|faydal|zararl|vitamin|mineral|takviye|kefir|yoğurt|süt|ayran|çay|kahve|"
                       r"kafein|kreatin|protein|whey|toz|preworkout|pre-workout|enerji içece|gıda|besin|şeker|tuz|"
                       r"vücud|vücut|bağışıklık|kas|kilo|uyku|ilaç|ilac|\bhap|antibiyotik|ağrı kesici|parol|aspirin|"
                       r"ibuprofen|majezik|arveles|nurofen|vermidon|grip|soğuk algınlığı|alkol|sigara|içsem|içmem|yesem")
# "Kahve uykumu bozar mı?" gibi genel bilgi soruları kendi verisini sormak değildir
SENTENCE = re.compile(r"(?:[^.!?]|\.(?=\d))+[.!?]+(?:\s*\[\d\])*")
FOREIGN = re.compile(r"[\u3000-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff]")
GENERAL_Q = re.compile(r"bozar m|etkiler m|etkiler\b|faydal|yararl|zararl|iyi gelir|sorun olur|kullanmal|içmeli|"
                       r"\biçmek|\biçsem|\byemek\b.*m[ıi]\b")
MEDICINE = re.compile(r"ilaç|ilac|\bhap|antibiyotik|ağrı kesici|parol|aspirin|ibuprofen|majezik|arveles|nurofen|"
                      r"vermidon|parasetamol")
MEDICINE_RULE = ("7. Bu bir ilaç sorusu. İlaç bilgisini parçalardan al; parçalarda olmayan bir şeyi "
                 "(ör. bir ilacın içinde ne olduğunu) uydurma. Etken maddeyi ve en önemli dikkat noktasını söyle "
                 "(ör. gün içindeki toplam kafein, alkol, aç karnına alma). Hiçbir ilaç için doz ya da miktar yazma.\n")
# İlaç cevabında doz cümleleri ve kaçamak cümleler atılır; son cümleyi kod ekler
DOSE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mg|gr|g|gram|tablet|hap|kapsül)\b", re.I)
DODGE = re.compile(r"yardımcı olama|bilgim yok|eczacı|doktor|hekim", re.I)
PHARMACIST = "Emin değilsen eczacına sor."
GREETING = re.compile(r"\b(merhaba|selam|günaydın|iyi akşamlar|naber|nasılsın|hey)\b")
QUESTION_MARK = re.compile(r"\?|\b(mı|mi|mu|mü)\b")
THANKS = re.compile(r"teşekkür|sağ ?ol|eyvallah")
# "Neden taşıdın?", "niye hafif seans ekledin?", "bugün ne yaptın?": koçun kendi kararını soran mesajlar
# Model cevap vermezse kullanıcıya teknik ayrıntı (model, sunucu adı) söylenmez
OFFLINE_REPLY = "Bu soruya şu an cevap veremiyorum. Bir iki dakika sonra yeniden sorar mısın?"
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


class ChatState(TypedDict, total=False):
    text: str
    today: str
    safety: dict
    want: dict
    intent: str
    topic: str
    reply: str
    sources: list
    action_ids: list
    trace: Annotated[list, operator.add]


def build_chat_graph(tb, llm):
    def screen(s):
        r = safety.screen(s["text"], llm)
        msg = f"ACİL İŞARET: {r['reason']}" if r["red_flag"] else "acil durum işareti yok"
        return {"safety": r, "trace": [f"Güvenlik denetçisi mesajı taradı ({r['method']} ile): {msg}."]}

    def emergency(s):
        day = s["today"]
        cal = CalendarAgent(tb, "guvenlik", day)
        todays = cal.training_events(day, day)
        ids = []
        if todays:
            changes = [(e, {"intensity": "iptal", "title": "İPTAL: " + e["title"]}) for e in todays]
            ids.append(cal.change_many(changes, f"Bugünkü {len(todays)} antrenmanı iptal ettim",
                                       f"Mesajında acil uyarı işareti vardı: {s['safety']['reason']}."))
        return {"reply": safety.stop_message(s["safety"]["reason"]), "action_ids": ids,
                "trace": [f"Güvenlik denetçisi diğer ajanları durdurdu; bugünkü {len(todays)} antrenmanı iptal etti."]}

    def route(s):
        if WHY.search(rule_parser.lower(s["text"])):
            return {"intent": "why", "topic": "general",
                    "trace": ["Baş Koç: bu, koçun bir kararıyla ilgili bir soru; cevabı kendisi veriyor."]}
        defined = None if db.get_setting("pending_log") else meaning.wants(s["text"])
        if defined:
            return {"intent": "anlam", "topic": "general", "want": {"metrics": defined},
                    "trace": ["Baş Koç: bir ölçümün ne demek olduğu soruluyor; tanımı kendisi veriyor."]}
        general = GENERAL_Q.search(rule_parser.lower(s["text"]))
        focus = None if general or db.get_setting("pending_log") else insight.wants(s["text"])
        if focus:
            return {"intent": "yorum", "topic": "general", "want": focus,
                    "trace": [f"Baş Koç: kendi verinle ilgili bir yorum isteği ({insight._focus_text(focus)}); "
                              "Veri ajanı bütün verini topluyor."]}
        want = None if general else (data_agent.wants(s["text"]) or data_agent.followup(s["text"]))
        if want:
            return {"intent": "data", "topic": "general", "want": want,
                    "trace": ["Baş Koç: bu, kendi verinle ilgili bir soru; işi Veri ajanı devraldı."]}
        if db.get_setting("pending_log"):
            return {"intent": "log", "topic": "general",
                    "trace": ["Baş Koç: bu mesaj Kayıt ajanının sorusunun cevabı; Kayıt ajanı devraldı."]}
        if (nutrition.food_question(s["text"]) or nutrition.protein_question(s["text"])
                or nutrition.meal_question(s["text"])):
            return {"intent": "food", "topic": "nutrition",
                    "trace": ["Baş Koç: bu bir yiyecek sorusu; işi Beslenme ajanı devraldı."]}
        try:
            it = llm.structured([{"role": "system", "content": ROUTER_PROMPT}, {"role": "user", "content": s["text"]}],
                                Intent, num_predict=60)
        except Exception:
            it = Intent(**rule_parser.fake_Intent(s["text"]))
        intent, topic = it.intent, it.topic
        t = rule_parser.lower(s["text"])
        if topic == "general" and not MEDICINE.search(t):
            topic = rule_parser.topic_of(t)          # "kefir", "kreatin" gibi kelimeler konuyu belli eder
        if intent in ("other", "log", "data") and (HEALTHISH.search(t) or general) and QUESTION_MARK.search(t):
            intent = "question"                      # "kefir içsem faydalı mı?" bir kayıt değil, sorudur
        if intent == "question" and topic == "general" and not HEALTHISH.search(t):
            intent = "other"            # para, siyaset gibi sağlıkla ilgisiz sorulara cevap uydurmasın
        if intent == "other" and insight.mentions_data(s["text"]) and not GREETING.search(t):
            # Ölçüm ya da antrenman geçen bir mesajı "alan dışı" diye reddetme: koç verine bakıp cevap versin
            focus = {"metrics": insight._metrics_in(insight.fold(s["text"])),
                     "exercise": insight.exercise_in(insight.fold(s["text"])), "workouts": True, "overall": False}
            focus["overall"] = not focus["metrics"] and not focus["exercise"]
            return {"intent": "yorum", "topic": "general", "want": focus,
                    "trace": ["Baş Koç: mesajda kendi verinden bir şey geçiyor; Veri ajanı bütün verini topluyor."]}
        agent = TOPIC_AGENT[topic] if intent == "question" else INTENT_AGENT[intent]
        return {"intent": intent, "topic": topic,
                "trace": [f"Baş Koç: mesajın türü '{intent}', konusu '{topic}'; işi {agent} devraldı."]}

    def data_node(s):
        r = data_agent.answer(s["text"], tb, date.fromisoformat(s["today"]), s.get("want"))
        what = ", ".join(r["metrics"]) or r["kind"]
        return {"reply": r["reply"],
                "trace": [f"Veri ajanı: sağlık MCP sunucusundan ölçümleri okudu ({what}) ve cevabı kodla hesapladı."]}

    def yorum_node(s):
        r = insight.answer(s["text"], tb, llm, date.fromisoformat(s["today"]), s.get("want"))
        how = ("Baş Koç bu veriye bakıp yorumu yazdı (dil modeli; sayı kontrolünden geçti)" if r["used_model"]
               else "cevap kodla yazıldı")
        return {"reply": r["reply"], "sources": r.get("sources", []),
                "trace": [f"Veri ajanı: son {insight.DAYS} günün bütün ölçümlerini, antrenmanlarını, öğünlerini ve "
                          f"planını sağlık MCP sunucusundan okudu; ortalama ve eğilimleri kodla hesapladı "
                          f"(odak: {r['focus']}).", f"Baş Koç: {how}."]}

    def food_node(s):
        if nutrition.meal_question(s["text"]):            # "bugün ne yesem?" türü öğün sorusu
            today = date.fromisoformat(s["today"])
            r = nutrition.meal_suggestions(s["text"], tb, s["today"], learning.constraints()["exclude_foods"],
                                           plan=db.get_plan(clock.monday_of(today).isoformat()),
                                           hour=clock.now().hour)
            where = "haftalık plandaki bugünün menüsünden" if r["from_plan"] else "yemek tablosundan"
            return {"reply": r["reply"],
                    "trace": [f"Beslenme ajanı: bugün kaydedilen öğünleri günlük hedefle karşılaştırdı ve kalan "
                              f"öğünler için {where} yemek önerdi (hesap kodla)."]}
        if not nutrition.food_question(s["text"]):        # "protein için ne yesem?" türü öneri sorusu
            r = nutrition.protein_suggestions(tb, s["today"], learning.constraints()["exclude_foods"])
            return {"reply": r["reply"],
                    "trace": ["Beslenme ajanı: bugün kaydedilen proteini hedefle karşılaştırdı ve tablodan hazır, "
                              "protein yüksek yiyecekler önerdi (hesap kodla)."]}
        r = nutrition.food_advice(s["text"], tb, s["today"])
        note = "değerini buldu ve bugünkü hedefle karşılaştırdı (hesap kodla)" if r["found"] else "değerini bulamadı"
        return {"reply": r["reply"], "trace": [f"Beslenme ajanı: yiyeceğin {note}."]}

    def log_node(s):
        r = log_agent.handle(s["text"], tb, llm, date.fromisoformat(s["today"]))
        return {"reply": r["reply"], "trace": [f"Kayıt ajanı: {'kaydetti' if r['saved'] else 'kaydetmedi'}."]}

    def checkin_node(s):
        day = s["today"]
        scores = recovery.parse_checkin(s["text"], llm)
        if all(scores.get(k) is None for k in ("soreness", "stress", "mood")):
            return {"reply": "Nasıl hissettiğini tam anlayamadım, o yüzden bir şey kaydetmedim. " + HELP,
                    "trace": ["Toparlanma ajanı: mesajda kas ağrısı, stres ya da enerji bilgisi bulamadı; "
                              "durum bildirimi kaydetmedi."]}
        old = tb.call("health", "get_checkin", day=day)["checkin"] or {}
        merged = {k: scores.get(k) if scores.get(k) is not None else old.get(k) for k in ("soreness", "stress", "mood")}
        cons = learning.constraints()
        before = recovery.readiness(date.fromisoformat(day), tb, cons["readiness_offset"])["score"]
        tb.call("health", "save_checkin", day=day, note=s["text"], **merged)
        r = recovery.readiness(date.fromisoformat(day), tb, cons["readiness_offset"])
        given = [f"{label} {merged[key]}/5" for key, label in (("soreness", "kas ağrısı"), ("stress", "stres"),
                                                                ("mood", "enerji ve ruh hâli")) if merged.get(key)]
        reply = "Durum bildirimini kaydettim: " + ", ".join(given) + "."
        trace = [f"Toparlanma ajanı: durum bildirimini kaydetti, hazırlık skoru {r['score']}."]
        ids = []
        if r["score"] is not None:
            reply += f" Bugünkü hazırlık skorun {r['score']}/100" + (
                f" (bildiriminden önce {before}/100 idi; ana sayfada)." if before is not None and before != r["score"]
                else " (ana sayfada).")
            if r["low"]:
                result = morning(date.fromisoformat(day), tb, llm, force=True)
                ids = result.get("action_ids", [])
                trace += ["Baş Koç: skor düşük olduğu için sabah kontrolünü yeniden çalıştırdı."] + result.get("trace", [])
                if result.get("done"):
                    reply += (" Bu yüzden " + "; ".join(result["done"]) + ". Beğenmezsen 'Koçun yaptıkları' "
                              "listesinden geri alabilirsin.")
                else:
                    reply += " Bugün ağır bir antrenmanın yok; planın aynı kalıyor, kendini zorlama."
        return {"reply": reply, "action_ids": ids, "trace": trace}

    def question_node(s):
        hits = get_kb().search(s["text"], k=3)
        agent = TOPIC_AGENT[s.get("topic", "general")]
        profile = tb.call("health", "get_profile")
        summary = tb.call("health", "weekly_summary", end_date=s["today"])
        tg = nutrition.targets(profile)
        note, raw = "", ""
        medicine = bool(MEDICINE.search(rule_parser.lower(s["text"])))
        if not hits and llm.is_fake:
            return {"reply": "Bilgi tabanımda bu konuda bir şey bulamadım.", "sources": [],
                    "trace": [f"{agent}: bilgi tabanında ilgili parça bulamadı."]}
        if llm.is_fake:
            reply = "Bilgi tabanında bulduğum en ilgili bilgi: " + first_sentences(hits[0]["text"], 3) + " [1]"
        else:
            user_data = {"profil": {k: profile[k] for k in ("age", "weight_kg", "height_cm", "goal", "training_days")},
                         "günlük_hedef": {"kcal": tg["kcal"], "protein_g": tg["protein_g"]}, "son_7_gün": summary}
            try:
                reply = llm.chat([
                    {"role": "system", "content": PERSONA + f" Şu an {agent} olarak cevap veriyorsun.\n"
                     "Kurallar:\n1. Soruyu SADECE aşağıdaki bilgi parçalarına dayanarak en fazla 5 cümleyle cevapla. "
                     "Önerideki sayıları (dakika, gram, gün) parçalardan aynen al.\n"
                     "2. Cümlenin sonuna kullandığın parçanın numarasını [1] gibi yaz.\n"
                     "3. Kullanıcı verisini sadece soru onun kendi durumuyla ilgiliyse kullan ve bunu ayrıca belirt "
                     "(ör. 'Geçen hafta 75 dakika yapmışsın, hedefin altında.').\n"
                     "4. Parçalarda cevap yoksa, herkesçe bilinen genel bilgiyle yine SOMUT bir cevap ver; bu "
                     "durumda [n] işareti koyma ve emin olmadığın sayı yazma.\n"
                     "5. Her cevap 2-4 cümle olsun. İlk cümle soruya doğrudan ve net cevap versin; sonraki cümleler "
                     "bu cevapla çelişmesin. Sonra nedenini ve dikkat edilecek en önemli noktayı yaz. 'Yardımcı "
                     "olamam' ya da 'bilgim yok' deme. 'Sen' diye hitap et.\n"
                     "6. Cevabın tamamı Türkçe olsun; başka dilde tek kelime yazma.\n"
                     + (MEDICINE_RULE if medicine else "") + "\n"
                     f"BİLGİ PARÇALARI:\n{format_context(hits)}\n\nKULLANICI VERİSİ:\n"
                     + json.dumps(user_data, ensure_ascii=False)},
                    {"role": "user", "content": s["text"]}], profile="soru")
            except Exception as e:
                reply, note = "", f"model hatası: {e}"
            raw = reply
            reply = FOREIGN.split(reply)[0]          # model bazen Çinceye kayıyor; o noktadan sonrası atılır
            reply = first_sentences(clean_citations(reply), 5)
            if medicine:
                reply = " ".join(x for x in SENTENCE.findall(reply)
                                 if not DODGE.search(x) and not (DOSE.search(x) and "kafein" not in x.lower()))
            # Uydurma kontrolü: cevaptaki sayılar parçalarda, kullanıcı verisinde ya da soruda geçmeli;
            # bilinmeyen sayı geçen cümleler atılır
            facts = {"parçalar": format_context(hits), "veri": user_data, "soru": s["text"]}
            reply = " ".join(x.strip() for x in SENTENCE.findall(reply) if grounded(x, facts)).strip()
            offline = not reply and note.startswith("model hatası")
            if offline and (not hits or keyword_overlap(s["text"], hits[0]) < 0.3):
                reply = OFFLINE_REPLY
                hits = []
            elif not reply and hits:
                reply = "Bilgi tabanında bulduğum en ilgili bilgi: " + first_sentences(hits[0]["text"], 3) + " [1]"
            elif not reply:
                reply = "Bu soruya şu an net bir cevap çıkaramadım; biraz farklı yazar mısın?"
        if medicine and reply != OFFLINE_REPLY:
            reply = reply.strip() + " " + PHARMACIST
        cited = bool(hits) and bool(re.search(r"\[\d\]", reply))
        if cited:
            reply = reply.strip() + "\n\n" + cited_sources(reply, hits)
        elif hits:
            reply = reply.strip() + "\n\n(Bu genel bilgidir; bilgi tabanındaki kaynaklardan gelmiyor.)"
        if raw and reply.startswith("Bilgi tabanında bulduğum"):
            note = "modelin cevabı sayı kontrolünden geçemedi: " + raw[:300]
        how = ("ve cevabı onlara dayandırdı" if cited
               else "ama cevapta kullanmadı; cevap genel bilgiye dayanıyor" if hits else "")
        return {"reply": reply, "sources": references(hits) if cited else [],
                "trace": [f"{agent}: bilgi tabanından {len(hits)} parça buldu (RAG){' ' + how if how else ''}."
                          + (f" ({note})" if note else "")]}

    def why_node(s):
        return {"reply": explain_last(s["text"], date.fromisoformat(s["today"])),
                "trace": ["Baş Koç: son kararının gerekçesini eylem kaydından okudu (sayılar ölçümlerden, kodla)."]}

    def plan_node(s):
        today = date.fromisoformat(s["today"])
        if re.search(r"planla|plan yap|hazırla|çıkar", rule_parser.lower(s["text"])):
            result = weekly(today, tb, llm)
            return {"reply": result["summary"], "action_ids": result.get("action_ids", []),
                    "trace": ["Baş Koç: haftalık planlamayı başlattı."] + result.get("trace", [])}
        cal = CalendarAgent(tb, "sohbet", s["today"])
        end = clock.monday_of(today) + timedelta(days=6)
        evs = [e for e in cal.events(s["today"], end.isoformat()) if e["created_by_agent"]]
        if not evs:
            return {"reply": "Bu hafta için takvimde WellCrew planı yok. 'Haftamı planla' yazarsan hazırlarım.",
                    "trace": ["Takvim ajanı: bu hafta plan bulamadı."]}
        lines = [f"- {nice_time(e['start'])}: {e['title'].replace('WellCrew · ', '')}" for e in evs]
        return {"reply": "Bu haftanın kalanı:\n" + "\n".join(lines), "trace": ["Takvim ajanı: haftanın planını okudu."]}

    def meaning_node(s):
        return {"reply": meaning.answer(s["want"]["metrics"], date.fromisoformat(s["today"])),
                "trace": ["Baş Koç: ölçümün tanımını ve varsa son değerini yazdı."]}

    def other_node(s):
        # Serbest sohbet modeli saçmalatıyordu; alan dışı mesajlara sabit ve dürüst bir cevap verilir.
        t = rule_parser.lower(s["text"])
        if THANKS.search(t):
            reply = "Rica ederim! Başka bir şey olursa yaz."
        elif GREETING.search(t):
            reply = "Merhaba! " + HELP
        elif len(t.split()) <= 12 and not QUESTION_MARK.search(t):
            reply = "Bunu tam anlayamadım. " + HELP
        else:
            reply = ("Bu konu sağlık ve sporla ilgili değil, o yüzden yanlış bilgi vermemek için cevaplamıyorum. "
                     "Ben senin sağlık ve spor koçunum. " + HELP)
        return {"reply": reply, "trace": ["Baş Koç: mesaj WellCrew'un alanı dışında; sabit cevap verdi."]}

    def review(s):
        checked = safety.review_reply(s.get("reply", ""))
        note = "değiştirmedi" if checked == s.get("reply") else "düzeltti"
        return {"reply": checked, "trace": [f"Güvenlik denetçisi cevabı kontrol etti ve {note}."]}

    g = StateGraph(ChatState)
    for name, fn in [("tarama", screen), ("acil", emergency), ("yonlendirme", route), ("kayit", log_node),
                     ("durum", checkin_node), ("soru", question_node), ("yemek", food_node), ("plan", plan_node),
                     ("veri", data_node), ("yorum", yorum_node), ("neden", why_node), ("anlam", meaning_node),
                     ("genel", other_node),
                     ("denetim", review)]:
        g.add_node(name, fn)
    g.add_edge(START, "tarama")
    g.add_conditional_edges("tarama", lambda s: "acil" if s["safety"]["red_flag"] else "yonlendirme",
                            ["acil", "yonlendirme"])
    g.add_edge("acil", END)
    g.add_conditional_edges("yonlendirme", lambda s: {"log": "kayit", "checkin": "durum", "question": "soru",
                                                      "food": "yemek", "plan": "plan", "data": "veri",
                                                      "yorum": "yorum", "why": "neden", "anlam": "anlam"}.get(s["intent"], "genel"),
                            ["kayit", "durum", "soru", "yemek", "plan", "veri", "yorum", "neden", "anlam", "genel"])
    for name in ["kayit", "durum", "soru", "yemek", "plan", "veri", "yorum", "neden", "anlam", "genel"]:
        g.add_edge(name, "denetim")
    g.add_edge("denetim", END)
    return g.compile()


def chat(text: str, toolbox=None, llm=None) -> dict:
    tb, llm = toolbox or get_toolbox(), llm or get_llm()
    db.add_chat("user", text)
    state = build_chat_graph(tb, llm).invoke({"text": text, "today": clock.today().isoformat(), "trace": []})
    db.add_chat("assistant", state["reply"])
    return state


# =============================================================================================
# 2. SABAH KONTROLÜ
# =============================================================================================

class MorningState(TypedDict, total=False):
    day: str
    cons: dict
    readiness: dict
    streak: int
    ops: list
    action_ids: Annotated[list, operator.add]
    done: Annotated[list, operator.add]
    tips: Annotated[list, operator.add]       # Takvim ajanı kapalıyken yapılmayıp önerilen değişiklikler
    warnings: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    notification: str


# Kullanıcının Ayarlar > Ajanlar'da kapatabildiği ajanlar. Diğerleri hep açık (onlarsız uygulama çalışmaz).
# Toparlanma ajanı kapalıyken plan hazırlık skoruna göre değişmez; Takvim ajanı kapalıyken sabah kontrolü
# takvime dokunmaz, yapacağı değişikliği öneri olarak yazar (kullanıcı kendisi karar verir).
TOPARLANMA, TAKVIM = "Toparlanma ajanı", "Takvim ajanı"
SWITCHABLE = (TOPARLANMA, TAKVIM)
TIPS_NOTE = "Takvim ajanı kapalı olduğu için takvimine dokunmadım."


def agent_on(name: str) -> bool:
    return name not in (db.get_setting("agents_off") or [])


def set_agent(name: str, on: bool):
    if name not in SWITCHABLE:
        raise ValueError(f"{name} kapatılamaz.")
    off = [n for n in (db.get_setting("agents_off") or []) if n != name]
    db.set_setting("agents_off", off if on else off + [name])


def recovery_minutes(ev) -> int:
    """Etkinliğin süresi (dakika)."""
    from datetime import datetime
    return int((datetime.fromisoformat(ev["end"]) - datetime.fromisoformat(ev["start"])).total_seconds() // 60)


def _heavy(ev) -> bool:
    return ev["kind"] == "training" and ev["intensity"] == "normal" and ev["details"].get("heavy", False)


def build_morning_graph(tb, llm):
    def data(s):
        day = date.fromisoformat(s["day"])
        cons = learning.constraints()
        r = recovery.readiness(day, tb, cons["readiness_offset"])
        streak = recovery.low_streak(day, tb, cons["readiness_offset"]) if r["low"] else 0
        cons_json = {k: sorted(v) if isinstance(v, set) else v for k, v in cons.items()}
        off = "" if agent_on(TOPARLANMA) else " Ajan kapalı: skor plana etki etmez."
        return {"cons": cons_json, "readiness": r, "streak": streak,
                "trace": [f"Toparlanma ajanı: hazırlık skoru {r['score']} (eşik {r['threshold']}), "
                          f"üst üste düşük gün: {streak}.{off}"]}

    def decide(s):
        day = date.fromisoformat(s["day"])
        r, ops = s["readiness"], []
        week_start = clock.monday_of(day)
        cal = CalendarAgent(tb, "sabah", s["day"])
        deloaded = db.get_setting("deload_week") == week_start.isoformat()
        heavy_today = [e for e in cal.training_events(s["day"], s["day"]) if _heavy(e)]
        low = r["low"] and agent_on(TOPARLANMA)     # Toparlanma ajanı kapalıysa düşük skor planı değiştirmez
        if low and s["streak"] >= config.LOW_STREAK_FOR_DELOAD and not deloaded:
            ops.append({"op": "deload"})
        elif low:
            ops += [{"op": "move_heavy", "event": e} for e in heavy_today]
        yesterday = day - timedelta(days=1)
        if yesterday >= week_start:
            done = tb.call("health", "get_workouts", start=yesterday.isoformat(), end=yesterday.isoformat())["items"]
            missed = [e for e in cal.training_events(yesterday.isoformat(), yesterday.isoformat())
                      if e["kind"] == "training" and not done]
            ops += [{"op": "reschedule_missed", "event": e} for e in missed]
        names = {"deload": "haftayı hafiflet", "move_heavy": "ağır antrenmanı taşı",
                 "reschedule_missed": "kaçırılan antrenmanı yeniden koy"}
        text = ", ".join(names[o["op"]] for o in ops) or "değişiklik gerekmiyor"
        return {"ops": ops, "trace": [f"Baş Koç: karar: {text}."]}

    def act(s):
        day = date.fromisoformat(s["day"])
        cons = {k: set(v) if isinstance(v, list) else v for k, v in s["cons"].items()}
        cal = CalendarAgent(tb, "sabah", s["day"])
        profile = tb.call("health", "get_profile")
        pref = int(profile.get("preferred_hour", 18))
        week_end = clock.monday_of(day) + timedelta(days=6)
        why = " ".join(s["readiness"]["explain"])
        ids, done, tips, warnings = [], [], [], []
        auto = agent_on(TAKVIM)        # kapalıysa takvime dokunmaz; yapacağı değişikliği öneri olarak yazar

        def free_day(start_day, minutes=60):
            """Kuvvet antrenmanı olmayan ilk gün ve o günün boş saati (yürüyüş olan gün de olur)."""
            d = start_day
            while d <= week_end:
                if not [e for e in cal.training_events(d.isoformat(), d.isoformat()) if e["kind"] == "training"]:
                    slot = cal.find_slot(d, minutes, cons, pref)
                    if slot:
                        return slot
                d += timedelta(days=1)
            return None

        for op in s["ops"]:
            if op["op"] == "deload":
                evs = [e for e in cal.training_events(s["day"], week_end.isoformat()) if e["kind"] == "training"
                       and e["intensity"] == "normal"]
                changes = [(e, {"intensity": "hafif", "title": e["title"] + " (hafif)",
                                "details": training.deload_details(e["details"])}) for e in evs]
                if not auto:
                    if changes:
                        tips.append(f"haftanın kalan {len(changes)} antrenmanını hafif yapmanı öneririm")
                    continue
                if changes:
                    ids.append(cal.change_many(changes, f"Haftanın kalan {len(changes)} antrenmanını hafif haftaya "
                                               "çevirdim (set 3'ten 2'ye, ağırlık %10 az)",
                                               f"Üst üste {s['streak']} gün hazırlık düşük. {why}"))
                    done.append(f"haftanın kalan {len(changes)} antrenmanını hafifleştirdim")
                db.set_setting("deload_week", clock.monday_of(day).isoformat())
            elif op["op"] == "move_heavy":
                ev = op["event"]
                target = free_day(day + timedelta(days=1), recovery_minutes(ev))
                title = ev["title"].replace("WellCrew · ", "")
                if not auto:
                    tips.append(f"{title} antrenmanını {nice_time(target)} saatine taşımanı öneririm" if target
                                else f"{title} antrenmanını bugün hafif yapmanı öneririm")
                    continue
                if target:
                    move_id = cal.move(ev, target, f"{title} antrenmanını {nice_time(target)} saatine taşıdım",
                                       f"Hazırlık skorun düşük ({s['readiness']['score']}/100). {why}")
                    ids.append(move_id)
                    done.append(f"{title} antrenmanını {nice_time(target)} saatine taşıdım")
                    light = cal.find_slot(day, config.LIGHT_SESSION_MINUTES, cons, pref) or None
                    if light:
                        light_id, _ = cal.create("Hafif seans: yürüyüş ve esneme", light,
                                                 config.LIGHT_SESSION_MINUTES, "light", "hafif",
                                                 {"exercises": [{"name": "yürüyüş ve esneme", "sets": None,
                                                                 "reps": None, "unit": "dakika", "weight_kg": None,
                                                                 "note": "Rahat tempoda, nefes nefese kalmadan."}]},
                                                 f"Bugün {light[11:16]} için 30 dakikalık hafif seans ekledim",
                                                 "Düşük hazırlık gününde tamamen oturmak yerine hafif hareket "
                                                 "toparlanmaya yardımcı olur.")
                        ids.append(light_id)
                        actions.link([move_id, light_id])
                        done.append(f"bugün {light[11:16]} için hafif bir seans ekledim")
                else:
                    ids.append(cal.change_many([(ev, {"intensity": "hafif", "title": ev["title"] + " (hafif)",
                                                      "details": training.deload_details(ev["details"])})],
                                               f"{title} antrenmanını bugün hafif yapacak şekilde değiştirdim",
                                               f"Bu hafta taşıyacak boş gün yok. Hazırlık düşük. {why}"))
                    done.append(f"{title} antrenmanını bugün için hafifleştirdim (taşıyacak boş gün yoktu)")
            elif op["op"] == "reschedule_missed":
                ev = op["event"]
                start_from = day + timedelta(days=1) if s["readiness"]["low"] else day
                target = free_day(start_from, recovery_minutes(ev))
                title = ev["title"].replace("WellCrew · ", "")
                if target and not auto:
                    tips.append(f"dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine koymanı öneririm")
                elif target:
                    ids.append(cal.move(ev, target, f"Dün kaçırdığın {title} antrenmanını {nice_time(target)} "
                                        "saatine taşıdım", "Dün antrenman kaydı yok; haftanın boş bir gününe koydum."))
                    done.append(f"dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine taşıdım")
                else:
                    warnings.append(f"Dün kaçırdığın {title} antrenmanı için bu hafta boş gün bulamadım.")
        line = (f"Takvim ajanı: {len(ids)} değişiklik yaptı (MCP takvim araçlarıyla)." if auto else
                f"Takvim ajanı kapalı: takvime dokunmadı, {len(tips)} öneri yazdı.")
        return {"action_ids": ids, "done": done, "tips": tips, "warnings": warnings, "trace": [line]}

    def check(s):
        day = date.fromisoformat(s["day"])
        cal = CalendarAgent(tb, "sabah", s["day"])
        week_end = clock.monday_of(day) + timedelta(days=6)
        per_day = {}
        for e in cal.training_events(s["day"], week_end.isoformat()):
            if _heavy(e):
                per_day[e["start"][:10]] = per_day.get(e["start"][:10], 0) + 1
        warnings = [f"{nice_date(d)} günü iki ağır antrenman var; birini hafif yapmanı öneririm."
                    for d, n in per_day.items() if n > 1]
        return {"warnings": warnings,
                "trace": [f"Güvenlik denetçisi: sonucu kontrol etti, {len(warnings)} uyarı."]}

    def notify(s):
        r = s["readiness"]
        if r["score"] is None:
            text = "Günaydın! Bugün için sağlık ölçümü bulamadım, planını değiştirmedim."
        else:
            state = "düşük" if r["low"] else "iyi"
            # Dil modeli sadece skorun nedenini 1-2 cümleyle anlatır; skor ve yapılan değişiklikler
            # hesaplanan değerlerden olduğu gibi yazılır (model sayıları bozamaz). Model bir ölçümün yönünü
            # ters söylerse (HRV düşükken "yüksek" gibi) hazır metin kullanılır.
            fallback = " ".join(r["explain"][:2])
            why = _say(llm, "Aşağıdaki ölçümlere bakarak bugünkü hazırlık durumunun nedenini en fazla 2 kısa cümleyle "
                            "anlat. Yapılan değişikliklerden ve öneriden bahsetme. Parantez içindeki durumları "
                            "(normalin altında, yüksek, normal) değiştirmeden kullan: HRV'nin düşük, dinlenik nabzın "
                            "yüksek olması yorgunluk işaretidir. Örnek: 'HRV'n ortalamanın altında ve uykun kısa "
                            "kalmış; vücudun bugün yorgun görünüyor.'",
                       {"hazırlık_skoru": r["score"], "düşük_mü": r["low"], "ölçümler": r["explain"]},
                       fallback, num_predict=150, max_sentences=2)
            if direction_slip(why, r["explain"]):
                why = fallback
            text = f"Günaydın! Hazırlık skorun {r['score']}/100 ({state}). {why}"
            # Sohbete kısa hali gider: kararın nedeni ve geri alma düğmesi zaten Bugün sayfasındaki koç kartında.
            chat = f"Günaydın! Hazırlık skorun {r['score']}/100 ({state})."
            if s["done"]:
                text += "\n\nYaptıklarım:\n" + "\n".join(f"- {_capitalize(d)}" for d in s["done"])
                text += "\n\nBeğenmezsen 'Koçun yaptıkları' listesinden geri alabilirsin."
                chat += " " + " ".join(f"{_capitalize(d)}." for d in s["done"])
            if s.get("tips"):                 # Takvim ajanı kapalı: değişiklik yapılmadı, öneri olarak yazıldı
                text += ("\n\nÖnerilerim:\n" + "\n".join(f"- {_capitalize(t)}" for t in s["tips"])
                         + "\n\n" + TIPS_NOTE)
                chat += " " + " ".join(f"{_capitalize(t)}." for t in s["tips"]) + " " + TIPS_NOTE
            elif not s["done"]:
                same = (" Toparlanma ajanı kapalı olduğu için planını değiştirmedim."
                        if r["low"] and not agent_on(TOPARLANMA) else " Planın aynı kalıyor.")
                text += same
                chat += same
        if s["warnings"]:
            text += "\n\n" + " ".join(s["warnings"])
        db.add_notification(text, s.get("action_ids", []))
        if r["score"] is not None:
            db.add_chat("assistant", " ".join([chat] + s["warnings"]))   # koçun mesajı sohbette de görünsün
        db.set_setting("last_morning", s["day"])
        return {"notification": text, "trace": ["Baş Koç: bildirimi yazdı."]}

    g = StateGraph(MorningState)
    for name, fn in [("veri", data), ("karar", decide), ("takvim", act), ("kontrol", check), ("bildirim", notify)]:
        g.add_node(name, fn)
    g.add_edge(START, "veri")
    g.add_edge("veri", "karar")
    g.add_edge("karar", "takvim")
    g.add_edge("takvim", "kontrol")
    g.add_edge("kontrol", "bildirim")
    g.add_edge("bildirim", END)
    return g.compile()


def morning(day: date | None = None, toolbox=None, llm=None, force=False) -> dict:
    """Sabah kontrolü. Aynı gün ikinci kez çalışmaz (force=True değilse)."""
    day = day or clock.today()
    if not force and db.get_setting("last_morning") == day.isoformat():
        return {"skipped": True, "notification": "Bugünün sabah kontrolü zaten yapıldı.", "action_ids": [], "trace": []}
    tb, llm = toolbox or get_toolbox(), llm or get_llm()
    result = build_morning_graph(tb, llm).invoke({"day": day.isoformat(), "trace": [], "action_ids": [], "done": [],
                                                  "tips": [], "warnings": []})
    # Ana sayfadaki "Nasıl karar verdim?" bu adımları sırayla oynatır (zamanlayıcı çalıştırsa da saklanır).
    # tips: Takvim ajanı kapalıyken yapılmayan, öneri olarak yazılan değişiklikler (ana sayfadaki koç kartı gösterir).
    db.set_setting("last_morning_run", {"day": day.isoformat(), "time": clock.now().strftime("%H:%M"),
                                        "trace": list(result.get("trace") or []),
                                        "action_ids": list(result.get("action_ids") or []),
                                        "tips": list(result.get("tips") or [])})
    return result


# =============================================================================================
# 3. PAZAR PLANLAMASI
# =============================================================================================

class WeekState(TypedDict, total=False):
    today: str
    week_start: str
    cons: dict
    profile: dict
    review: dict
    deload: bool
    fixes: dict
    tries: int
    training: dict
    nutrition: dict
    issues: list
    warnings: list
    unplaced: list
    action_ids: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    summary: str


MAX_REVISIONS = 3


def build_weekly_graph(tb, llm):
    def cons_of(s):
        return {k: set(v) if isinstance(v, list) else v for k, v in s["cons"].items()}

    def history(s):
        today = date.fromisoformat(s["today"])
        summary = tb.call("health", "weekly_summary", end_date=s["today"])
        metrics = tb.call("health", "get_metrics", start=(today - timedelta(days=40)).isoformat(),
                          end=s["today"])["items"]
        cons = learning.constraints()
        low_days = sum(recovery.compute(today - timedelta(days=i), metrics, None, cons["readiness_offset"])["low"]
                       for i in range(7))
        rates = learning.undo_rate_by_week()
        review = {"summary": summary, "who": safety.who_check(summary), "low_days": low_days,
                  "undo_rate": rates[-1] if rates else None}
        cons_json = {k: sorted(v) if isinstance(v, set) else v for k, v in cons.items()}
        return {"review": review, "deload": low_days >= config.LOW_STREAK_FOR_DELOAD, "cons": cons_json,
                "profile": tb.call("health", "get_profile"), "fixes": {}, "tries": 0,
                "trace": [f"Baş Koç: geçen haftaya baktı ({summary['strength_days']} kuvvet günü, "
                          f"{summary['cardio_minutes']} dk kardiyo, {low_days} düşük hazırlık günü)."]}

    def plan_training(s):
        plan = training.plan_week(s["profile"], cons_of(s), tb, s["deload"], s["fixes"])
        n = len([x for x in plan["sessions"] if x["kind"] == "training"])
        return {"training": plan, "trace": [f"Antrenman ajanı: {n} kuvvet antrenmanı ve {plan['aerobic_minutes']} "
                                            f"dk aerobik planladı{' (hafif hafta)' if s['deload'] else ''}."]}

    def plan_nutrition(s):
        tg = nutrition.targets(s["profile"], s["fixes"])
        week_no = date.fromisoformat(s["week_start"]).isocalendar()[1]
        menu = nutrition.weekly_menu(tg, cons_of(s), s["week_start"], offset=week_no)
        return {"nutrition": {"targets": tg, "menu": menu, "shopping": nutrition.shopping_list(menu)},
                "trace": [f"Beslenme ajanı: günlük {tg['kcal']} kcal ve {tg['protein_g']} g protein hedefiyle "
                          "7 günlük menü ve alışveriş listesi hazırladı."]}

    def review(s):
        issues = safety.review_week_plan(s["training"], s["nutrition"], s["profile"])
        blocks = [i for i in issues if i["severity"] == "block"]
        fixes = dict(s["fixes"])
        for i in blocks:
            fixes.update(i["fix"])
        if blocks and s["tries"] < MAX_REVISIONS:
            msg = "planı geri gönderdi: " + " ".join(i["message"] for i in blocks)
        else:
            msg = "planı onayladı." if not blocks else "düzeltme hakkı bitti; sorunları özete yazdı."
        return {"issues": issues, "fixes": fixes, "tries": s["tries"] + (1 if blocks else 0),
                "warnings": [i["message"] for i in issues if i["severity"] == "warn"],
                "trace": [f"Güvenlik denetçisi {msg}"]}

    def schedule(s):
        week_start = date.fromisoformat(s["week_start"])
        today = date.fromisoformat(s["today"])
        old = db.get_plan(s["week_start"])
        trace = []
        if old:                                    # aynı hafta yeniden planlanıyorsa eskisini kaldır
            for aid in old.get("action_ids", []):
                a = db.get_action(aid)
                if a and a["status"] == "done":
                    actions.undo(aid, "replan", "hafta yeniden planlandı", tb, llm)
            trace.append("Takvim ajanı: bu haftanın eski planını kaldırdı.")
        cal = CalendarAgent(tb, "pazar", s["week_start"])
        cons = cons_of(s)
        plan = s["training"]
        placed, ids, unplaced = cal.schedule_week(week_start, plan, cons, int(s["profile"].get("preferred_hour", 18)),
                                                  today)
        prep_day = week_start - timedelta(days=1) if week_start - timedelta(days=1) >= today else week_start
        prep = cal.find_slot(prep_day, 90, cons, 15)
        if prep:
            aid, _ = cal.create("Haftalık yemek hazırlığı", prep, 90, "mealprep", None,
                                {"menu_week": s["week_start"]},
                                f"Yemek hazırlığını {nice_time(prep)} saatine koydum",
                                "Haftanın menüsünü önceden hazırlamak plana uymayı kolaylaştırır.")
            ids.append(aid)
        warnings = [f"{x['title']} için uygun gün ve saat bulamadım." for x in unplaced]
        return {"training": plan, "action_ids": ids, "unplaced": [x["title"] for x in unplaced],
                "warnings": warnings,
                "trace": trace + [f"Takvim ajanı: {len(placed)} antrenmanı takvime yerleştirdi"
                                  f"{', ' + str(len(unplaced)) + ' tanesine yer bulamadı' if unplaced else ''}."]}

    def shopping(s):
        cal = CalendarAgent(tb, "pazar", s["week_start"])
        items = s["nutrition"]["shopping"]
        title = f"WellCrew alışveriş ({nice_date(s['week_start'])} haftası)"
        aid = cal.create_tasks(title, items, f"Alışveriş listesine {len(items)} madde ekledim",
                               "Haftalık menünün malzemeleri.")
        return {"action_ids": [aid], "trace": [f"Takvim ajanı: {len(items)} maddelik alışveriş listesini yazdı."]}

    def summarize(s):
        tg = s["nutrition"]["targets"]
        sessions = [x for x in s["training"]["sessions"] if x.get("start")]
        lines = [f"{nice_time(x['start'])} {x['title']}" for x in sorted(sessions, key=lambda x: x["start"])]
        notes = []
        if s["deload"]:
            notes.append("Geçen hafta hazırlığın çok gün düşük olduğu için bu hafta hafif hafta.")
        if s["tries"]:
            notes.append("Güvenlik denetçisi ilk planı düzeltti.")
        notes += s.get("warnings", [])
        notes.append("Beğenmediğin bir şeyi 'Koçun yaptıkları' listesinden geri alabilirsin.")
        fallback = (f"{nice_date(s['week_start'])} haftasının planı hazır. Günlük hedef {tg['kcal']} kcal ve "
                    f"{tg['protein_g']} g protein.\n\nAntrenmanlar:\n" + "\n".join(f"- {x}" for x in lines)
                    + "\n\n" + " ".join(notes))
        fixed = [i["message"] for i in s["issues"] if i["severity"] == "block"]
        facts = {"geçen_hafta": s["review"]["summary"], "bu_hafta_hafif_hafta_mı": s["deload"],
                 "güvenlik_denetçisi_planı_kaç_kez_düzeltti": s["tries"], "kalan_sorunlar": fixed}
        intro = _say(llm, "Geçen haftaya bakarak gelecek hafta için en fazla 2 kısa cümlelik bir giriş yaz. "
                          "Sadece verilen bilgileri kullan.", facts, "", num_predict=150, max_sentences=2,
                     # hafif hafta değilse "hafif" ya da "dinlen" diyen giriş yanıltıcıdır; o zaman hazır metin kalır
                     forbid=None if s["deload"] else r"hafif|dinlen")
        text = (intro + "\n\n" if intro else "") + fallback
        plan = {"week_start": s["week_start"], "created_for": s["today"], "training": s["training"],
                "nutrition": s["nutrition"], "issues": s["issues"], "warnings": s.get("warnings", []),
                "review": s["review"], "revisions": s["tries"], "action_ids": s["action_ids"], "summary": text}
        db.save_plan(s["week_start"], plan)
        db.add_notification(text, s["action_ids"])
        # Sohbete kısa hali gider; antrenmanlar ve menü Takvim sayfasında gün gün duruyor.
        kcal = f"{tg['kcal']:,}".replace(",", ".")       # 2970 -> 2.970
        db.add_chat("assistant", (intro + " " if intro else "")
                    + f"{nice_date(s['week_start'])} haftasının planı hazır: {len(lines)} antrenman ve günlük "
                    f"{kcal} kcal'lik bir menü. Hepsini Takvim'de görebilirsin.")
        db.set_setting("last_weekly", s["today"])
        return {"summary": text, "trace": ["Baş Koç: haftalık özeti yazdı ve planı kaydetti."]}

    g = StateGraph(WeekState)
    for name, fn in [("gecmis", history), ("antrenman", plan_training), ("beslenme", plan_nutrition),
                     ("denetim", review), ("takvim", schedule), ("alisveris", shopping), ("ozet", summarize)]:
        g.add_node(name, fn)
    g.add_edge(START, "gecmis")
    g.add_edge("gecmis", "antrenman")
    g.add_edge("antrenman", "beslenme")
    g.add_edge("beslenme", "denetim")
    g.add_conditional_edges("denetim", _route_after_review, ["antrenman", "takvim"])
    g.add_edge("takvim", "alisveris")
    g.add_edge("alisveris", "ozet")
    g.add_edge("ozet", END)
    return g.compile()


def _route_after_review(s) -> str:
    """Engelleyici sorun varsa (ve düzeltme hakkı bitmediyse) planı yeniden yapmaya gönder (yansıtma)."""
    blocked = any(i["severity"] == "block" for i in s["issues"])
    return "antrenman" if blocked and s["tries"] <= MAX_REVISIONS else "takvim"


def weekly(today: date | None = None, toolbox=None, llm=None, week_start: date | None = None) -> dict:
    today = today or clock.today()
    week_start = week_start or clock.next_monday(today)
    tb, llm = toolbox or get_toolbox(), llm or get_llm()
    return build_weekly_graph(tb, llm).invoke({"today": today.isoformat(), "week_start": week_start.isoformat(),
                                               "trace": [], "action_ids": []})
