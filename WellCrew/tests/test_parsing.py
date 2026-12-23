from wellcrew.agents import log_agent
from wellcrew.rule_parser import fake_CheckinParse, fake_FeedbackRule, fake_Intent


def test_log_agent_reads_workouts_and_meals(llm):
    e = log_agent.parse("Bugün bench press 60 kg 3x8 yaptım", llm)
    x = e.exercises[0]
    assert (e.type, x.name, x.weight_kg, x.sets, x.reps) == ("workout", "bench press", 60, 3, 8)
    e = log_agent.parse("Dün 5 km koştum", llm)
    assert (e.day_offset, e.exercises[0].distance_km) == (-1, 5)
    e = log_agent.parse("Öğlen mercimek çorbası içtim", llm)
    assert (e.type, e.meal, e.foods[0].name) == ("meal", "lunch", "mercimek çorbası")
    assert log_agent.parse("Yarın spora gitmeyi düşünüyorum", llm).type == "other"


def test_missing_info_question(llm):
    e = log_agent.parse("Bugün squat yaptım", llm)
    assert "set" in log_agent.find_missing(e)


def test_intent_routing():
    assert fake_Intent("Günde ne kadar protein almalıyım?")["intent"] == "question"
    assert fake_Intent("Bacaklarım ağrıyor")["intent"] == "checkin"
    assert fake_Intent("bench press 60 kg 3x8 yaptım")["intent"] == "log"
    assert fake_Intent("haftamı planla")["intent"] == "plan"


def test_checkin_and_feedback_rules():
    assert fake_CheckinParse("Bacaklarım çok ağrıyor, biraz stresliyim") == {"soreness": 5, "stress": 3, "mood": None}
    assert fake_FeedbackRule("sabah 9'dan önce koyma") == {"rule_type": "earliest_hour", "value": "9", "weekday": None}
    assert fake_FeedbackRule("pazartesi akşamları futbol oynuyorum") == {"rule_type": "avoid_slot", "value": "evening",
                                                                          "weekday": 0}
    assert fake_FeedbackRule("çarşamba derslerim var")["value"] == "2"
