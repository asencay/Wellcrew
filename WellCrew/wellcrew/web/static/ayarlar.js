/* WellCrew Ayarlar sayfası (C. Canlı): Ajanlar, Ajan grafiği, Öğrenme, Yapay zekâ, Profil ve (giriş açıkken) Hesap.
   Sunucu sayfanın verisini HTML'in içine gömer (<script id="wc-data">); Alpine.js bu veriyi ekrana bağlar.
   Düğmeler önce ekranı değiştirir, sonra sunucuya yazar; sunucu hata verirse ekran eski hâline döner. */

const SECTIONS = ["ag", "gr", "le", "mo", "pr", "he"];
const INSIDE = ["ag", "gr", "mo"];       // yalnız sunum görünümünde (kullanıcı nasıl çalıştığını görmez)
const NAMES = { ag: "Ajanlar", gr: "Ajan grafiği", le: "Öğrenme", mo: "Yapay zekâ", pr: "Profil", he: "Hesap" };
const HASH = { ag: "ajanlar", gr: "ajan-grafigi", le: "ogrenme", mo: "yapay-zeka", pr: "profil", he: "hesap" };
// Google Takvim izninden dönüşte adresteki ?takvim=... sonucu
const CAL_BACK = {
  ok: "Google Takvim bağlandı. Antrenmanların artık orada da görünecek.",
  iptal: "Google Takvim bağlanmadı.",
  izin: "Takvim ve yapılacaklar izninin ikisi de gerekli. Yeniden bağlarken iki kutuyu da işaretle.",
  hata: "Google'a şu an ulaşılamadı. Biraz sonra yeniden dene.",
};
const MAX_UPLOAD = 1024 * 1024 * 1024;     // Sağlık dosyası en çok 1 GB (sunucudaki sınırla aynı)
const dayShort = (iso) => (iso ? new Date(iso + "T12:00").toLocaleDateString(EN ? "en-GB" : "tr-TR", { day: "numeric", month: "short" }) : "");
const WEIGHT_GOALS = ["kilo_ver", "kilo_al"];      // hedef kilo ve kaç haftada yalnız bunlarda
const FORM_KEYS = ["age", "height_cm", "weight_kg", "target_weight_kg", "weeks_to_target", "training_days",
  "session_minutes", "preferred_hour", "sex", "goal", "equipment", "activity", "level", "limitations"];

