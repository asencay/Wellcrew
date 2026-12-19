"""Kayıt ajanının doğruluğu: Türkçe test cümlelerinde alan doğruluğu (field accuracy).

Her cümle için tür, gün, öğün, hareket/yiyecek adı ve sayılar (kilo, set, tekrar, süre, mesafe,
miktar) beklenen değerle karşılaştırılır. Modeller ve kural tabanlı temel model (baseline,
LLM'siz) aynı test setinde ölçülür. Colab defterindeki (Sprint 1) ölçümün aynısıdır.

Test seti: proje klasöründe test_seti.xlsx (sayfa adı 'test') ya da test_seti.csv; yoksa
12 örnek cümle. Sütunlar için test_seti_sablon.xlsx'e bak.
Çalıştırma: python -m wellcrew.evaluation.logging_eval --models qwen2.5:7b gemma3:4b
"""
import argparse
import time
import unicodedata
from difflib import SequenceMatcher

from .. import config

COLUMNS = ["id", "sentence", "type", "day_offset", "meal", "name", "weight_kg", "sets", "reps",
           "duration_min", "distance_km", "amount", "unit"]
NUMBERS = ["weight_kg", "sets", "reps", "duration_min", "distance_km", "amount"]
SAMPLE_TEST = [
    (1, "Bugün bench press 60 kg 3x8 yaptım", "workout", 0, None, "bench press", 60, 3, 8, None, None, None, None),
    (2, "Dün 5 km koştum, 28 dakika sürdü", "workout", -1, None, "koşu", None, None, None, 28, 5, None, None),
    (3, "Squat 80 kilo 5 set 5 tekrar", "workout", 0, None, "squat", 80, 5, 5, None, None, None, None),
    (4, "Akşam yarım saat yürüyüş yaptım", "workout", 0, None, "yürüyüş", None, None, None, 30, None, None, None),
    (5, "20 şınav 3 set", "workout", 0, None, "şınav", None, 3, 20, None, None, None, None),
    (6, "Bugün sırt günüydü: lat pulldown 50 kg 4x10, barbell row 40 kg 3x12", "workout", 0, None,
     "lat pulldown", 50, 4, 10, None, None, None, None),
    (6, "Bugün sırt günüydü: lat pulldown 50 kg 4x10, barbell row 40 kg 3x12", "workout", 0, None,
     "barbell row", 40, 3, 12, None, None, None, None),
    (7, "Öğlen tavuk döner ve ayran", "meal", 0, "lunch", "tavuk döner", None, None, None, None, None, None, None),
    (7, "Öğlen tavuk döner ve ayran", "meal", 0, "lunch", "ayran", None, None, None, None, None, None, None),
    (8, "Akşam yemeğinde 200 gram ızgara köfte ve bir kase pilav yedim", "meal", 0, "dinner",
     "ızgara köfte", None, None, None, None, None, 200, "g"),
    (8, "Akşam yemeğinde 200 gram ızgara köfte ve bir kase pilav yedim", "meal", 0, "dinner",
     "pilav", None, None, None, None, None, 1, "kase"),
    (9, "Kahvaltıda 3 yumurta ve 2 dilim tam buğday ekmeği", "meal", 0, "breakfast",
     "yumurta", None, None, None, None, None, 3, "adet"),
    (9, "Kahvaltıda 3 yumurta ve 2 dilim tam buğday ekmeği", "meal", 0, "breakfast",
     "tam buğday ekmeği", None, None, None, None, None, 2, "dilim"),
    (10, "Dün ara öğünde bir muz yedim", "meal", -1, "snack", "muz", None, None, None, None, None, 1, "adet"),
    (11, "Bugün çok yorgun hissediyorum", "other", 0, None, None, None, None, None, None, None, None, None),
    (12, "Bacaklarım hâlâ ağrıyor", "other", 0, None, None, None, None, None, None, None, None, None),
]
FIELDS = {"workout": ["weight_kg", "sets", "reps", "duration_min", "distance_km"], "meal": ["amount"], "other": []}


