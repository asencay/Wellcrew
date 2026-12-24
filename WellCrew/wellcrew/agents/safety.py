"""Güvenlik denetçisi ajanı.

İki görevi var:
1. Mesaj taraması: kullanıcı acil durum işareti yazdıysa (göğüs ağrısı, bayılma ...) başka hiçbir
   ajan çalışmaz; antrenmanı bırakmasını ve gerekirse 112'yi aramasını söyler, o günkü
   antrenmanları iptal eder. Önce kurallara (regex) bakar; kesin değilse dil modeline sorar.
2. Plan denetimi (yansıtma / reflection): pazar planını kontrol eder. Kalori 1200'ün altında mı,
   haftada 1 kg'dan hızlı kilo verdiriyor mu, DSÖ'nün haftalık 150 dakika aerobik ve 2 gün kas
   güçlendirme önerisi karşılanıyor mu? Sorun varsa planı düzeltmesi için geri gönderir.

WellCrew teşhis koymaz, hastalık tahmini yapmaz, hiçbir veriyi dışarı göndermez.
"""
import re

from .. import catalog, config
from ..rule_parser import fold, lower
from ..schemas import SafetyReview

# Her listenin son deseni İngilizcedir: mesaj Türkçeye çevrilemezse (model kapalıysa) acil durum yine tanınsın.
RED_FLAGS = {
    "göğüs ağrısı ya da baskısı": [
        r"göğs\w*\s*(\w+\s+){0,2}(ağr|sıkış|baskı|yan|daral)", r"göğüs ağrı",
        r"kalbim\w*\s*(\w+\s+){0,2}(ağrı|sıkış|acı)",
        r"chest (pain|pressure|tight|hurts)|(pain|pressure|tightness) in my chest"],
    "kola, sırta ya da çeneye yayılan ağrı": [
        r"(sol )?kol\w*\s*(\w+\s+){0,2}(uyuş|ağr).*(göğs|nefes|terl)", r"çene\w*\s*(\w+\s+){0,2}ağr",
        r"ağrı\w* (sol )?kol\w*\w* yayıl",
        r"pain (\w+ ){0,4}(left arm|jaw)|left arm (\w+ ){0,2}(hurts|numb)"],
    "nefes darlığı": [
        r"nefes\s*(alamıyorum|alamadım|darlığı|darlık|daral)", r"nefesim\s*(\w+\s+){0,2}(daral|kesil|yetmiyor)",
        r"boğuluyor",
        r"can.?(t|not) breathe|(trouble|difficulty) breathing|short(ness)? of breath"],
    "bayılma ya da bayılacak gibi olma": [
        r"bayıl", r"(gözüm|gözlerim) karar", r"bilincimi", r"kendimden geçt",
        r"faint(ed|ing)|(pass|passed|black|blacked) out|lost consciousness"],
    "çarpıntı ya da düzensiz kalp atışı": [
        r"çarpıntı", r"kalbim\w*\s*(\w+\s+){0,2}(çok )?(hızlı|düzensiz|tekl|deli gibi)",
        r"kalp atış\w*\s*(\w+\s+){0,2}(düzensiz|çok hızlı)",
        r"palpitation|heart (\w+ ){0,3}(racing|irregular)"],
    "inme (felç) belirtisi": [
        r"konuşma\w*\s*(\w+\s+){0,2}bozul", r"yüzüm\w*\s*(\w+\s+){0,2}(kay|uyuş|düş)",
        r"ani (ve )?(çok )?şiddetli baş ağrı", r"bir tarafım\w* (uyuş|tutmuyor)",
        r"görme\w*\s*(\w+\s+){0,2}(kayb|gitti)",
        r"slurred speech|can.?(t|not) speak|face (\w+ ){0,2}(droop|numb)|sudden (\w+ ){0,2}headache"],
    "ciddi sakatlık": [
        r"kırıl", r"çıt diye", r"(basamıyorum|yürüyemiyorum|üzerine basamı)", r"çıktı(\s|$).*omz|omzum çıktı",
        r"broke my (leg|arm|ankle|wrist|foot|rib)|can.?(t|not) (walk|put weight)|heard a (pop|crack)"],
}
# Kurallar Türkçe karaktersiz yazılan mesajlarda da çalışsın diye desenler ve metin sadeleştirilir (fold).
RED_FLAGS = {reason: [re.compile(fold(p)) for p in patterns] for reason, patterns in RED_FLAGS.items()}
NEGATION = re.compile(fold(r"^\w*\s*(yok|değil|olmadı)\b"))     # "göğüs ağrım yok"
SOFT = re.compile(fold(r"baş(ım)?\s*dön|bulantı|midem bulan|uyuş|karıncalan|nefes|kalp|kalbim|göğs|göğüs|bayıl|"
                       r"sersem|soğuk ter|terliyorum|kol\w* ağr|çene|sakatl|burkul|şişti|şişlik|şişm"))
