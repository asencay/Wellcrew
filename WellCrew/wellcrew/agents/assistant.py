"""Araç kullanan ajan (tool-using agent): kullanıcı koçtan bir İŞ istediğinde ya da onunla sohbet ettiğinde çalışır.
Örnek: "Yarınki bacak antrenmanımı akşam 8'e al", "Bunu unutma: pazartesi akşamları futbol oynuyorum", "naber?"

Döngü (ReAct): düşün (agent_node) -> yap (tools_node) -> sonucu gör -> yeniden düşün ... -> cevap yaz
Hangi aracın hangi değerlerle çağrılacağına dil modeli karar verir. Araçların neye izin verdiğini kod belirler:
yalnız koçun takvime koyduğu etkinlikler değişir, her değişiklik eylem kaydına yazılır ve geri alınabilir.

Hafıza:
  kısa süreli  bu sohbetin son mesajları (state["messages"])
  uzun süreli  LangGraph deposu (store), ad alanı ("memories", user_id): bkz. memory.py
"""
import re
from datetime import date, datetime, timedelta

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.store.base import BaseStore

from .. import catalog, clock, db, memory
from ..catalog import MEAL_SLOTS
from ..clock import nice_time
from ..llm import text_of
from ..rag import get_kb
from ..rule_parser import coming_day, fold, target_day
from ..services import learning, plan_edits
from . import log_agent, recovery, training
from .calendar_agent import CalendarAgent, minutes_of, name_of
from .checks import capitalize, grounded, invented

HORIZON_DAYS = 14          # ajan bugünden en fazla iki hafta sonrasına bakar
MAX_STEPS = 6              # en fazla kaç kez araç çağırabilir (sonsuz döngüye girmesin)
TYPES = {"training": "workout", "cardio": "walk", "light": "light session"}

PROMPT = """You are the head coach of WellCrew, a health and fitness app. You know this user, and you talk with them like a
smart, warm friend who is also a very good coach. They ask you to DO something, ask you a question or just chat.
Today is {today}, {weekday}. The time is {time}.
Days: {days}.

How you talk:
- Answer the message itself, directly, in your first sentence. Do not list what you can do unless they ask for it.
- Natural everyday Turkish. Call the user "sen". 1-4 sentences (a list if they ask for a list or a menu); no headings,
  no bold. React to what they say and feel.
  Do not begin every answer the same way, and do not end every answer with a question or an offer.
- Short messages like "peki" or "neden" are about the messages before them.
- An everyday question (the time, the date, a small sum, general knowledge): just answer it in a sentence. You have
  no internet: for news, weather or prices say that you cannot look them up.
- Long work that has nothing to do with health (homework, code, an essay) and advice on politics or money: say no
  kindly in one sentence.
- Numbers about the user (sleep, heart rate, steps, score, workout times) come only from the tools and the text below.
  Call read_health or read_calendar when you need them. For a health or training question call search_knowledge.
- No diagnosis, no guesses about illness, no medicine doses. Do not mention doctors.
- If they ask what or who made you: you are the AI coach of WellCrew, made by the WellCrew team. Name no company or model.
- If they ask for the week's menu, write it as a list from the menu below, every day on its own line. "Haftamı planla" makes a
  new weekly plan; it is on the Calendar page.

Rules for a job:
1. Use the tools to do the job. Never say that you did something unless a tool did it.
2. Before you move, lighten or cancel a workout, call read_calendar to find its id. "Antrenman" means the event
   whose type is "workout"; a walk is a "walk". Only events with "editable": true can be changed.
3. If the user gives no time, call find_free_time and take the first slot.
4. If the user tells you a new lasting fact, preference or limit, call remember. Never save again what is already
   in the memories below; asking for one exception does not change a rule.
5. If the user does not like a meal, wants another one or names a dish, call change_menu right away; do not only
   suggest it. Afterwards name only the dishes the tool put in the menu.
6. If the request is unclear, ask ONE short question instead of guessing.
7. When the job is done, say it in 1-3 short sentences with the day and time of the event. Say what day or time it is
   now only if they ask.
8. If the user asks what you know or remember about them, answer from the profile and the memories below.

The user's profile: {profile}
The menu: {menu}
What you remember about this user (long-term memory; "sen" is the user):
{memories}"""