def _text(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    v = str(v).strip()
    return v or None


def _label(v):
    v = _text(v)
    return v.lower() if v else None


def _number(v):
    v = _text(v)
    try:
        return float(v.replace(",", ".")) if v else None
    except ValueError:
        return None


def load_test_set():
    import pandas as pd
    xlsx, csv_path = config.ROOT / "test_seti.xlsx", config.ROOT / "test_seti.csv"
    if xlsx.exists():
        df, source = pd.read_excel(xlsx, sheet_name="test", dtype=str), "test_seti.xlsx"
    elif csv_path.exists():
        df, source = pd.read_csv(csv_path, dtype=str, sep=None, engine="python", encoding="utf-8-sig"), "test_seti.csv"
    else:
        df, source = pd.DataFrame(SAMPLE_TEST, columns=COLUMNS), "12 örnek cümle"
    df.columns = [str(c).strip().lower() for c in df.columns]
    cases = {}
    for r in df.to_dict("records"):
        key = _text(r.get("id")) or _text(r.get("sentence"))
        if key is None:
            continue
        c = cases.setdefault(key, {"sentence": None, "type": None, "day_offset": 0, "meal": None, "items": []})
        c["sentence"] = c["sentence"] or _text(r.get("sentence"))
        c["type"] = c["type"] or _label(r.get("type"))
        c["meal"] = c["meal"] or _label(r.get("meal"))
        if _number(r.get("day_offset")) is not None:
            c["day_offset"] = int(_number(r.get("day_offset")))
        if _text(r.get("name")):
            c["items"].append({"name": _text(r.get("name")), **{f: _number(r.get(f)) for f in NUMBERS}})
    cases = [c for c in cases.values() if c["sentence"] and c["type"] in ("workout", "meal", "other")]
    return cases, source


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("ı", "i"))
    return " ".join("".join(ch for ch in s if not unicodedata.combining(ch)).split())


