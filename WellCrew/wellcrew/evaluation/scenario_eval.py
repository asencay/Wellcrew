"""Senaryo testi: sabah kontrolü dört durumda beklenen eylemi yapıyor mu?

Demo verisiyle (örnek veri) çalışır; amaç ajanların karar mantığını uçtan uca denemektir.
Çalıştırma: python -m wellcrew.evaluation.scenario_eval
"""
import csv

from .. import config, db

EXPECTED = {
    "normal": [],
    "dusuk_gun": ["move_event", "create_event"],
    "uc_dusuk_gun": ["change_events"],
    "kacirilan": ["move_event"],
}


def run(toolbox=None, llm=None) -> list[dict]:
    from ..agents import head_coach
    from ..services import demo_data
    rows = []
    for scenario, expected in EXPECTED.items():
        demo_data.load(scenario, toolbox=toolbox, llm=llm)
        r = head_coach.morning(toolbox=toolbox, llm=llm)
        got = [db.get_action(a)["action_type"] for a in r["action_ids"]]
        rows.append({"scenario": scenario, "expected": " + ".join(expected) or "değişiklik yok",
                     "got": " + ".join(got) or "değişiklik yok", "ok": sorted(got) == sorted(expected),
                     "notification": r["notification"]})
    return rows


def main():
    rows = run()
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.RESULTS_DIR / "scenario_eval.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{'GEÇTİ' if r['ok'] else 'KALDI'}  {r['scenario']}: beklenen {r['expected']}, olan {r['got']}")
    print(f"{sum(r['ok'] for r in rows)}/{len(rows)} senaryo geçti. Not: demo verisi silindi ve son senaryo yüklü kaldı.")


if __name__ == "__main__":
    main()
