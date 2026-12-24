"""İngilizce site. Ajanlar hep Türkçe çalışır; dil yalnız burada değişir: sunucudan giden metin İngilizceye,
kullanıcının İngilizce mesajı Türkçeye çevrilir. Dili üst menüdeki düğme seçer ("wc-lang" çerezi).

Bir metin sırayla şunlarla çevrilir:
1. Sözlük (static/en.json; tarayıcıdaki i18n.js de bunu kullanır): sabit yazılar ve kalıplar. Kalıpta # bir sayı,
   {a} yine çevrilen bir parça, {x} çevrilemezse olduğu gibi kalan bir parçadır:
   "{a} antrenmanını {b} saatine taşıdım" -> "I moved {a} to {b}"
2. Kelime kelime: tarih, saat ve birimler ("22 Aralık Salı 18:00" -> "Tuesday 22 December 18:00").
3. Dil modeli: kalan metinler, ör. modelin yazdığı cevaplar. Sayıları değişen çeviri kullanılmaz. Çeviriler
   kullanıcının veritabanında saklanır; aynı metin bir daha sorulmaz.
"""
import json
import re
from calendar import day_name, month_name
from collections import Counter
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from .. import config, db

WORDS: dict[str, str] = json.loads((Path(__file__).parent / "static" / "en.json").read_text(encoding="utf-8"))
LETTER = "A-Za-zÇĞİÖŞÜçğıöşüâîû"
NUMBER = r"%?(?<![A-Za-z\d])\d+(?:[.,:×x/–-]\d+)*(?![A-Za-z\d])"
SEPARATORS = (r"\n", " · ", r"(?<!\(ör)[.!?] ", "; ", ": ", ", ", r" \+ ")
DATE = re.compile(r"(\d+ [A-Z][a-z]+) ([A-Z][a-z]+day)\b")
SOURCE_LINE = re.compile(r"(.+)\n\nKaynak: ([^\n]+)", re.S)
SINGULAR = re.compile(r"(?<![\d.,])1 ((?:[a-z-]+ )?)(day|night|week|workout|change|item|passage|slice|can)s\b")
# Çevrilmeyen alanlar: ekranda yazı olarak görünmeyen kodlar, kullanıcının adı ve düzenleme formuna gelen kendi yazıları
CODES = {"id", "k", "key", "code", "kind", "type", "state", "status", "mode", "do", "hl", "node", "path", "graph", "goal",
         "sex", "level", "equipment", "activity", "limitations", "icon", "color", "href", "user", "email", "recipe",
         "placeholder", "edit"}


class Texts(BaseModel):
    texts: list[str]


def wanted(request) -> bool:
    """Kullanıcı İngilizceyi mi seçti?"""
    return request.cookies.get("wc-lang") == "en"


# --- 1. sözlük ve 2. kelimeler --------------------------------------------------------------------------

def _pattern(key: str) -> re.Pattern:
    slot = {"#": f"({NUMBER})", **{"{%s}" % s: rf"(?P<{s}>(?:(?![.!?] |\n).)+?)" for s in "abcx"}}
    return re.compile("".join(slot.get(p) or re.escape(p) for p in re.split(r"(\{[abcx]\}|#)", key)), re.S)


# özel kalıp genel olandan önce denenir: önce yazıyla başlayanlar, sonra uzun olanlar
PATTERNS = [(_pattern(k), v) for k, v in sorted(WORDS.items(), key=lambda kv: (kv[0][0] == "{", -len(kv[0]))) if "{" in k]


def number(text: str) -> str:
    """'8.671' -> '8,671', '6,6' -> '6.6', '%57' -> '57%'"""
    text = re.sub(r"([.,])(\d+)", lambda m: ("," if m[1] == "." and len(m[2]) == 3 else ".") + m[2], text)
    return text[1:] + "%" if text.startswith("%") else text


def fill(text: str, numbers: list[str]) -> str:
    """# yerlerine sayıları sırayla koyar; İngilizcede sıra değişiyorsa sözlükte #1, #2 yazar."""
    text = re.sub(r"#(\d)", lambda m: number(numbers[int(m[1]) - 1]), text)
    left = iter(numbers)
    text = re.sub("#", lambda m: number(next(left)), text)
    return SINGULAR.sub(r"1 \1\2", text)                                # "1 days" -> "1 day"


