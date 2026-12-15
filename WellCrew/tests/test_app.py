"""Arayüz testleri: her sayfa hatasız açılıyor mu, Bugün sayfasındaki sohbet ve koçun kartı çalışıyor mu, sohbette
yazılan antrenman Kayıtlar sayfasında görünüyor mu, takvim koçun taşıdığı antrenmanı doğru çiziyor mu."""
from datetime import timedelta

import pytest
from streamlit.testing.v1 import AppTest

from wellcrew import clock, db
from wellcrew.services import demo_data

PAGES = ["today_page", "calendar_page", "records_page", "settings_page"]


def _page(name):
    """Tek bir sayfayı çalıştıran küçük betik (AppTest bu fonksiyonun kodunu ayrı bir uygulama gibi çalıştırır)."""
    from wellcrew import db
    from wellcrew.ui import pages, style
    db.init_db()
    style.inject()
    getattr(pages, name)()


def _html(at) -> str:
    return " ".join(str(e.proto) for kind in ("markdown", "html") for e in at.get(kind))


def test_app_opens_on_today_page_and_chat_answers(tb, llm):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    at = AppTest.from_file("../app.py", default_timeout=120)
    at.run()
    assert not at.exception
    html = _html(at)
    assert "ÖRNEK VERİ" in html                       # örnek veri olduğu her sayfada yazıyor
    assert "Koçun haftalık planı" in html             # koçun kartı açılışta pazar günkü planı gösteriyor
    assert "Son işte ajanlar" not in html             # ajanların ayrıntısı ana ekranda yok (Ayarlar > Ajanlar'da)
    # sohbet ilk açılan sayfada, balona basmadan yazılabiliyor
    at.chat_input(key="wc_chat_input").set_value("Dün kaç adım attım?").run()
    assert not at.exception
    answer = db.chat_history(5)[-1]["content"]
    assert "adım" in answer and "Not ettim" not in answer
    run = db.get_setting("last_run")                  # Ayarlar > Ajanlar: hangi ajanların ne yaptığı
    assert run["what"] == "Sohbet" and any(line.startswith("Veri ajanı") for line in run["trace"])


def test_morning_check_from_coach_card_then_approve(tb, llm):
    """Sunumdaki akış: koçun kartında 'Sabah kontrolünü yap', karar kartta kısa bir cümle, sonra Onayla."""
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    at = AppTest.from_function(_page, args=("today_page",), default_timeout=120)
    at.run()
    at.button(key="coach_run").click().run()
    assert not at.exception
    html = _html(at)
    # tarih kartta 'yarın' diye yazıyor; gerekçe (HRV) cümlenin başında
    assert "HRV&#x27;n normalin altında. Alt vücut A antrenmanını yarın 16:30 saatine taşıdım." in html \
        or "HRV'n normalin altında. Alt vücut A antrenmanını yarın 16:30 saatine taşıdım." in html
    at.button(key="coach_ok").click().run()
    assert not at.exception
    assert "Onayladın" in _html(at)
    assert db.get_setting("koc_onay")["id"] == db.list_notifications(1)[0]["id"]


def test_agents_tab_shows_last_job(tb, llm):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    at = AppTest.from_function(_page, args=("settings_page",), default_timeout=120)
    at.run()
    assert not at.exception
    html = _html(at)
    assert "Son iş:</b> Haftalık plan" in html and "wc-agent on" in html


def test_logged_workout_shows_on_records_page(tb, llm):
    at = AppTest.from_function(_page, args=("today_page",), default_timeout=120)
    at.run()
    at.chat_input(key="wc_chat_input").set_value("Bugün bench press 60 kg 3x8 yaptım").run()
    assert not at.exception
    reply = db.chat_history(5)[-1]["content"]
    assert "Kaydettim" in reply and "Kayıtlar sayfasında" in reply
    records = AppTest.from_function(_page, args=("records_page",), default_timeout=120)
    records.run()
    assert not records.exception
    html = _html(records)
    assert "Bench press" in html and "60 kg · 3×8" in html and "sohbetten" in html


