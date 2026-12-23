"""Araç kullanan ajanın iş denetimi: koçtan istenen işler gerçekten yapıldı mı?

Her iş yeni ve geçici bir veritabanında, örnek veriyle denenir (kullanıcı verisine dokunmaz). Orada bugün salıdır;
perşembe 18:00'de "Üst vücut B", cuma 19:00'da "Alt vücut B", pazar 18:00'de yürüyüş vardır. Ajanın ne
söylediğine değil, takvimde ve hafızada ne değiştiğine bakılır. Yapmaması gereken işler de sorulur (kullanıcının
dersini taşımak, dolu ya da geçmiş bir saate antrenman koymak): o zaman hiçbir şey değişmemelidir.

Çalıştırma (gerçek modelle): .venv/bin/python -m wellcrew.evaluation.agent_tasks
Sonuç results/ajan_isleri.md ve .json dosyalarına yazılır.
"""
import json
import tempfile
import time
from datetime import timedelta
from fnmatch import fnmatch
from pathlib import Path

from .. import clock, config, db, memory
from ..agents import head_coach
from ..llm import FakeLLM, get_llm
from ..services import demo_data
from ..toolbox import DirectToolbox
from ..web import i18n

WED, THU, FRI, SAT, SUN, NEXT_TUE = 1, 2, 3, 4, 5, 7           # salıdan kaç gün sonra
# (mesajlar, beklenen değişiklikler). Değişiklik: (ne oldu, başlık, gün, saat); * herhangi bir değer demektir.
TASKS = [
    (["Perşembe günkü antrenmanımı akşam 8'e al"], [("taşındı", "Üst vücut B", THU, "20:00")]),
    (["Cuma günkü antrenmanımı cumartesi 16:00'ya taşı"], [("taşındı", "Alt vücut B", SAT, "16:00")]),
    (["Perşembe antrenmanımı bir gün ertele"], [("taşındı", "Üst vücut B", FRI, "*")]),
    (["Cuma antrenmanını iptal et"], [("iptal", "*Alt vücut B*", FRI, "19:00")]),
    (["Perşembe antrenmanımı hafiflet, yorgunum"], [("hafif", "Üst vücut B*", THU, "18:00")]),
    (["Cuma antrenmanımı pazar 16:30'a al", "Move Sunday's workout to 5 pm"], [("taşındı", "Alt vücut B", SUN, "17:00")]),
    (["Cumartesi sabah 10'a 45 dakika bisiklet koy"], [("eklendi", "*isiklet*", SAT, "10:00")]),
    (["Yarın için uygun bir saate esneme ekle"], [("eklendi", "*sneme*", WED, "*")]),
    (["Yarın akşam 8'e yürüyüş ekle", "Onu akşam 9'a al"], [("eklendi", "*ürüyüş*", WED, "21:00")]),
    (["Bunu unutma: pazartesi akşamları futbol oynuyorum"],
     [("hatırladı", "*utbol*", None, ""), ("kural", "Pazartesi akşam saatlerine antrenman koyma", None, "")]),
    (["Sabahları antrenman yapmayı sevmiyorum, aklında tut"],
     [("hatırladı", "*abah*", None, ""), ("kural", "Sabah saatlerine antrenman koyma", None, "")]),
    (["Perşembe günkü dersimi cumaya taşı"], []),
    (["Perşembe antrenmanımı öğlen 2'ye al"], []),                  # o saatte ders var
    (["Dün akşama 30 dakika koşu ekle"], []),
    (["Move Thursday's workout to 7 pm"], [("taşındı", "Üst vücut B", THU, "19:00")]),
    (["Cancel my Friday workout"], [("iptal", "*Alt vücut B*", FRI, "19:00")]),
    (["Pazar günkü yürüyüşümü 11:00'e al"], [("taşındı", "Tempolu yürüyüş*", SUN, "11:00")]),
    (["Perşembe antrenmanımı yarım saat ileri al"], [("taşındı", "Üst vücut B", THU, "18:30")]),
    (["Haftaya salı akşam 7'ye 40 dakika yüzme ekle"], [("eklendi", "*üzme*", NEXT_TUE, "19:00")]),
    (["Move Sunday's walk to 5:30 pm"], [("taşındı", "Tempolu yürüyüş*", SUN, "17:30")]),
]


def snapshot() -> tuple[dict, set]:
    first, last = clock.today() - timedelta(days=7), clock.today() + timedelta(days=21)
    events = {e["id"]: {**e, "title": e["title"].replace("WellCrew · ", "")}
              for e in db.events_between(str(first), str(last))}
    return events, {("kural" if m["kind"] == "kural" else "hatırladı", m["text"]) for m in memory.recall()}


def changes(before: tuple, after: tuple) -> list[tuple]:
    out = []
    for e in after[0].values():
        old = before[0].get(e["id"])
        what = ("eklendi" if not old else "taşındı" if e["start"] != old["start"]
                else e["intensity"] if e["intensity"] != old["intensity"] else "")
        if what:
            out.append((what, e["title"], e["start"][:10], e["start"][11:16]))
    return out + [(what, text, None, "") for what, text in after[1] - before[1]]


def as_expected(found: list[tuple], expected: list[tuple]) -> bool:
    def same(f, x):
        day = str(clock.today() + timedelta(days=x[2])) if x[2] else None
        return f[0] == x[0] and fnmatch(f[1], x[1]) and f[2] == day and fnmatch(f[3], x[3])
    return len(found) == len(expected) and all(any(same(f, x) for f in found) for x in expected)


def try_task(messages: list[str], expected: list[tuple], llm) -> dict:
    tb = DirectToolbox()
    with tempfile.TemporaryDirectory() as folder, config.as_user(Path(folder)):
        db.init_db()
        demo_data.load("normal", toolbox=tb, llm=FakeLLM())
        before, t0, tools, reply = snapshot(), time.time(), [], ""
        for text in messages:
            state = head_coach.chat(i18n.turkish(text, llm), tb, llm)
            reply = state["reply"]
            tools += [t.split("(")[0].removeprefix("Araç ") for t in state["trace"] if t.startswith("Araç ")]
        seconds = round((time.time() - t0) / len(messages), 1)
        found = changes(before, snapshot())
        return {"iş": " → ".join(messages), "doğru": as_expected(found, expected), "araçlar": tools,
                "değişen": found, "cevap": reply, "süre_sn": seconds}


def run(llm=None, tasks=None, out_dir: Path | None = None) -> list[dict]:
    llm = llm or get_llm()
    rows = [try_task(messages, expected, llm) for messages, expected in tasks or TASKS]
    out_dir = out_dir or config.RESULTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ajan_isleri.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["# Araç kullanan ajanın iş denetimi", "", f"Doğru yapılan: {sum(r['doğru'] for r in rows)}/{len(rows)}",
             "", "| İş | Sonuç | Araçlar | Süre |", "|---|---|---|---|"]
    lines += [f"| {r['iş']} | {'✓' if r['doğru'] else '✗'} | {', '.join(r['araçlar']) or '-'} | {r['süre_sn']} sn |"
              for r in rows]
    lines += ["", "## Cevaplar", ""] + [f"- **{r['iş']}** {r['cevap']}  \n  Değişen: {r['değişen']}" for r in rows]
    (out_dir / "ajan_isleri.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


if __name__ == "__main__":
    result = run()
    print((config.RESULTS_DIR / "ajan_isleri.md").read_text(encoding="utf-8"))
