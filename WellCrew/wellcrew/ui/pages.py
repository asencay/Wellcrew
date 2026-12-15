"""WellCrew'un dört sayfası: Bugün (ilk açılan sayfa), Takvim, Kayıtlar ve Ayarlar.

- Bugün: üstte koçun kartı (hazırlık halkası ve koçun bugünkü kararı), altında dört ölçüm ve gelişim grafiği;
  sağda sayfa boyunca koçla sohbet. Pencerenin tamamını kullanır.
- Takvim: haftanın saatli takvimi (koçun eklediği antrenmanlar mavi, koçun taşıdığı antrenmanın eski saati kesikli
  çizgiyle) ve seçilen günün programı, antrenmanı ve menüsü.
- Kayıtlar: sohbette yazılan antrenman ve öğünler, telefondan gelen ölçümler; yazı yerine kart ve grafik.
- Ayarlar: profil, telefon, ajanlar (son işte hangi ajanın ne yaptığı), öğrenme ve sistem.
Sayılar sağlık MCP sunucusundan okunur (ajanların gördüğü veriyle aynı). Örnek veri modunda sayfaların üstünde
"ÖRNEK VERİ" yazar; örnek veri modu kapalıyken örnek kayıtlar hiçbir yerde gösterilmez.
"""
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from statistics import mean

import pandas as pd
import streamlit as st

from .. import clock, config, db
from ..agents import head_coach, recovery
from ..catalog import MEAL_SLOTS
from ..clock import MONTHS, WEEKDAYS, nice_date
from ..llm import FakeLLM, get_llm
from ..metrics import BY_KEY, METRICS, fmt, fmt_hours, shortcut_description
from ..services import actions, demo_data, learning, plan_edits
from ..services.calendar import backend_name
from ..toolbox import get_toolbox
from . import chat
from . import dashboard as dash
from . import widgets as w
from .tokens import C, COACH_STATUS, metric_color, rgba, status_color

GOALS = {"kas": "Kas kazanmak", "kilo_ver": "Kilo vermek", "kondisyon": "Kondisyon", "koru": "Kilomu korumak"}
PAGES = {}
SHORT_MONTHS = [m[:3] for m in MONTHS]
DAY_SHORT = dash.DAY_NAMES                       # Pzt, Sal, Çar ...


# =============================================================================================
# Ortak: servisler, dil modeli, sayfa listesi
# =============================================================================================

@st.cache_resource
def _services():
    """MCP sunucularını ve zamanlayıcıyı bir kez başlatır."""
    from .. import scheduler
    tb = get_toolbox()
    scheduler.start_background()
    return tb


def _pick_llm():
    """Model hazırsa (Ollama'da ya da bulut API'sinde) gerçek modeli, değilse kural tabanlı yedeği kullanır."""
    if config.FAKE_LLM or db.get_setting("force_fake_llm", False):
        return FakeLLM(), {"fake": True, "reason": "Ayarlardan kural tabanlı mod seçili."}
    cached = st.session_state.get("llm_status")
    if not cached or time.time() - cached[0] > 30:
        real = get_llm(db.get_setting("model") or None)
        cached = (time.time(), real.status())
        st.session_state["llm_status"] = cached
    status = cached[1]
    if (status.get("ollama") or status.get("api")) and status.get("model"):
        return get_llm(db.get_setting("model") or None), status
    if config.LLM_PROVIDER == "api":
        reason = ("Bulut modeline ulaşılamadı: " + status.get("error", "") if not status.get("api")
                  else f"{config.API_MODEL} modeli API'de bulunamadı.")
    else:
        reason = ("Ollama çalışmıyor." if not status.get("ollama")
                  else "Model indirilmemiş (kurulum.bat'ı çalıştır).")
    return FakeLLM(), {**status, "fake": True, "reason": reason}


def context():
    """Sayfaların ortak parçaları: araç kutusu (MCP), dil modeli ve modelin durumu."""
    tb = _services()
    llm, status = _pick_llm()
    return tb, llm, status


def navigation():
    PAGES.update({
        "bugun": st.Page(today_page, title="Bugün", icon=":material/today:", default=True),
        "takvim": st.Page(calendar_page, title="Takvim", icon=":material/calendar_month:", url_path="takvim"),
        "kayitlar": st.Page(records_page, title="Kayıtlar", icon=":material/history:", url_path="kayitlar"),
        "ayarlar": st.Page(settings_page, title="Ayarlar", icon=":material/settings:", url_path="ayarlar"),
    })
    return st.navigation(list(PAGES.values()), position="top")


def _short(d) -> str:
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1]}"


def _short_tr(d) -> str:
    """'2026-11-17' -> '17 Kas'"""
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    return f"{d.day} {SHORT_MONTHS[d.month - 1]}"


def _sync_text() -> str | None:
    """Telefonun en son veri gönderdiği an, örneğin 'bugün 09:13' ya da '30 Ekim 21:00'."""
    from ..integrations.shortcuts_sync import last_phone_time
    ts = last_phone_time()
    if not ts:
        return None
    when = "bugün" if ts[:10] == date.today().isoformat() else _short(ts[:10])
    return f"{when} {ts[11:16]}"


def _val(key: str, v) -> str:
    m = BY_KEY[key]
    return fmt_hours(v) if key == "sleep_hours" else f"{fmt(v, m.decimals)} {m.unit}"


def _metrics(tb, today: date, days: int = 95) -> list[dict]:
    return tb.call("health", "get_metrics", start=(today - timedelta(days=days)).isoformat(),
                   end=today.isoformat())["items"]


def show(body: str, where=None, anim: str = ""):
    """HTML parçasını ekrana basar. st.html SVG çizimlerini (halka, mini grafik, sütunlar) sildiği için
    st.markdown kullanılır. Boş satır HTML bloğunu böleceği için satır sonları boşluğa çevrilir.
    anim="wc-anim" verilirse içindeki animasyonlar oynar (sayfanın ilk çizimi)."""
    cls = f"wc-block {anim}".strip()
    (where or st).markdown(f'<div class="{cls}">{body}</div>'.replace("\n", " "), unsafe_allow_html=True)


def header(title: str, subtitle: str = ""):
    """Sayfanın üstü: başlık ve tek satırlık bilgi. Örnek veri modunda 'ÖRNEK VERİ' etiketi, değilse telefondan
    son verinin geldiği an. Dil modeli ve takvim bilgisi kullanıcıyı ilgilendirmediği için Ayarlar > Sistem'de."""
    bits = [f"<span>{subtitle}</span>"] if subtitle else []
    if db.demo_mode():
        bits.append('<span class="wc-tagdemo">ÖRNEK VERİ</span><span>bu sayılar gerçek değil</span>')
    else:
        sync = _sync_text()
        bits.append(f'<span class="wc-sync">{w.ic("smartphone")}'
                    + (f"Telefondan son veri {sync}" if sync else "iPhone henüz bağlanmadı") + "</span>")
    show(f'<div class="wc-head"><div class="wc-h1">{title}</div><div class="wc-date">{"".join(bits)}</div></div>')
    if st.session_state.get("toast"):
        st.toast(st.session_state.pop("toast"), icon=":material/check_circle:")


def run_and_remember(what: str, fn, *args, **kwargs):
    """Bir iş akışını çalıştırır; ajanların adımlarını Ayarlar > Ajanlar için saklar."""
    r = fn(*args, **kwargs)
    chat.remember(what, r.get("trace", []))
    return r


def first_visit(name: str) -> bool:
    """Sayfa bu ziyarette ilk kez mi çiziliyor? Animasyonlar yalnız o zaman oynar: sayfa açılınca ya da başka
    sayfadan dönünce evet, aynı sayfada bir düğmeye basınca hayır."""
    first = st.session_state.get("wc_seen") != name
    st.session_state["wc_seen"] = name
    return first


def _relative(text: str, today: date) -> str:
    """Koçun cümlesindeki bugünün ve yarının tarihini 'bugün' ve 'yarın' yapar ('25 Kasım Çarşamba 16:30' ->
    'yarın 16:30'); kartta cümle kısa dursun."""
    for d, word in ((today, "bugün"), (today + timedelta(days=1), "yarın")):
        text = text.replace(nice_date(d), word)
    return text


def banners():
    """Gerçek veriyle çalışırken gereken iki uyarı, tek satır: eski örnek veri ve onaylanmamış profil.
    Örnek veri modunda gösterilmez (orada profil de örnek)."""
    if db.demo_mode():
        return
    if demo_data.leftovers():
        with st.container(key="card_banner_demo"):
            a, b = st.columns([4, 1.2], vertical_alignment="center")
            show(f'<div class="wc-banner">{w.ic("eraser")}<div><b>Eski örnek veri duruyor.</b> Ekranda gösterilmiyor, '
                 "ama örnek veriyle yapılan eski planlar ve sohbet veritabanında kaldı.</div></div>", a)
            with b.popover("Örnek verileri temizle", width="stretch"):
                st.markdown("**Silinecekler:** örnek ölçümler, antrenman ve öğünler; koçun planları, yerel takvim, "
                            "eylem geçmişi, öğrenilen kurallar, sohbet ve durum bildirimleri.")
                st.markdown("**Kalacaklar:** telefondan ve Apple Health'ten gelen ölçümler, profilin ve ayarların.")
                st.caption("Silmeden önce veritabanının yedeği WellCrew/data/yedek klasörüne alınır.")
                if st.button("Evet, temizle", type="primary", key="clear_demo"):
                    _clear_demo()
    if not db.get_setting("profile_confirmed"):
        p = db.get_profile()
        with st.container(key="card_banner_profile"):
            a, b = st.columns([4, 1.2], vertical_alignment="center")
            show(f'<div class="wc-banner">{w.ic("user")}<div><b>Profilini kontrol et.</b> Kalori hedefin şu bilgilerle '
                 f"hesaplanıyor: yaş {p['age']}, boy {p['height_cm']} cm, hedef "
                 f"'{w.esc(GOALS.get(p['goal'], p['goal']))}'.</div></div>", a)
            if b.button("Profilimi aç", width="stretch", key="open_profile"):
                st.switch_page(PAGES["ayarlar"])


def _clear_demo():
    from ..integrations import shortcuts_sync
    res = demo_data.clear()
    shortcuts_sync.import_new(force=True)
    st.session_state["toast"] = f"Örnek veriler temizlendi. Yedek: {res['backup']}"
    st.rerun()


# =============================================================================================
# Bugün: koçun kartı (hazırlık ve koçun kararı), dört ölçüm, gelişim; sağda sohbet
# =============================================================================================

