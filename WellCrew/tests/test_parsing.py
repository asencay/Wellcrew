from wellcrew.agents import log_agent
from wellcrew.evaluation.logging_eval import SAMPLE_TEST, COLUMNS, score_case
from wellcrew.rule_parser import fake_CheckinParse, fake_FeedbackRule, fake_Intent


def test_logging_baseline_parses_sample_sentences(llm):
    cases = {}
    for row in SAMPLE_TEST:
        r = dict(zip(COLUMNS, row))
        c = cases.setdefault(r["id"], {"sentence": r["sentence"], "type": r["type"], "day_offset": r["day_offset"],
                                       "meal": r["meal"], "items": []})
        if r["name"]:
            c["items"].append({"name": r["name"], **{f: r[f] for f in
                                                     ["weight_kg", "sets", "reps", "duration_min", "distance_km",
                                                      "amount"]}})
    for c in cases.values():
        ok, total, errors = score_case(c, log_agent.parse(c["sentence"], llm))
        assert ok == total, (c["sentence"], errors)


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
    assert fake_FeedbackRule("sabah 9'dan önce koyma") == {"rule_type": "earliest_hour", "value": "9"}
    assert fake_FeedbackRule("çarşamba derslerim var")["value"] == "2"
