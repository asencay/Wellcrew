/* /hedef: ilk girişte hedef belirleme (Ahmet, 17 Aralık 2026). 1) seni tanıyalım: cinsiyet ve çarklarla yaş, boy,
   kilo; 2) koçun önerisi (sunucu: /api/hedef/oneri; sayıları kod hesaplar, açıklamayı Baş Koç yazar) ve hedefin;
   3) haftan. Kaydetme Ayarlar > Profil'deki gibi /api/profile ile olur; sonra koçun cevabı ve ana sayfa. */

const KEYS = ["age", "height_cm", "weight_kg", "target_weight_kg", "weeks_to_target", "training_days",
  "session_minutes", "preferred_hour", "sex", "goal", "equipment", "activity", "level", "limitations"];
const WEIGHT_GOALS = ["kilo_ver", "kilo_al"];
const trNum = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1).replace(".", ","));

document.addEventListener("alpine:init", () => {
  Alpine.data("hedef", () => ({
    ...wcWheel(),
    d: JSON.parse(document.getElementById("wc-data").textContent),
    n: 1, p: {}, vk: {}, adv: null, advFor: "", busy: false, saving: false, reply: "", toast: "", done: false,

    init() {
      this.p = Object.assign({}, this.d.v);
      if (this.p.weeks_to_target == null) this.p.weeks_to_target = 12;
      if (this.p.target_weight_kg == null) this.p.target_weight_kg = this.p.weight_kg;
      this.$watch("n", () => {
        window.scrollTo({ top: 0, behavior: "smooth" });
        // gizliyken genişliği olmayan çarklar görününce yerine oturur
        this.$nextTick(() => Object.keys(this._wh).forEach((k) => this.wheelTo(k, false)));
      });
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
      if (res.status === 401 && this.d.auth) { location.href = "/giris"; throw new Error("Oturumun kapandı."); }
      if (!res.ok) throw new Error(data && typeof data.detail === "string" ? data.detail : "Sunucuya ulaşılamadı. Biraz sonra tekrar dene.");
      return data;
    },

    // --- sayılar (Ayarlar > Profil'deki gibi) -------------------------------------------------------
    st(k) { return this.d.steppers[k]; },
    show(k) {
      const v = this.p[k];
      if (v == null) return "–";
      if (k === "preferred_hour") return String(v).padStart(2, "0") + ":00";
      return trNum(v);
    },
    kg(v) { return v == null ? "" : trNum(v) + " kg"; },
    atMin(k) { return this.p[k] - this.st(k).step < this.st(k).min - 1e-9; },
    atMax(k) { return this.p[k] + this.st(k).step > this.st(k).max + 1e-9; },
    step(k, dir) {
      const s = this.st(k);
      const v = Math.round((this.p[k] + dir * s.step) * 10) / 10;
      if (v < s.min || v > s.max) return;
      this.p[k] = v;
      const prev = this.vk[k] || "";
      this.vk[k] = (dir > 0 ? "u" : "d") + (prev.charAt(1) === "A" ? "B" : "A");
      this.wheelTo(k, true);
    },
    thumb(k) {
      const i = Math.max(0, this.d.choices[k].findIndex((c) => c.k === this.p[k]));
      return "--i: " + i + "; --c: " + (i % 2) + "; --r: " + Math.floor(i / 2);
    },
    choose(k, v) {
      if (this.p[k] === v) return;
      this.p[k] = v;
      if (k === "goal" && WEIGHT_GOALS.includes(v)) this.defaultTarget();
    },
    toggleArea(k) {
      const on = this.p.limitations.includes(k);
      this.p.limitations = on ? this.p.limitations.filter((x) => x !== k) : [...this.p.limitations, k].sort();
    },
    get goals() { return this.d.choices.goal; },
    get weightGoal() { return WEIGHT_GOALS.includes(this.p.goal); },

    // --- 2. adım: koçun önerisi ------------------------------------------------------------------
    async toAdvice() {
      const key = [this.p.sex, this.p.age, this.p.height_cm, this.p.weight_kg].join("|");
      this.n = 2;
      if (this.adv && this.advFor === key) return;       // aynı bilgilerle yeniden sorma
      this.adv = null;
      this.busy = true;
      try {
        const a = await this.post("/api/hedef/oneri", { sex: this.p.sex, age: this.p.age, height_cm: this.p.height_cm, weight_kg: this.p.weight_kg });
        this.adv = a;
        this.advFor = key;
        this.p.goal = a.goal;
        if (a.target != null) { this.p.target_weight_kg = a.target; this.p.weeks_to_target = a.weeks; }
        else this.defaultTarget();
        this.$nextTick(() => this.wheelTo("target_weight_kg", false));
      } catch (e) {
        this.say(e.message);
        this.n = 1;
      } finally {
        this.busy = false;
      }
    },
    // hedef kilo seçilen yöne uygun değilse: koçun önerisi ya da 3-5 kg ötesi
    defaultTarget() {
      const w = this.p.weight_kg;
      const t = this.p.target_weight_kg;
      if (this.p.goal === "kilo_ver" && !(t < w)) {
        this.p.target_weight_kg = this.adv && this.adv.target != null && this.adv.target < w ? this.adv.target : Math.max(35, Math.round((w - 5) * 2) / 2);
      } else if (this.p.goal === "kilo_al" && !(t > w)) {
        this.p.target_weight_kg = this.adv && this.adv.target != null && this.adv.target > w ? this.adv.target : Math.min(250, Math.round((w + 3) * 2) / 2);
      }
      this.$nextTick(() => this.wheelTo("target_weight_kg", true));
    },
    get perWeek() {
      return this.weightGoal ? Math.abs(this.p.target_weight_kg - this.p.weight_kg) / this.p.weeks_to_target : 0;
    },
    get tooFast() { return this.p.goal === "kilo_ver" ? this.perWeek > 1 : this.perWeek > 0.5; },
    get pace() {
      if (!this.weightGoal) return "";
      const w = String(parseFloat(this.perWeek.toFixed(2))).replace(".", ",");
      const verb = this.p.goal === "kilo_ver" ? "vermek" : "almak";
      if (this.tooFast) return "Haftada " + w + " kg " + verb + " hızlı. " + (this.p.goal === "kilo_ver" ? "Haftada 0,5-1 kg" : "Haftada 0,25-0,5 kg") + " daha sağlıklı: haftayı artır.";
      return "Haftada yaklaşık " + w + " kg " + verb + " demek.";
    },
    get goalProblem() {
      if (this.p.goal === "kilo_ver" && !(this.p.target_weight_kg < this.p.weight_kg)) return "Hedef kilo şimdiki kilondan az olmalı.";
      if (this.p.goal === "kilo_al" && !(this.p.target_weight_kg > this.p.weight_kg)) return "Hedef kilo şimdiki kilondan fazla olmalı.";
      return "";
    },
    get goalOk() { return !!this.adv && !this.goalProblem; },
    // sağlıklı aralık çubuğu: aralık, şimdiki kilo ve hedefin hepsi görünsün diye ölçek kenarlara biraz pay bırakır
    get scale() {
      const vals = [this.adv.range[0], this.adv.range[1], this.p.weight_kg].concat(this.weightGoal ? [this.p.target_weight_kg] : []);
      const lo = Math.min(...vals) - 6;
      const hi = Math.max(...vals) + 6;
      return { lo, hi };
    },
    pos(v) { const s = this.scale; return ((v - s.lo) / (s.hi - s.lo)) * 100; },
    band() { return "left: " + this.pos(this.adv.range[0]) + "%; width: " + (this.pos(this.adv.range[1]) - this.pos(this.adv.range[0])) + "%"; },
    mark(v) { return "left: " + this.pos(v) + "%"; },
    markLow() { return this.weightGoal && Math.abs(this.pos(this.p.target_weight_kg) - this.pos(this.p.weight_kg)) < 22; },

    back() { if (this.n > 1) this.n -= 1; },

    // --- kaydet ----------------------------------------------------------------------------------
    async finish() {
      if (this.saving) return;
      const body = {};
      KEYS.forEach((k) => { body[k] = this.p[k]; });
      if (!this.weightGoal) { body.target_weight_kg = null; body.weeks_to_target = null; }
      this.saving = true;
      try {
        const r = await this.post("/api/profile", body);
        this.reply = r.reply;
        this.n = 4;
      } catch (e) {
        this.say(e.message);
      } finally {
        this.saving = false;
      }
    },
  }));
});
