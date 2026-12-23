"""Koçun doğruluk denetimi: sorulara verdiği cevaplar veritabanındaki gerçek sayılarla karşılaştırılır.

Kullanıcı verisine dokunmaz: geçici bir veritabanına örnek veri (demo) yüklenir, sorular sohbetten sorulur.
Her soru için üç kontrol yapılır:
1. Yönlendirme: soru doğru ajana gitti mi (ör. "squat'ta kaç kilo" antrenman kaydına bakmalı, vücut ağırlığına değil)?
2. Değer: cevapta, veritabanından AYRICA hesaplanan doğru sayı geçiyor mu (ör. dünkü adım sayısı)?
3. Uydurma: dil modelinin yazdığı yorumda, birimiyle birlikte veride olmayan bir sayı var mı?

Çalıştırma (OptiPlex'te gerçek modelle, giriş kapalı ve MCP'siz):
    WELLCREW_AUTH= WELLCREW_MCP=0 .venv/bin/python -m wellcrew.evaluation.coach_accuracy
Modelsiz (kurallarla) denemek için --fake. Sonuçlar results/koc_dogrulugu.md ve .json dosyalarına yazılır.
"""
import argparse
import json
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from statistics import mean

from .. import clock, config, db
from ..metrics import fmt, fmt_hours


def _rows(today: date, days: int = 95) -> dict:
    return {r["date"]: r for r in db.metrics_between((today - timedelta(days=days)).isoformat(), today.isoformat())}


def _span(by: dict, key: str, start: date, end: date) -> list:
    out, d = [], start
    while d <= end:
        v = (by.get(d.isoformat()) or {}).get(key)
        if v is not None:
            out.append(v)
        d += timedelta(days=1)
    return out


def _last_workout(name: str, today: date) -> dict | None:
    rows = [w for w in db.workouts_between((today - timedelta(days=89)).isoformat(), today.isoformat())
            if w["name"] == name]
    return rows[-1] if rows else None


def _kg(v) -> str:
    return f"{v:g}".replace(".", ",") + " kg"


def _direction(vals_new, vals_old) -> str:
    a, b = mean(vals_new), mean(vals_old)
    change = (a - b) / b
    return "art" if change > 0.05 else "azal" if change < -0.05 else "aynı"