DONE = re.compile(r"(taşı|kaydır|al|ertele|iptal et|ekle|koy|hafiflet|değiştir|kaydet|not et|unut|sil|çıkar|yap)(d|t)[ıiuü]m\b")
CHANGED = re.compile(r"(taşı|kaydır|ertele|iptal et|ekle|hafiflet|değiştir)(d|t)[ıi]m\b")      # sohbette "not ettim" olur
DOING = re.compile(r"\b((not ed|al|çek|kayded|ekl|taş|kaydır|ertel|iptal ed|hafiflet|değiştir)[iı]yorum"   # "hemen not alıyorum"
                   r"|hatırlayacağım|aklımda tut(uyorum|acağım))\b")
OWN_EVENT = re.compile(r"\b(dersi|sinavi|toplantiy|toplantimi|randevuy|randevumu)")           # "dersimi cumaya taşı"
WORKOUT = re.compile(r"\b(antrenman|spor|idman|egzersiz|kuvvet|yuruyus|kosu|bisiklet|yuzme|esneme)")
FAILED = "Bunu şu an yapamadım. Takvim sayfasından kendin de değiştirebilirsin."
NO_ANSWER = "Buna şu an net bir cevap veremedim. Biraz daha açar mısın?"
YES = re.compile(r"\b(evet|olur|olsun|tamam|aynen|tabi|ekle|koy|al|yap|yine de)")          # koçun sorusuna onay
NO = re.compile(r"\b(hayir|yok|vazgec|bosver|istemi|olmasin|ekleme|koyma|alma|yapma)(?!y)")
READ_ONLY = {"read_calendar", "find_free_time", "read_health", "search_knowledge"}         # hiçbir şeyi değiştirmeyen araçlar
NOTHING_DONE = """Earlier in this chat:
{earlier}

The user's new message: {text}

Nothing has been done for the new message yet. Call the right tool now (read_calendar first if you need an id). If a tool
returned an error, try once more with other values, or say in one sentence that you did not do it and why."""


