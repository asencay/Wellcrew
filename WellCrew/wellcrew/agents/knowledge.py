"""Bilgi sorusu (RAG): cevap, bilgi tabanında bulunan kaynak parçalarına dayanır ve kaynağını gösterir.

1. rag.py soruya en yakın 3 parçayı bulur (DSÖ, ACSM, ISSN ... rehberleri)
2. Dil modeli yalnız bu parçalara bakarak cevap yazar ve cümle sonuna [1] gibi kaynak numarası koyar
3. Kontrol: kaynak gösteren ya da kullanıcıdan söz eden bir cümlede, verilen bilgilerde olmayan bir sayı varsa cümle atılır
4. Numaralar silinir, cevabın altına kullanılan kaynakların adı yazılır
"""
import json
import re
from datetime import date, timedelta

from .. import clock, memory, rule_parser
from ..clock import nice_date, nice_time
from ..rag import format_context, get_kb, keyword_overlap, references
from ..catalog import HOW
from . import insight, nutrition
from .calendar_agent import CalendarAgent, name_of
from .checks import FOREIGN, PERSONA, SENTENCE, clean_citations, first_sentences, grounded, invented, with_sources

MEDICINE = re.compile(r"ilaç|ilac|\bhap|antibiyotik|ağrı kesici|parol|aspirin|ibuprofen|majezik|arveles|nurofen|"
                      r"vermidon|parasetamol")
# İlaç cevabında doz cümleleri ve kaçamak cümleler atılır; son cümleyi kod ekler
DOSE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mg|gr|g|gram|tablet|hap|kapsül)\b", re.I)
DODGE = re.compile(r"yardımcı olama|bilgim yok|eczacı|doktor|hekim", re.I)
PHARMACIST = "Emin değilsen eczacına sor."
QUOTE = "Rehberlerde bu konuda şu yazıyor: "
# Model cevap vermezse kullanıcıya teknik ayrıntı (model, sunucu adı) söylenmez
OFFLINE_REPLY = "Bu soruya şu an cevap veremiyorum. Bir iki dakika sonra yeniden sorar mısın?"

PROMPT = PERSONA + """ Şu an {agent} olarak cevap veriyorsun.
Kurallar:
1. İlk cümle tam olarak sorulan şeyi cevaplasın: "ne zaman" zamanı, "nasıl" yapılışı, "neden" sebebi, "kaç" miktarı ister.
   "Sağlıklı mı", "olur mu", "şart mı" gibi sorularda ilk kelime Evet, Hayır ya da Duruma göre olsun.
2. Aşağıdaki bilgi parçalarından soruyu cevaplayanı kullan, sayıları aynen al ve cümlenin sonuna parçanın numarasını
   [1] gibi yaz.
3. Cevabı bu kişiye göre ver: işe yarıyorsa öneriyi onun hedefine, son günlerine ya da yaklaşan antrenmanının saatine
   bağla. İlgisiz veriyi sayma. Soru başka bir amaçla ilgiliyse (hedefi kas olan biri yağ yakmayı soruyorsa) soruyu
   cevapla, hedefini en sonda an.
4. Parçalar aynı konudan söz etse de sorulan şeyi cevaplamıyorsa onları bir yana bırak ve iyi bir koçun genel
   bilgisiyle SOMUT bir cevap ver; bu durumda [n] işareti koyma ve emin olmadığın sayı yazma.
5. Bilgili bir arkadaş gibi, sohbet eder gibi yaz; her cevap 2-4 cümle olsun. İlk cümle soruya doğrudan ve net
   cevap versin; sonraki cümleler bu cevapla çelişmesin. Sonra nedenini ve dikkat edilecek en önemli noktayı yaz.
   'Yardımcı olamam' ya da 'bilgim yok' deme. 'Sen' diye hitap et.
6. Cevabın tamamı Türkçe olsun; başka dilde tek kelime yazma.
7. Parçalardaki başka konulara geçme: kullanıcı tam olarak neyi öğrenmek istiyorsa cevap onu anlatsın.
{extra}
BİLGİ PARÇALARI:
{passages}

KULLANICI VERİSİ:
{data}"""
TECHNIQUE = re.compile(r"\bnasil (yap|calis|cek|in)|\bteknig|\bdogru (yap|form)|\bformu\b")          # "squat nasıl yapılır"
TECHNIQUE_RULE = """8. Kullanıcı {name} hareketinin yapılışını soruyor. Tarifi: "{how}" Bunu başlangıç duruşu, hareket, nefes ve
   en sık yapılan hata ile sırayla anlat. Set, tekrar ve dinlenme süresinden söz etme.
"""
MEDICINE_RULE = """8. Bu bir ilaç sorusu. İlaç bilgisini parçalardan al; parçalarda olmayan bir şeyi (ör. bir
   ilacın içinde ne olduğunu) uydurma. Etken maddeyi ve en önemli dikkat noktasını söyle (ör. gün içindeki
   toplam kafein, alkol, aç karnına alma). Hiçbir ilaç için doz ya da miktar yazma.
"""