def test_calendar_grid_shows_moved_workout(tb, llm):
    """Sabah kontrolü ağır antrenmanı taşıyınca takvimde yeni saatinde 'taşındı' yazar, eski yeri kesikli kalır."""
    from wellcrew.agents import head_coach
    from wellcrew.ui import pages
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    today = clock.today()
    head_coach.morning(today, tb, llm, force=True)
    monday = clock.monday_of(today)
    events = tb.call("calendar", "list_events", start=monday.isoformat(),
                     end=(monday + timedelta(days=6)).isoformat())["events"]
    moves = pages.week_moves(monday)
    assert len(moves) == 1
    html = pages.week_grid(events, monday, today, today, moves)
    assert "wc-cal-ghost" in html and "Eski saati. Koç bu antrenmanı" in html   # eski yer kesikli, adı üstü çizili
    assert "16:30 · <em>taşındı</em>" in html
    assert html.count('class="wc-cal-dh') == 7 and "wc-cal-dh today sel" in html


def test_overlapping_events_sit_side_by_side():
    from wellcrew.ui.pages import lanes
    assert lanes([(9, 10), (9.5, 11), (11, 12)]) == [(0, 2), (1, 2), (0, 1)]
    assert lanes([(18, 19)]) == [(0, 1)]
    assert lanes([]) == []


@pytest.mark.parametrize("view", ["antrenman", "ogun", "olcum"])
def test_records_views_with_sample_data(tb, llm, view):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    at = AppTest.from_function(_page, args=("records_page",), default_timeout=120)
    at.session_state["rec_view"] = view
    at.run()
    assert not at.exception, at.exception
    html = _html(at)
    marker = {"antrenman": "antrenman günü", "ogun": "Günlük kalori", "olcum": "Dinlenik nabız"}[view]
    assert marker in html


@pytest.mark.parametrize("name", PAGES)
def test_pages_with_sample_data(tb, llm, name):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    at = AppTest.from_function(_page, args=(name,), default_timeout=120)
    at.run()
    assert not at.exception, at.exception


@pytest.mark.parametrize("name", PAGES)
def test_pages_without_any_data(name):
    """İlk açılışta (hiç veri yokken) sayfalar boş durumu anlatmalı, hata vermemeli."""
    at = AppTest.from_function(_page, args=(name,), default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    if name == "settings_page":
        assert "henüz gelmedi" in _html(at)          # Ayarlar > Telefon: hangi veri gelmedi
    if name == "records_page":
        assert "antrenman kaydı yok" in _html(at)
    if name == "today_page":
        assert "Bugünkü kontrol henüz yapılmadı." in _html(at)


def test_morning_message_in_chat_is_short(tb, llm):
    """Sohbete sabah kontrolünün kısa hali gider; uzun hali (nedenler, liste) koçun kartında ve bildirimde kalır."""
    from wellcrew.agents import head_coach
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    head_coach.morning(clock.today(), tb, llm, force=True)
    said = db.chat_history(5)[-1]["content"]
    assert said.startswith("Günaydın! Hazırlık skorun") and "taşıdım" in said
    assert "Yaptıklarım" not in said and "\n" not in said
    assert "Yaptıklarım" in db.list_notifications(1)[0]["text"]


def test_records_show_last_four_days_then_older(tb, llm):
    """Kayıtlar yazıyla dolmasın: son dört gün kart, daha eskiler açılır bölümde."""
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    at = AppTest.from_function(_page, args=("records_page",), default_timeout=120)
    at.run()
    assert not at.exception
    labels = [e.label for e in at.expander]
    assert any(label.startswith("Daha eski antrenmanlar") for label in labels)
    # 4 kart üstte + 5 gün açılır bölümde (örnek veride son 14 günde 9 antrenman günü); \" : proto metnindeki tırnak
    assert _html(at).count('class=\\"wc-dcard-head') == 9