class Tools:
    """Ajanın araçları. @tool her fonksiyonun adını, parametrelerini ve İngilizce açıklamasını modele tanıtır."""

    def __init__(self, tb, llm, today: date):
        self.tb, self.llm, self.today = tb, llm, today
        self.calendar = CalendarAgent(tb, "sohbet", today.isoformat())
        self.text = ""             # kullanıcının mesajı: araç, onun söylediği güne mi bakıyor?
        self.agreed = None         # {"day", "hour"}: kullanıcı bu gün için kuralını bir kez esnetti
        self.actions = []          # (eylem numarası, yapılan iş): cevabın kontrolü ve "Geri al" düğmesi için
        self.last_day = today + timedelta(days=HORIZON_DAYS)
        self.by_name = {t.name: t for t in self.build()}

    def listen(self, text: str, earlier: list[str]) -> None:
        """Yeni mesajı alır. Koç az önce "kuralın var, yine de ekleyeyim mi?" diye sorduysa ve cevap olumluysa, kural o
        gün için bu kez sayılmaz (silinmez). earlier: kullanıcının önceki mesajları; soru başka konudan kalma olmasın."""
        if text == self.text:
            return                                                   # aynı mesajın sonraki adımı
        self.text, plain = text, fold(text)
        asked = db.get_setting("rule_asked")
        db.set_setting("rule_asked", None)
        if asked and earlier[-1:] == [asked["text"][:400]] and YES.search(plain) and not NO.search(plain):
            self.agreed = asked

    def workout(self, event_id: str) -> dict:
        plain = fold(self.text)
        if OWN_EVENT.search(plain) and not WORKOUT.search(plain):     # model onun yerine antrenmanı taşımasın
            raise ValueError("The user means their own event, not a workout. You cannot change it: say so in one sentence.")
        for e in self.calendar.training_events(self.today.isoformat(), self.last_day.isoformat()):
            if e["id"] == event_id:
                return e
        raise ValueError("No editable workout with this id. Call read_calendar first.")

    def check_day(self, *days: str, until: str = "") -> None:
        """Kullanıcı tek bir gün söylediyse ("cumartesi yürüyüş ekle") araç da o günle çalışmalı. Model tarihi bir gün
        kaydırırsa hata alır ve doğru tarihle yeniden dener."""
        plain = fold(self.text)
        named = set(re.findall(r"\b(bugun|yarin|pazartesi|sali|carsamba|persembe|cumartesi|cuma|pazar)", plain))
        asked = coming_day(self.text, self.today) if len(named) == 1 and not re.search(r"\b(baska|farkli)", plain) else None
        if self.agreed and not named:                                # "evet": onayladığı gün
            asked = date.fromisoformat(self.agreed["day"])
        if asked and asked > self.today and not (days[0] <= f"{asked}" <= until if until else f"{asked}" in days):
            raise ValueError(f"The user means {asked:%A} {asked}. Use that date.")

    def check_target(self, day: str) -> None:
        """"Yarınki yürüyüşümü cumaya al": boş saat aranan ve etkinliğin konduğu gün, kullanıcının istediği gün olmalı."""
        target = target_day(self.text, self.today)
        if target and target > self.today and day != f"{target}":
            raise ValueError(f"The user wants it on {target:%A} {target}. Use that date.")

    def did(self, action_id: int, summary: str) -> str:
        self.actions.append((action_id, summary))
        return "Done: " + summary

    def note(self, kind: str, summary: str, memories: list[dict]):
        """Hafızada yapılan işi eylem kaydına yazar: ana sayfada görünür ve geri alınabilir."""
        self.did(db.log_action("sohbet", "Baş Koç", kind, summary, "Sohbette sen söyledin.",
                               {"memories": memories, "week_of": self.today.isoformat()}), summary)

    def build(self) -> list:
        cal, today = self.calendar, self.today

        @tool
        def read_calendar(start_day: str, end_day: str) -> list[dict]:
            """List the events in the user's calendar between two days (YYYY-MM-DD), with their ids."""
            self.check_day(start_day, until=end_day)
            ours = {e["id"] for e in cal.training_events(start_day, end_day)}
            return [{"id": e["id"], "title": e["title"], "type": TYPES.get(e["kind"], "user's own event"),
                     "weekday": f"{date.fromisoformat(e['start'][:10]):%A}", "start": e["start"], "end": e["end"][11:16],
                     "editable": e["id"] in ours} for e in cal.events(start_day, end_day)]

        @tool
        def find_free_time(day: str, minutes: int = 60, near_hour: int = 0) -> list[str] | str:
            """Free start times on a day (YYYY-MM-DD) for a session of this length, best ones first.
            near_hour: the hour the user wants, like 9 for "in the morning"; 0 if they did not say."""
            self.check_target(day)
            when, agreed = date.fromisoformat(day), self.agreed if self.agreed and self.agreed["day"] == day else None
            hour = near_hour or (agreed or {}).get("hour") or int(db.get_profile()["preferred_hour"])
            free = cal.free_slots(when, minutes, learning.constraints(learned=not agreed), hour)[:5]
            anyway = [] if free else cal.free_slots(when, minutes, learning.constraints(learned=False), hour)[:5]
            if not anyway:
                return free
            db.set_setting("rule_asked", {"day": day, "hour": near_hour, "text": self.text})
            return ("Blocked by a rule the user gave you (see the memories). Say which rule and ask if they still want "
                    f"it. Free without the rule: {', '.join(anyway)}")

        @tool
        def move_workout(event_id: str, new_start: str) -> str:
            """Move one of the coach's workouts to a new start time (YYYY-MM-DDTHH:MM)."""
            event = self.workout(event_id)
            start = self.check_time(new_start, minutes_of(event), event_id)
            self.check_day(event["start"][:10], start[:10])
            if start[:10] != event["start"][:10]:                    # yalnız saati değişiyorsa gün sorulmaz
                self.check_target(start[:10])
            summary = f"{name_of(event)} antrenmanını {nice_time(start)} saatine taşıdım"
            return self.did(cal.move(event, start, summary, "Sohbette sen istedin."), summary)

        @tool
        def lighten_workout(event_id: str) -> str:
            """Make a workout easier: fewer sets and 10% less weight."""
            event = self.workout(event_id)
            summary = f"{name_of(event)} antrenmanını hafiflettim"
            change = {"intensity": "hafif", "title": event["title"] + " (hafif)",
                      "details": training.deload_details(event["details"])}
            return self.did(cal.change_many([(event, change)], summary, "Sohbette sen istedin."), summary)

        @tool
        def cancel_workout(event_id: str) -> str:
            """Cancel one of the coach's workouts."""
            event = self.workout(event_id)
            summary = f"{name_of(event)} antrenmanını iptal ettim"
            change = {"intensity": "iptal", "title": "İPTAL: " + event["title"]}
            return self.did(cal.change_many([(event, change)], summary, "Sohbette sen istedin."), summary)

        @tool
        def add_session(name: str, start: str, minutes: int = 0) -> str:
            """Add a session the user asked for to the calendar: a walk, run, bike, swim or stretching, or a strength
            workout (this tool picks its exercises). name: short Turkish name that says what it is, like "yürüyüş",
            "kuvvet antrenmanı" or "göğüs antrenmanı". start: YYYY-MM-DDTHH:MM. minutes: 0 if the user did not say."""
            name, profile = name.strip().lower()[:40], db.get_profile()
            key = training.template_of(name)                    # kuvvet antrenmanıysa hangi program, değilse None
            minutes = minutes or (int(profile["session_minutes"]) if key else 30)
            start = self.check_time(start, minutes)
            self.check_day(start[:10])
            self.check_target(start[:10])
            if key:
                kind, intensity, heavy = "training", "normal", catalog.SESSIONS[key]["heavy"]
                exercises = training.exercises_of(key, profile, learning.constraints(), self.tb)
            else:
                kind, intensity, heavy = "cardio", "orta", False
                exercises = [{"name": name, "sets": None, "reps": None, "unit": "dakika", "weight_kg": None,
                              "note": "Sohbette sen istedin."}]
            summary = f"{nice_time(start)} için {minutes} dakikalık {name} ekledim"
            action, _ = cal.create(name.capitalize(), start, minutes, kind, intensity,
                                   {"exercises": exercises, "heavy": heavy}, summary, "Sohbette sen istedin.")
            return self.did(action, summary)

        @tool
        def change_menu(day: str, meal: str = "all", dish: str = "") -> str:
            """Put other meals in the user's menu. day: YYYY-MM-DD. meal: breakfast, lunch, snack, dinner or all.
            dish: the dish the user asked for, in Turkish; empty if the user did not name one (you choose)."""
            slots = list(MEAL_SLOTS) if meal == "all" else [meal]
            return self.did(*plan_edits.change_menu(day, slots, dish, self.tb))

        @tool
        def remember(fact: str) -> str:
            """Save a lasting fact, preference or limit about the user in long-term memory. fact: one short
            Turkish sentence that speaks to the user, like "Balık sevmiyorsun"."""
            fact = capitalize(re.sub(r"^Kullanıcı(nın)? ", "", fact.strip()).rstrip("."))
            if fold(fact) in {fold(m["text"]).rstrip(".") for m in memory.recall()}:
                return "Already in the memories. Nothing was saved, do not mention it."
            old = {m["id"] for m in memory.recall()}
            memory.add("bilgi", fact)
            rule = learning.rule_from_text(fact, self.llm)      # "sabahları olmasın" gibi ise plana da uygulanır
            self.note("remember", f"Aklıma yazdım: {fact}",
                      [m for m in memory.recall() if m["id"] not in old])
            menu = plan_edits.drop_foods(self.tb)               # "köfte sevmiyorum": bu haftanın menüsünden de çıkar
            return "Saved." + (f" New planning rule: {rule}." if rule else "") + (" " + self.did(*menu) if menu else "")

        @tool
        def forget(memory_id: str) -> str:
            """Delete one memory by its id."""
            item = next((m for m in memory.recall() if m["id"] == memory_id), None)
            if not item:
                return "No memory with this id."
            memory.forget(memory_id)
            self.note("forget", f"Unuttum: {item['text'].rstrip('.')}", [item])
            return "Forgotten."

        @tool
        def save_record(sentence: str) -> str:
            """Log a workout the user did or something they ate. sentence: the user's own Turkish words."""
            r = log_agent.handle(sentence, self.tb, self.llm, today)
            for action_id in r.get("action_ids", []):
                self.did(action_id, db.get_action(action_id)["summary"])
            return r["reply"]

        @tool
        def read_health() -> dict:
            """Today's readiness score (0-100) with its reasons, and a summary of the last 7 days."""
            r = recovery.readiness(today, self.tb, learning.constraints()["readiness_offset"])
            return {"readiness": r["score"], "low": r["low"], "why": r["explain"],
                    "last_7_days": self.tb.call("health", "weekly_summary", end_date=today.isoformat())}

        @tool
        def search_knowledge(question: str) -> list[str]:
            """Search the knowledge base (WHO, ACSM and other guidelines). question: in Turkish."""
            return [h["text"] for h in get_kb().search(question, k=3)]

        return [read_calendar, find_free_time, move_workout, lighten_workout, cancel_workout, add_session, change_menu,
                remember, forget, save_record, read_health, search_knowledge]

    def check_time(self, start: str, minutes: int, moving: str | None = None) -> str:
        """Modelin verdiği saat geçerli mi: geçmişte değil, iki haftadan uzak değil, o saatler boş (taşınan
        etkinliğin kendi eski saati dolu sayılmaz)."""
        when = datetime.fromisoformat(start)
        if when <= clock.now() or when.date() > self.last_day:
            raise ValueError(f"The time must be after now ({clock.now():%Y-%m-%d %H:%M}) and before {self.last_day}.")
        start, end = f"{when:%Y-%m-%dT%H:%M}", f"{when + timedelta(minutes=minutes):%Y-%m-%dT%H:%M}"
        for e in self.calendar.events(start[:10], start[:10]):
            if e["start"] < end and start < e["end"] and e["id"] != moving and e["intensity"] != "iptal":
                raise ValueError(f"This time is taken by '{e['title']}' ({e['start'][11:16]}-{e['end'][11:16]}).")
        return start


