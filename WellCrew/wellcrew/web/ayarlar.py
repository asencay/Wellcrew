"""Ayarlar sayfasının verisi (C. Canlı tasarımı): Ajanlar, Öğrenme, Yapay zekâ ve Profil.

Her bölümün verisi burada hazırlanır; değişiklikler server.py'deki /api/... adreslerine gider.
- Ajanlar: ekipteki 8 ajan. Toparlanma ve Takvim ajanı kapatılabilir (kapalıyken ne olduğu NOTES'ta yazar,
  davranışı head_coach'taki sabah kontrolü uygular); diğerleri hep açık.
- Ajan grafiği: iş akışlarının çizimi ve ajan günlüğü (graphs.py).
- Öğrenme: hafıza düğmesi, öğrendikleri (silinebilir) ve öğrenme deneyinin sonucu. Deney bir SİMÜLASYONDUR
  (20 sanal kullanıcı); sonucu results/learning_experiment.json'dan okunur, grafik ve altında bunu söyler.
- Yapay zekâ: model (EVREN ya da bu bilgisayardaki Ollama) ya da "Yalnız kurallar" (modelsiz yedek).
- Profil: yaş, boy, kilo, hedef ve antrenman tercihleri. Kaydedince koç yeni günlük hedefi söyler.
Çizim yapmaz: grafik dışında her şey sayı ve kısa metin olarak tarayıcıya gider (static/ayarlar.js çizer).
"""
import json
import math
from datetime import date, timedelta

from .. import catalog, clock, config, db, memory
from ..agents import limits, morning_graph, nutrition
from ..services import learning
from .. import dashboard as dash
from ..dashboard import cap
from . import views

# --- ikonlar (24x24, çizgi) ------------------------------------------------------------------------

ICON = {
    "coach": "M6.4 9l2.55 6.4 3.05-7.2 3.05 7.2 2.55-6.4",
    "pen": "M5 19l1.2-4.3 9.4-9.4a1.9 1.9 0 0 1 2.7 0l.4.4a1.9 1.9 0 0 1 0 2.7l-9.4 9.4zM13.6 7.2l3.2 3.2",
    "gauge": "M4.5 16.5a7.5 7.5 0 1 1 15 0M12 16.5l3.2-4.2",
    "cal": "M6.5 5.5h11a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2v-10a2 2 0 0 1 2-2zM4.5 10h15M9 3.5v4M15 3.5v4",
    "dumb": "M7 7v10M17 7v10M4 9.5v5M20 9.5v5M7 12h10",
    "leaf": "M5.5 18.5c0-7.5 4.8-12.4 13-13-.6 8.2-5.5 13-13 13zM5.5 18.5l6.5-6.5",
    "chart": "M4.5 19.5h15M6.5 15.5l3.5-4.5 3 2.5 4.5-6",
    "shield": "M12 3.5l7 2.8v5c0 4.3-2.9 7.6-7 9.2-4.1-1.6-7-4.9-7-9.2v-5zM9.2 12l2 2 3.8-4",
    "clock": "M12 7.5V12l3 2M12 20.5a8.5 8.5 0 1 1 0-17 8.5 8.5 0 0 1 0 17z",
    "bowl": "M4 11.5h16a8 8 0 0 1-16 0zM9.5 8c0-1.4 1-1.9 1-3.3M13.5 8c0-1.4 1-1.9 1-3.3",
}

# --- ajanlar ---------------------------------------------------------------------------------------

ROLES = {  # ajanın adı -> (ne yaptığı, ikonu)
    "Baş Koç": ("İşi ajanlara dağıtır, günün mesajını yazar", "coach"),
    "Kayıt ajanı": ("Yazdığın antrenmanı ve öğünü kaydeder", "pen"),
    "Toparlanma ajanı": ("Hazır olmanı ölçer", "gauge"),
    "Takvim ajanı": ("Antrenmanları takvime koyar ve taşır", "cal"),
    "Antrenman ajanı": ("Haftanın antrenmanlarını yazar", "dumb"),
    "Beslenme ajanı": ("Menüyü ve kalori hedefini hazırlar", "leaf"),
    "Veri ajanı": ("Verilerinle ilgili soruları cevaplar", "chart"),
    "Güvenlik denetçisi": ("Riskli planı ve cevabı durdurur", "shield"),
}
NOTES = {  # kapatılabilen ajanlar: kapalıyken ne olur (morning_graph.SWITCHABLE ile aynı adlar)
    morning_graph.TOPARLANMA: "Kapalıyken planın hazır olmana göre değişmez.",
    morning_graph.TAKVIM: "Kapalıyken sabah takvimine dokunmaz, sadece önerir.",
}