def exact(text: str) -> str | None:
    """Sözlükteki karşılığı. İlk harfin büyük ya da küçük olması fark etmez."""
    if text in WORDS:
        return WORDS[text]
    first = {"i": "İ", "ı": "I", "İ": "i", "I": "ı"}.get(text[0], text[0].swapcase())
    found = WORDS.get(first + text[1:])
    if not found or text[0].isupper():
        return found and found[0].upper() + found[1:]
    name = re.match(r"I\b|[A-Z]{2}", found) or found.split()[0] in {*day_name, *month_name}
    return found if name else found[0].lower() + found[1:]


def by_words(text: str) -> str | None:
    parts = re.split(f"([{LETTER}]+(?:/[{LETTER}]+)*)", re.sub(NUMBER, lambda m: number(m[0]), text))
    parts[1::2] = [exact(word) for word in parts[1::2]]
    return None if None in parts else DATE.sub(r"\2 \1", "".join(parts))


@lru_cache(maxsize=20000)
def lookup(text: str) -> str | None:
    """Metnin sözlükle İngilizcesi; bir parçası bile bilinmiyorsa None."""
    core = text.strip()
    if core != text:
        found = lookup(core)
        return found and text.replace(core, found)
    if not re.search(f"[{LETTER}]", core):
        return re.sub(NUMBER, lambda m: number(m[0]), core)
    core = re.sub(r"(?<=\d)'[a-zçğıöşü]+", "", core)                    # "18:00'de" -> "18:00"
    numbers = re.findall(NUMBER, core)
    for end in ("", core[-1] if core[-1] in ".:!" else ""):              # sondaki nokta sözlükte yazmaz
        body = core.removesuffix(end)
        found = body and (exact(body) or exact(re.sub(NUMBER, "#", body)))
        if found:
            return fill(found, numbers) + end
    if re.match(r"\d+ [A-ZŞ]\w+ [A-ZÇ]\w+", core) and (found := by_words(core)):    # "22 Aralık Salı 18:00"
        return found
    if bullet := re.match(r"[^\w\s]+ ", core):                          # "- Uyku", "🌙 Uyku"
        found = lookup(core[bullet.end():])
        return found and bullet[0] + found
    for pattern, english_text in PATTERNS:
        m = pattern.fullmatch(core)
        if m:
            slots = {k: lookup(v) or (v if k == "x" else None) for k, v in m.groupdict().items()}
            if None not in slots.values():
                own = [m[i] for i in range(1, len(m.groups()) + 1) if i not in pattern.groupindex.values()]
                found = re.sub(r"\{([abcx])\}", lambda s: slots[s[1]], fill(english_text, own))
                return re.sub(r"(?<=\w )(Today|Tomorrow|Yesterday)\b", lambda d: d[0].lower(), found)
    for sep in SEPARATORS:
        parts = re.split(f"({sep})", core)
        parts[::2] = [lookup(p) if p else p for p in parts[::2]] if len(parts) > 1 else [None]
        if None not in parts:
            return "".join(parts)
    if core[-1] in ".:!" and len(core) > 1:
        found = lookup(core[:-1])
        return found and found + core[-1]
    return by_words(core)


# --- 3. dil modeli --------------------------------------------------------------------------------------

ENGLISH = ("Translate the Turkish texts of a fitness coaching app into natural, friendly English. "
           "Write 8,671 for 8.671, 6.6 for 6,6, 57% for %57, h for sa, min for dk, bpm for atım/dk. "
           "Clock times stay as they are: 17:00, never 5 pm. "
           "Koç = Coach, hazırlık skoru = readiness score, antrenman = workout.")
AGAIN = " Your last answer changed a number or missed a text. Copy every digit; a number in words stays in words."
SMALL = "zero one two three four five six seven eight nine ten eleven twelve".split()


def ask_model(texts: list[str], llm, task: str) -> list[str] | None:
    """Metinlerin çevirileri; model cevap vermezse None, eksik cevap verirse boş liste."""
    try:
        out = llm.structured([{"role": "system", "content": task + " Return exactly one text per input text, in the same "
                               "order. Keep numbers, line breaks, bullets and exercise names."},
                              {"role": "user", "content": Texts(texts=texts).model_dump_json()}],
                             Texts, profile="ceviri").texts
    except Exception:  # noqa: BLE001 - model cevap vermezse metin çevrilmeden kalır
        return None
    return out if len(out) == len(texts) and all(out) else []


def clock24(text: str) -> str:
    """'5 pm' -> '17:00': sitede saatler hep 24 saatlik yazılır."""
    return re.sub(r"\b(\d{1,2})(?::(\d\d))? ?([ap])(?:m\b|\.m\.)", lambda m:
                  f"{int(m[1]) % 12 + 12 * (m[3] in 'pP'):02d}:{m[2] or '00'}", text, flags=re.I)