def build_nodes(tb, llm, today: date):
    """Döngünün iki düğümü (node): ajan (düşünür) ve araçlar (yapar)."""
    tools = Tools(tb, llm, today)

    def agent_node(state, config: RunnableConfig, *, store: BaseStore):
        if llm.is_fake:
            return {"reply": FAILED, "trace": ["Baş Koç: dil modeli kapalı olduğu için işi yapamadı."]}
        user_id, talk = config["configurable"]["user_id"], state["intent"] == "ask"
        memories = store.search(("memories", user_id), limit=50)
        days = ", ".join(f"{clock.WEEKDAYS[d.weekday()]} ({d:%A}) = {d}"
                         for d in (today + timedelta(days=i) for i in range(1, HORIZON_DAYS + 1)))
        said = [m.content for m in state["messages"] if isinstance(m, HumanMessage)]
        tools.listen(state["text"], said[:-1])
        p = db.get_profile()
        profile = (f"goal {p['goal']}, {p['training_days']} workouts a week, {p['session_minutes']} minutes each, "
                   f"usually at {p['preferred_hour']}:00"
                   + (f", target weight {p['target_weight_kg']:g} kg" if p["target_weight_kg"] else ""))
        remembered = "\n".join(f"- [{m.key}] {m.value['text']}" for m in memories) or "- nothing yet"
        time = f"{clock.now():%H:%M}"
        prompt = PROMPT.format(today=today, weekday=f"{today:%A}", time=time, days=days, profile=profile,
                               menu=menu_text(today), memories=remembered)
        # Model artık bu araçları çağırabilir. Sohbette kelimeleri biraz daha serbest seçer (config.SAMPLING)
        model = llm.bind_tools(list(tools.by_name.values()), profile="yorum" if talk else "ajan")
        messages = [SystemMessage(prompt), *state["messages"]]
        answer = model.invoke(messages)
        if not talk and not answer.tool_calls and claims(text_of(answer)) and not changed(state["messages"]):
            answer = model.invoke([messages[0], *second_try(state["messages"])])          # "ekledim" dedi ama eklemedi
        if answer.tool_calls and sum(isinstance(m, ToolMessage) for m in state["messages"]) < MAX_STEPS:
            names = ", ".join(c["name"] for c in answer.tool_calls)
            return {"messages": [answer], "trace": [f"Baş Koç: düşündü ve araç seçti: {names}."]}
        known = [profile, menu_text(today), *(m.value["text"] for m in memories), str(today), time, days]
        reply = check_answer(text_of(answer), state["messages"], tools.actions, known, talk)
        return {"messages": [AIMessage(reply)], "reply": reply, "action_ids": [a for a, _ in tools.actions],
                "trace": [f"Baş Koç: {len(memories)} hatırayı ve araçların sonucunu okuyup cevabı yazdı."]}

    def tools_node(state):
        messages, trace = [], []
        for call in state["messages"][-1].tool_calls:
            try:
                result = tools.by_name[call["name"]].invoke(call["args"])
            except Exception as e:  # noqa: BLE001 - hata modele geri gider; model başka bir yol dener
                result = f"Error: {e}"
            messages.append(ToolMessage(str(result), tool_call_id=call["id"], name=call["name"]))
            args = ", ".join(f"{k}={v}" for k, v in call["args"].items())
            trace.append(f"Araç {call['name']}({args}): {short(call['name'], result)}")
        return {"messages": messages, "trace": trace}

    return agent_node, tools_node