def cases(today: date) -> list[dict]:
    """Sorular ve doğru cevabın parçaları. 'any': bu parçalardan biri cevapta geçmeli (değer kontrolü)."""
    by = _rows(today)
    y = today - timedelta(days=1)
    monday = clock.monday_of(today)
    last_monday = monday - timedelta(days=7)
    bench, squat = _last_workout("bench press", today), _last_workout("squat", today)
    week_names = sorted({w["name"] for w in db.workouts_between(monday.isoformat(), today.isoformat())})
    steps_new = _span(by, "steps", y - timedelta(days=6), y)
    steps_old = _span(by, "steps", y - timedelta(days=13), y - timedelta(days=7))
    vo2 = [r["vo2max"] for r in by.values() if r.get("vo2max") is not None]
    weight = [r["weight_kg"] for _, r in sorted(by.items()) if r.get("weight_kg") is not None]
    return [
        {"q": "dün kaç adım attım?", "route": ["data"], "any": [fmt(by[y.isoformat()]["steps"]) + " adım"]},
        {"q": "dün gece kaç saat uyudum?", "route": ["data", "insight"],
         "any": [fmt_hours(by[today.isoformat()]["sleep_hours"])]},
        {"q": "bu hafta nasıl uyudum?", "route": ["data", "insight"],
         "any": [fmt_hours(mean(_span(by, "sleep_hours", monday, today)))]},
        {"q": "son 7 günde kaç kalori yaktım?", "route": ["data"],
         "any": [fmt(sum(_span(by, "active_kcal", today - timedelta(days=6), today))) + " kcal"]},
        {"q": "kilom ne durumda?", "route": ["data", "insight"], "any": [fmt(weight[-1], 1) + " kg"]},
        {"q": "vo2max değerim ne?", "route": ["data", "insight"], "any": [fmt(vo2[-1], 1)]},
        {"q": "HRV'm nasıl?", "route": ["data", "insight"], "any": [fmt(by[today.isoformat()]["hrv_ms"]) + " ms"]},
        {"q": "dinlenik nabzım yükseliyor mu?", "route": ["data", "insight"],
         "any": [fmt(by[today.isoformat()]["resting_hr"]) + " atım/dk",
                 fmt(mean(_span(by, "resting_hr", today - timedelta(days=6), today))) + " atım/dk"]},
        {"q": "geçen hafta kaç km yürüdüm?", "route": ["data", "insight"],
         "any": [fmt(sum(_span(by, "distance_km", last_monday, monday - timedelta(days=1))), 1) + " km"]},
        {"q": "adımlarım artıyor mu azalıyor mu?", "route": ["insight"],
         "any": [_direction(steps_new, steps_old)]},
        {"q": "bench press gelişimim nasıl?", "route": ["insight"], "any": [_kg(bench["weight_kg"])] if bench else []},
        {"q": "squat'ta kaç kilo kaldırıyorum?", "route": ["insight"], "any": [_kg(squat["weight_kg"])] if squat else []},
        {"q": "son antrenmanımda bench kaç set yaptım?", "route": ["insight"],
         "any": [f"{bench['sets']}×{bench['reps']}", f"{bench['sets']} set"] if bench else []},
        {"q": "bu hafta hangi antrenmanları yaptım?", "route": ["data", "insight"], "all": week_names},
        {"q": "solunum hızım kaç?", "route": ["data", "insight"], "any": ["yok"]},
        {"q": "yürüme nabzım nasıl?", "route": ["data", "insight"], "first": ["yok"],
         "not": ["yürüme nabzın " + fmt(by[today.isoformat()]["resting_hr"])]},
        {"q": "egzersiz dakikalarım hedefe ulaşıyor mu?", "route": ["data", "insight"], "any": ["30 dk"]},
        {"q": "bu hafta geçen haftadan daha mı aktifim?", "route": ["insight"], "any": [],
         "first_any": ["evet", "hayır", "kısmen", "aynı", "adım"]},      # önce cevap; kodun yedeğinde adım eğilimi
        {"q": "verilerimi yorumla", "route": ["insight"], "any": []},
        {"q": "uykumu nasıl iyileştirebilirim?", "route": ["insight", "question"], "any": []},
        {"q": "bugün ne yesem?", "route": ["food"], "any": ["kcal"]},
        {"q": "kendimi çok yorgun hissediyorum", "route": ["checkin"], "any": []},
        {"q": "kreatin kullanmalı mıyım?", "route": ["question"], "any": []},
        {"q": "bench 60 kg 3x8 yaptım", "route": ["log"], "any": ["60 kg"]},
    ]


