"""Ajan günlüğü (log): iş akışlarının her adımı agent_log tablosuna yazılır: kim, ne yaptı, kaç milisaniye sürdü.

run() bir LangGraph grafını adım adım çalıştırır. stream() her düğümden (node) sonra o düğümün ürettiğini verir;
adım o anda kaydedilir.

Son çalışmaları görmek için: python -m wellcrew.journal [kullanıcının klasörü, ör. data/users/1]
"""
import sys
import time
from uuid import uuid4

from . import config, db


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


def show() -> None:
    """Her iş akışının son çalışmasını adım adım yazdırır."""
    for name in ("chat", "morning", "weekly"):
        steps = db.last_run(name)
        if steps:
            print(f"\n{name} | {steps[0]['ts'][:16]} | {steps[0]['title']}")
        for step in steps:
            print(f"  {step['node']:<16}{step['ms']:>6} ms  {step['text']}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        with config.as_user(sys.argv[1]):
            show()
    else:
        show()
