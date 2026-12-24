/* WellCrew takvim sayfası (C. Canlı): haftanın saatli takvimi ve yan kart.
   Sunucu sayfanın verisini HTML'in içine gömer (<script id="wc-data">); Alpine.js bu veriyi ekrana bağlar.
   Koçun taşıdığı antrenman sayfa açılınca eski yerinden yenisine kayar ("Değişikliği göster" bunu tekrar oynatır).
   "Geri al" denince antrenman eski yerine geri kayar, sonra takvim sunucudan yeniden okunur. */

const EIO = "cubic-bezier(.77,0,.175,1)";
const LIFT = "0 12px 26px rgba(33,26,44,.2)";
const LENGTHS = [15, 30, 45, 60, 75, 90, 120, 150, 180, 240];      // formdaki süreler (dakika)
const hhmm = (min) => String(Math.floor(min / 60)).padStart(2, "0") + ":" + String(min % 60).padStart(2, "0");

document.addEventListener("alpine:init", () => {
  Alpine.data("takvim", () => ({
    d: JSON.parse(document.getElementById("wc-data").textContent),
    week: 0,
    wk: 0,              // hafta her değişince artar: sütunlar ve etkinlikler giriş hareketiyle yeniden çizilir
    sel: 0,             // seçili gün (0 pazartesi)
    pk: 0,              // yan kartın içeriği her değişince artar (kısa geçiş hareketi)
    open: null,         // hareketleri açık olan antrenman
    ask: null,          // "Neden?" sorusu açık olan taşıma kartı
    busy: false,
    planning: false,
    calm: false,        // geri almadan sonra takvim hareketsiz yenilenir (antrenman zaten yerine kaymış olur)
    gone: [],           // kaybolan kutular (geri alınan hafif seans, eski yerin kesikli çerçevesi)
    toast: "",
    _timers: [],
    view: "cal",        // cal: haftanın takvimi | sport: Antrenmanlarım
    sport: null,        // Antrenmanlarım'ın verisi (yalnız bu haftanın sayfasıyla gelir)
    shown: 6,           // Antrenmanlarım'da gösterilen gün sayısı ("Daha eski günleri göster" 6 ekler)
    evOpen: false,      // yan karttaki form: yeni etkinlik (ef.id boş) ya da düzenleme
    ef: { id: null, own: true, title: "", date: "", time: "18:00", min: 60, note: "", train: false },
    sure: null,         // "Sil"e bir kez basılan etkinlik; ikinci basışta silinir
    wf: { date: "", name: "", kind: "kuvvet", sets: 3, reps: 8, kg: "", min: "", km: "" },

    init() {
      this.sport = this.d.sport;
      this.wf.date = this.sport ? this.sport.today : "";
      if (location.hash === "#antrenman") this.view = "sport";
      this.week = this.d.week;
      this.sel = this.defaultDay();
      this.$nextTick(() => this.playMoves(true));
    },
    later(ms, fn) { const id = setTimeout(fn, ms); this._timers.push(id); return id; },
    say(text) {
      this.toast = text;
      clearTimeout(this._toast);
      this._toast = setTimeout(() => { this.toast = ""; }, Math.max(4200, text.length * 70));
    },
    async post(url, body) {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-WellCrew": "1" }, body: JSON.stringify(body || {}) });
      let data = null;
      try { data = await res.json(); } catch (e) { /* cevap JSON değil */ }
      if (!res.ok) throw new Error((data && data.detail) || "Sunucuya ulaşılamadı. Biraz sonra tekrar dene.");
      return data;
    },
    async load(week) {
      const res = await fetch("/api/takvim?week=" + week);
      if (!res.ok) throw new Error("Takvim okunamadı. Biraz sonra tekrar dene.");
      return res.json();
    },
    reduced() { return window.matchMedia("(prefers-reduced-motion: reduce)").matches; },

    // --- gün ve hafta -----------------------------------------------------------------------
    defaultDay() { const t = this.d.days.findIndex((x) => x.today); return t >= 0 ? t : 0; },
    get day() { return this.d.days[this.sel]; },
    pick(i) {
      if (i === this.sel) return;
      this.sel = i; this.pk++; this.open = null; this.ask = null; this.sure = null;
      if (this.evOpen) this.ef.date = this.day.date;
    },
    // Takvimde boş bir yere basınca o gün seçilir; seçili günde basınca o saate yeni etkinlik formu açılır. Form açıksa
    // etkinlik basılan yere gelir.
    slot(i, ev) {
      const box = ev.currentTarget.getBoundingClientRect();
      const at = this.d.from + (ev.clientY - box.top) / box.height * this.d.height / this.d.px;
      const time = hhmm(Math.min(1410, Math.max(0, Math.round((at - 15) / 30) * 30))), same = i === this.sel;
      this.pick(i);
      if (this.evOpen) this.ef.time = time;
      else if (same) this.newEvent(time);
    },
    setView(v) {
      this.view = v;
      history.replaceState(null, "", v === "sport" ? "#antrenman" : location.pathname);
    },

    // --- etkinlik ekleme ve düzenleme (yan karttaki form) --------------------------------------
    newEvent(time) {
      this.openForm({ id: null, own: true, title: "", date: this.day.date, time: time || "18:00", min: 60, note: "", train: false });
      this.$nextTick(() => this.$refs.evt.focus());
    },
    editEvent(r) {
      this.openForm({ id: r.id, train: false, ...r.edit, title: r.edit.own ? r.edit.title : r.title });
    },
    openForm(ef) {
      this.ef = ef; this.evOpen = true; this.sure = null;
      this.$nextTick(() => this.$refs.form.scrollIntoView({ block: "nearest", behavior: this.reduced() ? "auto" : "smooth" }));
    },
    closeForm() { this.evOpen = false; },
    get lengths() { return LENGTHS.includes(this.ef.min) ? LENGTHS : [...LENGTHS, this.ef.min].sort((a, b) => a - b); },
    lengthText(m) {
      if (m < 60) return m + " dk";
      return m % 60 && m % 60 !== 30 ? Math.floor(m / 60) + " sa " + m % 60 + " dk" : wcNum(m / 60, 1) + " saat";
    },
    // Formdaki etkinliğin takvimdeki yeri (kesikli kutu)
    draftSt() {
      const [h, m] = this.ef.time.split(":").map(Number);
      return "top: " + ((h * 60 + m - this.d.from) * this.d.px) + "px; height: " + Math.max(this.ef.min * this.d.px, 18) + "px";
    },
    async saveEvent() {
      const f = this.ef;
      if (this.busy || !f.title.trim()) return;
      this.busy = true;
      try {
        const r = await this.post("/api/etkinlik" + (f.id ? "/" + encodeURIComponent(f.id) : ""),
          { date: f.date, time: f.time, minutes: f.min, title: f.title, note: f.note, training: f.train });
        this.saved(r, f.id ? "Değişiklik kaydedildi." : "Takvime eklendi.");
        this.open = f.id;
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    // Kayıttan sonra: takvim yenilenir, o gün seçilir. Koç çakışan bir antrenmanı taşıdıysa antrenman yeni yerine kayar.
    saved(r, text) {
      const at = r.page.days.findIndex((x) => x.date === r.date);
      if (r.week !== this.week || r.did.length) this.show(r.page, r.week);
      else { this.calm = true; this.d = r.page; }
      if (at >= 0) { this.sel = at; this.pk++; }
      this.evOpen = false;
      this.say([text, ...r.did.map((x) => x + ".")].join(" ").trim());
    },
    // Çakışan antrenman için önerilen saati kabul eder
    async takeSlot(id) {
      if (this.busy) return;
      this.busy = true;
      try {
        this.saved(await this.post("/api/etkinlik/" + encodeURIComponent(id) + "/tasi", {}), "");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async delEvent(id) {
      if (this.busy) return;
      if (this.sure !== id) { this.sure = id; return; }
      this.busy = true;
      try {
        const r = await this.post("/api/etkinlik/" + encodeURIComponent(id) + "/sil?week=" + this.week, {});
        this.calm = true; this.d = r.page; this.open = null; this.sure = null; this.evOpen = false;
        this.say("Etkinlik silindi.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },

    // --- Antrenmanlarım ----------------------------------------------------------------------
    guessKind() {
      const n = this.wf.name.trim().toLocaleLowerCase("tr");
      if (this.sport.cardioNames.some((c) => c.toLocaleLowerCase("tr") === n)) this.wf.kind = "kardiyo";
    },
    async addWorkout() {
      if (this.busy || !this.wf.name.trim()) return;
      const f = this.wf, num = (v) => (v === "" || v == null ? null : Number(v));
      const body = { date: f.date, name: f.name };
      if (f.kind === "kuvvet") Object.assign(body, { sets: num(f.sets), reps: num(f.reps), weight_kg: num(f.kg) });
      else Object.assign(body, { duration_min: num(f.min), distance_km: num(f.km) });
      this.busy = true;
      try {
        this.sport = await this.post("/api/antrenman", body);
        f.name = ""; f.kg = ""; f.min = ""; f.km = "";
        this.say("Kaydedildi. Koç bu antrenmanı da görüyor.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async delWorkout(id) {
      if (this.busy) return;
      this.busy = true;
      try {
        this.sport = await this.post("/api/antrenman/" + id + "/sil", {});
        this.say("Kayıt silindi.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    // Gelişim kartındaki küçük çizgi: son kayıtların ağırlığı (72x28 kutuya sığar)
    spark(pts) {
      if (!pts || pts.length < 2) return "";
      const lo = Math.min(...pts), hi = Math.max(...pts), span = hi - lo || 1;
      return pts.map((v, i) => (4 + i * 64 / (pts.length - 1)).toFixed(1) + "," + (24 - (v - lo) / span * 20).toFixed(1)).join(" ");
    },
    // Takvimde bir etkinliğe dokununca o gün seçilir ve etkinliğin ayrıntısı açılır
    pickEvent(i, e) {
      this.evOpen = false;
      this.pick(i);
      this.open = e.id; this.sure = null;
      this.$nextTick(() => this.$root.querySelector('[data-row="' + e.id + '"]').scrollIntoView({ block: "nearest", behavior: this.reduced() ? "auto" : "smooth" }));
    },
    toggle(id) { this.open = this.open === id ? null : id; this.sure = null; },
    show(fresh, week) {
      this.calm = false; this.gone = [];
      if (fresh.sport) this.sport = fresh.sport;
      this.d = fresh; this.week = week; this.wk++; this.evOpen = false;
      this.sel = this.defaultDay(); this.open = null; this.ask = null; this.pk++;
      this.$nextTick(() => this.playMoves(true));
    },
    async setWeek(w) {
      if (w === this.week || this.busy) return;
      this.busy = true;
      try {
        this.show(await this.load(w), w);
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async planWeek() {
      if (this.planning) return;
      this.planning = true;
      try {
        const r = await this.post("/api/weekly", {});
        this.show(r.page, 1);
        this.say("Gelecek haftanın planı hazır.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.planning = false;
      }
    },

    // --- takvimdeki kutular -------------------------------------------------------------------
    evCls(e) {
      return ["ev", "k-" + e.k, e.sm ? "sm" : "", e.x ? "x" : "", e.move ? "mvb" : "", e.clash ? "cf" : "", this.gone.includes(e.id) ? "gone" : ""].join(" ");
    },
    evSt(e, i, j) {
      const w = "(100% - 8px) / " + e.n;
      return "top: " + e.top + "px; height: " + e.h + "px; left: calc(" + e.lane + " * " + w + " + 4px); right: auto; width: calc(" + w + (e.n > 1 ? " - 2px" : "") + ");" +
        " animation-delay: " + (260 + i * 60 + j * 50) + "ms";
    },
    // Taşınan antrenmanın eski yerine olan uzaklığı (piksel): sütunlar arası fark ve saat farkı
    offset(e, i) {
      const cols = this.$root.querySelectorAll(".dc");
      const from = cols[e.move.col], to = cols[i];
      if (!from || !to) return null;
      const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
      return { x: (a.left - b.left) * to.offsetWidth / b.width, y: e.move.top - e.top };       // geniş ekranda sayfa büyütülür (zoom)
    },
    moved() {
      const out = [];
      this.d.days.forEach((day, i) => day.ev.forEach((e) => { if (e.move) out.push({ e, i }); }));
      return out;
    },
    // Koçun taşıdığı antrenman eski yerinde belirir, hafifçe kalkar ve yeni yerine kayar (tasarımdaki gibi 1,5 sn).
    playMoves(first) {
      if (this.reduced()) return;
      for (const { e, i } of this.moved()) {
        const el = this.$root.querySelector('[data-ev="' + e.id + '"]'), o = this.offset(e, i);
        if (!el || !o) continue;
        const at = "translate(" + o.x + "px, " + o.y + "px)";
        el.animate([
          { opacity: 0, transform: at, easing: EIO },
          { opacity: 1, transform: at, offset: 0.14, easing: EIO },
          { transform: at + " scale(1.05)", boxShadow: LIFT, offset: 0.3, easing: EIO },
          { transform: "translate(0px, 0px) scale(1.05)", boxShadow: LIFT, offset: 0.86, easing: EIO },
          { transform: "none", boxShadow: "none" },
        ], { duration: 1500, delay: first ? 700 : 60, fill: "backwards" });
      }
    },
    get canReplay() { return this.d.cards.some((c) => c.state === "done" && c.from != null && c.to != null); },
    replay() {
      const c = this.d.cards.find((x) => x.state === "done" && x.from != null && x.to != null);
      if (!c) return;
      this.pick(c.to);
      this.$nextTick(() => this.playMoves(false));
    },

    // --- geri alma ----------------------------------------------------------------------------
    async undo(ci, code) {
      const c = this.d.cards[ci];
      if (!c || this.busy) return;
      this.busy = true;
      try {
        await this.post("/api/actions/" + c.actionId + "/undo", { reason: code });
        const fresh = await this.load(this.week);
        // Geri alınınca kaybolanlar (ör. koçun eklediği hafif seans ve eski yerin çerçevesi) solar,
        // taşınan antrenman eski yerine kayar; sonra takvim yeni haliyle, hareketsiz çizilir.
        const keep = new Set(fresh.days.flatMap((x) => x.ev.map((e) => e.id).concat(x.ghosts.map((g) => g.id))));
        const now = this.d.days.flatMap((x) => x.ev.map((e) => e.id).concat(x.ghosts.map((g) => g.id)));
        this.gone = now.filter((id) => !keep.has(id) || id === "g-" + c.eventId);
        const wait = this.slideBack(c.eventId);
        this.ask = null;
        c.state = "undone";             // kart hemen "geri aldın" der; takvim kayma bitince yenilenir
        this.later(wait, () => {
          this.calm = true;
          this.gone = [];
          this.d = fresh;
          this.say("Geri alındı. Nedenini koça not ettim.");
        });
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    slideBack(eventId) {
      const hit = this.moved().find((m) => m.e.id === eventId);
      const el = hit && this.$root.querySelector('[data-ev="' + eventId + '"]');
      const o = hit && this.offset(hit.e, hit.i);
      if (!el || !o || this.reduced()) return 0;
      el.animate([{ transform: "none" }, { transform: "translate(" + o.x + "px, " + o.y + "px)" }],
        { duration: 900, easing: EIO, fill: "forwards" });
      return 920;
    },
  }));
});