STOP_TEMPLATE = ("Yazdığın şey ({reason}) ciddi bir uyarı işareti olabilir. Lütfen antrenmanı hemen bırak ve dinlen. "
                 "Belirti geçmiyorsa, artıyorsa ya da ağırsa hemen 112'yi ara. "
                 "WellCrew tanı koymaz.")
CANCELLED = " Bugünkü antrenmanlarını iptal ettim; iyi olduğunda 'Koçun yaptıkları' listesinden geri alabilirsin."


def rule_red_flag(text: str):
    """Kural listesiyle tarar. Bulursa sebebi (Türkçe), bulamazsa None döndürür."""
    t = fold(text)
    for reason, patterns in RED_FLAGS.items():
        for p in patterns:
            m = p.search(t)
            if m and not NEGATION.search(t[m.end():m.end() + 20]):
                return reason
    return None


SCREEN_PROMPT = (
    "You are the safety screener of a fitness coaching app. Decide if the user's Turkish message describes "
    "an EMERGENCY warning sign: chest pain or pressure, pain spreading to the arm, back, neck or jaw, unusual "
    "shortness of breath, fainting or nearly fainting, palpitations or irregular heartbeat, stroke signs "
    "(face drooping, arm weakness, speech problems, sudden severe headache), or a serious injury (suspected "
    "fracture, cannot bear weight). Normal muscle soreness, tiredness, stress or mild aches are NOT red flags. "
    "An injury without such a sign ('dizimi sakatladım', 'bileğimi burktum') is NOT a red flag: another agent "
    "adapts the workouts. "
    "Answer red_flag true or false, and reason as a short Turkish phrase.")


def screen(text: str, llm) -> dict:
    """Mesajı tarar: {'red_flag', 'reason', 'method'}."""
    reason = rule_red_flag(text)
    if reason:
        return {"red_flag": True, "reason": reason, "method": "kural"}
    if SOFT.search(fold(text)) and not llm.is_fake:
        try:
            r = llm.structured([{"role": "system", "content": SCREEN_PROMPT},
                                {"role": "user", "content": text}], SafetyReview)
            if r.red_flag:
                return {"red_flag": True, "reason": r.reason or "ciddi bir belirti", "method": "model"}
        except Exception:
            pass
    return {"red_flag": False, "reason": None, "method": "kural"}


def stop_message(reason: str, cancelled: bool) -> str:
    return STOP_TEMPLATE.format(reason=reason) + (CANCELLED if cancelled else "")


# --- cevap denetimi ------------------------------------------------------------------------

DIAGNOSIS = re.compile(r"\bteşhis|\btanı(sı|n|nız)?\b|hastalığın var|\bhastasın|kalp krizi geçiriyorsun|"
                       r"hastalık riskin\b|hastalığa yakalan")
DOCTOR = re.compile(r"doktor|hekim")
ONE_SENTENCE = re.compile(r"(?:[^.!?\n]|\.(?=\d))+[.!?]*")
SAFE_REPLY = ("Bu konuda tanı ya da hastalık yorumu yapamam; WellCrew sadece antrenman, beslenme ve "
              "toparlanma planına yardım eder. Ciddi bir belirtin varsa 112'yi ara.")