def agents() -> list[dict]:
    out = []
    for i, (name, _, _) in enumerate(dash.AGENTS):
        role, icon = ROLES[name]
        switch = name in morning_graph.SWITCHABLE
        out.append({"i": i, "key": name, "name": name, "role": role, "icon": ICON[icon], "lock": not switch,
                    "on": morning_graph.agent_on(name) if switch else True, "note": NOTES.get(name, "")})
    return out


# --- öğrenme ---------------------------------------------------------------------------------------

SLOT_WORD = {"morning": "Sabah", "afternoon": "Öğleden sonra", "evening": "Akşam"}
RULE_ICON = {"earliest_hour": "clock", "latest_start_hour": "clock", "avoid_slot": "clock", "avoid_weekday": "cal",
             "exclude_food": "bowl", "exclude_exercise": "dumb", "readiness_offset": "gauge"}


def rule_label(r: dict) -> str:
    """Kuralın kısa adı ("Brokoli yok", "Akşam antrenman yok"); uzun açıklaması r['text']."""
    p, kind = r["params"], r["rule_type"]
    if kind == "avoid_slot":
        slot = SLOT_WORD[p["slot"]]
        return f"{slot if p.get('weekday') is None else clock.WEEKDAYS[p['weekday']] + ' ' + slot.lower()} antrenman yok"
    if kind == "avoid_weekday":
        return f"{clock.WEEKDAYS[p['weekday']]} antrenman yok"
    if kind == "earliest_hour":
        return f"En erken saat {p['hour']:02d}:00"
    if kind == "latest_start_hour":
        return f"En geç başlama {p['hour']:02d}:00"
    if kind == "exclude_food":
        return f"{cap(p['food'])} yok"
    if kind == "exclude_exercise":
        return f"{cap(p['exercise'])} yok"
    if kind == "readiness_offset":
        return f"Hazırlık eşiği {abs(p['delta'])} puan düşük"
    return r["text"]


def learned() -> list[dict]:
    """Uzun süreli hafızadakiler: geri almalardan öğrenilen kurallar ve kullanıcının sohbette söyledikleri."""
    rules = [{"id": r["id"], "label": rule_label(r), "text": r["text"],
              "icon": ICON[RULE_ICON.get(r["rule_type"], "clock")]} for r in learning.rules()]
    facts = [{"id": m["id"], "label": m["text"].rstrip("."), "text": m["text"], "icon": ICON["pen"]}
             for m in memory.recall("bilgi")]
    return rules + facts


def undone() -> list[dict]:
    """Kullanıcının geri aldığı son kararlar ve nedenleri: kurallar bunlardan öğrenilir."""
    acts = [a for a in db.list_actions(1000) if a["status"] == "undone" and a["undo_reason_code"] in learning.REASONS]
    return [{"id": a["id"], "day": clock.nice_date(a["ts"]), "text": a["summary"],
             "why": a["undo_reason_text"] or learning.REASONS[a["undo_reason_code"]]} for a in acts[:5]]


def pct(v: float) -> str:
    """43.1 -> '%43,1'; 0 -> '%0'"""
    v = round(v, 1)
    return "%" + (str(int(v)) if v == int(v) else f"{v:.1f}".replace(".", ","))


def _f(v: float) -> str:
    return ("%.1f" % v).rstrip("0").rstrip(".")