def same_name(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    return a == b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.8


def _show(v):
    return "boş" if v is None else f"{v:g}" if isinstance(v, float) else str(v)


def score_case(case, pred):
    """(doğru alan sayısı, toplam alan sayısı, hatalar)"""
    fields = FIELDS[case["type"]]
    if pred is None:
        total = 2 + (case["type"] == "meal" and case["meal"] is not None) + sum(
            1 + sum(item[f] is not None for f in fields) for item in case["items"])
        return 0, total, ["model geçerli bir cevap üretemedi"]
    ok = total = 0
    errors = []

    def check(correct, error):
        nonlocal ok, total
        total += 1
        if correct:
            ok += 1
        else:
            errors.append(error)

    check(pred.type == case["type"], f"tür: beklenen {case['type']}, gelen {pred.type}")
    check(pred.day_offset == case["day_offset"], f"gün: beklenen {case['day_offset']}, gelen {pred.day_offset}")
    if case["type"] == "meal" and case["meal"]:
        check(pred.meal == case["meal"], f"öğün: beklenen {case['meal']}, gelen {_show(pred.meal)}")
    predicted = [x.model_dump() for x in pred.exercises] + [f.model_dump() for f in pred.foods]
    used = set()
    for item in case["items"]:
        match = next((i for i, p in enumerate(predicted) if i not in used and same_name(item["name"], p["name"])), None)
        if match is None:
            check(False, f"{item['name']}: bulunamadı")
            for f in fields:
                if item[f] is not None:
                    check(False, f"{item['name']} {f}: bulunamadı")
            continue
        used.add(match)
        check(True, "")
        for f in fields:
            expected, got = item[f], predicted[match].get(f)
            if expected is None and got is None:
                continue
            check(expected is not None and got is not None and abs(expected - got) < 0.01,
                  f"{item['name']} {f}: beklenen {_show(expected)}, gelen {_show(got)}")
    for i, p in enumerate(predicted):
        if i not in used:
            check(False, f"fazladan kalem: {p['name']}")
    return ok, total, errors


def evaluate(llm, cases, few_shot=True, name=None):
    from ..agents.log_agent import parse
    try:
        parse("merhaba", llm, few_shot)            # ısınma: ilk çağrıda model belleğe yükleniyor
    except Exception:
        pass
    ok = total = exact = failed = 0
    seconds, errors = [], []
    for c in cases:
        start = time.time()
        try:
            pred = parse(c["sentence"], llm, few_shot)
        except Exception:
            pred, failed = None, failed + 1
        seconds.append(time.time() - start)
        o, t, errs = score_case(c, pred)
        ok, total, exact = ok + o, total + t, exact + (o == t)
        errors += [f"\"{c['sentence']}\" -> {e}" for e in errs]
    prompt = "-" if llm.is_fake else "few-shot" if few_shot else "zero-shot"
    row = {"model": name or getattr(llm, "model", "?"), "prompt": prompt,
           "field_accuracy_pct": round(100 * ok / total, 1), "fully_correct_pct": round(100 * exact / len(cases), 1),
           "avg_seconds": round(sum(seconds) / len(seconds), 2), "invalid_answers": failed, "sentences": len(cases)}
    return row, errors


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", nargs="*", default=[config.MODEL])
    ap.add_argument("--zero-shot", action="store_true", help="en iyi modeli örneksiz (zero-shot) de dene")
    args = ap.parse_args()
    import pandas as pd

    from ..llm import LLM, FakeLLM
    cases, source = load_test_set()
    print(f"Test seti: {source}, {len(cases)} cümle")
    rows, all_errors = [], {}
    row, errs = evaluate(FakeLLM(), cases, name="kural tabanlı (LLM'siz)")
    rows.append(row)
    all_errors[row["model"]] = errs
    for m in args.models:
        try:
            llm = LLM(model=m)
            if not llm.status().get("model"):
                print(f"{m} indirilmemiş, atlanıyor (ollama pull {m})")
                continue
        except Exception as e:
            print(f"Ollama'ya bağlanılamadı: {e}")
            break
        row, errs = evaluate(llm, cases, name=m)
        rows.append(row)
        all_errors[m] = errs
        print(row)
    llm_rows = [r for r in rows if r["model"] in args.models]
    if args.zero_shot and llm_rows:
        best = max(llm_rows, key=lambda r: r["field_accuracy_pct"])["model"]
        row, errs = evaluate(LLM(model=best), cases, few_shot=False, name=best)
        rows.append(row)
        all_errors[best + " (zero-shot)"] = errs
    df = pd.DataFrame(rows).sort_values("field_accuracy_pct", ascending=False)
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(config.RESULTS_DIR / "logging_eval.csv", index=False)
    with open(config.RESULTS_DIR / "logging_errors.txt", "w", encoding="utf-8") as f:
        f.write(f"Test seti: {source}\n")
        for model, errs in all_errors.items():
            f.write(f"\n== {model} ({len(errs)} hata) ==\n" + "\n".join(errs) + "\n")
    _plot(df)
    print(df.to_string(index=False))


def _plot(df):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    r = df.sort_values("field_accuracy_pct")
    labels = [f"{m} ({p})" for m, p in zip(r["model"], r["prompt"])]
    fig, ax = plt.subplots(figsize=(7, 0.55 * len(r) + 1.6))
    bars = ax.barh(labels, r["field_accuracy_pct"], color=["#2a78d6" if v == r["field_accuracy_pct"].max()
                                                           else "#c3c2b7" for v in r["field_accuracy_pct"]], height=0.5)
    ax.axvline(90, color="#898781", linewidth=1)
    for bar, v in zip(bars, r["field_accuracy_pct"]):
        ax.text(v + 1, bar.get_y() + bar.get_height() / 2, f"{v:.1f}%", va="center", fontsize=10)
    ax.set_xlim(0, 110)
    ax.set_xlabel("Türkçe kayıt test setinde alan doğruluğu (%)")
    ax.set_title("Kayıt ajanı: modele göre alan doğruluğu", loc="left")
    for side in ["top", "right"]:
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(config.RESULTS_DIR / "logging_eval.png", dpi=150)


if __name__ == "__main__":
    main()