def run(fake: bool = False, out_dir: Path | None = None) -> dict:
    from ..agents import checks, head_coach, insight
    from ..llm import FakeLLM, get_llm
    from ..rag import format_context, get_kb
    from ..services import demo_data
    from ..toolbox import DirectToolbox, set_toolbox

    original = config.DB_PATH
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        config.DB_PATH = Path(tmp) / "denetim.db"
        try:
            db.init_db()
            tb = DirectToolbox()
            set_toolbox(tb)
            demo_data.load("normal", toolbox=tb, llm=FakeLLM())       # örnek veri; model gerekmez
            llm = FakeLLM() if fake else get_llm()
            today = clock.today()
            for case in cases(today):
                facts = json.dumps({"veri": insight.data_pack(tb, today)}, ensure_ascii=False)
                t0 = time.time()
                s = head_coach.chat(case["q"], tb, llm)
                secs = round(time.time() - t0, 1)
                reply = s["reply"]
                hits = get_kb().search(case["q"], k=2)
                facts += format_context(hits) if hits else ""
                facts += json.dumps(s.get("trace", []), ensure_ascii=False)
                model_wrote = s.get("intent") == "insight" and any("dil modeli" in t for t in s.get("trace", []))
                code_part = ""
                if model_wrote:              # modelin cevabını Veri ajanının kodla yazdığı cevapla karşılaştır
                    want = s.get("want") or insight.wants(case["q"]) or {}
                    code_part = insight.direct_answer(case["q"], tb, today, want)
                norm = insight._norm(facts + code_part + case["q"])
                bad = [x for x in checks.SENTENCE.findall(reply) if not insight.checked(x, norm)]
                route_ok = s.get("intent") in case["route"]
                low = insight._norm(reply)                       # 3x8 ile 3×8, 8.035 ile 8035 aynı sayılır
                first = insight._norm((checks.SENTENCE.findall(reply) or [reply])[0])
                value_ok = ((not case.get("any") or any(insight._norm(a) in low for a in case["any"]))
                            and all(insight._norm(a) in low for a in case.get("all", []))
                            and all(insight._norm(a) in first for a in case.get("first", []))
                            and (not case.get("first_any") or any(insight._norm(a) in first
                                                                  for a in case["first_any"]))
                            and not insight.EMOJI.search(reply[:2])
                            and not any(insight._norm(a) in low for a in case.get("not", [])))
                results.append({"soru": case["q"], "ajan": s.get("intent"), "yönlendirme": route_ok,
                                "değer": value_ok, "beklenen": case.get("any") or case.get("all") or case.get("first") or [],
                                "uydurma_yok": not (model_wrote and bad), "modelin_yazdığı": model_wrote,
                                "şüpheli_cümleler": bad if model_wrote else [], "süre_sn": secs, "cevap": reply})
        finally:
            config.DB_PATH = original
            set_toolbox(None)
    ok = [r for r in results if r["yönlendirme"] and r["değer"] and r["uydurma_yok"]]
    summary = {"model": "kurallar (sahte model)" if fake else getattr(llm, "model", type(llm).__name__),
               "soru": len(results), "tam_doğru": len(ok),
               "yönlendirme_doğru": sum(r["yönlendirme"] for r in results),
               "değer_doğru": sum(r["değer"] for r in results),
               "uydurma_sayı_yok": sum(r["uydurma_yok"] for r in results),
               "modelin_yazdığı_cevap": sum(r["modelin_yazdığı"] for r in results)}
    out_dir = out_dir or config.RESULTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "koc_dogrulugu.json").write_text(json.dumps({"özet": summary, "sorular": results},
                                                           ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# Koçun doğruluk denetimi ({date.today().isoformat()})", "",
             f"Model: {summary['model']}. Örnek veri (demo), geçici veritabanı; gerçek kullanıcı verisi kullanılmadı.",
             "", f"- Tam doğru: {summary['tam_doğru']}/{summary['soru']}",
             f"- Doğru ajana gitti: {summary['yönlendirme_doğru']}/{summary['soru']}",
             f"- Doğru sayıyı söyledi: {summary['değer_doğru']}/{summary['soru']}",
             f"- Uydurma sayı yok: {summary['uydurma_sayı_yok']}/{summary['soru']} "
             f"(modelin yazdığı cevap: {summary['modelin_yazdığı_cevap']})", "",
             "| Soru | Ajan | Yön. | Değer | Uydurma yok | Süre |", "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['soru']} | {r['ajan']} | {'✓' if r['yönlendirme'] else '✗'} | "
                     f"{'✓' if r['değer'] else '✗'} | {'✓' if r['uydurma_yok'] else '✗'} | {r['süre_sn']} sn |")
    lines += ["", "## Cevaplar", ""]
    for r in results:
        lines += [f"**{r['soru']}** ({r['ajan']})", "", r["cevap"], ""]
        if r["şüpheli_cümleler"]:
            lines += ["Şüpheli: " + " / ".join(r["şüpheli_cümleler"]), ""]
    (out_dir / "koc_dogrulugu.md").write_text("\n".join(lines), encoding="utf-8")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fake", action="store_true", help="modelsiz, yalnız kurallarla")
    args = ap.parse_args()
    s = run(fake=args.fake)
    print(json.dumps(s, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
