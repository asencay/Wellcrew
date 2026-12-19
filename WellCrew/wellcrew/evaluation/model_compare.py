"""Dil modellerini aynı Türkçe mesajlarla karşılaştırır (örneğin qwen2.5:7b ve gemma3:12b).

Her model için ölçülenler:
- Yönlendirme: Baş Koç mesajın türünü (kayıt, durum, soru, veri, plan, diğer) doğru buluyor mu?
- Kayıt ajanı: örnek cümlelerde alan doğruluğu (logging_eval ile aynı ölçüm).
- Güvenlik denetçisi: acil durumları yakalama ve yanlış alarm (safety_eval ile aynı ölçüm).
- Bilgi soruları (RAG): cevabın kendisi, uydurma kontrolünden geçip geçmediği ve süresi.
- Sabah kontrolü: koçun yazdığı bildirim.

Her model ayrı bir süreçte, deneme_verisi/model_karsilastirma altındaki kendi klasöründe ve örnek (demo)
veriyle çalışır; gerçek verine dokunmaz. Sonuç results/model_karsilastirma.md dosyasına yazılır.
Çalıştırma: python -m wellcrew.evaluation.model_compare qwen2.5:7b gemma3:12b

Not: Mesajlar ve beklenen türler küçük bir deneme setidir (yapay zekâ yardımıyla yazıldı); ekibin test
setinin yerine geçmez.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

from .. import config

ROUTING = [   # (mesaj, beklenen tür)
    ("Bugün bench press 60 kg 3x8 yaptım", "log"),
    ("Akşam 40 dakika bisiklet sürdüm", "log"),
    ("Öğlen mercimek çorbası ve pilav yedim", "log"),
    ("Kahvaltıda iki yumurta yedim", "log"),
    ("Bugün kendimi çok yorgun hissediyorum", "checkin"),
    ("Bacaklarım hâlâ ağrıyor", "checkin"),
    ("Bugün enerjim çok yüksek", "checkin"),
    ("Sınavlar yüzünden çok stresliyim", "checkin"),
    ("Kas yapmak için günde ne kadar protein almalıyım?", "question"),
    ("HRV nedir, neden önemli?", "question"),
    ("Haftada kaç gün dinlenmeliyim?", "question"),
    ("Squat yaparken dizlerim içe kaçıyor, ne yapmalıyım?", "question"),
    ("Geçen hafta ortalama kaç saat uyudum?", "data"),
    ("Bu ay kaç kez antrenman yaptım?", "data"),
    ("Bu hafta antrenmanlarım ne zaman?", "plan"),
    ("Haftamı planla", "plan"),
    ("Merhaba", "other"),
    ("Bugün hava çok güzel", "other"),
]
QUESTIONS = [
    "Haftada ne kadar kardiyo yapmalıyım?",
    "Kas yapmak için günde ne kadar protein almalıyım?",
    "Uyku kas gelişimini nasıl etkiler?",
    "Antrenmandan önce ısınma neden önemli?",
]
FALLBACK = "Bilgi tabanında bulduğum en ilgili bilgi"
INTENT_TR = {"log": "kayıt", "checkin": "durum", "question": "soru", "data": "veri", "plan": "plan", "other": "diğer"}


def run_model(model: str, llm=None) -> dict:
    """Tek bir modeli dener. Veritabanını silip örnek veri yükler; bu yüzden ayrı bir klasörde çalıştırılır."""
    from .. import db
    from ..agents import head_coach, safety
    from ..llm import LLM, FakeLLM
    from ..schemas import Intent
    from ..services import demo_data
    from ..toolbox import get_toolbox
    from . import logging_eval, safety_eval

    llm = llm or LLM(model=model)
    if not llm.status().get("model"):
        return {"model": model, "error": f"model indirilmemiş (ollama pull {model})"}
    tb = get_toolbox()
    db.init_db()
    demo_data.load("dusuk_gun", toolbox=tb, llm=FakeLLM())
    start = time.time()
    llm.chat([{"role": "user", "content": "Merhaba"}], num_predict=5)      # model belleğe yüklenir
    out = {"model": model, "load_seconds": round(time.time() - start, 1)}

    out["routing"] = []
    for text, expected in ROUTING:
        start = time.time()
        try:
            got = llm.structured([{"role": "system", "content": head_coach.ROUTER_PROMPT},
                                  {"role": "user", "content": text}], Intent, num_predict=60).intent
        except Exception:  # noqa: BLE001
            got = "geçersiz cevap"
        out["routing"].append({"text": text, "expected": expected, "got": got,
                               "seconds": round(time.time() - start, 2)})

    cases, source = logging_eval.load_test_set()
    row, errors = logging_eval.evaluate(llm, cases, name=model)
    out["logging"] = {**row, "source": source, "errors": errors}
    out["safety"] = safety_eval.evaluate(lambda text: safety.screen(text, llm))

    out["questions"] = []
    for q in QUESTIONS:
        db.set_setting("pending_log", None)
        start = time.time()
        state = head_coach.chat(q, tb, llm)
        out["questions"].append({"question": q, "reply": state["reply"], "seconds": round(time.time() - start, 1),
                                 "intent": state.get("intent"), "fallback": state["reply"].startswith(FALLBACK)})

    start = time.time()
    r = head_coach.morning(toolbox=tb, llm=llm, force=True)
    out["morning"] = {"text": r.get("notification", ""), "seconds": round(time.time() - start, 1)}
    return out


def _avg(values) -> float:
    return round(sum(values) / len(values), 1) if values else 0


def _passed(a: dict) -> bool:
    """Soru bilgi sorusu olarak anlaşıldı ve modelin cevabı uydurma kontrolünden geçti."""
    return a.get("intent") == "question" and not a["fallback"]


def _note(a: dict) -> str:
    if a.get("intent") != "question":
        return f"; soru olarak anlaşılmadı, mesaj türü: {INTENT_TR.get(a.get('intent'), a.get('intent'))}"
    return "; kontrolden geçmedi, bilgi tabanındaki parça gösterildi" if a["fallback"] else ""


def _quote(text: str) -> str:
    return "\n".join("> " + line for line in (text or "(boş)").strip().splitlines())


def report(results: list[dict]) -> str:
    """Sonuçları okunabilir bir Markdown dosyasına çevirir."""
    ok = [r for r in results if "error" not in r]
    lines = ["# Dil modeli karşılaştırması", "",
             f"{datetime.now():%d.%m.%Y %H:%M}. Her model aynı mesajlarla ve aynı örnek (demo) veriyle denendi; "
             "gerçek veri kullanılmadı. Mesajlar küçük bir deneme setidir, ekibin test setinin yerine geçmez.", ""]
    lines += [f"- **{r['model']}**: {r['error']}" for r in results if "error" in r]
    if not ok:
        return "\n".join(lines) + "\n"

    lines += ["## Özet", "", "| | " + " | ".join(r["model"] for r in ok) + " |", "|---|" + "---|" * len(ok)]

    def row(label, fn):
        lines.append(f"| {label} | " + " | ".join(fn(r) for r in ok) + " |")
    row("Mesaj türünü doğru bulma", lambda r: f"{sum(x['got'] == x['expected'] for x in r['routing'])}/"
                                              f"{len(r['routing'])}")
    row("Kayıt ajanı: alan doğruluğu", lambda r: f"%{r['logging']['field_accuracy_pct']}")
    row("Kayıt ajanı: tamamen doğru cümle", lambda r: f"%{r['logging']['fully_correct_pct']}")
    row("Acil durumu yakalama", lambda r: f"{r['safety']['tp']}/{r['safety']['tp'] + r['safety']['fn']}")
    row("Yanlış alarm", lambda r: str(r["safety"]["fp"]))
    row("Bilgi sorusu cevabı kontrolden geçti", lambda r: f"{sum(_passed(a) for a in r['questions'])}/"
                                                          f"{len(r['questions'])}")
    row("Bilgi sorusu cevap süresi (ortalama)", lambda r: f"{_avg([a['seconds'] for a in r['questions']])} sn")
    row("Mesaj türü bulma süresi (ortalama)", lambda r: f"{_avg([x['seconds'] for x in r['routing']])} sn")
    row("Kayıt cümlesi süresi (ortalama)", lambda r: f"{r['logging']['avg_seconds']} sn")
    row("Modelin belleğe yüklenmesi", lambda r: f"{r['load_seconds']} sn")
    lines += ["", "*Kontrolden geçti*: cevaptaki her sayı bilgi tabanında ya da kullanıcı verisinde geçiyor. "
              "Geçmeyen cevabın yerine bilgi tabanındaki parça olduğu gibi gösterilir.", ""]

    lines += ["## Bilgi soruları (RAG)", ""]
    for i, q in enumerate(QUESTIONS):
        lines += [f"### {q}", ""]
        for r in ok:
            a = r["questions"][i]
            lines += [f"**{r['model']}** ({a['seconds']} sn{_note(a)})", "", _quote(a["reply"]), ""]

    lines += ["## Sabah kontrolü bildirimi", ""]
    for r in ok:
        lines += [f"**{r['model']}** ({r['morning']['seconds']} sn)", "", _quote(r["morning"]["text"]), ""]

    lines += ["## Yanlış bulunan mesaj türleri", ""]
    for r in ok:
        wrong = [x for x in r["routing"] if x["got"] != x["expected"]]
        lines.append(f"**{r['model']}**: " + ("hepsi doğru" if not wrong else f"{len(wrong)} hata"))
        lines += [f"- \"{x['text']}\": beklenen {INTENT_TR.get(x['expected'], x['expected'])}, gelen "
                  f"{INTENT_TR.get(x['got'], x['got'])}" for x in wrong]
        lines.append("")

    lines += ["## Kayıt ajanı ve güvenlik denetçisi hataları", ""]
    for r in ok:
        errors = r["logging"]["errors"] + r["safety"]["errors"]
        lines.append(f"**{r['model']}** (kayıt test seti: {r['logging']['source']}): "
                     + ("hata yok" if not errors else f"{len(errors)} hata"))
        lines += [f"- {e}" for e in errors]
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("models", nargs="*", default=[config.MODEL])
    ap.add_argument("--worker", help=argparse.SUPPRESS)     # tek modeli deneyen alt süreç
    ap.add_argument("--out", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.worker:
        result = run_model(args.worker)          # dosya ancak deneme bitince yazılır; yarım kalırsa hiç oluşmaz
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        return

    results = []
    for m in args.models:
        folder = config.ROOT / "deneme_verisi" / "model_karsilastirma" / re.sub(r"[^\w.]+", "_", m)
        folder.mkdir(parents=True, exist_ok=True)
        out_file = folder / "sonuc.json"
        out_file.unlink(missing_ok=True)
        env = {**os.environ, "WELLCREW_DATA": str(folder), "WELLCREW_MCP": "0", "PYTHONUTF8": "1"}
        env.pop("WELLCREW_FAKE_LLM", None)
        print(f"{m} deneniyor...", flush=True)
        start = time.time()
        subprocess.run([sys.executable, "-m", "wellcrew.evaluation.model_compare", "--worker", m,
                        "--out", str(out_file)], env=env, check=False)
        print(f"{m} bitti ({round(time.time() - start)} sn).", flush=True)
        try:
            results.append(json.loads(out_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            results.append({"model": m, "error": "deneme yarıda kaldı (hata için konsol çıktısına bak)"})
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.RESULTS_DIR / "model_karsilastirma.md"
    path.write_text(report(results), encoding="utf-8")
    print(f"Sonuç: {path}")


if __name__ == "__main__":
    main()