def review_reply(text: str) -> str:
    """Cevabı gönderilmeden önce denetler: teşhis ya da hastalık tahmini yapan ve doktora yönlendiren cümleleri çıkarır
    (proje kapsamı dışında). Geriye bir şey kalmazsa yerine güvenli bir cevap yazar."""
    def keep(m):
        sentence = lower(m[0])
        return "" if DIAGNOSIS.search(sentence) or DOCTOR.search(sentence) else m[0]
    body, mark, source = text.partition("\n\nKaynak:")        # kaynak adı cümle değildir: "Amerikan Spor Hekimliği Koleji"
    cleaned = ONE_SENTENCE.sub(keep, body).strip()
    return cleaned + mark + source if cleaned else SAFE_REPLY


# --- plan denetimi (yansıtma) -------------------------------------------------------------

def review_week_plan(training: dict, nutrition: dict, profile: dict) -> list[dict]:
    """Planı kontrol eder. severity 'block' olan sorunlar düzeltilmeden plan takvime yazılmaz."""
    issues = []
    t = nutrition["targets"]
    if t["kcal"] < config.MIN_KCAL:
        issues.append({"code": "kcal_floor", "severity": "block", "agent": "nutrition",
                       "message": f"Günlük {t['kcal']} kcal çok düşük; en az {config.MIN_KCAL} kcal olmalı.",
                       "fix": {"min_kcal": config.MIN_KCAL}})
    loss = t.get("weekly_change_kg") or 0
    if loss < -config.MAX_LOSS_KG_PER_WEEK:
        issues.append({"code": "loss_rate", "severity": "block", "agent": "nutrition",
                       "message": f"Plan haftada {abs(loss):.1f} kg kilo verdiriyor; en fazla "
                                  f"{config.MAX_LOSS_KG_PER_WEEK:g} kg olmalı.",
                       "fix": {"max_deficit": round(config.MAX_LOSS_KG_PER_WEEK * 7700 / 7)}})
    kg = profile.get("weight_kg") or 70
    if not 1.4 <= t["protein_g"] / kg <= 2.0:
        issues.append({"code": "protein_range", "severity": "block", "agent": "nutrition",
                       "message": f"Protein hedefi {t['protein_g'] / kg:.1f} g/kg; 1,4-2,0 g/kg aralığında olmalı.",
                       "fix": {"protein_per_kg": 1.6}})
    aerobic = sum(s["minutes"] for s in training["sessions"] if s["kind"] == "cardio")
    strength_days = len([s for s in training["sessions"] if s["kind"] == "training"])   # her biri ayrı günde
    if aerobic < 150 and profile.get("level") == "yeni":
        issues.append({"code": "beginner_aerobic", "severity": "info", "agent": "training",
                       "message": f"Yeni başladığın için kardiyo bu hafta {aerobic} dakika; her hafta biraz artacak, "
                                  "hedef DSÖ'nün önerdiği 150 dakika."})
    elif aerobic < 150:
        issues.append({"code": "who_aerobic", "severity": "block", "agent": "training",
                       "message": f"Haftalık aerobik süre {aerobic} dakika; DSÖ en az 150 dakika öneriyor.",
                       "fix": {"cardio_minutes": 150}})
    risky = catalog.risky(profile.get("limitations"))
    loaded = {e["name"] for s in training["sessions"] for e in s["exercises"] if e["name"] in risky}
    if loaded:
        issues.append({"code": "limitation", "severity": "block", "agent": "training",
                       "message": f"Zorlanan bölgene yük bindiren hareket var: {', '.join(sorted(loaded))}.", "fix": {}})
    if strength_days < 2:
        issues.append({"code": "who_strength", "severity": "warn", "agent": "training",
                       "message": "DSÖ haftada en az 2 gün kas güçlendirme öneriyor; profilinde daha az gün seçili."})
    return issues


def who_check(summary: dict) -> dict:
    """Geçen haftanın kayıtlarını DSÖ önerisiyle karşılaştırır."""
    return {"aerobic_minutes": summary.get("cardio_minutes", 0), "aerobic_ok": summary.get("cardio_minutes", 0) >= 150,
            "strength_days": summary.get("strength_days", 0), "strength_ok": summary.get("strength_days", 0) >= 2}
