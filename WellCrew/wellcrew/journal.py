"""Ajan günlüğü (log): iş akışlarının her adımı agent_log tablosuna yazılır: kim, ne yaptı, kaç milisaniye sürdü.

run() bir LangGraph grafını adım adım çalıştırır. stream() her düğümden (node) sonra o düğümün ürettiğini verir;
adım o anda kaydedilir. Ayarlar > Ajan grafiği bu kaydı listeler ve grafta izlenen yolu gösterir.
"""
import time
from uuid import uuid4

from . import db


def run(name: str, graph, state: dict, title: str = "", config: dict | None = None) -> dict:
    """name: iş akışının adı ('chat', 'morning', 'weekly'). Grafın son durumunu (state) döndürür."""
    run_id, result, last = uuid4().hex[:8], state, time.perf_counter()
    for mode, chunk in graph.stream(state, config, stream_mode=["updates", "values"]):
        if mode == "values":
            result = chunk
            continue
        ms = round((time.perf_counter() - last) * 1000)
        for node, update in chunk.items():
            db.add_log(run_id, name, title, node, (update or {}).get("trace") or [], ms)
        last = time.perf_counter()
    return result