document.addEventListener("alpine:init", () => {
  Alpine.data("ayarlar", () => ({
    ...wcWheel(),       // yaş, boy, kilo ve hedef kilo için kaydırmalı çark (wheel.js)
    d: JSON.parse(document.getElementById("wc-data").textContent),
    sec: "pr",
    flown: false,       // ajan ikonları sayfa ilk açıldığında küreden yerlerine uçar; sonra bir daha uçmaz
    ck: 0,              // açık ajan sayısı her değişince artar (sayı kısa bir hareketle yenilenir)
    ping: -1, pk: 0,    // kapatılıp açılan ajanın küredeki noktası halka atar
    mk: 0,              // yapay zekâ seçimi her değişince artar (akış yeniden oynar)
    g: "chat", run: null,      // ajan grafiği: gösterilen iş akışı ve yolu boyanan çalışma
    out: [],            // silinirken küçülen kural çipleri
    busy: false,
    toast: "",
    // profil formu
    p: {}, saved: {}, vk: {}, done: false, saving: false, reply: "", rk: 0,
    // hesap
    copied: "", inv: "", delOpen: false, delText: "",
    setup: false,       // Apple Sağlık kurulum adımları açık mı (telefon hiç veri göndermediyse açık başlar)
    lnk: "",            // yöneticinin kaydettiği kestirme bağlantısı (iCloud)
    hx: { state: "yok" },   // geçmiş veriler: yok | yukleniyor | sirada | okuyor | bitti | hata | ornek

    init() {
      const want = Object.keys(HASH).find((k) => "#" + HASH[k] === location.hash);
      if (!this.d.inside) this.flown = true;
      else this.sec = "ag";
      if (want && (want !== "he" || this.d.account) && this.secs.includes(want)) { this.sec = want; this.flown = want !== "ag"; }
      this.resetForm(this.d.profile.v);
      if (this.d.flow && this.d.flow.runs.length) this.pickRun(this.d.flow.runs[0]);
      if (this.d.account) {
        this.setup = !["ok", "demo"].includes(this.d.account.phone.state);
        this.lnk = this.d.account.phone.link || "";
        this.hx = this.d.account.history || { state: "yok" };
        if (this.hxBusy) this.pollHx();      // sayfa okuma sürerken yenilendiyse
      }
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
    get secs() { return SECTIONS.filter((k) => this.d.inside || !INSIDE.includes(k)); },
    get secIndex() { return Math.max(0, this.secs.indexOf(this.sec)); },   // Hesap en sonda: giriş kapalıyken yok
    get secName() { return NAMES[this.sec]; },
    go(k) {
      if (k === this.sec) return;
      this.flown = true;
      this.sec = k;
      history.replaceState(null, "", "#" + HASH[k]);
    },

    async toggleInside() {
      if (this.busy) return;
      const on = !this.d.inside;
      this.busy = true;
      try {
        await this.post("/api/sunum", { on });
        location.reload();          // menü ve sayfalar baştan çizilsin
      } catch (e) {
        this.say(e.message);
        this.busy = false;
      }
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
        const r = await this.post("/api/agents", { name: a.key, on });
        this.d.agents = r.agents;
      } catch (e) {
        a.on = !on; this.ck++;
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },

    // --- ajan grafiği -------------------------------------------------------------------------
    get flowIndex() { return this.d.flow.graphs.findIndex((x) => x.k === this.g); },
    took(ms) { return ms < 1000 ? ms + " ms" : wcNum(ms / 1000, 1) + " sn"; },
    pickGraph(k) {      // iş akışı seçilince onun bugünkü son çalışması da seçilir
      this.g = k;
      this.run = this.d.flow.runs.find((r) => r.graph === k) || null;
      this.$nextTick(() => this.paint());
    },
    pickRun(r) {
      this.g = r.graph;
      this.run = r;
      this.$nextTick(() => this.paint());
    },
    // çalışmanın geçtiği düğümleri ve okları sırayla boyar (graphs.py çizimdeki adları data-n ve data-e olarak yazar)
    paint() {
      const svg = this.$refs.graph && this.$refs.graph.querySelector("svg");
      if (!svg) return;
      const path = this.run ? this.run.path : [];
      const moves = path.slice(1).map((n, i) => path[i] + ">" + n);
      const mark = (el, i) => { el.classList.toggle("on", i >= 0); el.style.setProperty("--i", Math.max(0, i)); };
      svg.classList.toggle("ran", path.length > 0);
      svg.querySelectorAll("[data-n]").forEach((el) => mark(el, path.indexOf(el.dataset.n)));
      const first = svg.querySelector("[data-n]");
      svg.querySelectorAll("[data-e]").forEach((el) => {
        const i = moves.indexOf(el.dataset.e);
        mark(el, i);
        if (i >= 0) svg.insertBefore(el, first);        // boyanan ok gri okların üstünde dursun
      });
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
      if (m.ok === false) return "Yapay zekâ şu an cevap vermiyor; koç kurallarla cevap veriyor.";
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
      this.$nextTick(() => Object.keys(this._wh).forEach((k) => this.wheelTo(k, false)));
    },
    // "Kilo ver" seçilince hedef kilo boşsa 5 kg azı, "Kilo al"da 3 kg fazlası; 12 haftada
    defaultTarget() {
      const w = this.p.weight_kg;
      return this.p.goal === "kilo_al" ? Math.min(250, Math.round((w + 3) * 2) / 2) : Math.max(35, Math.round((w - 5) * 2) / 2);
    },
    get weightGoal() { return WEIGHT_GOALS.includes(this.p.goal); },
    get perWeek() { return this.weightGoal ? Math.abs(this.p.target_weight_kg - this.p.weight_kg) / this.p.weeks_to_target : 0; },
    get tooFast() { return this.p.goal === "kilo_ver" ? this.perWeek > 1 : this.perWeek > 0.5; },
    get pace() {
      if (!this.weightGoal) return "";
      const wrong = this.p.goal === "kilo_ver" ? this.p.target_weight_kg >= this.p.weight_kg : this.p.target_weight_kg <= this.p.weight_kg;
      if (wrong) return this.p.goal === "kilo_ver" ? "Hedef kilo şimdiki kilondan az olmalı." : "Hedef kilo şimdiki kilondan fazla olmalı.";
      const w = wcNum(this.perWeek);
      const verb = this.p.goal === "kilo_ver" ? "vermek" : "almak";
      if (this.tooFast) return "Haftada " + w + " kg " + verb + " hızlı. " + (this.p.goal === "kilo_ver" ? "Haftada 0,5-1 kg" : "Haftada 0,25-0,5 kg") + " daha sağlıklı: haftayı artır.";
      return "Haftada yaklaşık " + w + " kg " + verb + " demek.";
    },
    st(k) { return this.d.profile.steppers[k]; },
    show(k) {
      const v = this.p[k];
      if (v == null) return "–";
      if (k === "preferred_hour") return String(v).padStart(2, "0") + ":00";
      return wcNum(v);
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
      this.wheelTo(k, true);
    },
    thumb(k) {   // koyu seçim kutusunun yeri: --i sıradaki yeri; telefonda 2x2 dizilen Hedef için --c sütun, --r satır
      const i = Math.max(0, this.d.profile.choices[k].findIndex((c) => c.k === this.p[k]));
      return "--i: " + i + "; --c: " + (i % 2) + "; --r: " + Math.floor(i / 2);
    },
    choose(k, v) {
      if (this.p[k] === v) return;
      this.p[k] = v;
      const t = this.p.target_weight_kg, w = this.p.weight_kg;
      if (k === "goal" && ((v === "kilo_ver" && t >= w) || (v === "kilo_al" && t <= w))) {
        this.p.target_weight_kg = this.defaultTarget();
        this.$nextTick(() => this.wheelTo("target_weight_kg", true));
      }
      this.done = false;
    },
    toggleArea(k) {
      const on = this.p.limitations.includes(k);
      this.p.limitations = on ? this.p.limitations.filter((x) => x !== k) : [...this.p.limitations, k].sort();
      this.done = false;
    },
    get dirty() { return FORM_KEYS.some((k) => (k === "target_weight_kg" || k === "weeks_to_target") && !this.weightGoal ? false : String(this.p[k]) !== String(this.saved[k])); },
    // --- hesap (giriş açıkken) -------------------------------------------------------------------
    get initial() { return ((this.d.account.user || this.d.account.email).trim().charAt(0) || "?").toLocaleUpperCase("tr"); },
    get cal() { return this.d.account.calendar; },
    get calTitle() {
      if (!this.cal.ready) return "Henüz ayarlanmadı";
      if (this.cal.reconnect) return "İzin yenilenmeli";
      return this.cal.on ? "Bağlı" : "Bağlı değil";
    },
    get calText() {
      if (!this.cal.ready) return "Yönetici Google bağlantısını kurunca açılır.";
      if (this.d.demo) return "Örnek veride plan yalnız WellCrew'da durur.";
      if (this.cal.reconnect) return "Plan şimdilik yalnız WellCrew'da. Yeniden bağlayınca Google'a da yazılır.";
      return this.cal.on ? "Koçun yaptığı değişiklikler Google Takvim'ine de yazılıyor." : "Plan yalnız WellCrew'da duruyor.";
    },
    get ph() { return this.d.account.phone; },
    // iPhone ya da iPad mi? (iPadOS Safari kendini Mac gibi tanıtır; dokunmatik ekran farkı ele verir)
    get ios() { return /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1); },
    get phoneTitle() {
      const s = this.ph.state;
      if (s === "ok") return "Bağlı";
      if (s === "old") return "Veri gecikti";
      if (s === "demo") return "Örnek veri açık";
      return "Henüz bağlı değil";
    },
    get phoneText() {
      const s = this.ph.state;
      if (s === "none") return "Kestirme her sabah ve akşam son 3 günü doğrudan buraya gönderir. Dört adımda kur.";
      if (s === "old") return this.ph.text + ". Otomasyonları kontrol et.";
      if (s === "demo") return "Telefonun verisi kendi hesabına yazılmaya devam eder.";
      return this.ph.text;
    },
    get delOk() {
      const t = this.delText.trim();
      return ["sil", "sıl"].includes(t.toLocaleLowerCase("tr")) || ["sil", "delete"].includes(t.toLowerCase());
    },
    // what: "url" (kişiye özel adres) ya da "recipe" (kestirmeyi yazarak oluşturma metni)
    async copy(what) {
      const text = what === "recipe" ? this.ph.recipe : this.ph.url;
      try {
        if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
        else this.copyOld(text);
        this.copied = what;
        clearTimeout(this._cp);
        this._cp = setTimeout(() => { this.copied = ""; }, 2000);
      } catch (e) {
        this.say(what === "recipe" ? "Kopyalanamadı. Biraz sonra yeniden dene." : "Kopyalanamadı. Adresi basılı tutup kopyala.");
      }
    },
    copyOld(text) {     // güvenli olmayan (http) sayfalarda panoya eski yolla yaz
      const t = document.createElement("textarea");
      t.value = text;
      t.setAttribute("readonly", "");
      t.style.position = "fixed";
      t.style.opacity = "0";
      document.body.appendChild(t);
      t.select();
      const ok = document.execCommand("copy");
      t.remove();
      if (!ok) throw new Error("copy");
    },
    // --- geçmiş veriler: Sağlık uygulamasından dışa aktarılan dosya ------------------------------
    // Dosya isteğin gövdesinde gider (XMLHttpRequest: fetch yükleme yüzdesini veremez). Sunucu dosyayı arka planda
    // okur; sayfa bitene kadar 1,5 saniyede bir durumu sorar.
    get hxBusy() { return ["yukleniyor", "sirada", "okuyor"].includes(this.hx.state); },
    get hxText() {
      const h = this.hx;
      if (h.state === "yukleniyor") return "Yükleniyor: %" + (h.pct || 0);
      if (h.state === "sirada") return "Yüklendi, sırada bekliyor.";
      if (h.state === "okuyor") return h.records ? "Okunuyor: " + wcNum(h.records) + " kayıt" : "Okunuyor…";
      if (h.state === "hata") return h.text;
      if (h.state === "ornek") return "Gördüğün sayılar uydurma. Kendi verilerin duruyor; kapatınca geri gelir.";
      if (h.state === "bitti") {
        if (!h.days) return "Dosyada son 120 güne ait veri yok.";
        return "Alındı: " + h.days + " gün" + (h.workouts ? ", " + h.workouts + " antrenman" : "") + ", " +
          dayShort(h.first) + " – " + dayShort(h.last);
      }
      return "Sağlık uygulamandaki eski verileri bir kez yükle; koçun seni hemen tanısın.";
    },
    upload(ev) {
      const file = ev.target.files && ev.target.files[0];
      ev.target.value = "";
      if (!file || this.hxBusy) return;
      if (file.size > MAX_UPLOAD) { this.hx = { state: "hata", text: "Dosya çok büyük (1 GB'tan fazla)." }; return; }
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/hesap/saglik-dosyasi");
      xhr.setRequestHeader("X-WellCrew", "1");
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.responseType = "json";
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && this.hx.state === "yukleniyor") this.hx.pct = Math.min(99, Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        const r = xhr.response;
        if (xhr.status === 401) { location.href = "/giris"; return; }
        if (xhr.status === 202 && r) { this.hx = r; this.pollHx(); return; }
        this.hx = { state: "hata", text: r && typeof r.detail === "string" ? r.detail : "Yüklenemedi. Biraz sonra yeniden dene." };
      };
      xhr.onerror = () => { this.hx = { state: "hata", text: "Bağlantı koptu, dosya yüklenemedi. Yeniden dene." }; };
      this.hx = { state: "yukleniyor", pct: 0 };
      xhr.send(file);
    },
    pollHx() {
      clearTimeout(this._hx);
      this._hx = setTimeout(async () => {
        try {
          const res = await fetch("/api/hesap/saglik-dosyasi", { headers: { "X-WellCrew": "1" } });
          if (res.status === 401) { location.href = "/giris"; return; }
          if (res.ok) {
            const r = await res.json();
            if (r.state === "ornek") { location.href = "/"; return; }        // örnek veri hazır: site dolu
            if (r.state === "bitti" && r.days) this.say("Verilerin alındı. Ana sayfada görebilirsin.");
            this.hx = r;
          }
        } catch (e) { /* ağ hatası: bir sonraki turda yeniden sorulur */ }
        if (this.hxBusy) this.pollHx();
      }, 1500);
    },
    async sampleOff() {
      this.busy = true;
      try {
        location.href = (await this.post("/api/hesap/ornek-kapat")).next;
      } catch (e) {
        this.say(e.message);
        this.busy = false;
      }
    },
    async newPhone() {
      if (this.busy) return;
      this.busy = true;
      try {
        const r = await this.post("/api/hesap/telefon");
        this.ph.url = r.url;
        this.say("Adres yenilendi. Eski adres artık çalışmaz; yenisini kestirmenin en üstündeki kutuya yapıştır.");
      } catch (e) {
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async saveLink() {
      if (this.busy) return;
      this.busy = true;
      try {
        const r = await this.post("/api/hesap/kestirme", { link: this.lnk.trim() });
        this.ph.link = r.link;
        this.lnk = r.link;
        this.say(r.link ? "Kaydedildi. Herkes 1. adımda Kestirmeyi ekle düğmesini görecek." : "Kestirme bağlantısı kaldırıldı.");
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
      if (!WEIGHT_GOALS.includes(body.goal)) { body.target_weight_kg = null; body.weeks_to_target = null; }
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
