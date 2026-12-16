/* WellCrew Ayarlar sayfası (C. Canlı): Ajanlar, Öğrenme, Yapay zekâ, Profil ve (giriş açıkken) Hesap.
   Sunucu sayfanın verisini HTML'in içine gömer (<script id="wc-data">); Alpine.js bu veriyi ekrana bağlar.
   Düğmeler önce ekranı değiştirir, sonra sunucuya yazar; sunucu hata verirse ekran eski hâline döner. */

const SECTIONS = ["ag", "le", "mo", "pr", "he"];
const NAMES = { ag: "Ajanlar", le: "Öğrenme", mo: "Yapay zekâ", pr: "Profil", he: "Hesap" };
const HASH = { ag: "ajanlar", le: "ogrenme", mo: "yapay-zeka", pr: "profil", he: "hesap" };
// Google Takvim izninden dönüşte adresteki ?takvim=... sonucu
const CAL_BACK = {
  ok: "Google Takvim bağlandı. Antrenmanların artık orada da görünecek.",
  iptal: "Google Takvim bağlanmadı.",
  izin: "Takvim ve yapılacaklar izninin ikisi de gerekli. Yeniden bağlarken iki kutuyu da işaretle.",
  hata: "Google'a şu an ulaşılamadı. Biraz sonra yeniden dene.",
};
const FORM_KEYS = ["age", "height_cm", "weight_kg", "target_weight_kg", "weeks_to_target", "training_days",
  "session_minutes", "preferred_hour", "sex", "goal", "equipment", "activity"];