def coming(tb, today: str) -> list[str]:
    """Önümüzdeki üç günün antrenmanları: öneri bunların saatine bağlanabilsin."""
    last = (date.fromisoformat(today) + timedelta(days=2)).isoformat()
    return [f"{nice_time(e['start'])} {name_of(e)}" for e in CalendarAgent(tb, "sohbet", today).training_events(today, last)
            if e["start"][:16] > f"{clock.now():%Y-%m-%dT%H:%M}"]


def user_data(tb, today: str) -> dict:
    """Modele verilen kullanıcı bilgisi: profil, günlük hedef, son 7 gün ve sohbette söyledikleri."""
    profile = tb.call("health", "get_profile")
    target = nutrition.targets(profile)
    return {"profil": {k: profile[k] for k in ("age", "weight_kg", "height_cm", "goal", "training_days")},
            "günlük_hedef": {"kcal": target["kcal"], "protein_g": target["protein_g"]},
            "son_7_gün": tb.call("health", "weekly_summary", end_date=today),
            "şu_an": f"{nice_date(today)} {clock.now():%H:%M}", "yaklaşan_antrenmanlar": coming(tb, today),
            "bana_söylediklerin": [m["text"] for m in memory.recall("bilgi")]}


def check(reply: str, facts: dict, medicine: bool) -> str:
    """Modelin cevabından kaynağı olmayan sayıları ve istenmeyen cümleleri çıkarır."""
    reply = FOREIGN.split(reply)[0]          # model bazen Çinceye kayıyor; o noktadan sonrası atılır
    sentences = SENTENCE.findall(first_sentences(clean_citations(reply), 5))
    if medicine:
        sentences = [s for s in sentences
                     if not DODGE.search(s) and not (DOSE.search(s) and "kafein" not in s.lower())]
    return " ".join(s.strip() for s in sentences
                    if grounded(s, facts) or not (medicine or re.search(r"\[\d\]", s) or invented(s, facts))).strip()


def answer(question: str, agent: str, today: str, tb, llm, history=()) -> dict:
    """agent: konunun uzmanı ("Beslenme ajanı" gibi); history: sohbetin son mesajları ("peki akşam olsa?" gibi devam
    soruları anlaşılsın diye). Dönen: {'reply', 'sources', 'trace'}."""
    move = insight.exercise_in(rule_parser.fold(question)) if TECHNIQUE.search(rule_parser.fold(question)) else None
    how_to = HOW.get(move, "")                                  # hareketin tarifi rehberlerde değil, hareket tablosunda
    if how_to and llm.is_fake:
        return {"reply": how_to, "sources": [], "trace": [f"{agent}: hareketin tarifini tablodan okudu."]}
    hits = [] if how_to else get_kb().search(question, k=3)                                     # 1. bul
    if not hits and llm.is_fake:
        return {"reply": "Bu konuda elimdeki rehberlerde bir şey bulamadım.", "sources": [],
                "trace": [f"{agent}: bilgi tabanında ilgili parça bulamadı."]}
    quote = QUOTE + first_sentences(hits[0]["text"], 3) + " [1]" if hits else ""
    medicine = bool(MEDICINE.search(rule_parser.lower(question)))
    reply, note = quote, ""
    if not llm.is_fake:
        data, passages, raw = user_data(tb, today), format_context(hits), ""
        extra = MEDICINE_RULE if medicine else TECHNIQUE_RULE.format(name=move, how=how_to) if how_to else ""
        prompt = PROMPT.format(agent=agent, extra=extra, passages=passages or "(yok)",
                               data=json.dumps(data, ensure_ascii=False))
        try:
            raw = llm.chat([{"role": "system", "content": prompt}, *history, {"role": "user", "content": question}],
                           profile="soru")                                                      # 2. yaz
        except Exception as e:  # noqa: BLE001 - modele ulaşılamadı
            note = f"model hatası: {e}"
        reply = check(raw, {"parçalar": passages, "veri": data, "soru": question}, medicine)    # 3. denetle
        if not reply and note and (not hits or keyword_overlap(question, hits[0]) < 0.3):
            reply, hits = OFFLINE_REPLY, []
        elif not reply:
            reply = quote or "Bu soruya şu an net bir cevap çıkaramadım; biraz farklı yazar mısın?"
            note = f"modelin cevabı sayı kontrolünden geçemedi: {raw[:300]}" if quote and raw else note
    if medicine and reply != OFFLINE_REPLY:
        reply += " " + PHARMACIST
    reply, cited = with_sources(reply, hits)
    if hits and not cited:
        reply += "\n\n(Bu genel bilgidir, belirli bir rehbere dayanmıyor.)"
    how = (" ve cevabı onlara dayandırdı" if cited
           else " ama cevapta kullanmadı; cevap genel bilgiye dayanıyor" if hits else "")
    return {"reply": reply, "sources": references(hits) if cited else [],
            "trace": [f"{agent}: bilgi tabanından {len(hits)} parça buldu (RAG){how}."
                      + (f" ({note})" if note else "")]}