def chart_svg(on: list[float], off: list[float], narrow: bool = False) -> str:
    """Hafıza açık ve kapalıyken haftalık geri alma oranı (yüzde): iki çizgi, uçlarında adları, üzerine gelince
    haftanın iki değeri. Sayılar sunucuda hesaplanan deney sonucundan gelir (kullanıcı metni içermez).
    narrow=True: telefon için dar çizim; çizgilerin adları grafiğin üstündeki küçük açıklamada durur."""
    n = len(on)
    top = max(50, math.ceil(max(on + off) / 25) * 25)
    W, x0, x1 = (340, 50, 330) if narrow else (720, 60, 578)
    edge = W - 4 if narrow else 590                              # ipucu kutusu bu çizgiyi geçmesin
    dx = (x1 - x0) / max(1, n - 1)
    X = lambda i: x0 + dx * i                                    # noqa: E731
    Y = lambda v: 222 - v * 190 / top                            # noqa: E731
    out = [f'<svg class="lcv {"nar" if narrow else "wid"}" width="{W}" height="268" viewBox="0 0 {W} 268" '
           'aria-hidden="true">']
    for v in (top, top / 2, 0):
        out.append(f'<line class="{"bl" if v == 0 else "gl"}" x1="{x0 - 8}" y1="{_f(Y(v))}" x2="{x1 + 12}" '
                   f'y2="{_f(Y(v))}"></line>'
                   f'<text class="ax" x="{x0 - 18}" y="{_f(Y(v) + 4.5)}" text-anchor="end">{pct(v)}</text>')
    out += [f'<text class="ax" x="{_f(X(i))}" y="248" text-anchor="middle">{i + 1}</text>' for i in range(n)]
    out.append('<text class="ax" x="0" y="248">Hafta</text>')
    path = lambda vals: "M" + " L".join(f"{_f(X(i))} {_f(Y(v))}" for i, v in enumerate(vals))   # noqa: E731
    out.append(f'<path class="ln l2" d="{path(off)}" pathLength="100"></path>'
               f'<path class="ln l1" d="{path(on)}" pathLength="100"></path>')
    xe = X(n - 1)
    out.append(f'<circle class="ed e2" cx="{_f(xe)}" cy="{_f(Y(off[-1]))}" r="5.5" stroke="#FFFFFF" stroke-width="2.5"></circle>'
               f'<circle class="ed e1" cx="{_f(xe)}" cy="{_f(Y(on[-1]))}" r="5.5" stroke="#FFFFFF" stroke-width="2.5"></circle>')
    if not narrow:
        yo, yn = Y(off[-1]), Y(on[-1])
        if abs(yo - yn) < 36:                                    # uçlar yakınsa adlar üst üste binmesin
            mid = (yo + yn) / 2
            yo, yn = (mid - 18, mid + 18) if yo <= yn else (mid + 18, mid - 18)
        out.append(f'<g class="el e2"><text class="lb" x="600" y="{_f(yo - 3)}">Hafıza kapalı</text>'
                   f'<text class="lv" x="600" y="{_f(yo + 15)}">{pct(off[-1])}</text></g>'
                   f'<g class="el e1"><text class="lb" x="600" y="{_f(yn - 3)}">Hafıza açık</text>'
                   f'<text class="lv" x="600" y="{_f(yn + 15)}">{pct(on[-1])}</text></g>')
    for i in range(n):
        x = X(i)
        tx = x + 14 if x + 14 + 132 <= edge else x - 14 - 132
        out.append(f'<g class="hw"><rect class="hit" x="{_f(x - dx / 2)}" y="20" width="{_f(dx)}" height="214"></rect>'
                   f'<line class="hx" x1="{_f(x)}" y1="28" x2="{_f(x)}" y2="222" stroke="#C9C3D6" stroke-width="1.5"></line>'
                   f'<circle class="hd" cx="{_f(x)}" cy="{_f(Y(off[i]))}" r="5.5" fill="#8C84A0" stroke="#FFFFFF" stroke-width="2.5"></circle>'
                   f'<circle class="hd" cx="{_f(x)}" cy="{_f(Y(on[i]))}" r="5.5" fill="#6A4CE2" stroke="#FFFFFF" stroke-width="2.5"></circle>'
                   f'<g class="tp"><rect x="{_f(tx)}" y="80" width="132" height="72" rx="12"></rect>'
                   f'<text class="t1" x="{_f(tx + 14)}" y="103">{i + 1}. hafta</text>'
                   f'<circle cx="{_f(tx + 18)}" cy="120" r="4" fill="#A996F5"></circle>'
                   f'<text class="t2" x="{_f(tx + 28)}" y="124.5">Açık {pct(on[i])}</text>'
                   f'<circle cx="{_f(tx + 18)}" cy="139" r="4" fill="#C9C3D6"></circle>'
                   f'<text class="t2" x="{_f(tx + 28)}" y="143.5">Kapalı {pct(off[i])}</text></g></g>')
    out.append("</svg>")
    return "".join(out)


