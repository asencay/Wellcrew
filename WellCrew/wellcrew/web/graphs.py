"""Ajan grafiği (agent graph): üç iş akışının çizimi ve son çalışmalarda izlenen yol. Ayarlar > Ajan grafiği'nde,
yalnız sunum görünümünde durur.

Düğümler ve oklar elle yazılmaz: LangGraph'ın derlediği graftan (compiled.get_graph()) okunur. Burada yalnız
düğümlerin yeri hesaplanır ve SVG çizilir. İzlenen yolu tarayıcı boyar (static/ayarlar.js): günlükteki (agent_log)
düğüm adları çizimdeki data-n, geçişler data-e ile eşleşir.
"""
from datetime import date

from .. import dashboard as dash
from .. import db
from ..agents import chat_graph, morning_graph, weekly_graph
from ..agents.router import ROUTES

W, NODE_W, NODE_H = 1080, 132, 36
AGENT = {name: i for i, (name, _, _) in enumerate(dash.AGENTS)}
COACH, RECOVERY, CALENDAR, TRAINING, FOOD, SAFETY = (AGENT[n] for n in (
    "Baş Koç", "Toparlanma ajanı", "Takvim ajanı", "Antrenman ajanı", "Beslenme ajanı", "Güvenlik denetçisi"))
OWNER = {  # düğüm -> işi yapan ajan (rengi)
    **{node: AGENT.get(agent, COACH) for node, agent in ROUTES.values()},
    "safety_scan": SAFETY, "emergency": SAFETY, "safety_review": SAFETY, "router": COACH, "tools": CALENDAR,
    "measure": RECOVERY, "decide": COACH, "act": CALENDAR, "check": SAFETY, "notify": COACH,
    "look_back": COACH, "plan_training": TRAINING, "plan_nutrition": FOOD, "schedule": CALENDAR,
    "shopping": CALENDAR, "summary_text": COACH}
TITLES = {"chat": "Sohbet", "morning": "Sabah kontrolü", "weekly": "Haftalık plan"}
RUNS = 12                 # listede duran son çalışma sayısı


def compiled(name: str):
    """Grafı kurar. Yalnız çizilir, çalıştırılmaz: bu yüzden araç kutusu ve model verilmez."""
    if name == "chat":
        return chat_graph.build(None, None, date.today())
    return {"morning": morning_graph, "weekly": weekly_graph}[name].build(None, None)


def places(name: str, nodes: list[str]) -> tuple[dict, int]:
    """Her düğümün orta noktası ve çizimin yüksekliği. Sohbette uzmanlar alt alta, diğerlerinde düğümler yan yana."""
    if name != "chat":
        step = (W - NODE_W - 60) / (len(nodes) - 1)
        return {n: (30 + NODE_W / 2 + i * step, 70) for i, n in enumerate(nodes)}, 110
    experts = [n for n in nodes if n not in ("safety_scan", "emergency", "router", "agent", "tools", "safety_review")]
    rows = ["agent", *experts]
    top, gap = 62, 46
    last = top + gap * (len(rows) - 1)
    middle = (top + last) / 2
    at = {n: (560, top + gap * i) for i, n in enumerate(rows)}
    at.update({"safety_scan": (110, middle), "router": (330, middle), "tools": (790, top),
               "safety_review": (970, middle), "emergency": (330, last)})
    return at, last + 30


def edge_path(a: tuple, b: tuple, back: bool) -> str:
    (x1, y1), (x2, y2) = a, b
    if back:                                             # geri dönen ok (döngü): düğümlerin üstünden dolanır
        return f"M{x1:.0f} {y1 - NODE_H / 2:.0f} C{x1:.0f} {y1 - 62:.0f} {x2:.0f} {y2 - 62:.0f} {x2:.0f} {y2 - NODE_H / 2 - 3:.0f}"
    x1, x2 = x1 + NODE_W / 2, x2 - NODE_W / 2 - 3
    mid = (x1 + x2) / 2
    return f"M{x1:.0f} {y1:.0f} C{mid:.0f} {y1:.0f} {mid:.0f} {y2:.0f} {x2:.0f} {y2:.0f}"


def svg(name: str) -> str:
    graph = compiled(name).get_graph()
    nodes = [n for n in graph.nodes if not n.startswith("__")]
    at, height = places(name, nodes)
    out = [f'<svg class="gsv" viewBox="0 0 {W} {height}" role="img" aria-label="{TITLES[name]}">'
           '<defs><marker id="ar" viewBox="0 0 8 8" refX="6.5" refY="4" markerWidth="7" markerHeight="7" orient="auto">'
           '<path d="M1 1l5.5 3L1 7" fill="none" stroke="context-stroke" stroke-width="1.4"/></marker></defs>']
    for e in graph.edges:
        if e.source in at and e.target in at:
            back = at[e.target][0] < at[e.source][0]
            out.append(f'<path class="ge{" cond" if e.conditional else ""}" data-e="{e.source}>{e.target}" '
                       f'd="{edge_path(at[e.source], at[e.target], back)}" marker-end="url(#ar)"/>')
    for n in nodes:
        x, y = at[n]
        out.append(f'<g class="gn" data-n="{n}" style="--c: var(--a{OWNER.get(n, COACH)})" '
                   f'transform="translate({x - NODE_W / 2:.0f} {y - NODE_H / 2:.0f})">'
                   f'<rect width="{NODE_W}" height="{NODE_H}" rx="12"/><circle cx="17" cy="{NODE_H / 2:.0f}" r="5"/>'
                   f'<text x="30" y="{NODE_H / 2 + 4.5:.0f}">{n}</text></g>')
    return "".join(out) + "</svg>"


def runs(day: str) -> list[dict]:
    """O günün çalışmaları, yeniden eskiye: hangi mesaj ya da kontrol, hangi adımlar, ne kadar sürdü."""
    by_run = {}
    for r in reversed(db.list_log(600, day=day)):
        by_run.setdefault(r["run_id"], []).append(r)
    out = []
    for run_id, rows in reversed(by_run.items()):
        nodes = [r["node"] for i, r in enumerate(rows) if i == 0 or r["node"] != rows[i - 1]["node"]]
        # bir düğüm birkaç satır yazabilir; süresi her satırda aynı olduğu için bir kez sayılır
        ms = sum(r["ms"] for i, r in enumerate(rows) if i == 0 or r["node"] != rows[i - 1]["node"])
        out.append({"id": run_id, "graph": rows[0]["graph"], "title": rows[0]["title"], "time": rows[0]["ts"][11:16],
                    "path": nodes, "ms": ms, "steps": dash.steps(rows)})
    return out[:RUNS]


def view(today: date) -> dict:
    return {"graphs": [{"k": k, "label": label, "svg": svg(k)} for k, label in TITLES.items()],
            "runs": runs(today.isoformat())}