PART_NAMES = {"hrv": "HRV", "rhr": "Dinlenik nabız", "sleep": "Uyku", "checkin": "Durum"}
STATE_WORDS = {"low": "Düşük", "mid": "Orta", "good": "İyi"}


def today_page():
    tb, llm, _ = context()
    today = clock.today()
    anim = "wc-anim" if first_visit("bugun") else ""
    hour = clock.now().hour
    hello = ("İyi geceler" if hour < 5 or hour >= 23 else "Günaydın" if hour < 12 else "İyi günler" if hour < 18
             else "İyi akşamlar")
    name = w.esc(db.get_profile().get("name") or "")
    header(f"{hello}, {name}" if name else hello, nice_date(today))
    banners()
    chat.warm_up(llm)
    main, side = st.columns([1.65, 1], gap="medium")
    with side:
        chat.panel(tb, llm)
    with main:
        # Sohbet bir şey değiştirmiş olabilir (ör. durum bildirimi sabah kontrolünü çalıştırır); bu yüzden kart
        # sohbetten sonra okunur.
        cons = learning.constraints()
        rows = _metrics(tb, today)
        ready = recovery.readiness(today, tb, cons["readiness_offset"])
        coach_card(tb, llm, today, cons, ready, anim)
        show(body_tiles(rows, today), anim=anim)
        trend_card(rows, today, ready, anim)


# --- Koçun kartı ---------------------------------------------------------------------------------

def _ready_kind(r: dict) -> str | None:
    if r["score"] is None:
        return None
    return "low" if r["low"] else "mid" if r["score"] < 65 else "good"


def hero_ring(r: dict) -> str:
    """Koç kartının solundaki hazırlık halkası (koyu zemin için açık tonlar). Dilimlerin üzerine gelince her
    parçanın puanı ve skordaki payı görünür."""
    segs = [(PART_NAMES[k], share, v, status_color(v, dark=True)) for k, share, v in dash.ring_segments(r["parts"])]
    kind = _ready_kind(r)
    if kind is None:
        center, label, state = '<span class="wc-score wc-none">–</span>', "Hazırlık skoru henüz yok", \
            "<b>Veri bekleniyor</b>"
    else:
        score = r["score"]
        center = (f'<span class="wc-score wc-count" style="--to:{score}" aria-hidden="true"></span>'
                  f'<span class="wc-sr">{score}</span>')
        label = f"Hazırlık {score}/100, {STATE_WORDS[kind].lower()}"
        state = f'<i class="{kind}"></i><b>{STATE_WORDS[kind]}</b><span>eşik {r["threshold"]}</span>'
    return (f'<div class="wc-hring"><div class="wc-ringwrap">{w.soft_ring(segs, label, track=COACH_STATUS["track"])}'
            f'<div class="wc-center">{center}<span class="wc-of">hazırlık</span></div></div>'
            f'<div class="wc-hstate">{state}</div></div>')


def _learning_line(r: dict) -> str:
    """İlk günlerde: koçun seni tanımak için kaç günlük geçmişi olduğu (HRV ve nabız o zaman skora girer)."""
    n = r.get("history_days", {}).get("hrv", recovery.MIN_HISTORY)
    if n >= recovery.MIN_HISTORY:
        return ""
    tip = (f"HRV ve dinlenik nabız {recovery.MIN_HISTORY} günlük geçmişle senin normalinle karşılaştırılır; o "
           "zamana kadar skora girmezler.")
    return (f'<div class="wc-hnote" title="{w.esc(tip)}">Koç seni tanıyor: {n}/{recovery.MIN_HISTORY} gün'
            f'<div class="wc-track thin"><div class="wc-fill" style="width:{100 * n / recovery.MIN_HISTORY:.0f}%">'
            "</div></div></div>")


def _eyebrow(icon_name: str, text: str) -> str:
    return f'<div class="wc-eyebrow">{w.ic(icon_name)}<span>{w.esc(text)}</span></div>'


def coach_card(tb, llm, today: date, cons: dict, ready: dict, anim: str):
    """Koçun kartı (sayfadaki tek koyu kart): solda hazırlık halkası, sağda koçun en son kararı ve en çok iki
    düğme. Kartta kararın uzun gerekçesi ve ajanların adımları yazmaz; kart sade kalsın diye. Bütün
    değişiklikler ve tek tek geri alma 'Koçun yaptıkları' penceresinde."""
    notes = db.list_notifications(1)
    note = notes[0] if notes else None
    dec = dash.decision(note, [db.get_action(i) for i in (note or {}).get("action_ids", [])])
    fresh = db.get_setting("last_morning") == today.isoformat()
    with st.container(key="card_coach"):
        left, right = st.columns([1, 3.4], gap="medium", vertical_alignment="center")
        with left:
            show(hero_ring(ready), anim=anim)
            text = "Durumunu güncelle" if "checkin" in ready["parts"] else "Nasıl hissediyorsun?"
            with st.popover(text, type="tertiary", icon=":material/sentiment_satisfied:", width="stretch"):
                checkin_form(tb, llm, today, cons)
        with right:
            _coach_body(tb, llm, today, dec, note, fresh, ready, anim)


def _coach_body(tb, llm, today: date, dec: dict | None, note: dict | None, fresh: bool, ready: dict, anim: str):
    learn = _learning_line(ready)
    if dec is None:
        show(_eyebrow("sunrise", "Koç") + '<div class="wc-decision">Bugünkü kontrol henüz yapılmadı.</div>'
             '<p class="wc-why">Her sabah 07:00\'den sonra hazırlığına bakarım; gerekirse antrenmanını taşır ya da '
             "hafifletirim.</p>" + learn, anim=anim)
        _coach_buttons(tb, llm, today, morning=True)
        return
    if dec["routine"] == "pazar":
        para = " ".join(dec["note"]["text"].split("\n\n")[0].split())
        head = head_coach.first_sentences(para, 1) or para      # başlık ilk cümle ("!" ya da "?" ile bitse de)
        acts = [a for a in [dec["primary"]] + dec["others"] if a["status"] == "done"]
        n_events = sum(1 for a in acts if a["action_type"] == "create_event")
        bits = [f"Takvimine {n_events} etkinlik ekledim"] if n_events else []
        if any(a["action_type"] == "create_tasks" for a in acts):
            bits.append("alışveriş listesini hazırladım")
        why = (" ve ".join(bits) + ".") if bits else ""
        if not fresh:
            why += " Bugünün kontrolü henüz yapılmadı."
        show(_eyebrow("sparkles", f"Koçun haftalık planı · {_short_tr(note['ts'])}")
             + f'<div class="wc-decision">{w.esc(head)}</div>'
             + (f'<p class="wc-why">{w.esc(why.strip())}</p>' if why.strip() else "") + learn, anim=anim)
        _coach_buttons(tb, llm, today, morning=not fresh, calendar=True)
        return
    when = ("Koçun bu sabahki " if fresh else "Koçun son ") + ("kontrolü" if dec["state"] == "none" else "kararı")
    when += "" if fresh else f" · {_short_tr(note['ts'])}"
    if dec["state"] == "none":
        title = ("Bugün planında değişiklik gerekmedi." if ready["score"] is not None
                 else "Bugün için ölçüm gelmedi, planın aynı kalıyor.")
        first = head_coach.first_sentences(note["text"].split("\n\n")[0].replace("Günaydın! ", ""), 1)
        show(_eyebrow("calendar-clock", when) + f'<div class="wc-decision">{title}</div>'
             + (f'<p class="wc-why">{w.esc(first)}</p>' if first else "") + learn, anim=anim)
        _coach_buttons(tb, llm, today, morning=not fresh)
        return
    p = dec["primary"]
    if dec["state"] == "undone":
        show(_eyebrow("calendar-clock", when)
             + f'<div class="wc-decision">Geri aldın: {w.esc(_relative(p["summary"], today))}.</div>'
             '<p class="wc-why">Planın eski hâline döndü. Nedenini not ettim; bir dahakine buna göre karar '
             "veririm.</p>" + learn, anim=anim)
        _coach_buttons(tb, llm, today, morning=not fresh)
        return
    lead = dash.lead(ready) if fresh else None
    title = (f"{lead[1]} " if lead else "") + w.cap(_relative(p["summary"], today)) + "."
    also = "".join(f'<div class="wc-also">{w.ic("plus" if a["action_type"] == "create_event" else "arrow-right")}'
                   f'<span>{w.esc(w.cap(_relative(a["summary"], today)))}.</span></div>' for a in dec["others"][:2])
    show(_eyebrow("calendar-clock", when) + f'<div class="wc-decision">{w.esc(title)}</div>{also}' + learn,
         anim=anim)
    if not fresh:
        _coach_buttons(tb, llm, today, morning=True)
        return
    if db.get_setting("koc_onay") == {"id": note["id"], "ts": note["ts"]}:
        show(f'<div class="wc-coach-done">{w.ic("circle-check")}<span>Onayladın, plan böyle kalıyor.</span></div>')
        _coach_buttons(tb, llm, today)
        return
    _coach_buttons(tb, llm, today, decide=(p, note))