document.addEventListener("alpine:init", () => {
  Alpine.data("ayarlar", () => ({
    d: JSON.parse(document.getElementById("wc-data").textContent),
    sec: "ag",
    flown: false,       // ajan ikonları sayfa ilk açıldığında küreden yerlerine uçar; sonra bir daha uçmaz
    ck: 0,              // açık ajan sayısı her değişince artar (sayı kısa bir hareketle yenilenir)
    ping: -1, pk: 0,    // kapatılıp açılan ajanın küredeki noktası halka atar
    mk: 0,              // yapay zekâ seçimi her değişince artar (akış yeniden oynar)
    logOpen: false,
    out: [],            // silinirken küçülen kural çipleri
    busy: false,
    toast: "",
    // profil formu
    p: {}, saved: {}, vk: {}, done: false, saving: false, reply: "", rk: 0,
    // hesap
    copied: false, inv: "", delOpen: false, delText: "",

    init() {
      const want = Object.keys(HASH).find((k) => "#" + HASH[k] === location.hash);
      if (want && (want !== "he" || this.d.account)) { this.sec = want; this.flown = want !== "ag"; }
      this.resetForm(this.d.profile.v);
      this._fly = setTimeout(() => { this.flown = true; }, 2200);
      const q = new URLSearchParams(location.search);
      if (q.get("yeni")) this.say("Hoş geldin. Koçun seni tanısın diye önce profilini doldur.");
      else if (CAL_BACK[q.get("takvim")]) this.say(CAL_BACK[q.get("takvim")]);
      if (location.search) history.replaceState(null, "", location.pathname + location.hash);
    },
    say(text) {
      this.toast = text;
      clearTimeout(this._toast);
      this._toast = setTimeout(() => { this.toast = ""; }, 4200);
    },
    async post(url, body) {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-WellCrew": "1" }, body: JSON.stringify(body || {}) });
      let data = null;
      try { data = await res.json(); } catch (e) { /* cevap JSON değil */ }
      if (res.status === 401 && this.d.account) { location.href = "/giris"; throw new Error("Oturumun kapandı."); }
      if (!res.ok) {
        const msg = data && typeof data.detail === "string" ? data.detail : "Sunucuya ulaşılamadı. Biraz sonra tekrar dene.";
        throw new Error(msg);
      }
      return data;
    },

    // --- bölümler ---------------------------------------------------------------------------
    get secIndex() { return Math.max(0, SECTIONS.indexOf(this.sec)); },   // Hesap en sonda: giriş kapalıyken yok
    get secName() { return NAMES[this.sec]; },
    go(k) {
      if (k === this.sec) return;
      this.flown = true;
      this.sec = k;
      history.replaceState(null, "", "#" + HASH[k]);
    },

    // --- ajanlar ----------------------------------------------------------------------------
    get onCount() { return String(this.d.agents.filter((a) => a.on).length); },
    dotCls(i) { const a = this.d.agents[i]; return a && !a.on ? "off" : ""; },
    ringCls(i) { return this.ping === i ? (this.pk % 2 ? "pA" : "pB") : ""; },
    // ikon küreden kendi satırına uçar (küre solda, satırlar sağda alt alta)
    flySt(i) { return "--fx: -210px; --fy: " + (252 - 72 * i) + "px; animation-delay: " + (260 + i * 60) + "ms"; },
    txSt(i) { return "animation-delay: " + (500 + i * 60) + "ms"; },
    async toggleAgent(i) {
      const a = this.d.agents[i];
      if (a.lock || this.busy) return;
      const on = !a.on;
      a.on = on; this.ping = i; this.pk++; this.ck++;
      this.busy = true;
      try {
        const r = await this.post("/api/agents", { name: a.name, on });
        this.d.agents = r.agents;
      } catch (e) {
        a.on = !on; this.ck++;
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },

    // --- öğrenme ----------------------------------------------------------------------------
    async toggleMemory() {
      if (this.busy) return;
      const on = !this.d.memory;
      this.d.memory = on;
      this.busy = true;
      try {
        this.d.memory = (await this.post("/api/memory", { on })).memory;
      } catch (e) {
        this.d.memory = !on;
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async forget(r) {
      if (this.out.includes(r.id)) return;
      this.out.push(r.id);
      try {
        const res = await this.post("/api/rules/" + r.id + "/forget");
        setTimeout(() => { this.d.rules = res.rules; this.out = this.out.filter((x) => x !== r.id); }, 500);
      } catch (e) {
        this.out = this.out.filter((x) => x !== r.id);
        this.say(e.message);
      }
    },

    // --- yapay zekâ ---------------------------------------------------------------------------
    get pillName() { return this.d.model.mode === "ai" ? this.d.model.ai.name : "Yalnız kurallar"; },
    get pillState() {
      if (this.d.model.mode !== "ai") return "rules";
      return this.d.model.ok === false ? "down" : "";
    },
    get modelNote() {
      const m = this.d.model;
      if (m.mode !== "ai") return "Yapay zekâ kapalı; koç kurallarla cevap veriyor.";
      if (m.ok === false) return m.ai.name + " şu an cevap vermiyor; koç kurallarla cevap veriyor.";
      return "Yapay zekâ: " + m.ai.name + " (" + m.ai.sub + ")" + (m.ai.tag === "Yerli altyapı" ? ", yerli altyapı" : "");
    },
    async pickModel(mode) {
      const m = this.d.model;
      if (m.locked || m.mode === mode || this.busy) return;
      const before = m.mode;
      m.mode = mode; this.mk++;
      this.busy = true;
      try {
        this.d.model = await this.post("/api/model", { mode });
      } catch (e) {
        m.mode = before; this.mk++;
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },

    // --- profil ---------------------------------------------------------------------------------
    resetForm(v) {
      this.p = Object.assign({}, v);
      if (this.p.target_weight_kg == null) this.p.target_weight_kg = this.defaultTarget();
      if (this.p.weeks_to_target == null) this.p.weeks_to_target = 12;
      this.saved = Object.assign({}, this.p);
    },
    // "Kilo ver" seçilince hedef kilo boşsa 5 kg azı, 12 haftada (haftada yaklaşık 0,4 kg) önerilir
    defaultTarget() { return Math.max(35, Math.round((this.p.weight_kg - 5) * 2) / 2); },
    st(k) { return this.d.profile.steppers[k]; },
    show(k) {
      const v = this.p[k];
      if (v == null) return "–";
      if (k === "preferred_hour") return String(v).padStart(2, "0") + ":00";
      return Number.isInteger(v) ? String(v) : v.toFixed(1).replace(".", ",");
    },
    atMin(k) { return this.p[k] - this.st(k).step < this.st(k).min - 1e-9; },
    atMax(k) { return this.p[k] + this.st(k).step > this.st(k).max + 1e-9; },
    step(k, dir) {
      const s = this.st(k);
      const v = Math.round((this.p[k] + dir * s.step) * 10) / 10;
      if (v < s.min || v > s.max) return;
      this.p[k] = v;
      const prev = this.vk[k] || "";
      this.vk[k] = (dir > 0 ? "u" : "d") + (prev.charAt(1) === "A" ? "B" : "A");   // sayı yönüne göre kayar
      this.done = false;
    },
    thumb(k) {   // koyu seçim kutusunun yeri: --i sıradaki yeri; telefonda 2x2 dizilen Hedef için --c sütun, --r satır
      const i = Math.max(0, this.d.profile.choices[k].findIndex((c) => c.k === this.p[k]));
      return "--i: " + i + "; --c: " + (i % 2) + "; --r: " + Math.floor(i / 2);
    },
    choose(k, v) {
      if (this.p[k] === v) return;
      this.p[k] = v;
      if (k === "goal" && v === "kilo_ver" && this.p.target_weight_kg >= this.p.weight_kg) this.p.target_weight_kg = this.defaultTarget();
      this.done = false;
    },
    get dirty() { return FORM_KEYS.some((k) => (k === "target_weight_kg" || k === "weeks_to_target") && this.p.goal !== "kilo_ver" ? false : this.p[k] !== this.saved[k]); },
    // --- hesap (giriş açıkken) -------------------------------------------------------------------
    get initial() { return ((this.d.account.name || this.d.account.email).trim().charAt(0) || "?").toLocaleUpperCase("tr"); },
    get cal() { return this.d.account.calendar; },
    get calTitle() {
      if (!this.cal.ready) return "Henüz ayarlanmadı";
      if (this.cal.reconnect) return "İzin yenilenmeli";
      return this.cal.on ? "Bağlı" : "Bağlı değil";
    },
    get calText() {
      if (!this.cal.ready) return "Yönetici Google bağlantısını kurunca açılır.";
      if (this.cal.reconnect) return "Plan şimdilik yalnız WellCrew'da. Yeniden bağlayınca Google'a da yazılır.";
      return this.cal.on ? "Koçun yaptığı değişiklikler Google Takvim'ine de yazılıyor." : "Plan yalnız WellCrew'da duruyor.";
    },
    get delOk() {
      const t = this.delText.trim();
      return t.toLocaleLowerCase("tr") === "sil" || t.toLocaleLowerCase("tr") === "sıl" || t.toLowerCase() === "sil";
    },
    async copy() {
      try {
        await navigator.clipboard.writeText(this.d.account.phone.url);
        this.copied = true;
        clearTimeout(this._cp);
        this._cp = setTimeout(() => { this.copied = false; }, 2000);
      } catch (e) {
        this.say("Kopyalanamadı. Adresi basılı tutup kopyala.");
      }
    },
    async newPhone() {
      if (this.busy) return;
      this.busy = true;
      try {
        this.d.account.phone.url = (await this.post("/api/hesap/telefon")).url;
        this.say("Adres yenilendi. Kestirmedeki adresi de değiştir; eski adres artık çalışmaz.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async calOff() {
      if (this.busy) return;
      this.busy = true;
      try {
        this.d.account.calendar = (await this.post("/api/hesap/takvim-kes")).calendar;
        this.say("Google Takvim bağlantısı kesildi.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async invite() {
      const email = this.inv.trim();
      if (!email || this.busy) return;
      this.busy = true;
      try {
        this.d.account.invites = (await this.post("/api/hesap/davet", { email })).invites;
        this.inv = "";
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async uninvite(email) {
      if (this.busy) return;
      this.busy = true;
      try {
        this.d.account.invites = (await this.post("/api/hesap/davet-sil", { email })).invites;
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async logout() {
      this.busy = true;
      try { location.href = (await this.post("/api/cikis")).next; } catch (e) { location.href = "/giris"; }
    },
    async del() {
      if (!this.delOk || this.busy) return;
      this.busy = true;
      try {
        location.href = (await this.post("/api/hesap/sil", { onay: this.delText.trim() })).next;
      } catch (e) {
        this.say(e.message);
        this.busy = false;
      }
    },

    async save() {
      if (!this.dirty || this.saving) return;
      const body = {};
      FORM_KEYS.forEach((k) => { body[k] = this.p[k]; });
      if (body.goal !== "kilo_ver") { body.target_weight_kg = null; body.weeks_to_target = null; }
      this.saving = true;
      try {
        const r = await this.post("/api/profile", body);
        this.d.profile = r.profile;
        this.resetForm(r.profile.v);
        this.reply = r.reply; this.rk++;
        this.done = true;
        clearTimeout(this._done);
        this._done = setTimeout(() => { this.done = false; }, 2400);
      } catch (e) {
        this.say(e.message);
      } finally {
        this.saving = false;
      }
    },
  }));
});
