"""Baş Koç: diğer ajanları yöneten ajan (master agent). Üç iş akışı var, her biri bir LangGraph grafı:

chat()     sohbet          chat_graph.py     mesajı anlar, uygun uzmana verir ya da araçlarını kullanıp işi yapar
morning()  sabah kontrolü  morning_graph.py  hazır olma skoruna bakar, gerekirse antrenmanı kendi taşır
weekly()   pazar planı     weekly_graph.py   gelecek haftanın antrenmanı, menüsü ve alışveriş listesi

Grafları journal.run() çalıştırır; böylece her adım ajan günlüğüne (log) yazılır.
"""
from datetime import date

from langchain_core.messages import AIMessage, HumanMessage

from .. import clock, db, journal, memory
from ..llm import get_llm
from ..toolbox import get_toolbox
from . import chat_graph, morning_graph, weekly_graph

SHORT_MEMORY = 6           # kısa süreli hafıza: ajan son 6 mesajı görür


def chat(text: str, toolbox=None, llm=None) -> dict:
    tb, llm, today = toolbox or get_toolbox(), llm or get_llm(), clock.today()
    history = [(HumanMessage if m["role"] == "user" else AIMessage)(m["content"][:400])
               for m in db.chat_history(SHORT_MEMORY)]
    db.add_chat("user", text)
    with memory.open_store() as store:
        state = journal.run("chat", chat_graph.build(tb, llm, today, store),
                            {"text": text, "today": today.isoformat(), "messages": [*history, HumanMessage(text)]},
                            title=text, config={"configurable": {"user_id": memory.user_id()}})
    db.add_chat("assistant", state["reply"])
    db.set_setting("agent_asked", state.get("intent") in ("action", "ask", "plan") and "?" in state["reply"])
    return state


def morning(day: date | None = None, toolbox=None, llm=None, force=False) -> dict:
    """Sabah kontrolü. Aynı gün ikinci kez çalışmaz (force=True değilse)."""
    day = day or clock.today()
    if not force and db.get_setting("last_morning") == day.isoformat():
        return {"skipped": True, "notification": "Bugünün sabah kontrolü zaten yapıldı.", "action_ids": [], "done": [],
                "tips": [], "trace": []}
    graph = morning_graph.build(toolbox or get_toolbox(), llm or get_llm())
    return journal.run("morning", graph, {"day": day.isoformat(), "trace": [], "action_ids": [], "done": [],
                                          "tips": [], "warnings": []}, title="Sabah kontrolü")


def weekly(today: date | None = None, toolbox=None, llm=None, week_start: date | None = None) -> dict:
    """Haftalık plan; week_start verilmezse gelecek hafta."""
    today = today or clock.today()
    week_start = week_start or clock.next_monday(today)
    graph = weekly_graph.build(toolbox or get_toolbox(), llm or get_llm())
    return journal.run("weekly", graph, {"today": today.isoformat(), "week_start": week_start.isoformat(),
                                         "trace": [], "action_ids": []}, title="Haftalık plan")