def simulation() -> dict | None:
    """Öğrenme deneyinin (simülasyon) sonucu: grafik, ekran okuyucu için tablo ve açıklama. Deney hiç
    çalıştırılmadıysa None (python -m wellcrew.evaluation.learning_experiment)."""
    try:
        data = json.loads((config.RESULTS_DIR / "learning_experiment.json").read_text(encoding="utf-8"))
        weekly = data["weekly"]
        on = [100 * w["undo_rate_acik"] for w in weekly]
        off = [100 * w["undo_rate_kapali"] for w in weekly]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not weekly:
        return None
    rows = "".join(f"<tr><th scope=\"row\">{i + 1}. hafta</th><td>{pct(a)}</td><td>{pct(b)}</td></tr>"
                   for i, (a, b) in enumerate(zip(on, off)))
    table = ('<table class="sr"><caption>Geri alınan öneriler (simülasyon)</caption><thead><tr><th scope="col">Hafta</th>'
             '<th scope="col">Hafıza açık</th><th scope="col">Hafıza kapalı</th></tr></thead><tbody>' + rows + "</tbody></table>")
    return {"svg": chart_svg(on, off) + chart_svg(on, off, narrow=True), "table": table,
            "end": {"on": pct(on[-1]), "off": pct(off[-1])},
            "cap": f"Simülasyon: {data.get('users', '?')} sanal kullanıcı, {len(weekly)} hafta. Gerçek kullanıcı verisi değil."}


# --- yapay zekâ ------------------------------------------------------------------------------------

def model_view(ok: bool | None) -> dict:
    """ok: model en son sorulduğunda hazır mıydı (None: henüz bilinmiyor). mode 'rules' ise koç modelsiz, hazır
    kalıplarla çalışır (Ayarlar'daki eski "Modeli kullanma" seçeneğiyle aynı ayar: force_fake_llm)."""
    if config.LLM_PROVIDER == "api":
        evren = "evren" in config.API_BASE_URL
        host = config.API_BASE_URL.split("//")[-1].split("/")[0]
        name = "EVREN" if evren else host
        ai = {"kind": "cloud", "name": name, "sub": config.API_MODEL, "tag": "Yerli altyapı" if evren else "Bulut",
              "where": name, "cap": (f"Sayıları kod hesaplar, {name} cevabı yazar. Bunun için mesajın "
                                     + ("EVREN'e gider." if evren else f"{host} adresine gider."))}
    else:
        ai = {"kind": "local", "name": "Bu bilgisayar", "sub": config.MODEL,
              "tag": "İnternetsiz", "where": "bu bilgisayarda",
              "cap": "Sayıları kod hesaplar, model cevabı bu bilgisayarda yazar. Mesajın dışarı çıkmaz."}
    rules_only = config.FAKE_LLM or bool(db.get_setting("force_fake_llm", False))
    return {"mode": "rules" if rules_only else "ai", "ai": ai, "ok": ok, "locked": config.FAKE_LLM,
            "rulesCap": "Cevaplar hazır kalıplarla yazılır. Mesajın WellCrew'dan dışarı çıkmaz."}


def set_model(mode: str):
    if mode not in ("ai", "rules"):
        raise ValueError("Bilinmeyen seçim.")
    db.set_setting("force_fake_llm", mode == "rules")


# --- profil ----------------------------------------------------------------------------------------

STEPPERS = {  # alan -> (etiket, birim, en az, en çok, adım); sınırlar eski Ayarlar sayfasıyla aynı
    "age": ("Yaş", "", 14, 90, 1),
    "height_cm": ("Boy", "cm", 120, 220, 1),
    "weight_kg": ("Kilo", "kg", 35, 250, 0.5),
    "target_weight_kg": ("Hedef kilo", "kg", 35, 250, 0.5),
    "weeks_to_target": ("Kaç haftada", "hafta", 1, 104, 1),
    "training_days": ("Haftada", "gün", 1, 6, 1),
    "session_minutes": ("Süre", "dk", 20, 150, 5),
    "preferred_hour": ("Saat", "", 7, 21, 1),
}
CHOICES = {
    "goal": [("kas", "Kas kazan"), ("kondisyon", "Kondisyon"), ("koru", "Formu koru"), ("kilo_ver", "Kilo ver"),
             ("kilo_al", "Kilo al")],
    "sex": [("male", "Erkek"), ("female", "Kadın")],
    "equipment": [("salon", "Spor salonu"), ("dambil", "Evde dambıl"), ("ekipmansiz", "Ekipmansız")],
    "activity": [("az", "Az"), ("orta", "Orta"), ("cok", "Çok")],
    "level": [("yeni", "Yeni başlıyorum"), ("duzenli", "Düzenli yapıyorum")],
}
OPTIONAL = ("target_weight_kg", "weeks_to_target")      # yalnız "Kilo ver" ve "Kilo al" hedeflerinde kullanılır
WEIGHT_GOALS = ("kilo_ver", "kilo_al")


