"""Bilgi sorusu (RAG): cevap, bilgi tabanında bulunan kaynak parçalarına dayanır ve kaynağını gösterir.

1. rag.py soruya en yakın 3 parçayı bulur (DSÖ, ACSM, ISSN ... rehberleri)
2. Dil modeli yalnız bu parçalara bakarak cevap yazar ve cümle sonuna [1] gibi kaynak numarası koyar
3. Kontrol: parçalarda, kullanıcı verisinde ya da soruda olmayan bir sayı geçen cümle atılır
"""
import json
import re

from .. import memory, rule_parser
from ..rag import format_context, get_kb, keyword_overlap, references
from . import nutrition
from .checks import FOREIGN, PERSONA, SENTENCE, cited_sources, clean_citations, first_sentences, grounded

MEDICINE = re.compile(r"ilaç|ilac|\bhap|antibiyotik|ağrı kesici|parol|aspirin|ibuprofen|majezik|arveles|nurofen|"
                      r"vermidon|parasetamol")
MEDICINE_RULE = ("7. Bu bir ilaç sorusu. İlaç bilgisini parçalardan al; parçalarda olmayan bir şeyi "
                 "(ör. bir ilacın içinde ne olduğunu) uydurma. Etken maddeyi ve en önemli dikkat noktasını söyle "
                 "(ör. gün içindeki toplam kafein, alkol, aç karnına alma). Hiçbir ilaç için doz ya da miktar yazma.\n")
# İlaç cevabında doz cümleleri ve kaçamak cümleler atılır; son cümleyi kod ekler
DOSE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mg|gr|g|gram|tablet|hap|kapsül)\b", re.I)
DODGE = re.compile(r"yardımcı olama|bilgim yok|eczacı|doktor|hekim", re.I)
PHARMACIST = "Emin değilsen eczacına sor."
# Model cevap vermezse kullanıcıya teknik ayrıntı (model, sunucu adı) söylenmez
OFFLINE_REPLY = "Bu soruya şu an cevap veremiyorum. Bir iki dakika sonra yeniden sorar mısın?"


def answer(question: str, agent: str, today: str, tb, llm) -> dict:
    """agent: konunun uzmanı ("Beslenme ajanı" gibi). Dönen: {'reply', 'sources', 'trace'}."""
    hits = get_kb().search(question, k=3)
    profile = tb.call("health", "get_profile")
    summary = tb.call("health", "weekly_summary", end_date=today)
    tg = nutrition.targets(profile)
    note, raw = "", ""
    medicine = bool(MEDICINE.search(rule_parser.lower(question)))
    if not hits and llm.is_fake:
        return {"reply": "Bilgi tabanımda bu konuda bir şey bulamadım.", "sources": [],
                "trace": [f"{agent}: bilgi tabanında ilgili parça bulamadı."]}
    if llm.is_fake:
        reply = "Bilgi tabanında bulduğum en ilgili bilgi: " + first_sentences(hits[0]["text"], 3) + " [1]"
    else:
        user_data = {"profil": {k: profile[k] for k in ("age", "weight_kg", "height_cm", "goal", "training_days")},
                     "günlük_hedef": {"kcal": tg["kcal"], "protein_g": tg["protein_g"]}, "son_7_gün": summary,
                     "bana_söylediklerin": [m["text"] for m in memory.recall("bilgi")]}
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
                {"role": "user", "content": question}], profile="soru")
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
        facts = {"parçalar": format_context(hits), "veri": user_data, "soru": question}
        reply = " ".join(x.strip() for x in SENTENCE.findall(reply) if grounded(x, facts)).strip()
        offline = not reply and note.startswith("model hatası")
        if offline and (not hits or keyword_overlap(question, hits[0]) < 0.3):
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