def _coach_buttons(tb, llm, today: date, morning: bool = False, calendar: bool = False, decide=None):
    """Koç kartının düğmeleri, yan yana: Onayla ve Geri al (karar varsa), Sabah kontrolünü yap (bugün daha
    yapılmadıysa), Takvimi aç (haftalık plandan sonra) ve en sağda 'Koçun yaptıkları'."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="coach_buttons"):
        if decide:
            p, note = decide
            if st.button("Onayla", type="primary", icon=":material/check:", key="coach_ok"):
                db.set_setting("koc_onay", {"id": note["id"], "ts": note["ts"]})
                st.session_state["toast"] = "Onayladın, plan böyle kalıyor."
                st.rerun()
            with st.popover("Geri al", icon=":material/undo:", key="coach_undo"):
                undo_form(p, tb, llm, "coach_undo", reason=False)
        if morning and st.button("Sabah kontrolünü yap", type="primary", icon=":material/wb_twilight:",
                                 key="coach_run"):
            _morning(today, tb, llm)
        if calendar and st.button("Takvimi aç", icon=":material/calendar_month:", key="coach_cal"):
            st.switch_page(PAGES["takvim"])
        st.space("stretch")
        if st.button("Koçun yaptıkları", type="tertiary", icon=":material/history:", key="coach_log"):
            coach_log(tb, llm)


def undo_form(a: dict, tb, llm, prefix: str = "undo", reason: bool = True):
    """Geri alma formu: neden sorulur; koç bu nedenden öğrenir (Ayarlar > Öğrenme).
    Koç kartında karar zaten yazılı olduğu için orada gerekçe tekrar gösterilmez (reason=False)."""
    if reason and a.get("reason"):
        st.caption(a["reason"])
    with st.form(f"{prefix}_{a['id']}", border=False):
        code = st.radio("Neden?", list(learning.REASONS), format_func=learning.REASONS.get,
                        key=f"{prefix}_{a['id']}_why")
        text = st.text_input("Diğer ise yaz (ör. 'sabah 9'dan önce koyma')", key=f"{prefix}_{a['id']}_text")
        if st.form_submit_button("Geri al", type="primary"):
            st.session_state["toast"] = actions.undo(a["id"], code, text, tb, llm)["message"]
            st.rerun()


def checkin_form(tb, llm, today: date, cons: dict):
    old = tb.call("health", "get_checkin", day=today.isoformat())["checkin"] or {}
    with st.form("checkin", border=False):
        st.caption("1 = hiç, 5 = çok. Hazırlık skorunun %20'si buradan gelir.")
        soreness = st.slider("Kas ağrısı", 1, 5, old.get("soreness") or 1)
        stress = st.slider("Stres", 1, 5, old.get("stress") or 1)
        mood = st.slider("Enerji ve ruh hâli", 1, 5, old.get("mood") or 3)
        if st.form_submit_button("Kaydet", type="primary"):
            tb.call("health", "save_checkin", day=today.isoformat(), soreness=soreness, stress=stress, mood=mood,
                    note=old.get("note") or "")
            if recovery.readiness(today, tb, cons["readiness_offset"])["low"]:
                run_and_remember("Durum bildirimi", head_coach.morning, today, tb, llm, force=True)
            st.session_state["toast"] = "Durum bildirimin kaydedildi."
            st.rerun()


def _morning(today: date, tb, llm):
    with st.spinner("Koçun bugünkü verine bakıyor..."):
        r = run_and_remember("Sabah kontrolü", head_coach.morning, today, tb, llm, force=True)
    # Kararın kendisi koçun kartında ve sohbette; burada yalnız bittiğini söylemek yeter.
    st.session_state["toast"] = "Sabah kontrolü bitti." if r.get("notification") else "Sabah kontrolü yapıldı."
    st.rerun()


def _weekly(today: date, tb, llm):
    with st.spinner("Koçun gelecek haftanın antrenmanını ve menüsünü hazırlıyor..."):
        run_and_remember("Haftalık plan", head_coach.weekly, today, tb, llm)
    st.session_state["toast"] = "Gelecek haftanın planı hazır, takvimde görebilirsin."
    st.session_state["cal_week_next"] = 7           # Takvim gelecek haftayı açsın (bkz. calendar_page)
    st.rerun()


@st.dialog("Koçun yaptıkları", width="large")
def coach_log(tb, llm):
    """Koçun takvimde ve listelerde yaptığı bütün değişiklikler (en yenisi üstte) ve tek tek geri alma."""
    st.caption("Beğenmediğini geri al; koç nedenini öğrenir ve bir dahakine buna göre karar verir. "
               "Sabah kontrolü her gün 07:00'den, haftalık plan pazar 19:00'dan sonra kendiliğinden çalışır "
               "(uygulama açıkken).")
    actions_list(tb, llm, limit=8)
    history = [{"zaman": a["ts"][:16].replace("T", " "), "değişiklik": a["summary"],
                "durum": "yapıldı" if a["status"] == "done" else "geri alındı"}
               for a in db.list_actions(60) if a["undo_reason_code"] != "replan"]
    if len(history) > 8:
        with st.expander(f"Bütün geçmiş ({len(history)} değişiklik)", icon=":material/history:"):
            st.dataframe(pd.DataFrame(history), hide_index=True, width="stretch")
    if st.button("Sabah kontrolünü şimdi yeniden yap", icon=":material/wb_twilight:", key="log_morning"):
        _morning(clock.today(), tb, llm)


def actions_list(tb, llm, limit: int = 8):
    """Son değişiklikler. Yapılanların yanında Geri al, geri alınanların yanında 'geri alındı' yazar."""
    acts = [a for a in db.list_actions(40) if a["undo_reason_code"] != "replan"][:limit]
    if not acts:
        show('<div class="wc-muted">Koç henüz bir değişiklik yapmadı.</div>')
    for a in acts:
        done = a["status"] == "done"
        line, btn = st.columns([4, 1.2], vertical_alignment="center")
        show(f'<div class="wc-act{"" if done else " off"}"><b>{w.esc(a["summary"])}</b>'
             f'<span>{_short(a["ts"])} {a["ts"][11:16]}</span></div>', line)
        if done:
            with btn.popover("Geri al", width="stretch", key=f"undo_pop_{a['id']}"):
                undo_form(a, tb, llm)
        else:
            show('<span class="wc-tag">geri alındı</span>', btn)


# --- Dört ölçüm: HRV, dinlenik nabız, uyku ve adım ------------------------------------------------

def body_tiles(rows: list[dict], today: date) -> str:
    """HRV, dinlenik nabız, uyku ve adım: en son değer, kısa yorum ve mini grafik. (VO2max ve kilo Gelişim
    grafiğinde ve Kayıtlar > Ölçümler'de.)"""
    by_day = dash.by_day(rows)
    tiles = []

    def empty(icon_name, key, k, text=""):
        m = BY_KEY[key]
        tiles.append(w.stat_tile(icon_name, m.name, empty=text or f"Henüz gelmedi. {w.esc(m.phone_tip)}",
                                 delay=.25 + .05 * k, color=metric_color(key)))

    for k, (key, icon_name) in enumerate((("hrv_ms", "activity"), ("resting_hr", "heart-pulse"))):
        m = BY_KEY[key]
        last = dash.latest(rows, key, today)
        if not last:
            empty(icon_name, key, k)
            continue
        day, v = last
        band = dash.normal_band(rows, key, day)
        ser = dash.series(rows, key, date.fromisoformat(day), 14)
        last_color, note = None, "Karşılaştırmak için birkaç gün daha gerekiyor"
        if band:
            lo, hi, mu, _ = band
            low, high = v < lo, v > hi
            bad = low if m.higher_is_better else high
            good = high if m.higher_is_better else low
            word = "düşük" if low else "yüksek" if high else "normal"
            icon2, cls = (("arrow-down" if low else "arrow-up"), "low" if bad else "good") if (low or high) else ("minus", "")
            note = f'{w.ic(icon2, "wc-ic " + cls)}<span>{word} · ort. {fmt(mu)}</span>'
            last_color = C["low"] if bad else C["good"] if good else None
        titles = [f"{_short_tr(d)}: {_val(key, x)}" if x is not None else "" for d, x in ser]
        sp = w.spark([x for _, x in ser], metric_color(key), band=band[:2] if band else None, last_color=last_color,
                     titles=titles, w=200, h=50)     # kutudaki gerçek boyutuna yakın: çizgi kalınlaşmasın
        tiles.append(w.stat_tile(icon_name, m.name, f'{fmt(v, m.decimals)}<small>{w.esc(m.unit)}</small>', note, sp,
                                 "" if day == today.isoformat() else _short_tr(day), delay=.25 + .05 * k,
                                 color=metric_color(key)))

    night = dash.last_night(rows, today)
    if night:
        d = date.fromisoformat(night["date"])
        h, mi = divmod(round(night["sleep_hours"] * 60), 60)
        avg = dash.average(rows, "sleep_hours", today, 7)
        note = f"<span>7 gün ort. {fmt_hours(avg[0])}</span>" if avg and avg[1] > 1 else ""
        extra = w.stage_bar(night.get("sleep_stages") or {})
        if not extra:
            ser = dash.series(rows, "sleep_hours", today, 14)
            extra = w.spark([x for _, x in ser], C["sleep"], last_color=C["low"] if night["sleep_hours"] < 7 else None,
                            titles=[f"{_short_tr(x)}: {fmt_hours(y)}" if y is not None else "" for x, y in ser],
                            w=200, h=50)
        tiles.append(w.stat_tile("moon", "Uyku", f"{h}<small>sa</small> {mi:02d}<small>dk</small>", note, extra,
                                 "" if d == today else f"{_short_tr(d - timedelta(days=1))} gecesi",
                                 delay=.35, color=C["sleep"]))
    else:
        empty("moon", "sleep_hours", 2)

    steps = BY_KEY["steps"]
    v = (by_day.get(today.isoformat()) or {}).get("steps")
    if v is None:
        y = (by_day.get((today - timedelta(days=1)).isoformat()) or {}).get("steps")
        empty("footprints", "steps", 3, "Bugünün adım verisi henüz gelmedi." + (f" Dün {fmt(y)} adım." if y else ""))
    else:
        done = v >= steps.goal
        note = (f'{w.ic("circle-check", "wc-ic good")}<span>hedef {fmt(steps.goal)} tamam</span>' if done
                else f"<span>hedefe {fmt(steps.goal - v)} adım kaldı</span>")
        bar = (f'<div class="wc-track thin wc-tbar"><div class="wc-fill" style="width:{min(100, 100 * v / steps.goal):.0f}%;'
               f'background:{C["steps"]};--d:.5s"></div></div>')
        tiles.append(w.stat_tile("footprints", "Adım", fmt(v), note, bar, delay=.4, color=C["steps"]))
    return '<div class="wc-tiles">' + "".join(tiles) + "</div>"


# --- Gelişim: seçilen ölçümün 2 hafta, 1 ay ya da 3 aylık grafiği -------------------------------

TREND = {"hrv_ms": "HRV", "resting_hr": "Nabız", "sleep_hours": "Uyku", "steps": "Adım", "weight_kg": "Kilo",
         "vo2max": "VO2max"}
PERIODS = {14: "2 hafta", 30: "1 ay", 90: "3 ay"}


def trend_chart(rows: list[dict], key: str, today: date, days: int) -> str:
    """Hedefi olan ölçümler (adım, kalori, egzersiz, uyku) çubuk: hedefin altı soluk, üstü dolu. Diğerleri çizgi;
    HRV ve dinlenik nabızda koçun 'normal' dediği aralık gri şerit. Hedef ve ortalama çizgisi grafiğin içinde."""
    m = BY_KEY[key]
    ser = dash.series(rows, key, today, days)
    present = [v for _, v in ser if v is not None]
    if not present:
        return (f'<div class="wc-empty" style="padding:30px 0">Son {days} günde {m.name} verisi yok. '
                f'{w.esc(m.phone_tip)}</div>')
    values = [v for _, v in ser]
    labels = [_short_tr(d) for d, _ in ser[:-1]] + ["Bugün"]
    avg = mean(present)
    vfmt = w.hm if key == "sleep_hours" else (lambda x: fmt(x, m.decimals))
    colors = w.chart_colors(metric_color(key))          # grafik ölçümün kendi renginde
    aria = (f"{m.name}, son {days} gün. Ortalama {_val(key, avg)}"
            + (f", hedef {_val(key, m.goal)}" if m.goal else "") + ".")
    if m.daily in ("toplam", "uyku"):
        def tip(d, v):
            if v is None:
                return f"{nice_date(d)}: veri yok"
            side = "" if not m.goal else " (hedefin üstünde)" if v >= m.goal else " (hedefin altında)"
            return f"{nice_date(d)}: {_val(key, v)}{side}"
        titles = [tip(d, v) for d, v in ser]

        def make(**kw):
            return w.step_bars(values, labels, titles, m.goal, avg, vfmt=vfmt, aria=aria, c=colors, **kw)
    else:
        titles = [f"{nice_date(d)}: {_val(key, v)}" if v is not None else "" for d, v in ser]
        band = dash.normal_band(rows, key, today.isoformat()) if key in ("hrv_ms", "resting_hr") else None
        extra = {}
        if band:
            unit = m.unit.replace("atım/dk", "atım")
            extra = dict(band=band[:2], band_label=f"Normal aralığın {band[0]:.0f}–{band[1]:.0f} {unit}")

        def make(**kw):
            return w.line_chart(values, labels, titles, avg, vfmt=vfmt, unit=m.unit if len(m.unit) <= 4 else "",
                                aria=aria, c=colors, **extra, **kw)
    # Üç çizim: kart genişliğine göre biri görünür (büyük ekranda geniş çizim; yazılar büyümesin)
    return w.pair(make(w=860, h=220), make(w=360, h=190, gutter=84), make(w=1320, h=270, gutter=104, fs=13))


def trend_summary(rows: list[dict], key: str, today: date, days: int) -> str:
    """Grafiğin altındaki tek satırlık özet: ortalama, en iyi gün, hedefe ulaşılan günler ya da değişim."""
    m = BY_KEY[key]
    data = [(d, v) for d, v in dash.series(rows, key, today, days) if v is not None]
    if not data:
        return ""
    values = [v for _, v in data]
    if m.daily == "son":
        if len(data) < 2:
            return f"Bu dönemde tek ölçüm var: {_val(key, values[0])} ({_short(data[0][0])})."
        diff = values[-1] - values[0]
        sign = "+" if diff > 0 else "−" if diff < 0 else "±"
        return (f"{_short(data[0][0])}: {_val(key, values[0])}, {_short(data[-1][0])}: {_val(key, values[-1])} "
                f"(<b>{sign}{fmt(abs(diff), m.decimals)} {m.unit}</b>, {len(data)} ölçüm)")
    avg = sum(values) / len(values)
    parts = [f"Ortalama <b>{_val(key, avg)}</b>"]
    if m.goal:
        hit = sum(1 for v in values if v >= m.goal)
        parts.append(f"hedefe ({_val(key, m.goal)}) ulaşılan gün <b>{hit}/{len(values)}</b>")
    if m.higher_is_better is not None and len(values) > 1:
        pick = max if m.higher_is_better else min
        best_day, best = pick(data, key=lambda x: x[1])
        parts.append(f"en iyi gün {_short(best_day)} (<b>{_val(key, best)}</b>)")
    if len(values) < days:
        parts.append(f"{days - len(values)} gün veri yok")
    return " · ".join(parts)


def trend_card(rows: list[dict], today: date, ready: dict, anim: str):
    """Gelişim kartı. Hazırlık düşükse grafik ilk açılışta düşüklüğün nedenini (HRV, nabız ya da uyku) gösterir;
    koçun kararının kanıtı kartın hemen altında durur."""
    lead = dash.lead(ready)
    default = {"hrv": "hrv_ms", "rhr": "resting_hr", "sleep": "sleep_hours"}.get(lead[0] if lead else "", "hrv_ms")
    with st.container(key="card_trend"):
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            show(w.card_title("Gelişim", icon="chart-line"))
            st.space("stretch")
            key = st.segmented_control("Ölçüm", list(TREND), default=default, key="trend_metric",
                                       format_func=TREND.get, label_visibility="collapsed")
            days = st.segmented_control("Süre", list(PERIODS), default=30, key="trend_days",
                                        format_func=PERIODS.get, label_visibility="collapsed")
        key, days = key or default, days or 30
        summary = trend_summary(rows, key, today, days)
        show(trend_chart(rows, key, today, days) + (f'<div class="wc-muted">{summary}</div>' if summary else ""),
             anim=anim)


# =============================================================================================
# Takvim: haftanın saatli takvimi; seçilen günün programı, antrenmanı ve menüsü
# =============================================================================================

KIND_ICON = {"training": "dumbbell", "cardio": "footprints", "light": "person-standing", "mealprep": "salad"}
WEEKS = {0: "Bu hafta", 7: "Gelecek hafta"}


def _ev_lucide(ev) -> str:
    if not ev["created_by_agent"]:
        return "calendar"
    return KIND_ICON.get(ev["kind"], "calendar")


def _short_title(title: str) -> str:
    return title.replace("WellCrew · ", "")


def _hours(ts: str) -> float:
    t = datetime.fromisoformat(ts[:16])
    return t.hour + t.minute / 60


def week_moves(monday: date) -> dict[str, dict]:
    """O haftada koçun taşıdığı (geri alınmamış) etkinlikler: etkinlik kimliği -> eski ve yeni saat."""
    first, last = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    out = {}
    for a in db.list_actions(120):                      # en yeniden eskiye
        pl = a["payload"]
        if a["action_type"] != "move_event" or a["status"] != "done" or "old_start" not in pl:
            continue
        if first <= pl["old_start"][:10] <= last or first <= pl["new_start"][:10] <= last:
            out.setdefault(pl["event_id"], pl)
    return out


def lanes(spans: list[tuple[float, float]]) -> list[tuple[int, int]]:
    """Aynı saate denk gelen etkinlikleri yan yana koyar: her etkinlik için (sütun, o gruptaki sütun sayısı)."""
    order = sorted(range(len(spans)), key=lambda i: (spans[i][0], -spans[i][1]))
    out: list = [None] * len(spans)
    group, ends, group_end = [], [], 0.0

    def close():
        n = len(ends)
        for i, lane in group:
            out[i] = (lane, n)

    for i in order:
        s, e = spans[i]
        if group and s >= group_end:
            close()
            group, ends = [], []
        if not group:
            group_end = e
        lane = next((k for k, end in enumerate(ends) if end <= s), None)
        if lane is None:
            lane = len(ends)
            ends.append(e)
        else:
            ends[lane] = e
        group.append((i, lane))
        group_end = max(group_end, e)
    if group:
        close()
    return out


def _pos(s: float, e: float, h0: int, lane: int = 0, n: int = 1) -> str:
    return (f"top:calc({s - h0:.3f} * var(--hh) + 1px);height:calc({max(e - s, .35):.3f} * var(--hh) - 3px);"
            f"left:calc({lane} * 100% / {n} + 2px);width:calc(100% / {n} - 4px)")


def _event_block(ev: dict, s: float, e: float, h0: int, lane: int, n: int, moved: bool) -> str:
    """Takvimdeki bir etkinlik: ikon ve ad, altında saat. Taşınan ya da hafifletilen antrenmanda saatin yanında
    kısa bir not ('taşındı', 'hafif'). Kısa etkinlikte (yarım saat) yalnız ad görünür; saat üstüne gelince."""
    kind = ev["kind"] if ev["created_by_agent"] else "user"
    cls = ["wc-cal-ev", kind if kind in ("training", "cardio", "light", "mealprep", "user") else "cardio"]
    if ev.get("intensity") in ("hafif", "iptal"):
        cls.append(ev["intensity"])
    if e - s < .6:
        cls.append("short")
    title = _short_title(ev["title"])
    name = title.split(":")[0]                     # "Hafif seans: yürüyüş ve esneme" -> "Hafif seans"
    span = f'{ev["start"][11:16]}–{ev["end"][11:16]}'
    tag = "taşındı" if moved else {"hafif": "hafif", "iptal": "iptal"}.get(ev.get("intensity") or "", "")
    tip = (f"{title}, {span}" + (" · koç ekledi" if ev["created_by_agent"] else " · senin etkinliğin")
           + (" · koç bu saate taşıdı" if moved else "")
           + {"hafif": " · hafifletildi", "iptal": " · iptal"}.get(ev.get("intensity") or "", ""))
    when = f'{ev["start"][11:16]} · <em>{tag}</em>' if tag else span
    return (f'<div class="{" ".join(cls)}" style="{_pos(s, e, h0, lane, n)}" title="{w.esc(tip)}">'
            f'<b>{w.ic(_ev_lucide(ev))}<span>{w.esc(name)}</span></b><small>{when}</small></div>')


def week_grid(events: list[dict], monday: date, today: date, sel: date, moves: dict) -> str:
    """Haftanın saatli takvimi (Google Takvim'deki hafta görünümü gibi): solda saatler, yan yana yedi gün, her
    etkinlik saatine ve süresine göre bir blok. Koçun eklediği antrenman mavi, yürüyüş ve hafif seans açık mavi,
    senin ders ve randevuların gri. Koçun taşıdığı antrenmanın eski yeri kesikli çizgiyle durur."""
    days = [monday + timedelta(days=i) for i in range(7)]
    spans = [(_hours(e["start"]), _hours(e["end"]) if e["end"][:10] == e["start"][:10] else 24.0) for e in events]
    ghosts = [(m["old_start"][:10], _hours(m["old_start"]), _hours(m["old_end"]), m) for m in moves.values()
              if monday.isoformat() <= m["old_start"][:10] <= days[-1].isoformat()]
    lo = min([s for s, _ in spans] + [g[1] for g in ghosts] + [8.0])
    hi = max([e for _, e in spans] + [g[2] for g in ghosts] + [21.0])
    h0, h1 = max(0, int(lo)), min(24, int(-(-hi // 1)))
    now = clock.now()
    now_h = now.hour + now.minute / 60
    head = ['<div class="wc-cal-corner"></div>']
    cols = []
    for i, d in enumerate(days):
        flags = (" today" if d == today else "") + (" sel" if d == sel else "") + (" past" if d < today else "")
        head.append(f'<div class="wc-cal-dh{flags}"><span>{DAY_SHORT[i]}</span><b>{d.day}</b></div>')
        day = [(sp, ev) for sp, ev in zip(spans, events) if ev["start"][:10] == d.isoformat()]
        blocks = []
        for gd, gs, ge, m in ghosts:
            if gd == d.isoformat():
                # Eski yer: kesikli çerçeve ve antrenmanın adı (açıklaması altta, renk anahtarında)
                blocks.append(f'<div class="wc-cal-ghost" style="{_pos(gs, ge, h0)}" title="Eski saati. Koç bu '
                              f'antrenmanı {w.esc(_short(m["new_start"]))} {w.esc(m["new_start"][11:16])} saatine '
                              f'taşıdı"><span>{w.esc(_short_title(m.get("title", "")))}</span></div>')
        for (sp, ev), (lane, n) in zip(day, lanes([sp for sp, _ in day])):
            blocks.append(_event_block(ev, sp[0], sp[1], h0, lane, n, ev["id"] in moves))
        if d == today and h0 <= now_h <= h1:
            blocks.append(f'<div class="wc-cal-now" style="top:calc({now_h - h0:.3f} * var(--hh))"></div>')
        cols.append(f'<div class="wc-cal-col{flags}">{"".join(blocks)}</div>')
    hours = "".join(f'<span style="top:calc({k} * var(--hh))">{h0 + k:02d}:00</span>' for k in range(h1 - h0))
    legend = ('<div class="wc-cal-legend"><span><i class="training"></i>Koçun eklediği antrenman</span>'
              '<span><i class="cardio"></i>Yürüyüş ve hafif seans</span><span><i class="user"></i>Senin ders ve '
              'randevuların</span>' + ('<span><i class="ghost"></i>Koçun taşıdığı antrenmanın eski saati</span>'
                                       if ghosts else "") + "</div>")
    return (f'<div class="wc-cal" style="--hours:{h1 - h0}"><div class="wc-cal-head">{"".join(head)}</div>'
            f'<div class="wc-cal-body"><div class="wc-cal-hours">{hours}</div>{"".join(cols)}</div>{legend}</div>')


def calendar_page():
    tb, llm, _ = context()
    today = clock.today()
    this_monday = clock.monday_of(today)
    if "cal_week_next" in st.session_state:           # 'Haftayı planla'dan sonra gelecek hafta açılsın
        st.session_state["cal_week"] = st.session_state.pop("cal_week_next")
    left, right = st.columns([1, 1.6], vertical_alignment="bottom")
    with right, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                             gap="small", key="cal_tools"):
        offset = st.segmented_control("Hafta", list(WEEKS), default=0, key="cal_week", format_func=WEEKS.get,
                                      label_visibility="collapsed") or 0
        monday = this_monday + timedelta(days=offset)
        plan = db.get_plan(monday.isoformat())
        if st.button("Koçun yaptıkları", type="tertiary", icon=":material/history:", key="cal_log"):
            coach_log(tb, llm)
        with st.popover("Alışveriş listesi", icon=":material/shopping_cart:", key="cal_shop"):
            shopping_popover(plan)
        if st.button("Haftayı planla", type="primary", icon=":material/auto_awesome:", key="run_weekly",
                     help="Koç gelecek haftanın antrenmanını ve menüsünü hazırlar, takvime koyar"):
            _weekly(today, tb, llm)
    with left:
        cal = "Google Takvim" if backend_name() == "google" else "WellCrew takvimi"
        header("Takvim", f"{_short(monday)} – {_short(monday + timedelta(days=6))} · {cal}")
    events = tb.call("calendar", "list_events", start=monday.isoformat(),
                     end=(monday + timedelta(days=6)).isoformat())["events"]
    moves = week_moves(monday)
    grid_col, day_col = st.columns([2.35, 1], gap="medium")
    with day_col:
        default = today.weekday() if offset == 0 else 0
        pick = st.segmented_control("Gün", list(range(7)), default=default, key=f"cal_day_{offset}",
                                    format_func=lambda i: DAY_SHORT[i], label_visibility="collapsed",
                                    width="stretch")
        sel = monday + timedelta(days=default if pick is None else pick)
        day_panel(tb, sel, today, events, plan, moves)
    with grid_col:
        show(week_grid(events, monday, today, sel, moves))


def shopping_popover(plan: dict | None):
    """Alışveriş listesi reyonlara göre (aynı liste Google Tasks'a da yazılır)."""
    if not plan:
        st.write("Bu hafta için plan yok; önce 'Haftayı planla'ya bas.")
        return
    groups: dict[str, list[str]] = {}
    for it in plan["nutrition"]["shopping"]:
        groups.setdefault(it.get("notes") or "Diğer", []).append(it["title"])
    st.caption(f"{len(plan['nutrition']['shopping'])} madde · haftanın menüsünden. Google'a bağlıysan Google "
               "Tasks'ta da var.")
    show('<div class="wc-shop">' + "".join(
        f'<div><b>{w.esc(g)}</b>' + "".join(f"<span>{w.esc(x)}</span>" for x in v) + "</div>"
        for g, v in groups.items()) + "</div>")


def _exercise_row(e: dict) -> str:
    """Bir hareket satırı: set x tekrar, adı ve ağırlığı. Üzerine gelince koçun notu görünür."""
    if e.get("sets"):
        dose = f"{e['sets']}×{e['reps']}" + (" sn" if e.get("unit") == "saniye" else "")
        kg = f'{e["weight_kg"]:g}'.replace(".", ",") if e.get("weight_kg") else ""
        weight = f'<span class="wc-pill">{kg} kg</span>' if kg else ""
        return (f'<div class="wc-xrow" title="{w.esc(e.get("note", ""))}"><span class="wc-dose">{dose}</span>'
                f'<b>{w.esc(w.cap(e["name"]))}</b>{weight}</div>')
    return (f'<div class="wc-xrow" title="{w.esc(e.get("note", ""))}"><span class="wc-dose">{w.ic("footprints")}'
            f'</span><b>{w.esc(w.cap(e["name"]))}</b></div>')


def _toast_swap(res: dict, what: str):
    st.session_state["toast"] = f"{res['old']} yerine {res['new'] or what + ' bulunamadı'}. " + " ".join(res["learned"])
    st.rerun()


def day_panel(tb, d: date, today: date, events: list[dict], plan: dict | None, moves: dict):
    """Seçilen günün kartı: günün programı (saat sırasıyla), koçun antrenmanlarındaki hareketler ve günün menüsü.
    Yapamadığın bir hareketi ya da istemediğin bir yemeği buradan değiştirirsin; koç bunu hatırlar."""
    day_evs = sorted((e for e in events if e["start"][:10] == d.isoformat()), key=lambda e: e["start"])
    sessions = {s.get("event_id"): s for s in ((plan or {}).get("training") or {}).get("sessions", [])}
    menu = (plan or {}).get("nutrition", {}).get("menu", [])
    menu_i = next((i for i, m in enumerate(menu) if m["date"] == d.isoformat()), None)
    with st.container(key="card_day"):
        badge = '<span class="wc-badge2">Bugün</span>' if d == today else ""
        show(f'<div class="wc-dayhead"><b>{WEEKDAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]}</b>{badge}</div>')
        if not day_evs and menu_i is None:
            show('<div class="wc-empty">Bu gün için takviminde bir şey yok.'
                 + ("" if plan else " Koçun planı için 'Haftayı planla'ya bas.") + "</div>")
            return
        rows = []
        for e in day_evs:
            tag = ("taşındı" if e["id"] in moves else {"hafif": "hafif", "iptal": "iptal"}.get(e.get("intensity") or "")
                   or ("koç" if e["created_by_agent"] else ""))
            rows.append(f'<div class="wc-prog{" coach" if e["created_by_agent"] else ""}">'
                        f'<span>{e["start"][11:16]}</span><b>{w.ic(_ev_lucide(e))}{w.esc(_short_title(e["title"]))}</b>'
                        + (f'<em>{tag}</em>' if tag else "") + "</div>")
        if rows:
            show('<div class="wc-sec">Program</div>' + "".join(rows))
        for e in (x for x in day_evs if x["created_by_agent"] and x["kind"] in ("training", "cardio", "light")):
            s = sessions.get(e["id"])
            exercises = (s or {}).get("exercises") or (e.get("details") or {}).get("exercises") or []
            if not exercises:
                continue
            minutes = int((datetime.fromisoformat(e["end"]) - datetime.fromisoformat(e["start"])).total_seconds() // 60)
            show(f'<div class="wc-sec">{w.esc(_short_title(e["title"]))}<span>{minutes} dk</span></div>'
                 + "".join(_exercise_row(x) for x in exercises))
            if s and s["kind"] == "training" and e.get("intensity") != "iptal":
                with st.popover("Yapamadığın bir hareketi değiştir", type="tertiary", icon=":material/swap_horiz:",
                                key=f"swap_ex_{e['id']}"):
                    st.caption("Koç yerine aynı kası çalıştıran başka bir hareket koyar ve bunu hatırlar.")
                    for j, x in enumerate(s.get("exercises", [])):
                        if st.button(w.cap(x["name"]), key=f"ex_{plan['week_start']}_{s['seq']}_{j}", width="stretch"):
                            _toast_swap(plan_edits.swap_exercise(plan["week_start"], s["seq"], j, toolbox=tb),
                                        "hareket")
        if menu_i is not None:
            day = menu[menu_i]
            target = plan["nutrition"]["targets"]
            rows = "".join(f'<div class="wc-xrow"><span class="wc-slot">{MEAL_SLOTS[slot]}</span>'
                           f'<b>{w.esc(meal["dish"])}</b><span class="wc-pill">{fmt(meal["kcal"])} kcal</span></div>'
                           for slot, meal in day["meals"].items())
            show(f'<div class="wc-sec">Menü<span>{fmt(day["kcal"])} kcal · {fmt(day["protein_g"])} g protein</span>'
                 f"</div>{rows}"
                 f'<div class="wc-mnote">Günlük hedefin {fmt(target["kcal"])} kcal ve {target["protein_g"]} g protein.</div>')
            with st.container(horizontal=True, gap="small"):
                with st.popover("Bir yemeği değiştir", type="tertiary", icon=":material/swap_horiz:",
                                key=f"swap_meal_{d.isoformat()}"):
                    for slot, meal in day["meals"].items():
                        if st.button(f"{MEAL_SLOTS[slot]}: {meal['dish']}", width="stretch",
                                     key=f"meal_{plan['week_start']}_{menu_i}_{slot}"):
                            _toast_swap(plan_edits.swap_meal(plan["week_start"], menu_i, slot, toolbox=tb), "yemek")
                with st.popover("Hedef nasıl hesaplandı?", type="tertiary", icon=":material/calculate:",
                                key=f"kcal_{d.isoformat()}"):
                    for note in target["notes"]:
                        st.write("• " + note)


# =============================================================================================
# Kayıtlar: sohbette yazılan antrenman ve öğünler, telefondan gelen ölçümler
# =============================================================================================

SOURCES = {"chat": "sohbetten", "apple_health": "Apple Health", "iphone": "iPhone", "demo": "örnek", "elle": "elle"}
SLOT_ORDER = {slot: i for i, slot in enumerate(MEAL_SLOTS)}
VIEWS = {"antrenman": ":material/exercise: Antrenmanlar", "ogun": ":material/restaurant: Öğünler",
         "olcum": ":material/monitor_heart: Ölçümler"}


def records_page():
    tb, llm, _ = context()
    today = clock.today()
    left, right = st.columns([1, 1.2], vertical_alignment="center")
    with right, st.container(horizontal=True, horizontal_alignment="right", key="rec_tools"):
        view = st.segmented_control("Görünüm", list(VIEWS), default="antrenman", key="rec_view",
                                    format_func=VIEWS.get, label_visibility="collapsed") or "antrenman"
    with left:
        header("Kayıtlar", "Koça yazdıkların ve telefondan gelenler")
    if view == "ogun":
        meals_view(tb, today)
    elif view == "olcum":
        metrics_view(tb, today)
    else:
        workouts_view(tb, today)
    show(f'<div class="wc-foot">{w.ic("database")}<span>Koça yazdığın antrenman ve öğünler buraya kaydedilir. Hepsi '
         "bu bilgisayardaki WellCrew veritabanında durur, başka bir yere gönderilmez.</span></div>")


def _day_name(d: date, today: date) -> str:
    if d == today:
        return "Bugün"
    if d == today - timedelta(days=1):
        return "Dün"
    return WEEKDAYS[d.weekday()]


def _by_day(items: list[dict]) -> dict[str, list[dict]]:
    """Kayıtları güne göre gruplar: en yeni gün en üstte, bir günün kayıtları yazıldığı sırayla."""
    groups: dict[str, list[dict]] = {}
    for it in sorted(items, key=lambda x: (x["date"], -(x.get("id") or 0)), reverse=True):
        groups.setdefault(it["date"], []).append(it)
    return groups


def _source(source) -> str:
    """Yalnız sohbetten gelen kayda küçük bir etiket (kayıtların çoğu telefondan; her satıra yazmaya gerek yok)."""
    return '<span class="wc-src chat">sohbetten</span>' if source == "chat" else ""


def _num(v) -> str:
    return f"{v:g}".replace(".", ",")


def _day_card(day: str, today: date, rows: str, right: str = "") -> str:
    d = date.fromisoformat(day)
    r = f"<em>{right}</em>" if right else ""
    return (f'<div class="wc-dcard"><div class="wc-dcard-head"><b>{_day_name(d, today)}</b>'
            f'<span>{d.day} {SHORT_MONTHS[d.month - 1]}</span>{r}</div>{rows}</div>')


def activity_strip(groups: dict, today: date, n: int) -> tuple[int, str]:
    """Son n gün yan yana: antrenman yapılan gün dolu (dambıl: ağırlık, ayak izi: yürüyüş ya da koşu), bugün
    çerçeveli; üstüne gelince o günün hareketleri. Antrenman günü sayısını ve şeridin HTML'ini döndürür."""
    cells, on = [], 0
    for k in range(n - 1, -1, -1):
        d = today - timedelta(days=k)
        group = groups.get(d.isoformat(), [])
        on += bool(group)
        strength = any(x.get("sets") or x.get("weight_kg") for x in group)
        icon = w.ic("dumbbell" if strength else "footprints") if group else ""
        tip = f"{nice_date(d)}: " + (", ".join(w.cap(x["name"]) for x in group) if group else "antrenman yok")
        cells.append(f'<div class="wc-sd{" on" if group else ""}{" today" if d == today else ""}" title="{w.esc(tip)}">'
                     f'<small>{DAY_SHORT[d.weekday()]}</small><b>{d.day}</b><i>{icon}</i></div>')
    return on, f'<div class="wc-strip" style="--n:{n}">{"".join(cells)}</div>'


RECENT_CARDS = 4                                  # kartlarla gösterilen son gün sayısı; eskiler açılır bölümde


def _recent_then_older(groups: dict, today: date, card_html, older_label: str):
    """Son RECENT_CARDS günü kart olarak gösterir, daha eskileri 'Daha eski ...' bölümüne koyar (sayfa yazıyla
    dolmasın diye)."""
    days = list(groups)
    show(card_html({d: groups[d] for d in days[:RECENT_CARDS]}, today))
    if len(days) > RECENT_CARDS:
        with st.expander(f"{older_label} ({len(days) - RECENT_CARDS} gün)", icon=":material/history:"):
            show(card_html({d: groups[d] for d in days[RECENT_CARDS:]}, today))


def workouts_view(tb, today: date):
    items = tb.call("health", "get_workouts", start=(today - timedelta(days=13)).isoformat(),
                    end=today.isoformat())["items"]
    groups = _by_day(items)
    on, strip = activity_strip(groups, today, 14)
    with st.container(key="card_strip"):
        show(w.card_title("Son 14 gün", icon="calendar-days", right=f"<b>{on}</b> antrenman günü") + strip)
    if not items:
        show('<div class="wc-empty">Son 14 günde antrenman kaydı yok. Koça yaptığın antrenmanı yaz, örneğin '
             "<i>squat 80 kg 5x5 yaptım</i>.</div>")
        return
    _recent_then_older(groups, today, workouts_html, "Daha eski antrenmanlar")


def workouts_html(groups: dict, today: date) -> str:
    """Her gün bir kart: hareketin adı ve yanında ağırlık, set x tekrar (ya da süre, mesafe)."""
    cards = []
    for day, group in groups.items():
        rows = []
        for it in group:
            bits = []
            if it.get("weight_kg"):
                bits.append(f"{_num(it['weight_kg'])} kg")
            if it.get("sets"):
                bits.append(f"{it['sets']}×{it['reps']}" if it.get("reps") else f"{it['sets']} set")
            if it.get("duration_min"):
                bits.append(f"{_num(it['duration_min'])} dk")
            if it.get("distance_km"):
                bits.append(f"{_num(it['distance_km'])} km")
            rows.append(f'<div class="wc-xrow"><b>{w.esc(w.cap(it["name"]))}</b>{_source(it.get("source"))}'
                        + (f'<span class="wc-pill">{" · ".join(bits)}</span>' if bits else "") + "</div>")
        cards.append(_day_card(day, today, "".join(rows), f"{len(group)} hareket"))
    return f'<div class="wc-daygrid">{"".join(cards)}</div>'


def meals_view(tb, today: date):
    items = tb.call("health", "get_meals", start=(today - timedelta(days=6)).isoformat(),
                    end=today.isoformat())["items"]
    plan = db.get_plan(clock.monday_of(today).isoformat())
    target = plan["nutrition"]["targets"]["kcal"] if plan else None
    if not items:
        show('<div class="wc-empty">Son 7 günde öğün kaydı yok. Koça yediğini yaz, örneğin <i>öğlen mercimek '
             "çorbası içtim</i>.</div>")
        return
    by = _by_day(items)
    days = [today - timedelta(days=k) for k in range(6, -1, -1)]
    values = [sum(m["kcal"] or 0 for m in by.get(d.isoformat(), [])) or None for d in days]
    labels = [DAY_SHORT[d.weekday()] for d in days[:-1]] + ["Bugün"]
    titles = [f"{nice_date(d)}: {fmt(v)} kcal" if v else f"{nice_date(d)}: kayıt yok" for d, v in zip(days, values)]
    present = [v for v in values if v]
    avg = mean(present) if present else None
    # Geniş çizim kartın gerçek genişliğine yakın; yazılar büyümesin
    # Kart sayfa genişliğinde: ekran büyüdükçe daha geniş çizim (yazılar hep aynı boyda kalsın)
    chart = w.pair(*(w.step_bars(values, labels, titles, target, avg, w=cw, h=ch, gutter=g, fs=fs,
                                 aria="Son 7 günün kalorisi", c=w.chart_colors(C["fuel"]))
                     for cw, ch, g, fs in [(1000, 220, 100, 12), (360, 190, 84, 12), (1320, 230, 110, 13),
                                           (1900, 250, 120, 13)]))
    with st.container(key="card_kcal"):
        show(w.card_title("Günlük kalori", icon="flame", right="son 7 gün · kesikli çizgi hedefin") + chart)
    _recent_then_older(by, today, meals_html, "Daha eski öğünler")


def meals_html(groups: dict, today: date) -> str:
    """Her gün bir kart: öğün, yemek ve kalori; başlıkta günün toplamı."""
    cards = []
    for day, group in groups.items():
        kcal = sum(m["kcal"] or 0 for m in group)
        rows = []
        for m in sorted(group, key=lambda m: SLOT_ORDER.get(m["meal"], 9)):
            amount = f"{_num(m['amount'])} {m['unit'] or ''}".strip() if m.get("amount") else ""
            pill = f"{fmt(m['kcal'])} kcal" if m.get("kcal") is not None else amount
            rows.append(f'<div class="wc-xrow" title="{w.esc(amount)}"><span class="wc-slot">'
                        f'{w.esc(MEAL_SLOTS.get(m["meal"], m["meal"] or "Öğün"))}</span>'
                        f'<b>{w.esc(w.cap(m["name"]))}</b>{_source(m.get("source"))}'
                        + (f'<span class="wc-pill">{pill}</span>' if pill else "") + "</div>")
        cards.append(_day_card(day, today, "".join(rows), f"{fmt(kcal)} kcal" if kcal else ""))
    return f'<div class="wc-daygrid">{"".join(cards)}</div>'


SMALL = [("hrv_ms", "activity"), ("resting_hr", "heart-pulse"), ("sleep_hours", "moon"), ("steps", "footprints"),
         ("exercise_min", "timer"), ("weight_kg", "weight")]


def metrics_view(tb, today: date):
    """Telefondan gelen ölçümler: her ölçüm için son 30 günün mini grafiği ve en son değeri; tablo isteyene."""
    rows = _metrics(tb, today, 30)
    if not rows:
        show('<div class="wc-empty">Son 30 günde ölçüm yok. Telefon bağlantısı: Ayarlar > Telefon.</div>')
        return
    tiles = []
    for k, (key, icon_name) in enumerate(SMALL):
        m = BY_KEY[key]
        ser = dash.series(rows, key, today, 30)
        have = [(d, v) for d, v in ser if v is not None]
        if not have:
            tiles.append(w.stat_tile(icon_name, m.name, empty=f"Son 30 günde yok. {w.esc(m.phone_tip)}",
                                     color=metric_color(key)))
            continue
        day, v = have[-1]
        value = (w.hm(v).replace(":", "<small>sa</small> ") + "<small>dk</small>" if key == "sleep_hours"
                 else f'{fmt(v, m.decimals)}<small>{w.esc(m.unit)}</small>')
        if key == "exercise_min":
            week = sum(x or 0 for _, x, _ in dash.week(rows, key, today))
            note = f"<span>bu hafta {fmt(week)} / 150 dk (DSÖ önerisi)</span>"
        else:
            note = f"<span>{len(have)} gün veri · ort. {_val(key, mean(x for _, x in have))}</span>"
        titles = [f"{_short_tr(d)}: {_val(key, x)}" if x is not None else "" for d, x in ser]
        sp = w.spark([x for _, x in ser], metric_color(key), titles=titles, w=440, h=80)
        tiles.append(w.stat_tile(icon_name, m.name, value, note, sp,
                                 "" if day == today.isoformat() else _short_tr(day), delay=.05 * k,
                                 color=metric_color(key)))
    show('<div class="wc-mgrid wc-anim">' + "".join(tiles) + "</div>")
    with st.expander("Günlük tablo (son 30 gün)", icon=":material/table:"):
        metrics_table(rows, today)


def metrics_table(rows: list[dict], today: date):
    """Telefondan (ya da Apple Health dışa aktarımından) gelen günlük ölçümler, son 30 gün."""
    names = {"date": "Gün", "sleep_hours": "Uyku (saat)", "hrv_ms": "HRV (ms)", "resting_hr": "Dinlenik nabız",
             "steps": "Adım", "active_kcal": "Aktif kalori", "exercise_min": "Egzersiz (dk)",
             "distance_km": "Mesafe (km)", "vo2max": "VO2max", "weight_kg": "Kilo", "source": "Kaynak"}
    metrics = pd.DataFrame([r for r in rows if r["date"] >= (today - timedelta(days=30)).isoformat()])
    if metrics.empty:
        show('<div class="wc-empty">Son 30 günde ölçüm yok. Telefon bağlantısı: Ayarlar > Telefon.</div>')
        return
    table = metrics.iloc[::-1][list(names)].rename(columns=names)
    table["Kaynak"] = table["Kaynak"].map(lambda s: SOURCES.get(s, s))
    st.dataframe(table, hide_index=True, width="stretch")


# =============================================================================================
# Ayarlar: profil, telefon, ajanlar, öğrenme ve sistem
# =============================================================================================

def settings_page():
    tb, llm, status = context()
    header("Ayarlar", "Profil, telefon bağlantısı, ajanlar, öğrenme ve sistem")
    t_profile, t_phone, t_agents, t_learning, t_system = st.tabs(
        [":material/person: Profil", ":material/smartphone: Telefon", ":material/smart_toy: Ajanlar",
         ":material/psychology: Öğrenme", ":material/settings: Sistem"])
    with t_profile:
        profile_tab()
    with t_phone:
        phone_tab(tb)
    with t_agents:
        chat.agents_view()
    with t_learning:
        learning_tab()
    with t_system:
        system_tab(tb, llm, status)


def profile_tab():
    p = db.get_profile()
    st.caption("Kalori ve protein hedefi bu bilgilerle hesaplanır. Kilo telefondan gelirse kendiliğinden güncellenir.")
    with st.form("profile"):
        a, b, c = st.columns(3)
        name = a.text_input("Ad", p["name"])
        sex = b.selectbox("Cinsiyet", ["male", "female"], ["male", "female"].index(p["sex"]),
                          format_func={"male": "Erkek", "female": "Kadın"}.get)
        age = c.number_input("Yaş", 14, 90, int(p["age"]))
        height = a.number_input("Boy (cm)", 120, 220, int(p["height_cm"]))
        weight = b.number_input("Kilo (kg)", 35.0, 250.0, float(p["weight_kg"]), 0.5)
        goal = c.selectbox("Hedef", list(GOALS), list(GOALS).index(p["goal"]), format_func=GOALS.get)
        target = a.number_input("Hedef kilo (kilo verme için, 0 = yok)", 0.0, 250.0,
                                float(p["target_weight_kg"] or 0), 0.5)
        weeks = b.number_input("Kaç haftada (0 = yok)", 0, 104, int(p["weeks_to_target"] or 0))
        days = c.slider("Haftada kaç gün kuvvet antrenmanı", 1, 6, int(p["training_days"]))
        minutes = a.number_input("Antrenman süresi (dk)", 20, 150, int(p["session_minutes"]), 5)
        hour = b.slider("Tercih ettiğin saat", 7, 21, int(p["preferred_hour"]))
        eq = {"salon": "Spor salonu", "dambil": "Evde dambıl", "ekipmansiz": "Ekipmansız"}
        equipment = c.selectbox("Ekipman", list(eq), list(eq).index(p["equipment"]), format_func=eq.get)
        act = {"az": "Az hareketli", "orta": "Orta", "cok": "Çok hareketli"}
        activity = a.selectbox("Gün içi hareket", list(act), list(act).index(p["activity"]), format_func=act.get)
        if st.form_submit_button("Kaydet", type="primary"):
            db.save_profile({"name": name, "sex": sex, "age": age, "height_cm": height, "weight_kg": weight,
                             "goal": goal, "target_weight_kg": target or None, "weeks_to_target": weeks or None,
                             "training_days": days, "session_minutes": minutes, "preferred_hour": hour,
                             "equipment": equipment, "activity": activity})
            db.set_setting("profile_confirmed", True)
            st.success("Kaydettim. Değişiklik bir sonraki haftalık planda kullanılır.")


def phone_tab(tb):
    """Telefon bağlantısı: verinin yolu, aktarım klasörü, hangi verilerin geldiği ve telefonda yapılacaklar."""
    today = clock.today()
    st.caption("Apple Watch ve iPhone ölçümlerin buradan gelir; gelen ölçümler Bugün sayfasında ve Kayıtlar > "
               "Ölçümler'de görünür.")
    show(w.flow([
        ("❤️", "Sağlık uygulaması", "Apple Watch ve iPhone ölçümleri burada toplanır."),
        ("⚡", "WellCrew Sağlık kestirmesi", "Her gün 09:00 ve 21:00'de son 3 günün ölçümlerini bir metin dosyasına yazar."),
        ("☁️", "iCloud Drive", "Dosya Kestirmeler > WellCrew klasörüne gider (saglik-tarih.txt)."),
        ("💻", "Bu bilgisayar", "iCloud uygulaması klasörü bilgisayara indirir. Veri başka bir sunucuya gitmez."),
        ("✨", "WellCrew", "Açıkken her dakika klasöre bakar, yeni dosyayı okur ve ekrana koyar."),
    ]))
    sync_card()
    show('<div class="wc-section">Telefondan gelen 9 veri</div>' + inventory(_metrics(tb, today, 90), today))
    phone_guide()
    history_import()


def sync_card():
    from ..integrations import shortcuts_sync
    with st.container(key="card_sync"):
        show(w.card_title("Telefon aktarımı", icon="smartphone"))
        if db.demo_mode():
            st.info("Örnek veri modundayken telefondan gelen veri alınmaz (Ayarlar > Sistem > Örnek veriden çık).")
            return
        folder = shortcuts_sync.find_folder()
        last = db.get_setting("shortcuts_last")
        a, b = st.columns([3, 1], vertical_alignment="bottom")
        if folder:
            files = sorted(folder.glob("saglik-*.txt"))
            a.markdown(f"Klasör: `{folder}`  \n{len(files)} dosya"
                       + (f" · telefondan son veri {_sync_text()} ({len(last['days'])} gün güncellendi)" if last else ""))
        else:
            a.warning("WellCrew klasörü bulunamadı. Bilgisayarda iCloud uygulaması kurulu ve iCloud Drive açık mı, "
                      "kestirme telefonda en az bir kez çalıştı mı? Klasör başka bir yerdeyse yolunu aşağıya yaz.")
        if b.button("🔄 Şimdi kontrol et", width="stretch"):
            show_phone_result(shortcuts_sync.import_new(force=True))
        custom = st.text_input("Klasör yolu (boş bırakırsan kendisi bulur)", db.get_setting("shortcuts_dir") or "",
                               placeholder=r"C:\Users\ahmet\iCloudDrive\iCloud~is~workflow~my~workflows\WellCrew")
        wanted = str(config.clean_path(custom)) if custom.strip() else ""
        if wanted != (db.get_setting("shortcuts_dir") or ""):
            db.set_setting("shortcuts_dir", wanted or None)
            st.rerun()


def show_phone_result(res: dict):
    """Telefon klasörünü okumanın sonucunu gösterir."""
    if res["status"] == "demo":
        st.info("Örnek veri modundayken telefondan gelen veri alınmaz (Ayarlar > Sistem > Örnek veriden çık).")
        return
    if res["status"] == "no_folder":
        st.error("Klasör bulunamadı.")
    elif not res["files"]:
        st.info("Klasörde henüz dosya yok. Kestirmeyi telefonda bir kez çalıştır.")
    else:
        span = f" ({res['days'][0]} - {res['days'][-1]})" if res["days"] else ""
        st.success(f"{res['files']} dosyadan {len(res['days'])} günün ölçümü alındı{span}.")
    if res["skipped"]:
        st.warning(f"{res['skipped']} satır okunamadı (tarih ya da değer anlaşılmadı).")
    if res["unknown"]:
        st.info("WellCrew'un tanımadığı türler atlandı: " + ", ".join(res["unknown"][:8]))
    for e in res["errors"]:
        st.warning(e)


def inventory(rows: list[dict], today: date) -> str:
    cards = []
    for i, m in enumerate(METRICS):
        vals = [r for r in rows if r.get(m.key) is not None]
        if vals:
            last = vals[-1]
            badge = '<span class="wc-badge ok">✓ geliyor</span>'
            status = (f"<p><b>{len(vals)} gün</b> veri var. En son {_short(last['date'])}: "
                      f"<b>{_val(m.key, last[m.key])}</b></p>")
            if date.fromisoformat(last["date"]) < today - timedelta(days=3) and m.daily != "son":
                status += f"<p>⚠️ {_short(last['date'])} tarihinden beri yeni veri yok.</p>"
        else:
            badge = '<span class="wc-badge no">henüz gelmedi</span>'
            status = f"<p>⚠️ <b>Gelmesi için:</b> {w.esc(m.phone_tip)}</p>"
        grouping = " · 'Gün'e göre gruplanır" if m.group_by_day else ""
        cards.append(
            f'<div class="wc-tile" style="animation-delay:{0.04 * i:.2f}s"><div class="wc-tile-top">'
            f'<span class="wc-icon" style="background:{rgba(metric_color(m.key), .17)}">{m.icon}</span>'
            f'<span class="wc-tile-name">{w.esc(m.name)}</span>{badge}</div>'
            f'<p>Sağlık\'taki adı: <b>{w.esc(m.health_name)}</b> · kod <b>{m.code}</b>{grouping}</p>'
            f'{status}<p>📍 <b>Ekranda:</b> {w.esc(m.shown_in)}</p><p>🧠 <b>Koç:</b> {w.esc(m.used_for)}</p></div>')
    return '<div class="wc-inv">' + "".join(cards) + "</div>"


def phone_guide():
    with st.expander("Telefonda yapman gerekenler (kestirme kurulumu)", icon=":material/phone_iphone:"):
        st.markdown(
            "1. **Kestirmeyi yenile.** Kestirmeler'de **WellCrew Sağlık**'ı aç, sağ alttaki yazı kutusuna aşağıdaki "
            "metni yapıştır ya da yeni bir kestirme oluştur (+). Yeni metin 9 veri türünü ister; eski kestirmede "
            "Egzersiz Dakikaları ve Yürüme + Koşu Mesafesi yoktu.\n"
            "2. **İzinleri ver.** İlk çalıştırmada Sağlık erişimi sorarsa hepsine izin ver.\n"
            "3. **Otomasyon kur.** Kestirmeler > Otomasyon > + > Günün Saati: 09:00 ve 21:00, Her Gün, Hemen Çalıştır.\n"
            "4. **Geceleri saati tak.** Uyku, HRV ve dinlenik nabız saat takılıyken ölçülür. iPhone'da Sağlık > Uyku "
            "> Uyku Programı açık olsun.\n"
            "5. **Tartıldığında** kilonu iPhone'da Sağlık > Kilo'ya ekle.")
        st.code(shortcut_description(), language=None, wrap_lines=True)
        st.caption("Ayrıntılı rehber: WellCrew klasöründe docs/KESTIRME_REHBERI.md. Veri senin iCloud hesabından geçer, "
                   "başka bir sunucuya gönderilmez.")


def history_import():
    with st.expander("Geçmiş veriyi bir kez yükle (Apple Health dışa aktarımı)", icon=":material/upload_file:"):
        st.write("iPhone > Sağlık > profil resmi > 'Tüm sağlık verilerini dışa aktar'. Oluşan export.zip dosyasını "
                 "bilgisayara kopyala ve buraya yükle ya da dosya yolunu yaz. Son 120 günün ölçümleri ve "
                 "antrenmanları alınır.")
        up = st.file_uploader("export.zip ya da export.xml", type=["zip", "xml"])
        path = st.text_input("ya da export.zip dosyasının yolu (büyük dosyalar için)",
                             placeholder=r"C:\Users\ahmet\Downloads\export.zip")
        if st.button("İçe aktar") and (up or path.strip()):
            from ..integrations import apple_health, shortcuts_sync
            folder = None if up else config.clean_path(path)
            if folder and shortcuts_sync.is_phone_folder(folder):
                db.set_setting("shortcuts_dir", str(folder))
                st.info("Bu, kestirmenin dosya yazdığı klasör. Telefon klasörü olarak kaydettim ve içindekileri okudum.")
                show_phone_result(shortcuts_sync.import_new(force=True))
                return
            src = path
            if up:
                src = config.DATA_DIR / ("upload_" + up.name)
                src.write_bytes(up.getbuffer())
            try:
                with st.spinner("Okunuyor (büyük dosyalarda birkaç dakika sürebilir)..."):
                    res = apple_health.import_file(src)
            except apple_health.ExportError as e:
                st.error(str(e))
            else:
                st.success(f"{res['days']} günlük ölçüm ({res['first']} - {res['last']}) ve "
                           f"{res['workouts']} antrenman alındı.")


def learning_tab():
    enabled = st.toggle("Bellek açık (geri almalardan öğrensin)", value=learning.memory_enabled())
    if enabled != learning.memory_enabled():
        db.set_setting("memory_enabled", enabled)
        st.rerun()
    st.subheader("Öğrenilen kurallar")
    rules = db.active_rules()
    if not rules:
        st.write("Henüz kural yok. Bir eylemi aynı sebeple iki kez geri alınca kural oluşur "
                 "(yemek, hareket ve 'iyi hissediyorum' hemen).")
    for rule in rules:
        a, b = st.columns([5, 1])
        a.write(f"• {rule['text']}  \n_{rule['created_at'][:16].replace('T', ' ')}_")
        if b.button("Kaldır", key=f"rule_{rule['id']}"):
            db.set_rule_active(rule["id"], False)
            st.rerun()
    st.subheader("Haftalık geri alma oranı")
    rates = pd.DataFrame(learning.undo_rate_by_week())
    if rates.empty:
        st.write("Henüz eylem yok.")
    else:
        st.bar_chart(rates.set_index("week")["rate"], color=C["data"])
    st.subheader("Öğrenme deneyi (simülasyon)")
    report = config.RESULTS_DIR / "learning_experiment.md"
    if report.exists():
        st.markdown(report.read_text(encoding="utf-8"))
        img = config.RESULTS_DIR / "learning_experiment.png"
        if img.exists():
            st.image(str(img))
    if st.button("Deneyi çalıştır (20 sanal kullanıcı, 8 hafta)"):
        with st.spinner("Simülasyon çalışıyor..."):
            out = subprocess.run([sys.executable, "-m", "wellcrew.evaluation.learning_experiment"],
                                 cwd=str(config.ROOT), capture_output=True, text=True, encoding="utf-8")
        if out.returncode:
            st.error(out.stderr[-2000:])
        st.rerun()


def system_tab(tb, llm, llm_status):
    st.subheader("Örnek veri")
    if db.demo_mode():
        st.info(f"Örnek veri modu açık: bugün {nice_date(clock.today())} kabul ediliyor.")
        if st.button("Örnek veriden çık", type="primary"):
            _clear_demo()
    scenario = st.selectbox("Senaryo", list(demo_data.SCENARIOS), format_func=demo_data.SCENARIOS.get)
    st.caption("Örnek veri gerçek ölçüm değildir; sadece ajanları denemek içindir. Yüklemek BÜTÜN verini siler "
               "(telefondan gelenler dahil; örnek veriden çıkınca telefon klasöründeki dosyalar yeniden okunur).")
    sure_demo = st.checkbox("Anladım, örnek veriyi yükle")
    if st.button("Örnek veriyi yükle", disabled=not sure_demo):
        db.backup()
        with st.spinner("Yükleniyor..."):
            demo_data.load(scenario, toolbox=tb, llm=llm)
        st.rerun()

    st.subheader("Takvim")
    backend = st.radio("Hangi takvim?", ["local", "google"], ["local", "google"].index(backend_name()),
                       format_func={"local": "Yerel (sadece bu uygulamada)", "google": "Google Calendar ve Tasks"}.get,
                       horizontal=True)
    from ..integrations import google_api
    if backend == "google":
        if not google_api.has_client_file():
            cred = st.file_uploader("credentials.json (README'deki Google adımlarıyla indirilen dosya)", type=["json"])
            if cred:
                try:
                    google_api.save_client_file(cred.getvalue())
                    st.success("Kaydettim.")
                except Exception as e:
                    st.error(str(e))
        elif not google_api.is_connected():
            if st.button("Google'a bağlan (tarayıcıda izin ver)"):
                try:
                    google_api.credentials(interactive=True)
                    st.success("Bağlandı.")
                except Exception as e:
                    st.error(str(e))
        else:
            st.success("Google bağlı.")
    if backend != backend_name():
        if backend == "google" and not google_api.is_connected():
            st.warning("Önce Google'a bağlan; sonra seçim kaydedilir.")
        else:
            db.set_setting("calendar_backend", backend)
            st.rerun()

    st.subheader("Dil modeli")
    if config.LLM_PROVIDER == "api":
        host = config.API_BASE_URL.split("//")[-1].split("/")[0]
        st.caption(f"Model bulutta çalışıyor: {config.API_MODEL} ({host}). Değiştirmek için .env dosyasındaki "
                   "WELLCREW_API_MODEL satırı değişir.")
        model = db.get_setting("model") or config.MODEL
    else:
        model = st.text_input("Ollama modeli", db.get_setting("model") or config.MODEL)
    fake = st.checkbox("Modeli kullanma (kural tabanlı mod)", db.get_setting("force_fake_llm", False))
    if st.button("Model ayarını kaydet"):
        db.set_setting("model", model)
        db.set_setting("force_fake_llm", fake)
        st.session_state.pop("llm_status", None)
        st.rerun()
    st.caption(f"Durum: {llm_status} · Araçlar: {'MCP sunucuları' if tb.kind == 'mcp' else 'doğrudan çağrı'}")
    with st.expander("Örnekleme ayarları (temperature, top-k, top-p)"):
        st.caption("Modelin her adımda bir sonraki kelimeyi nasıl seçtiği. Ayarlar kodda tek yerde durur: "
                   "wellcrew/config.py içindeki SAMPLING.")
        st.dataframe([{"Ayar": name, "temperature": o["temperature"], "top_k": o["top_k"], "top_p": o["top_p"],
                       "en fazla token": o["num_predict"], "Kullanan ajanlar": config.SAMPLING_USERS[name]}
                      for name, o in config.SAMPLING.items()], hide_index=True, use_container_width=True)

    st.subheader("Otomatik çalışma")
    sched = st.checkbox("Sabah 07:00 kontrolü ve pazar 19:00 planlaması otomatik çalışsın (uygulama açıkken)",
                        db.get_setting("scheduler_enabled", True))
    if sched != db.get_setting("scheduler_enabled", True):
        db.set_setting("scheduler_enabled", sched)

    st.subheader("Tehlikeli bölge")
    sure = st.checkbox("Eminim, bütün verilerimi silmek istiyorum")
    if st.button("Tüm verimi sil", disabled=not sure):
        db.backup()
        db.reset_all()
        db.set_setting("demo_today", None)
        st.rerun()
