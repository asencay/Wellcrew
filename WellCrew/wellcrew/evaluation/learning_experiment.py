"""Öğrenme deneyi: bellek AÇIK ve KAPALI iken haftalık geri alma oranı.

Bu bir SİMÜLASYONDUR. Gerçek kullanıcı yerine, gizli tercihleri olan kural tabanlı "sanal
kullanıcılar" kullanılır (ör. sabahları spor yapamaz, çarşamba günleri müsait değil, somon
sevmez, deadlift yapamaz). Her sanal kullanıcı için 8 hafta boyunca pazar planlaması çalışır;
sanal kullanıcı tercihlerine uymayan etkinlikleri sebebini seçerek geri alır, sevmediği yemeği
ve yapamadığı hareketi değiştirir. Aynı kullanıcı aynı takvimle iki kez denenir: bellek açık
ve bellek kapalı. Sonuç, mekanizmanın tasarlandığı gibi çalıştığını gösterir; gerçek
kullanıcılarla yapılmış bir çalışma değildir.

Çalıştırma: python -m wellcrew.evaluation.learning_experiment  (sonuçlar results/ klasörüne)
"""
import argparse
import csv
import json
import os
import random
import tempfile
from datetime import date, timedelta
from pathlib import Path

from .. import config, db
from ..services.calendar import LocalCalendar, new_id, slot_of

SLOTS = ["morning", "afternoon", "evening"]
FOODS = ["somon", "nohut", "kuru fasulye", "ton balığı (suda)", "lor peyniri", "dana kıyma"]
EXERCISES = ["deadlift", "squat", "barfiks", "bench press", "overhead press", "lunge"]
START = date(2026, 1, 5)          # bir pazartesi; simülasyonun takvim başlangıcı (gerçek tarih değil)