def digits(text: str) -> Counter:
    """Metindeki sayılar. Saatler 12 saatlik sayılır: "akşam 6" ile "18:00", "sabah 7" ile "07:00" aynıdır."""
    text = re.sub(r"\b(\d{1,2}):(\d\d)\b", lambda m: f"{int(m[1]) % 12 or 12}:{m[2]}".removesuffix(":00"), text)
    return Counter(int(n) for n in re.findall(r"\d+", text))


def same_numbers(tr: str, en: str) -> bool:
    """Çeviride sayılar değişmemeli. Küçük sayı İngilizcede yazıyla da olabilir: "4 antrenman" -> "four workouts"."""
    missing, extra = digits(tr) - digits(en), digits(en) - digits(tr)
    return not extra and all(n < len(SMALL) and re.search(rf"\b{SMALL[n]}\b", en, re.I) for n in missing)


def from_model(texts: list[str], llm) -> dict[str, str]:
    """Modelin çevirileri. Sayısı değişen çeviri bir kez daha istenir; yine değişirse o metin Türkçe kalır."""
    done: dict[str, str | None] = {}
    for task in (ENGLISH, ENGLISH + AGAIN):
        left = [t for t in texts if not done.get(t)]
        out = ask_model(left, llm, task) if left else None
        if out is None:
            break
        for tr, en in zip(left, map(clock24, out)):
            done[tr] = en if same_numbers(tr, en) else None
    return {tr: en or tr for tr, en in done.items()}


def english(texts: set[str], llm) -> dict[str, str]:
    """{Türkçe metin: İngilizcesi}. Sözlükte olmayan cümleler önce saklanan çevirilerde aranır, sonra modele sorulur.
    Cevabın altındaki kaynak adları modele gitmez: aynı kitabın adı her cevapta aynı yazılsın."""
    if cited := {t: m for t in texts if (m := SOURCE_LINE.fullmatch(t))}:
        done = english({m[1] for m in cited.values()} | (texts - set(cited)), llm)
        names = {t: "; ".join(lookup(n) or n for n in m[2].split("; ")) for t, m in cited.items()}
        return done | {t: f"{done.get(m[1], m[1])}\n\nSource: {names[t]}" for t, m in cited.items()}
    done = {t: found for t in texts if (found := lookup(t)) is not None}
    rest = [t for t in texts if t not in done]
    if not rest or (config.REQUIRE_USER and not config.user_dir()):    # kayıttan önce kimsenin veritabanı yok
        return done
    done |= db.translations(rest)
    rest = [t for t in rest if t not in done and re.search(rf"[{LETTER}]{{2}}\W+[{LETTER}]{{2}}", t)]   # tek kelime sorulmaz
    for i in range(0, 0 if llm.is_fake else len(rest), 12):
        new = from_model(rest[i:i + 12], llm)
        db.save_translations(new)
        done |= new
    return done


def turkish(text: str, llm) -> str:
    """Kullanıcının İngilizce mesajının Türkçesi: hazır soru düğmeleri sözlükten, kalanı modelden. Kendi cümlesi
    saklanır; ekranda hep onun yazdığı görünür."""
    known = next((tr for tr, en in WORDS.items() if en == text and "#" not in tr), None)
    if known or llm.is_fake:
        return known or text
    out = ask_model([text], llm, "Translate the user's message to a fitness coach into short, natural Turkish. If it is "
                                 "already Turkish, return it unchanged. Do not answer it. Keep the question the same: "
                                 "\"do I\" is yapıyorum, \"should I\" is yapmalıyım, \"to 7 pm\" is akşam 7'ye.")
    if not out:
        return text
    db.save_translations({out[0]: text})
    return out[0]


# --- sayfanın ya da cevabın bütün metinleri ---------------------------------------------------------------

def walk(value, change, key: str = ""):
    """JSON verisindeki her yazıyı change ile değiştirir. Kodlar ve adresler olduğu gibi kalır; çizimlerin (SVG)
    yalnız içindeki yazılar değişir."""
    if key in CODES or not value:
        return value
    if isinstance(value, dict):
        return {k: walk(v, change, k) for k, v in value.items()}
    if isinstance(value, list):
        return [walk(v, change, key) for v in value]
    if not isinstance(value, str) or value.startswith("/") or "://" in value:
        return value
    if value.startswith("<"):
        return re.sub(r">([^<>]+)<", lambda m: f">{change(m[1])}<", value)
    return change(value)


def translate(data, llm):
    found: set[str] = set()
    walk(data, lambda t: found.add(t) or t)
    en = english(found, llm)
    return walk(data, lambda t: en.get(t, t))