def menu_text(today: date) -> str:
    """Bugünden sonraki menülü yedi gün, modelin okuyacağı kısa hâliyle. Yeni plan gelecek hafta başlıyor olabilir."""
    out = []
    for day in (today + timedelta(days=i) for i in range(14)):
        _, plan, i = plan_edits.menu_of(day.isoformat())
        if plan:
            meals = plan["nutrition"]["menu"][i]["meals"]
            out.append(f"{clock.nice_date(day)} ({day}): " + "; ".join(f"{slot} {m['dish']}" for slot, m in meals.items()))
    return ". ".join(out[:7]) or "no menu yet"


def next_step(state) -> str:
    """Model araç istediyse araçlara, istemediyse güvenlik denetimine git."""
    return "tools" if getattr(state["messages"][-1], "tool_calls", None) else "safety_review"


def short(name: str, result) -> str:
    """Aracın sonucunun günlüğe yazılan özeti (modele sonucun tamamı gider)."""
    if isinstance(result, str):
        return "kullanıcının bir kuralı bu günü kapatıyor" if result.startswith("Blocked") else result[:160]
    if name == "find_free_time":
        return ", ".join(r[11:] for r in result) or "boş saat yok"
    if name == "read_health":
        return f"hazırlık skoru {result['readiness']}"
    return f"{len(result)} {'etkinlik' if name == 'read_calendar' else 'parça'}"


