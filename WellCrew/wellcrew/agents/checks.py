"""Metin kontrolleri: dil modelinin yazdığı cümleler kullanıcıya gitmeden önce buradan geçer.

Dil modeli bazen uydurur (hallucination). Bu yüzden:
  grounded()        cümledeki her sayı, modele verilen bilgilerde de geçiyor mu?
  direction_slip()  model bir ölçümün yönünü ters mi söyledi (HRV düşükken "yüksek" gibi)?
  say()             modele kısa bir metin yazdırır; kontrolden geçmezse kodun hazır cümlesini kullanır
  retell()          kodun hesapladığı cevabı modele, soruya uygun ve doğal cümlelerle söyletir
"""
import json
import re

from .. import rule_parser
from ..rule_parser import lower
from . import safety

PERSONA = ("Sen WellCrew'un Baş Koçusun: kullanıcının antrenman, beslenme ve toparlanmasını planlayan bir "
           "ekibin yöneticisisin. Doğal, akıcı Türkçe yaz; kullanıcıya 'sen' diye hitap et, kısa ve samimi ol. "
           "Sadece sana verilen bilgileri kullan; sayı, olay ya da plan uydurma. Başlık ya da madde işareti kullanma. "
           "Tanı koyma, hastalık yorumu yapma, doktordan bahsetme. Acil bir belirti varsa 112'yi aramasını söyle.")

NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
THOUSAND = re.compile(r"(?<=\b\d)\.(?=\d{3}\b)|(?<=\b\d\d)\.(?=\d{3}\b)")     # 2.970 ile 2970 aynı sayıdır
ID = re.compile(r"\b(?=\w*\d)(?=\w*[a-v])\w{8,}\b")          # etkinlik numarası (a59b23c1...): içindeki rakamlar bilgi değildir


def grounded(text: str, facts: dict) -> bool:
    """Uydurma kontrolü: metindeki her sayı modele verilen bilgilerde de geçmeli."""
    source = THOUSAND.sub("", ID.sub("", json.dumps(facts, ensure_ascii=False, default=str)))
    known = {n.replace(",", ".") for n in NUMBER.findall(source)}
    return all(n.replace(",", ".") in known for n in NUMBER.findall(THOUSAND.sub("", text)))


# Sohbette kullanıcının kendi ölçümünden, hedefinden ya da takviminden söz eden cümleler
PERSONAL = re.compile(r"\d:\d\d|\bhrv|\bskor|\bnabz|\bkilon\b|\bhedefin|\bortalaman|\bplanın|\bantrenmanın|"
                      r"(?<!\w)(uyu|yürü|at|yak|ye|iç|yap|kaydet|harca)(muş|miş|mış|müş)?(dun|dün|din|dın|tın|tin|sun|sün|sin|sın)\b")


def invented(sentence: str, facts: dict) -> bool:
    """Cümle, kullanıcı hakkında bilgilerde olmayan bir sayı mı söylüyor?"""
    return bool(PERSONAL.search(rule_parser.lower(sentence))) and not grounded(sentence, facts)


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


# "5.8 saat" gibi ondalıklarda bölmez; cümle sonundaki [1] gibi kaynak işaretini cümleyle birlikte tutar
SENTENCE = re.compile(r"(?:[^.!?]|\.(?=\d))+[.!?]+(?:\s*\[\d\])*")
FOREIGN = re.compile(r"[\u3000-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff]")    # Çince, Korece, Kiril, Arap harfleri


def first_sentences(text: str, n: int) -> str:
    """İlk n cümleyi bırakır; yarım kalan son cümleyi atar."""
    return " ".join(x.strip() for x in SENTENCE.findall(text.replace("\n", " "))[:n])


def with_sources(text: str, hits: list[dict]) -> tuple[str, bool]:
    """Modelin cümle sonuna yazdığı [1] gibi işaretler hangi kaynağı kullandığını gösterir. İşaretler silinir, cevabın
    altına o kaynakların adı yazılır. Dönen: (metin, kaynak kullanıldı mı)."""
    used = sorted({int(n) for n in re.findall(r"\[(\d)\]", text) if 1 <= int(n) <= len(hits)})
    text = re.sub(r"[,;]\s*(?=[.!?])", "", re.sub(r"\s*\[\d\]", "", text))
    names = dict.fromkeys(hits[i - 1]["name"] for i in used)
    return (f"{text}\n\nKaynak: {'; '.join(names)}", True) if names else (text, False)


def clean_citations(text: str) -> str:
    """Modelin bazen yazdığı bozuk kaynak işaretlerini temizler: '[g2]' ve '[Kullanıcı Verisi]' silinir,
    '[2, Kullanıcı Verisi]' '[2]' olur; [1], [2] gibi olanlar kalır."""
    text = re.sub(r"\[(\d)\s*,[^\]\d]*\]", r"[\1]", text)
    return re.sub(r"\s?\[(?:[^\]\d\s][^\]]{0,5}|[^\]\d]{6,40})\]", "", text)


def say(llm, instruction: str, facts: dict, fallback: str, num_predict=300, max_sentences=None,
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


RETELL = ("Sen WellCrew'un koçusun ve kullanıcıyla sohbet ediyorsun. Aşağıda kullanıcının mesajı ve programın hesapladığı "
          "bilgi var. Mesaja bu bilgiyle, bilgili ve sıcak bir arkadaş gibi, doğal Türkçeyle karşılık ver. İlk cümle "
          "mesajın kendisine cevap versin. Mesajla ilgisi olmayan bilgiyi atla. Sayıları ve yemek adlarını aynen yaz; yeni "
          "sayı, yemek ya da iş ekleme. En fazla 5 cümle yaz; birden çok seçenek varsa her birini '- ' ile ayrı satıra "
          "yaz. Başlık, kalın yazı ve 'canım' gibi sözler kullanma. Tanı koyma, doktordan bahsetme.\n\nMESAJ: {question}\n\nBİLGİ:\n{draft}")


DID = re.compile(r"\b(taşı|kaydır|al|ertele|iptal et|ekle|koy|hafiflet|değiştir|kaydet|sil|çıkar)(d|t)[ıiuü]m\b")


def retell(llm, question: str, draft: str) -> str:
    """draft: kodun yazdığı doğru ama hep aynı kalıptaki cevap. Model onu soruya göre yeniden söyler; bilgide olmayan bir
    sayı ya da yapılmamış bir iş yazarsa kodun cevabı kalır."""
    if llm.is_fake:
        return draft
    for _ in range(2):                                        # kontrolden geçmeyen metin bir kez daha istenir
        try:
            text = llm.chat([{"role": "user", "content": RETELL.format(question=question, draft=draft)}], profile="yorum")
        except Exception:  # noqa: BLE001 - modele ulaşılamadı
            break
        text = text.replace("**", "").strip()
        new_claim = {m[0] for m in DID.finditer(lower(text))} - {m[0] for m in DID.finditer(lower(draft))}
        if text and grounded(text, {"bilgi": draft, "mesaj": question}) and not new_claim and not FOREIGN.search(text):
            return text
    return draft


def capitalize(text: str) -> str:
    """Türkçeye uygun ilk harf büyütme (i -> İ)."""
    return ("İ" if text[:1] == "i" else text[:1].upper()) + text[1:]
