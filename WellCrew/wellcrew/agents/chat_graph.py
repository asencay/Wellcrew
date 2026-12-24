"""Sohbet grafı. LangGraph'ta iş akışı bir graf olarak yazılır: düğümler (node) adımlardır, oklar (edge) sıradır.
Her düğüm ortak durumu (state) okur ve değiştirdiği alanları döndürür.

safety_scan -> router -> uzman düğümlerden biri -> safety_review
                      -> agent <-> tools (araç kullanan ajanın döngüsü) -> safety_review
Acil bir belirti yazılmışsa: safety_scan -> emergency (başka hiçbir ajan çalışmaz)
"""
import operator
import re
from datetime import date, timedelta
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from .. import clock, db, rule_parser
from ..clock import nice_date, nice_time
from ..services import learning
from . import (assistant, clashes, data_agent, explain, insight, knowledge, limits, log_agent, meaning, nutrition, recovery,
               router, safety)
from .calendar_agent import CalendarAgent

HELP = ("Kendi verilerini sorabilirsin ('dün kaç adım attım?', 'bu hafta nasıl uyudum?'), yaptığın antrenmanı ya da "
        "yediğini yazabilirsin ('squat 80 kg 5x5 yaptım', 'öğlen mercimek çorbası içtim'), nasıl hissettiğini "
        "söyleyebilirsin ('bacaklarım çok ağrıyor'), benden bir iş isteyebilirsin ('yarınki antrenmanı akşam 8'e al', "
        "'bugünün menüsünü değiştir') "
        "ya da soru sorabilirsin ('günde ne kadar protein almalıyım?'). 'Haftamı planla' dersen haftalık planı "
        "hazırlarım.")
THANKS = re.compile(r"teşekkür|sağ ?ol|eyvallah")


class ChatState(TypedDict, total=False):
    text: str                                       # kullanıcının mesajı
    today: str
    messages: Annotated[list, add_messages]         # kısa süreli hafıza: son mesajlar + ajanın araç çağrıları
    safety: dict
    intent: str
    topic: str
    want: dict
    reply: str
    sources: list
    action_ids: Annotated[list, operator.add]       # yapılan değişiklikler (geri alınabilir)
    trace: Annotated[list, operator.add]            # ajan günlüğüne yazılacak satırlar


