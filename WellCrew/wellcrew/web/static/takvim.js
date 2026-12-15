/* WellCrew takvim sayfası (C. Canlı): haftanın saatli takvimi ve yan kart.
   Sunucu sayfanın verisini HTML'in içine gömer (<script id="wc-data">); Alpine.js bu veriyi ekrana bağlar.
   Koçun taşıdığı antrenman sayfa açılınca eski yerinden yenisine kayar ("Değişikliği göster" bunu tekrar oynatır).
   "Geri al" denince antrenman eski yerine geri kayar, sonra takvim sunucudan yeniden okunur. */

const EIO = "cubic-bezier(.77,0,.175,1)";
const LIFT = "0 12px 26px rgba(33,26,44,.2)";

document.addEventListener("alpine:init", () => {
  Alpine.data("takvim", () => ({
    d: JSON.parse(document.getElementById("wc-data").textContent),
    week: 0,
    wk: 0,              // hafta her değişince artar: sütunlar ve etkinlikler giriş hareketiyle yeniden çizilir
    sel: 0,             // seçili gün (0 pazartesi)
    tab: "day",         // day | shop
    pk: 0,              // yan kartın içeriği her değişince artar (kısa geçiş hareketi)
    open: null,         // hareketleri açık olan antrenman
    ask: null,          // "Neden?" sorusu açık olan taşıma kartı
    busy: false,
    planning: false,
    calm: false,        // geri almadan sonra takvim hareketsiz yenilenir (antrenman zaten yerine kaymış olur)
    gone: [],           // kaybolan kutular (geri alınan hafif seans, eski yerin kesikli çerçevesi)
    toast: "",
    _timers: [],

    init() {
      this.week = this.d.week;
      this.sel = this.defaultDay();
      this.$nextTick(() => this.playMoves(true));
    },
    later(ms, fn) { const id = setTimeout(fn, ms); this._timers.push(id); return id; },
    say(text) {
      this.toast = text;
      clearTimeout(this._toast);
      this._toast = setTimeout(() => { this.toast = ""; }, 4200);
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
      this.sel = i; this.pk++; this.open = null; this.ask = null;
    },
    // Takvimde bir antrenmana dokununca o gün seçilir ve hareketleri açılır
    pickEvent(i, e) {
      this.tab = "day";
      this.pick(i);
      const row = this.d.days[i].rows.find((r) => r.id === e.id);
      if (row && row.ex.length) this.open = e.id;
    },
    setTab(t) { if (t !== this.tab) { this.tab = t; this.pk++; } },
    toggle(id) { this.open = this.open === id ? null : id; },
    show(fresh, week) {
      this.calm = false; this.gone = [];
      this.d = fresh; this.week = week; this.wk++;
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
      return ["ev", "k-" + e.k, e.sm ? "sm" : "", e.x ? "x" : "", e.move ? "mvb" : "", this.gone.includes(e.id) ? "gone" : ""].join(" ");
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
      return { x: from.getBoundingClientRect().left - to.getBoundingClientRect().left, y: e.move.top - e.top };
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
      if (this.tab !== "day") this.setTab("day");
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

    // --- alışveriş listesi -----------------------------------------------------------------------
    get shopGroups() {
      const groups = [];
      for (const it of this.d.shop.items) {
        let g = groups.find((x) => x.name === it.group);
        if (!g) { g = { name: it.group, items: [] }; groups.push(g); }
        g.items.push(it);
      }
      return groups;
    },
    get shopCount() {
      const items = this.d.shop.items;
      return items.filter((x) => x.done).length + "/" + items.length + " alındı";
    },
    async toggleShop(it) {
      it.done = !it.done;
      try {
        await this.post("/api/shopping/" + it.id, { done: it.done });
      } catch (e) {
        it.done = !it.done;
        this.say("Liste kaydedilemedi. " + e.message);
      }
    },
  }));
});
