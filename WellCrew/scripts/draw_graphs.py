"""LangGraph graflarını koddan çizer: python scripts/draw_graphs.py -> docs/graphs.md (GitHub bu dosyada şemaları gösterir)"""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wellcrew.agents import chat_graph, morning_graph, weekly_graph  # noqa: E402

GRAPHS = {"Chat: one message from the user": chat_graph.build(None, None, date.today()),
          "Morning check: runs by itself every morning": morning_graph.build(None, None),
          "Weekly plan: runs by itself every Sunday": weekly_graph.build(None, None)}

if __name__ == "__main__":
    parts = ["# The three agent graphs", "Drawn from the code with `python scripts/draw_graphs.py` (LangGraph `draw_mermaid`)."]
    for title, graph in GRAPHS.items():
        parts += [f"## {title}", f"```mermaid\n{graph.get_graph().draw_mermaid().strip()}\n```"]
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs/graphs.md").write_text("\n\n".join(parts) + "\n", encoding="utf-8")
