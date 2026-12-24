"""'Bugün ne yesem?' sorusu: kalan öğünler için somut yemek önerisi (menüden ya da yemek tablosundan, hesap kodla)."""
from wellcrew import catalog, db
from wellcrew.agents import head_coach, nutrition
from wellcrew.services import demo_data

DAY = "2026-03-10"


def test_meal_question_is_told_apart_from_other_food_questions():
    for msg in ("Bugün ne yesem?", "akşama ne yemek yapsam", "Ne yiyeyim şimdi?", "Bugünkü menüm ne?"):
        assert nutrition.meal_question(msg), msg
    for msg in ("Lahmacun yesem mi?", "Protein için ne yesem?", "Günde ne kadar protein almalıyım?",
                "Kreatin önerir misin?", "Bugün 2 yumurta yedim"):
        assert not nutrition.meal_question(msg), msg
    assert nutrition.food_question("Lahmacun yiyim mi?") == "lahmacun"


def test_without_a_plan_it_picks_dishes_for_the_meals_left(tb):
    r = nutrition.meal_suggestions("Bugün ne yesem?", tb, DAY, hour=8)
    assert [x["slot"] for x in r["picks"]] == ["breakfast", "lunch", "dinner", "snack"]
    assert not r["from_plan"] and " Önerim:" in r["reply"]
    assert "henüz öğün kaydetmemişsin" in r["reply"] and "- Kahvaltı: " in r["reply"]
    for x in r["picks"]:
        assert catalog.DISHES[x["dish"]]["slot"] == x["slot"]
        assert f"{x['dish']} ({x['kcal']} kcal, {x['protein_g']} g protein)" in r["reply"]
    total = sum(x["kcal"] for x in r["picks"])
    assert f"günü yaklaşık {total} kcal" in r["reply"]


def test_eaten_meals_and_the_time_of_day_are_taken_into_account(tb):
    db.add_meal(DAY, "breakfast", "yumurta", kcal=400, protein_g=25)
    r = nutrition.meal_suggestions("ne yiyeyim", tb, DAY, hour=12)
    assert [x["slot"] for x in r["picks"]] == ["lunch", "dinner", "snack"]
    assert "Bugün şimdiye kadar 400 kcal ve 25 g protein kaydettin" in r["reply"]
    r = nutrition.meal_suggestions("ne yiyeyim", tb, DAY, hour=18)
    assert [x["slot"] for x in r["picks"]] == ["dinner", "snack"]
    r = nutrition.meal_suggestions("Akşam ne yesem?", tb, DAY, hour=8)
    assert [x["slot"] for x in r["picks"]] == ["dinner"]
    left = r["picks"][0]
    assert "bugün hedefine " in r["reply"] and f"bu öğün {left['kcal']} kcal." in r["reply"]
    assert "günü yaklaşık" not in r["reply"]           # tek öğün sorulunca gün toplamı yazılmaz


def test_reached_target_gets_only_a_light_snack(tb):
    db.add_meal(DAY, "ogle", "tavuk göğsü", kcal=4000, protein_g=150)
    r = nutrition.meal_suggestions("Bugün ne yesem?", tb, DAY, hour=13)
    assert [x["slot"] for x in r["picks"]] == ["snack"]
    assert "Kalori hedefine ulaşmışsın" in r["reply"]


def test_planned_menu_comes_first_and_disliked_dishes_are_skipped(tb):
    menu_day = {"date": DAY, "meals": {
        "breakfast": {"dish": "Menemen ve tam buğday ekmeği", "scale": 1.2, "kcal": 450, "protein_g": 26.2},
        "lunch": {"dish": "Tavuklu bulgur pilavı ve salata", "scale": 1.2, "kcal": 690, "protein_g": 54.2},
        "dinner": {"dish": "Fırında somon ve sebze", "scale": 1.2, "kcal": 638, "protein_g": 40.4}}}
    plan = {"nutrition": {"menu": [menu_day]}}
    r = nutrition.meal_suggestions("Bugün ne yesem?", tb, DAY, plan=plan, hour=8)
    assert r["from_plan"] and "Bugünkü menünden önerim:" in r["reply"] and "menünü hemen değiştireyim" in r["reply"]
    assert "- Öğle: Tavuklu bulgur pilavı ve salata (690 kcal, 54 g protein)" in r["reply"]
    r = nutrition.meal_suggestions("Bugün ne yesem?", tb, DAY, excluded={"somon"}, plan=plan, hour=8)
    dinner = next(x for x in r["picks"] if x["slot"] == "dinner")
    assert dinner["dish"] != "Fırında somon ve sebze" and not r["from_plan"]


def test_chat_answers_what_to_eat_with_meals_not_general_text(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("Bugün ne yesem?", tb, llm)
    assert s["intent"] == "food"
    assert "- Kahvaltı: " in s["reply"] and "kcal" in s["reply"]
    assert "genel bilgidir" not in s["reply"]
    assert any("Beslenme ajanı" in t and "yemek önerdi" in t for t in s["trace"])