def make_users(n: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    users = []
    for i in range(n):
        users.append({"id": i + 1, "bad_slot": rng.choice(SLOTS), "bad_day": rng.randrange(7),
                      "bad_food": rng.choice(FOODS), "bad_exercise": rng.choice(EXERCISES),
                      "training_days": rng.choice([3, 4, 4, 5]), "seed": rng.randrange(10**6)})
    return users


def busy_calendar(user: dict, week_start: date):
    """Sanal kullanıcının o haftaki dersleri ve randevuları (rastgele ama tekrarlanabilir)."""
    rng = random.Random(user["seed"] + week_start.toordinal())
    cal = LocalCalendar()
    for d in range(7):
        for _ in range(rng.choice([0, 1, 1, 2])):
            start = rng.choice([9, 10, 13, 14, 16, 17, 18, 19])
            length = rng.choice([1, 2, 3])
            day = (week_start + timedelta(days=d)).isoformat()
            cal.create_event({"id": new_id(), "title": "Meşgul", "start": f"{day}T{start:02d}:00",
                              "end": f"{day}T{min(23, start + length):02d}:00", "kind": "external",
                              "created_by_agent": False})


def dislikes_dish(user, dish) -> bool:
    from ..catalog import DISHES
    return any(ing == user["bad_food"] for ing, _ in DISHES[dish]["items"])


def run_user(user: dict, memory: bool, weeks: int, workdir: Path) -> list[dict]:
    from ..agents import head_coach
    from ..llm import FakeLLM
    from ..services import actions, plan_edits
    from ..toolbox import DirectToolbox
    config.DB_PATH = workdir / f"u{user['id']}_{'on' if memory else 'off'}.db"
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    db.init_db()
    db.set_setting("memory_enabled", memory)
    db.set_setting("calendar_backend", "local")
    db.save_profile({**db.DEFAULT_PROFILE, "training_days": user["training_days"], "preferred_hour": 18})
    tb, llm = DirectToolbox(), FakeLLM()
    rows = []
    for w in range(weeks):
        week_start = START + timedelta(weeks=w)
        sunday = week_start - timedelta(days=1)
        busy_calendar(user, week_start)
        db.set_setting("demo_today", sunday.isoformat())
        head_coach.weekly(sunday, tb, llm, week_start=week_start)
        plan = db.get_plan(week_start.isoformat())
        created = undone = 0
        for aid in plan["action_ids"]:
            a = db.get_action(aid)
            if a["action_type"] != "create_event":
                continue
            created += 1
            start = date.fromisoformat(a["payload"]["event"]["start"][:10])
            hour = int(a["payload"]["event"]["start"][11:13])
            if slot_of(hour) == user["bad_slot"]:
                actions.undo(aid, "saat_uymuyor", toolbox=tb, llm=llm)
                undone += 1
            elif start.weekday() == user["bad_day"]:
                actions.undo(aid, "gun_uymuyor", toolbox=tb, llm=llm)
                undone += 1
        rejected = 0
        for i, day in enumerate(plan["nutrition"]["menu"]):
            for slot, meal in day["meals"].items():
                tries = 0
                while dislikes_dish(user, meal["dish"]) and tries < 3:
                    r = plan_edits.swap_meal(week_start.isoformat(), i, slot, toolbox=tb, resync=False)
                    plan = db.get_plan(week_start.isoformat())
                    meal = plan["nutrition"]["menu"][i]["meals"][slot]
                    rejected, tries = rejected + 1, tries + 1
                    if not r["new"]:
                        break
        for s in plan["training"]["sessions"]:
            for j, ex in enumerate(s["exercises"]):
                if ex["name"] == user["bad_exercise"]:
                    plan_edits.swap_exercise(week_start.isoformat(), s["seq"], j, toolbox=tb)
                    rejected += 1
        rows.append({"user": user["id"], "memory": "acik" if memory else "kapali", "week": w + 1,
                     "events": created, "undone": undone, "undo_rate": round(undone / created, 3) if created else 0,
                     "rejected_items": rejected})
    return rows


def analyse(rows: list[dict], weeks: int, from_week: int = 3) -> dict:
    from scipy.stats import chi2_contingency, wilcoxon
    out = {"weekly": []}
    for w in range(1, weeks + 1):
        rec = {"week": w}
        for m in ("acik", "kapali"):
            sel = [r for r in rows if r["week"] == w and r["memory"] == m]
            ev, un = sum(r["events"] for r in sel), sum(r["undone"] for r in sel)
            rec[f"undo_rate_{m}"] = round(un / ev, 3) if ev else 0
            rec[f"rejected_{m}"] = round(sum(r["rejected_items"] for r in sel) / max(1, len(sel)), 2)
        out["weekly"].append(rec)
    table = []
    for m in ("acik", "kapali"):
        sel = [r for r in rows if r["memory"] == m and r["week"] >= from_week]
        ev, un = sum(r["events"] for r in sel), sum(r["undone"] for r in sel)
        table.append([un, ev - un])
    chi2, p, dof, _ = chi2_contingency(table)
    out["chi2"] = {"from_week": from_week, "table": table, "chi2": round(float(chi2), 2), "p": float(p), "dof": dof}
    users = sorted({r["user"] for r in rows})
    per_user = []
    for u in users:
        rate = {}
        for m in ("acik", "kapali"):
            sel = [r for r in rows if r["user"] == u and r["memory"] == m and r["week"] >= from_week]
            ev, un = sum(r["events"] for r in sel), sum(r["undone"] for r in sel)
            rate[m] = un / ev if ev else 0
        per_user.append((rate["acik"], rate["kapali"]))
    diffs = [a - b for a, b in per_user]
    try:
        stat, p_w = wilcoxon([a for a, _ in per_user], [b for _, b in per_user]) if any(diffs) else (0.0, 1.0)
    except ValueError:
        stat, p_w = 0.0, 1.0
    out["wilcoxon"] = {"n_users": len(users), "stat": float(stat), "p": float(p_w),
                       "mean_rate_on": round(sum(a for a, _ in per_user) / len(per_user), 3),
                       "mean_rate_off": round(sum(b for _, b in per_user) / len(per_user), 3)}
    return out


def save(rows, result, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "learning_experiment_rows.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    weeks = [r["week"] for r in result["weekly"]]
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    ax[0].plot(weeks, [r["undo_rate_acik"] for r in result["weekly"]], marker="o", label="Bellek açık")
    ax[0].plot(weeks, [r["undo_rate_kapali"] for r in result["weekly"]], marker="s", label="Bellek kapalı")
    ax[0].set(title="Haftalık geri alma oranı (takvim)", xlabel="Hafta", ylabel="Oran", ylim=(0, None))
    ax[0].legend()
    ax[1].plot(weeks, [r["rejected_acik"] for r in result["weekly"]], marker="o", label="Bellek açık")
    ax[1].plot(weeks, [r["rejected_kapali"] for r in result["weekly"]], marker="s", label="Bellek kapalı")
    ax[1].set(title="Kullanıcı başına reddedilen yemek/hareket", xlabel="Hafta", ylim=(0, None))
    ax[1].legend()
    fig.suptitle("Simülasyon: sanal kullanıcılarla öğrenme deneyi", fontsize=10)
    fig.tight_layout()
    fig.savefig(out_dir / "learning_experiment.png", dpi=130)
    c, wx = result["chi2"], result["wilcoxon"]
    lines = ["# Öğrenme deneyi (simülasyon)", "",
             "Bu sonuçlar sanal kullanıcılarla yapılan bir simülasyondan gelir, gerçek kullanıcı verisi değildir.", "",
             f"Sanal kullanıcı sayısı: {wx['n_users']}, hafta sayısı: {len(weeks)}", "",
             "| Hafta | Geri alma (açık) | Geri alma (kapalı) | Reddedilen (açık) | Reddedilen (kapalı) |",
             "|---|---|---|---|---|"]
    lines += [f"| {r['week']} | {r['undo_rate_acik']:.3f} | {r['undo_rate_kapali']:.3f} | {r['rejected_acik']} | "
              f"{r['rejected_kapali']} |" for r in result["weekly"]]
    lines += ["", f"Ki-kare testi ({c['from_week']}. haftadan itibaren, geri alınan / kalan etkinlik): "
                  f"açık {c['table'][0]}, kapalı {c['table'][1]}, chi2 = {c['chi2']}, p = {c['p']:.3g}",
              f"Wilcoxon işaretli sıra testi (kullanıcı başına oran): ortalama açık {wx['mean_rate_on']}, "
              f"kapalı {wx['mean_rate_off']}, p = {wx['p']:.3g}"]
    (out_dir / "learning_experiment.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # Web arayüzündeki Ayarlar > Öğrenme grafiği bu dosyayı okur (haftalık oranlar ve test sonuçları).
    (out_dir / "learning_experiment.json").write_text(json.dumps(
        {"users": wx["n_users"], "weeks": len(weeks), "weekly": result["weekly"], "chi2": c, "wilcoxon": wx},
        ensure_ascii=False, indent=1, default=lambda o: o.item()), encoding="utf-8")   # numpy sayıları -> Python


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--weeks", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    os.environ["WELLCREW_OFFLINE"] = "1"
    original = config.DB_PATH
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for user in make_users(args.users, args.seed):
            for memory in (True, False):
                rows += run_user(user, memory, args.weeks, Path(tmp))
            print(f"sanal kullanıcı {user['id']}/{args.users} bitti")
    config.DB_PATH = original
    result = analyse(rows, args.weeks)
    save(rows, result, config.RESULTS_DIR)
    print((config.RESULTS_DIR / "learning_experiment.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