def second_try(messages: list) -> list:
    """Model, eski cevaplarındaki "taşıdım" cümlesini taklit edip araç çağırmayabiliyor. İkinci denemede eski konuşmayı düz
    yazı olarak görür; bu mesajda çağırdığı araçlar ve sonuçları aynen kalır."""
    last = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    earlier = "\n".join(f"{'User' if isinstance(m, HumanMessage) else 'You'}: {text_of(m)}" for m in messages[:last])
    return [HumanMessage(NOTHING_DONE.format(earlier=earlier or "-", text=text_of(messages[last]))), *messages[last + 1:]]


def claims(text: str) -> bool:
    """Bir iş yaptığını mı söylüyor? ("ekledim", "hemen not ediyorum")"""
    return bool(DONE.search(text) or DOING.search(text))


def changed(messages: list) -> bool:
    """Bu mesajda takvimi, menüyü, hafızayı ya da kayıtları değiştiren bir araç işini yaptı mı?"""
    return any(isinstance(m, ToolMessage) and m.name not in READ_ONLY and not str(m.content).startswith("Error")
               for m in messages)


def check_answer(text: str, messages: list, actions: list, known: list, asked: bool) -> str:
    """Modelin son cevabı araçların gerçekten yaptığıyla uyuşuyor mu? Uyuşmuyorsa cevabı kod yazar.
    known: profil ve hatıralar; asked: kullanıcı iş istemedi, sordu ya da sohbet etti ("hakkımda ne biliyorsun?")."""
    facts = {"seen": [str(m.content) for m in messages], "known": known}
    text = re.sub(r"\b(\d{1,2})\.(\d{2})\b", r"\1:\2", text.replace("**", ""))     # 20.00 -> 20:00
    # Araçların sonucunda ve hafızada olmayan bir sayı söyleyen cümle silinir. Sohbette yalnız kullanıcı hakkındaki
    # sayılara bakılır: "bir yumurtada 6 gram protein var" genel bilgidir, "dün 6 saat uyudun" değildir.
    lines = [" ".join(s for s in re.split(r"(?<=[.!?])\s+", line.rstrip())
                      if grounded(s, facts) or asked and not invented(s, facts)) for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    tool_worked = any(isinstance(m, ToolMessage) and not str(m.content).startswith("Error") for m in messages)
    # Menü değiştiyse cevap yeni yemekleri aynen saymalı: ekrandaki menüyle sohbet birbirini tutsun
    dishes = [ch["new"]["dish"] for i, _ in actions for ch in db.get_action(i)["payload"].get("changes", []) if "slot" in ch]
    # İş istendiyse "yaptım" diyebilmesi için bir şeyi gerçekten değiştirmiş olmalı; takvime bakmış olması yetmez
    honest = tool_worked or not CHANGED.search(text) if asked else changed(messages) or not claims(text)
    if text and all(d.lower() in text.lower() for d in dishes) and honest:
        return text
    done = [capitalize(clock.relative(summary, clock.today())) for _, summary in actions]
    return f"Tamam. {'. '.join(done)}." if done else NO_ANSWER if asked else FAILED