def build(tb, llm, today: date, store=None):
    day = today.isoformat()
    agent_node, tools_node = assistant.build_nodes(tb, llm, today)

    def safety_scan(s):
        r = safety.screen(s["text"], llm)
        msg = f"ACİL İŞARET: {r['reason']}" if r["red_flag"] else "acil durum işareti yok"
        return {"safety": r, "trace": [f"Güvenlik denetçisi mesajı taradı ({r['method']} ile): {msg}."]}

    def emergency(s):
        calendar = CalendarAgent(tb, "guvenlik", day)
        todays = calendar.training_events(day, day)
        ids = []
        if todays:
            changes = [(e, {"intensity": "iptal", "title": "İPTAL: " + e["title"]}) for e in todays]
            ids.append(calendar.change_many(changes, f"Bugünkü {len(todays)} antrenmanı iptal ettim",
                                            f"Mesajında acil uyarı işareti vardı: {s['safety']['reason']}."))
        return {"reply": safety.stop_message(s["safety"]["reason"], bool(todays)), "action_ids": ids,
                "trace": [f"Güvenlik denetçisi diğer ajanları durdurdu; bugünkü {len(todays)} antrenmanı iptal etti."]}

    def route(s):
        return router.route(s["text"], llm)

    # --- uzmanlar ---------------------------------------------------------------------------------------

    def why(s):
        if explain.WHY.search(rule_parser.lower(s["text"])):
            return {"reply": explain.explain_last(s["text"], today),
                    "trace": ["Baş Koç: son kararının gerekçesini eylem kaydından okudu (sayılar ölçümlerden, kodla)."]}
        return {"reply": explain.changes(s["text"], today), "trace": ["Baş Koç: yaptığı işleri eylem kaydından okudu."]}

    def injury(s):
        area = s["want"]["area"]
        r = limits.report(area, tb, today) if s["want"]["op"] == "add" else limits.healed(area)
        return {**r, "trace": [f"Antrenman ajanı: {area} için programı uyarladı ({len(r['action_ids'])} değişiklik)."]}

    def meaning_node(s):
        return {"reply": meaning.answer(s["want"]["metrics"], today),
                "trace": ["Baş Koç: ölçümün tanımını ve varsa son değerini yazdı."]}

    def data(s):
        r = data_agent.answer(s["text"], tb, today, s["want"] or None)
        what = ", ".join(r["metrics"]) or r["kind"]
        return {"reply": r["reply"],
                "trace": [f"Veri ajanı: sağlık MCP sunucusundan ölçümleri okudu ({what}) ve cevabı kodla hesapladı."]}

    def insight_node(s):
        r = insight.answer(s["text"], tb, llm, today, s["want"])
        how = "yorumu dil modeli yazdı, sayılar kontrolden geçti" if r["used_model"] else "cevap kodla yazıldı"
        return {"reply": r["reply"], "sources": r.get("sources", []),
                "trace": [f"Veri ajanı: son {insight.DAYS} günün bütün verisini MCP ile okudu, eğilimleri kodla "
                          f"hesapladı (odak: {r['focus']}).", f"Baş Koç: {how}."]}

    def food(s):
        excluded = learning.constraints()["exclude_foods"]
        if nutrition.meal_question(s["text"]):                    # "bugün ne yesem?"
            r = nutrition.meal_suggestions(s["text"], tb, day, excluded,
                                           plan=db.get_plan(clock.monday_of(today).isoformat()), hour=clock.now().hour)
            what = "kalan öğünler için hedefe uygun yemek önerdi"
        elif not nutrition.food_question(s["text"]):              # "protein için ne yesem?"
            r = nutrition.protein_suggestions(tb, day, excluded)
            what = "eksik proteine göre hazır yiyecek önerdi"
        else:                                                     # "çiğ köfte yesem mi?"
            r = nutrition.food_advice(s["text"], tb, day)
            what = "yiyeceğin kalorisini bugünkü hedefle karşılaştırdı"
        return {"reply": r["reply"], "trace": [f"Beslenme ajanı: {what} (hesap kodla)."]}

    def log(s):
        r = log_agent.handle(s["text"], tb, llm, today)
        return {"reply": r["reply"], "action_ids": r.get("action_ids", []),
                "trace": [f"Kayıt ajanı: {'kaydetti' if r['saved'] else 'kaydetmedi'}."]}

    def checkin(s):
        scores = {k: v for k, v in recovery.parse_checkin(s["text"], llm).items() if v is not None}
        if not scores:
            return {"reply": "Nasıl hissettiğini tam anlayamadım, o yüzden bir şey kaydetmedim. " + HELP,
                    "trace": ["Toparlanma ajanı: mesajda kas ağrısı, stres ya da enerji bilgisi bulamadı."]}
        old = tb.call("health", "get_checkin", day=day)["checkin"]
        merged = {k: scores.get(k, (old or {}).get(k)) for k in ("soreness", "stress", "mood")}
        offset = learning.constraints()["readiness_offset"]
        before = recovery.readiness(today, tb, offset)["score"]
        tb.call("health", "save_checkin", day=day, note=s["text"], **merged)
        r = recovery.readiness(today, tb, offset)
        given = [f"{label} {merged[key]}/5" for key, label in (("soreness", "kas ağrısı"), ("stress", "stres"),
                                                               ("mood", "enerji ve ruh hâli")) if merged.get(key)]
        saved = db.log_action("sohbet", "Toparlanma ajanı", "checkin", f"Nasıl hissettiğini not ettim: {', '.join(given)}",
                              "Sohbette sen yazdın.", {"day": day, "old": old, "week_of": day})
        reply = f"Durum bildirimini kaydettim: {', '.join(given)}. Bugünkü hazırlık skorun {r['score']}/100"
        reply += (f" (bildiriminden önce {before}/100 idi; ana sayfada)." if before not in (None, r["score"])
                  else " (ana sayfada).")
        trace = [f"Toparlanma ajanı: durum bildirimini kaydetti, hazırlık skoru {r['score']}."]
        if not r["low"]:
            return {"reply": reply, "action_ids": [saved], "trace": trace}
        from .head_coach import morning                           # skor düştü: sabah kontrolü yeniden yapılır
        result = morning(today, tb, llm, force=True)
        reply += (" Bu yüzden " + "; ".join(result["done"]) + ". Beğenmezsen geri alabilirsin." if result["done"]
                  else " Bugün ağır bir antrenmanın yok; planın aynı kalıyor, kendini zorlama.")
        return {"reply": reply, "action_ids": result["action_ids"] or [saved],
                "trace": trace + ["Baş Koç: skor düşük olduğu için sabah kontrolünü yeniden çalıştırdı."]}

    def question(s):
        return knowledge.answer(s["text"], router.TOPIC_AGENT[s["topic"]], day, tb, llm)

    def plan(s):
        if explain.TRAIN_TODAY.search(rule_parser.fold(s["text"])):
            return {"reply": explain.train_today(today, tb),
                    "trace": ["Baş Koç: bugünün skoruna ve takvime bakıp cevabı yazdı (kodla)."]}
        if router.CLASH.search(rule_parser.fold(s["text"])):
            return {"reply": clashes.answer(tb, today),
                    "trace": ["Takvim ajanı: kullanıcının etkinlikleriyle çakışan antrenman var mı diye takvime baktı."]}
        if re.search(r"planla|plan yap|hazırla|çıkar", rule_parser.lower(s["text"])):
            from .head_coach import weekly
            result = weekly(today, tb, llm)
            return {"reply": result["summary"], "action_ids": result["action_ids"],
                    "trace": ["Baş Koç: haftalık planlamayı başlattı."]}
        asked = rule_parser.coming_day(s["text"], today)          # "cumartesi ne var?": yalnız o gün
        first, last = (asked, asked) if asked else (today, clock.monday_of(today) + timedelta(days=6))
        now = f"{clock.now():%Y-%m-%dT%H:%M}"
        events = [e for e in CalendarAgent(tb, "sohbet", day).events(first.isoformat(), last.isoformat())
                  if e["created_by_agent"] and e["intensity"] != "iptal" and e["end"][:16] > now]
        lines = [f"- {nice_time(e['start'])}: {e['title'].replace('WellCrew · ', '')}" for e in events]
        if asked:
            title, empty = f"Takvimine göre {nice_date(asked)} planın:", f"{nice_date(asked)} için planında bir şey yok."
        else:
            title = "Bu haftanın kalanı:"
            empty = "Bu hafta için takvimde WellCrew planı yok. 'Haftamı planla' yazarsan hazırlarım."
        return {"reply": "\n".join([title, *lines]) if lines else empty,
                "trace": [f"Takvim ajanı: takvimi okudu, {len(lines)} etkinlik buldu."]}

    def small_talk(s):
        # Serbest sohbette model saçmalayabiliyordu; alan dışı mesajlara sabit ve dürüst bir cevap verilir.
        t = rule_parser.lower(s["text"])
        if THANKS.search(t):
            reply = "Rica ederim! Başka bir şey olursa yaz."
        elif router.GREETING.search(t):
            reply = "Merhaba! " + HELP
        elif router.ABOUT.search(rule_parser.fold(s["text"])):
            reply = "Ben senin sağlık ve spor koçunum. " + HELP
        elif llm.is_fake:                                         # modele ulaşılamıyor, kurallar da anlamadı
            reply = f"{knowledge.OFFLINE_REPLY} {HELP}"
        elif len(t.split()) <= 12 and not router.QUESTION_MARK.search(t):
            reply = "Bunu tam anlayamadım. " + HELP
        else:
            reply = ("Bu konu sağlık ve sporla ilgili değil, o yüzden yanlış bilgi vermemek için cevaplamıyorum. "
                     "Ben senin sağlık ve spor koçunum. " + HELP)
        return {"reply": reply, "trace": ["Baş Koç: sabit cevap verdi."]}

    def safety_review(s):
        checked = safety.review_reply(s.get("reply", ""))
        note = "değiştirmedi" if checked == s.get("reply") else "düzeltti"
        return {"reply": checked, "trace": [f"Güvenlik denetçisi cevabı kontrol etti ve {note}."]}

    # --- graf ---------------------------------------------------------------------------------------------

    experts = {"why": why, "injury": injury, "meaning": meaning_node, "insight": insight_node, "data": data,
               "log": log, "checkin": checkin, "food": food, "question": question, "plan": plan,
               "small_talk": small_talk}
    g = StateGraph(ChatState)
    g.add_node("safety_scan", safety_scan)
    g.add_node("emergency", emergency)
    g.add_node("router", route)
    g.add_node("agent", agent_node)
    g.add_node("tools", tools_node)
    g.add_node("safety_review", safety_review)
    g.add_edge(START, "safety_scan")
    g.add_conditional_edges("safety_scan", lambda s: "emergency" if s["safety"]["red_flag"] else "router",
                            ["emergency", "router"])
    g.add_edge("emergency", END)
    for name, node in experts.items():
        g.add_node(name, node)
        g.add_edge(name, "safety_review")
    g.add_conditional_edges("router", lambda s: router.ROUTES[s["intent"]][0], [*experts, "agent"])
    g.add_conditional_edges("agent", assistant.next_step, ["tools", "safety_review"])       # düşün -> yap
    g.add_edge("tools", "agent")                                                            # sonucu gör -> düşün
    g.add_edge("safety_review", END)
    return g.compile(store=store)