def phone_view(today: date) -> dict:
    """Profil başlığındaki küçük etiket: telefondan (Apple Sağlık) en son ne zaman veri geldiği."""
    if db.demo_mode():
        return {"state": "demo", "text": "Örnek veri"}
    sync = views.sync_time()
    if not sync:
        return {"state": "none", "text": "Henüz veri gelmedi"}
    day = date.fromisoformat(sync[:10])
    when = ("bugün" if day == today else "dün" if day == today - timedelta(days=1)
            else views.short_date(sync[:10]))
    return {"state": "ok" if day >= today - timedelta(days=1) else "old", "text": f"Son veri {when} {sync[11:16]}"}


def form_view() -> dict:
    """Profil formunun alanları: Ayarlar > Profil ve /hedef aynı formu kullanır."""
    p = db.get_profile()
    return {"v": {k: p.get(k) for k in [*STEPPERS, *CHOICES, "limitations"]},
            "steppers": {k: {"label": lab, "unit": unit, "min": lo, "max": hi, "step": step}
                         for k, (lab, unit, lo, hi, step) in STEPPERS.items()},
            "choices": {k: [{"k": v, "label": lab} for v, lab in opts] for k, opts in CHOICES.items()},
            "areas": [{"k": k, "label": lab} for k, lab in catalog.AREAS.items()]}


def profile_view(today: date) -> dict:
    return {**form_view(), "phone": phone_view(today)}


def clean_profile(raw: dict) -> dict:
    """Formdan gelen profili denetler ve kaydedilecek hâline getirir; hatalıysa ValueError (Türkçe)."""
    out = {}
    for k, (label, _, lo, hi, step) in STEPPERS.items():
        v = raw.get(k)
        if v is None and k in OPTIONAL:
            out[k] = None
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"{label} {lo} ile {hi} arasında olmalı.")
        out[k] = round(v * 2) / 2 if step == 0.5 else int(round(v))
    for k, opts in CHOICES.items():
        if raw.get(k) not in {v for v, _ in opts}:
            raise ValueError("Bilinmeyen seçim.")
        out[k] = raw[k]
    out["limitations"] = sorted(raw.get("limitations") or [])
    if not set(out["limitations"]) <= set(catalog.AREAS):
        raise ValueError("Bilinmeyen bölge.")
    if out["goal"] not in WEIGHT_GOALS:
        out["target_weight_kg"] = out["weeks_to_target"] = None
    elif out["target_weight_kg"] is not None:
        if out["goal"] == "kilo_ver" and out["target_weight_kg"] >= out["weight_kg"]:
            raise ValueError("Hedef kilo şimdiki kilondan az olmalı.")
        if out["goal"] == "kilo_al" and out["target_weight_kg"] <= out["weight_kg"]:
            raise ValueError("Hedef kilo şimdiki kilondan fazla olmalı.")
    return out


def save_profile(raw: dict, tb) -> str:
    """Profili kaydeder ve koçun kısa cevabını döndürür (yeni günlük kalori ve protein hedefi). Yeni işaretlenen
    zorlanan bölgeler takvimdeki antrenmanlara da hemen yansır."""
    values = clean_profile(raw)
    new_areas = set(values["limitations"]) - set(db.get_profile()["limitations"] or [])
    db.save_profile(values)
    db.set_setting("profile_confirmed", True)
    changed = [area for area in sorted(new_areas) if limits.report(area, tb, clock.today())["action_ids"]]
    tg = nutrition.targets(db.get_profile())
    kcal = f"{tg['kcal']:,}".replace(",", ".")
    text = (f"Kaydettim. Günlük hedefin artık {kcal} kcal ve {tg['protein_g']} g protein. "
            "Gelecek haftanın planı da buna göre yapılır.")
    if changed:
        names = " ve ".join(catalog.AREAS[a].lower() for a in changed)
        text += f" Takvimindeki antrenmanlardan {names} bölgeni zorlayan hareketleri çıkardım."
    return text


# --- sayfanın bütünü -------------------------------------------------------------------------------

def ayarlar(ok: bool | None) -> dict:
    today = clock.today()
    return {
        "today": today.isoformat(),
        "demo": db.demo_mode(),
        "agents": agents(),
        "memory": learning.memory_enabled(),
        "rules": learned(),
        "undone": undone(),
        "sim": simulation(),
        "model": model_view(ok),
        "profile": profile_view(today),
        "inside": views.inside(),
    }
