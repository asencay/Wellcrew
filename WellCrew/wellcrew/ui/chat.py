"""Bugün sayfasının sağındaki sohbet ve Ayarlar > Ajanlar bölümü.

Sohbet Bugün sayfasının sağında durur ve sayfa kaysa da görünür kalır. Kullanıcı tek bir koçla konuşur: yazdığın
mesajı Baş Koç okur ve işi doğru ajana verir. Hangi ajanın ne yaptığı ana ekranda gösterilmez (24 Kasım 2026:
kullanıcının bunu bilmesi gerekmiyor); merak eden Ayarlar > Ajanlar'da son işin adımlarını görür.
"""
import threading
import time
from datetime import datetime

import streamlit as st

from .. import db
from ..agents import head_coach
from . import widgets as w

SUGGESTIONS = ["Bugün nasılım?", "Dün kaç adım attım?", "Haftamı planla"]
WELCOME = ("Merhaba, ben koçun. Yaptığın antrenmanı ya da yediğini yaz, **Kayıtlar**'a kaydedeyim "
           "(*squat 80 kg 5x5 yaptım*). Verilerini sorabilir (*dün kaç adım attım?*) ya da nasıl hissettiğini "
           "anlatabilirsin (*bacaklarım çok ağrıyor*).")
COACH_AVATAR, USER_AVATAR = ":material/auto_awesome:", ":material/person:"     # emoji yerine Material ikonları

# Ajanların adı (izdeki satırlar bu adla başlar), Ayarlar > Ajanlar'daki kısa adı ve ikonu.
AGENTS = [("Baş Koç", "Baş Koç", "sparkles"), ("Kayıt ajanı", "Kayıt", "notebook-pen"),
          ("Toparlanma ajanı", "Toparlanma", "heart-pulse"), ("Takvim ajanı", "Takvim", "calendar"),
          ("Antrenman ajanı", "Antrenman", "dumbbell"), ("Beslenme ajanı", "Beslenme", "salad"),
          ("Veri ajanı", "Veri", "chart-line"), ("Güvenlik denetçisi", "Güvenlik", "shield-check")]


def _show(body: str):
    st.markdown(f'<div class="wc-block">{body}</div>'.replace("\n", " "), unsafe_allow_html=True)


def _picked():
    """Örnek soruya basılınca soruyu sıraya koyar ve seçimi temizler (aynı örneğe tekrar basılabilsin)."""
    choice = st.session_state.get("wc_suggest")
    if choice:
        st.session_state["wc_pending"] = choice
        st.session_state["wc_suggest"] = None


_warmed_at = 0.0


def warm_up(llm):
    """Bugün sayfası açılınca dil modelini arka planda belleğe yükler; sen yazarken model hazır olur.
    Ollama modeli 5 dakika kullanılmayınca bellekten çıkarır; bu yüzden en fazla 4 dakikada bir çalışır."""
    global _warmed_at
    if llm.is_fake or time.time() - _warmed_at < 240:
        return None

    def run():
        try:
            llm.warm_up()
        except Exception:  # noqa: BLE001  (Ollama kapalıysa sohbet zaten kural tabanlı yedeğe geçer)
            pass
    _warmed_at = time.time()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def remember(what: str, trace: list[str], text: str = ""):
    """Ajanların son işini saklar; Ayarlar > Ajanlar bunu gösterir (sayfa yenilense de kalır)."""
    db.set_setting("last_run", {"what": what, "text": text[:90], "time": datetime.now().strftime("%H:%M"),
                                "trace": list(trace or [])})


def _messages():
    history = db.chat_history(40)
    if not history:
        with st.chat_message("assistant", avatar=COACH_AVATAR):
            st.markdown(WELCOME)
    for m in history:
        with st.chat_message(m["role"], avatar=COACH_AVATAR if m["role"] == "assistant" else USER_AVATAR):
            st.markdown(m["content"])


def panel(tb, llm):
    """Sohbet kartı: koçun adı, mesajlar (koçunki solda, seninki sağda), üç örnek soru ve yazı kutusu."""
    with st.container(key="card_chat"):
        model = "kural tabanlı yedek" if llm.is_fake else llm.model
        tip = (f"Dil modeli: {model}. Senin verinle ilgili sayılar ölçümlerinden kodla hesaplanır; dil modeli "
               "sadece anlatır.")
        _show(f'<div class="wc-chathead"><span class="wc-avatar">{w.ic("sparkles")}</span>'
              '<div class="wc-chathead-text"><b>Koçun</b><span>Antrenmanını, yediğini ya da nasıl hissettiğini yaz'
              f'</span></div><span class="wc-model" title="{w.esc(tip)}">{w.esc(model)}</span></div>')
        log = st.container(height=520, key="wc_chat_log", border=False, autoscroll=True)
        st.pills("Örnek sorular", SUGGESTIONS, key="wc_suggest", on_change=_picked, label_visibility="collapsed")
        prompt = st.chat_input("Koçuna yaz (ör. squat 80 kg 5x5 yaptım)", key="wc_chat_input")
        text = prompt or st.session_state.pop("wc_pending", None)
        with log:
            _messages()
            if text:
                with st.chat_message("user", avatar=USER_AVATAR):
                    st.markdown(text)
                with st.chat_message("assistant", avatar=COACH_AVATAR):
                    with st.spinner("Koçun düşünüyor..."):
                        state = head_coach.chat(text, tb, llm)
                    st.markdown(state["reply"])
                remember("Sohbet", state.get("trace", []), text)


def _split(line: str) -> tuple[int | None, str]:
    """İzdeki satırın hangi ajana ait olduğunu bulur: (AGENTS içindeki sırası, satırın geri kalanı)."""
    for i, (name, _, _) in enumerate(AGENTS):
        if line.startswith(name):
            return i, line[len(name):].lstrip(" :")
    return None, line


def agents_view():
    """Ayarlar > Ajanlar: ekip (son işte çalışanlar koyu) ve son işin adımları (sohbet mesajı, sabah kontrolü ya
    da haftalık plan). Ana ekranda yok; kullanıcı yalnız koçu görür."""
    run = db.get_setting("last_run") or {}
    steps = [_split(line) for line in run.get("trace", [])]
    active = {i for i, _ in steps if i is not None}
    team = "".join(f'<span class="wc-agent{" on" if i in active else ""}">{w.ic(icon)}{w.esc(short)}</span>'
                   for i, (_, short, icon) in enumerate(AGENTS))
    if steps:
        said = f" · “{w.esc(run['text'])}”" if run.get("text") else ""
        right = w.esc(run.get("time", ""))
        items = "".join(
            f'<li><span class="wc-step-agent">{w.esc(AGENTS[i][1]) if i is not None else "Adım"}</span>'
            f'<span>{w.esc(w.cap(rest))}</span></li>' for i, rest in steps)
        body = (f'<div class="wc-run"><b>Son iş:</b> {w.esc(run.get("what", ""))}{said}</div>'
                f'<ol class="wc-steps">{items}</ol>')
    else:
        right = ""
        body = ('<p class="wc-muted" style="margin:0">Koça bir mesaj yazınca ya da bir düğmeye basınca hangi '
                "ajanın ne yaptığı burada adım adım görünür.</p>")
    with st.container(key="card_agents"):
        _show(w.card_title("Son işte ajanlar ne yaptı?", icon="bot", right=right)
              + '<p class="wc-teamnote">Sen yalnız koçla konuşursun. Arkada Baş Koç mesajı okur ve işi doğru ajana '
                "verir; Güvenlik denetçisi her cevaba ve plana bakar.</p>"
              + f'<div class="wc-team">{team}</div>' + body)
