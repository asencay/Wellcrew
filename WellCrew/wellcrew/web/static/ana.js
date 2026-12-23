/* WellCrew ana sayfası (C. Canlı): sayfanın hareketli kısmı.
   Sunucu sayfanın verisini HTML'in içine gömer (<script id="wc-data">). Alpine.js, HTML'deki x-text, :class,
   @click gibi işaretleri buradaki veriye bağlar: veri değişince ekran kendiliğinden güncellenir.
   Düğmeler /api/... adreslerine istek gönderir (sohbet, geri alma, su, sabah kontrolü). */

const fmtTR = (n, digits = 0) => Number(n).toLocaleString("tr-TR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SLOT_TOP = [48, 222, 396];
const SLOT_DELAY = { L: [60, 140, 220], R: [100, 180, 260] };
// Koçun durumuna göre mesajın altındaki düğme (pill)
const PILLS = { data: "data", run: "run", moved: "moved", undone: "undone" };

document.addEventListener("alpine:init", () => {
  Alpine.data("ana", () => ({
    d: JSON.parse(document.getElementById("wc-data").textContent),
    sel: null,          // açık olan geçmiş (kutu anahtarı) ya da null
    hk: null,           // çekmecede gösterilen kutu (kapanırken içerik kaybolmasın diye ayrı tutulur)
    pill: "none",       // data (hiç veri yok) | run | moved | ask | undone | none
    busy: false,
    toast: "",
    shown: 0,           // çekirdekteki sayı (0'dan skora sayarak çıkar)
    first: true,        // sayfanın ilk açılışı: mesaj çekirdek göründükten sonra yazılır
    thinking: false,
    mode: "day",        // day: günün mesajı, ans: koçun cevabı
    q: "",
    input: "",
    reply: "",
    chatAct: null,      // sohbette yapılan değişiklik (cevabın altında "Geri al" ile görünür)
    msgK: 0,            // mesaj her değişince artar; kelimeler yeniden belirir
    step: -1,           // "Nasıl karar verdim?" oynarken adımın sırası
    adds: 0,            // bu ziyarette eklenen su bardağı sayısı
    waterShown: 0,
    missOpen: false,
    missK: 0,
    _timers: [],

    init() {
      this.setPill();
      const keys = Object.keys(this.d.history);
      this.hk = keys[0] || null;
      const w = this.waterTile();
      this.waterShown = w ? w.ml : 0;
      if (this.d.ready.score != null) this.later(520, () => this.tween("shown", this.d.ready.score, 1150));
      this.later(2700, () => { this.first = false; });
      this.fitHero();
    },

    // Mesajın altındaki düğme: günün mesajında koçun kararı, sohbette o cevapla yapılan değişiklik
    get act() { return this.mode === "ans" ? this.chatAct || {} : this.d.coach; },
    setPill() { this.pill = this.mode === "ans" ? (this.chatAct ? "moved" : "none") : PILLS[this.d.coach.state] || "none"; },

    // --- küçük yardımcılar ---------------------------------------------------------------------
    later(ms, fn) { const id = setTimeout(fn, ms); this._timers.push(id); return id; },
    tween(key, to, ms) {
      const from = this[key], t0 = performance.now();
      const stepFn = (now) => {
        const p = Math.min(1, (now - t0) / ms), e = 1 - Math.pow(1 - p, 3);
        this[key] = Math.round(from + (to - from) * e);
        if (p < 1) requestAnimationFrame(stepFn);
      };
      requestAnimationFrame(stepFn);
    },
    say(text) {
      this.toast = text;
      clearTimeout(this._toastT);
      this._toastT = setTimeout(() => { this.toast = ""; }, 4500);
    },
    async post(url, body) {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-WellCrew": "1" }, body: JSON.stringify(body || {}) });
      let data = null;
      try { data = await res.json(); } catch (e) { /* cevap JSON değil */ }
      if (!res.ok) throw new Error((data && data.detail) || "Sunucuya ulaşılamadı. Biraz sonra tekrar dene.");
      return data;
    },
    // Uzun mesajda hero yüksekliği mesaja göre büyür (geniş ekranda kutular mutlak konumlu).
    fitHero() {
      const hero = this.$root.querySelector(".hero"), mbk = hero && hero.querySelector(".mbk");
      if (!mbk || !window.ResizeObserver) return;
      const fit = () => {
        hero.style.height = window.innerWidth > 1279 ? Math.max(630, mbk.offsetTop + mbk.offsetHeight + 24) + "px" : "";
      };
      new ResizeObserver(fit).observe(mbk);
      window.addEventListener("resize", fit);
    },

    // --- çekirdek ve ajanlar ------------------------------------------------------------------
    get curStep() { return this.step >= 0 ? this.d.replay.steps[this.step] : null; },
    get coreTop() { return this.curStep ? this.d.replay.time : "Hazır olma"; },
    get coreNumber() { return this.d.ready.score == null ? "–" : String(this.shown); },
    get coreWord() { return this.curStep ? this.curStep.name : this.d.ready.word; },
    get coreCls() { return (this.thinking ? "think" : "") + (this.curStep && this.curStep.arc ? " s1" : ""); },
    agCls(i) {
      if (this.curStep && this.curStep.agent === i) return "lit";
      return (this.d.agentsOff || []).includes(i) ? "off" : "";   // Ayarlar'da kapatılan ajan sönük durur
    },
    get actHl() { return !!(this.curStep && this.curStep.pill); },

    // --- mesaj: günün özeti, koçun cevabı ya da oynatılan adım ---------------------------------
    get text() {
      if (this.thinking) return "";
      if (this.curStep) return this.curStep.text;
      if (this.mode === "ans") return this.reply;
      return this.d.coach.text;
    },
    get msgLong() { return this.text.length > 160 || this.text.includes("\n"); },
    get lines() {
      const raw = this.text.split("\n").map((l) => l.trim()).filter(Boolean);
      const total = raw.reduce((n, l) => n + l.split(/\s+/).length, 0) || 1;
      const base = this.first ? 1350 : 60, gap = Math.min(34, 1400 / total);
      let n = 0;
      return raw.map((l, li) => {
        const isLi = /^[-•]\s+/.test(l);
        const words = l.replace(/^[-•]\s+/, "").split(/\s+/).map((t, wi) => ({ t, k: wi, st: "animation-delay: " + Math.round(base + (n++) * gap) + "ms" }));
        return { k: this.msgK + "-" + li, li: isLi, words };
      });
    },

    // --- kutular -----------------------------------------------------------------------------
    slot(side, i) { return (side === "L" ? this.d.left : this.d.right)[i] || null; },
    flowCls(side, i) { const t = this.slot(side, i); return t ? this.tileCls(t.key) + (t.waiting ? " wt" : "") : ""; },
    flowSt(side, i) { const t = this.slot(side, i); return t ? "color: " + t.color : ""; },
    tileCls(key) {
      if (this.sel === key) return "on";
      return this.curStep && this.curStep.hl.includes(key) ? "hl" : "";
    },
    tileSt(side, i, t) {
      return "--c: " + t.color + "; " + (side === "L" ? "left" : "right") + ": 0px; top: " + SLOT_TOP[i] + "px; animation-delay: " + SLOT_DELAY[side][i] + "ms";
    },
    valueHtml(t) {
      if (t.key === "water") return esc(fmtTR(this.waterShown)) + "<i>ml</i>";
      return t.value.map(([n, u]) => esc(n) + (u ? "<i>" + esc(u) + "</i>" : "")).join("");
    },
    whenOf(t) { return t.key === "water" && this.adds > 0 ? "Şimdi" : t.when; },
    subOf(t) {
      if (t.key !== "water") return t.sub;
      const left = Math.max(0, t.goal - t.ml);
      return left > 0 ? "Kalan " + fmtTR(left / 1000, left % 1000 ? (left % 100 ? 2 : 1) : 0) + " L" : "Hedef tamam";
    },
    spark(t, hero) {
      const s = t.spark || {}, H = hero ? 60 : 52;
      const svg = (w, h, body) => '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + " " + h + '" style="overflow: visible">' + body + "</svg>";
      if (s.kind === "bars") {
        const known = s.vals.filter((v) => v != null);
        const max = s.max || Math.max(...known, s.goal || 0) * 1.1 || 1;
        const base = hero ? 58 : 50, span = hero ? 52 : 46, d0 = hero ? 420 : 520;
        let body = "";
        s.vals.forEach((v, i) => {
          if (v == null) return;
          const h = Math.max(3, Math.min(1, v / max) * span), hot = s.hot && i === s.vals.length - 1;
          body += '<rect class="vb" x="' + (2 + i * 12) + '" y="' + (base - h).toFixed(1) + '" width="7" height="' + h.toFixed(1) + '" rx="3" fill="' + (hot ? t.color : t.tint) + '" style="animation-delay: ' + (d0 + i * 45) + 'ms"></rect>';
        });
        if (s.goal) {
          const y = (base - Math.min(1, s.goal / max) * span).toFixed(1);
          body += '<line x1="0" y1="' + y + '" x2="84" y2="' + y + '" stroke="#8C84A0" stroke-width="1.2" stroke-dasharray="3 3"></line>';
        }
        return svg(84, H, body);
      }
      if (s.kind === "line") {
        const v = s.vals;
        if (!v.length) return "";
        const lo = Math.min(...v), hi = Math.max(...v), top = hero ? 11 : 14, bot = hero ? 48.5 : 38;
        const pts = v.map((x, i) => [v.length === 1 ? 79 : 5 + i * (74 / (v.length - 1)), hi === lo ? (top + bot) / 2 : bot - (x - lo) / (hi - lo) * (bot - top)]);
        const [ex, ey] = pts[pts.length - 1];
        const path = pts.length > 1 ? '<path class="vl" d="M' + pts.map((p) => p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" L") + '" pathLength="100" fill="none" stroke="' + t.color + '" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"></path>' : "";
        return svg(84, H, path + '<circle class="vp" cx="' + ex.toFixed(1) + '" cy="' + ey.toFixed(1) + '" r="4.5" fill="none" stroke="' + t.color + '" stroke-width="2"></circle><circle class="vd" cx="' + ex.toFixed(1) + '" cy="' + ey.toFixed(1) + '" r="4.5" fill="' + t.color + '"></circle>');
      }
      if (s.kind === "ring") {
        const R = hero ? 24 : 20, S = hero ? 64 : 52, W = hero ? 7 : 6, c = S / 2;
        const arc = s.pct > 0 ? '<circle class="' + (hero ? "vr" : "vr2") + '" cx="' + c + '" cy="' + c + '" r="' + R + '" fill="none" stroke="' + t.color + '" stroke-width="' + W + '" stroke-linecap="round" pathLength="100" stroke-dasharray="' + s.pct + ' 100" transform="rotate(-90 ' + c + " " + c + ')" style="--p: ' + s.pct + '"></circle>' : "";
        return svg(S, S, '<circle cx="' + c + '" cy="' + c + '" r="' + R + '" fill="none" stroke="#E3E0EA" stroke-width="' + W + '"></circle>' + arc) + '<span class="rl num">' + esc(s.label) + "</span>";
      }
      if (s.kind === "meals") {
        const xs = [8, 30.7, 53.3, 76];
        return svg(84, 24, '<line x1="8" y1="12" x2="76" y2="12" stroke="#E3E0EA" stroke-width="2"></line>' + s.slots.map((on, i) => on
          ? '<circle class="fd" cx="' + xs[i] + '" cy="12" r="6.5" fill="' + t.color + '" style="animation-delay: ' + (520 + i * 60) + 'ms"></circle>'
          : '<circle class="fd" cx="' + xs[i] + '" cy="12" r="5.5" fill="#FFFFFF" stroke="' + t.color + '" stroke-width="2" style="animation-delay: ' + (520 + i * 60) + 'ms"></circle>').join(""));
      }
      return "";
    },
    pick(key) {
      this.sel = this.sel === key ? null : key;
      if (this.sel) {
        this.hk = key;
        // çekmece açılınca görünür olsun (hareketi azalt seçiliyse kaydırma animasyonsuz)
        const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        this.later(140, () => { const el = document.getElementById("cn-hist"); if (el) el.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "nearest" }); });
      }
    },

    // --- 14 günlük geçmiş ----------------------------------------------------------------------
    get h() { return this.d.history[this.hk] || { title: "", cols: [], big: ["", ""], kind: "bar", max: 1 }; },
    get cols() {
      const h = this.h, n = h.cols.length;
      let focus = n - 1;
      if (h.sparse) for (let i = n - 1; i >= 0; i--) { if (h.cols[i].v != null) { focus = i; break; } }
      return h.cols.map((c, i) => {
        const hot = i === focus, col = hot ? h.color : h.tint, delay = "animation-delay: " + (i * 28) + "ms";
        const o = { k: h.key + "-" + i, cls: hot ? "today" : "", lcls: i === n - 1 ? "today" : "", lab: c.label, tip: c.tip, isBar: false, isDot: false, isNd: false, st: "", tipSt: "bottom: 22px" };
        if (c.v == null) { o.isNd = !h.sparse; return o; }
        if (h.kind === "bar") {
          const p = Math.min(100, c.v / h.max * 100);
          o.isBar = true; o.st = "height: " + p.toFixed(1) + "%; background: " + col + "; " + delay;
          o.tipSt = "bottom: calc(" + p.toFixed(1) + "% + 8px)";
        } else {
          const b = (c.v - h.lo) / (h.hi - h.lo) * 100;
          o.isDot = true; o.st = "bottom: " + b.toFixed(1) + "%; background: " + col + "; box-shadow: inset 0 0 0 2px " + h.color + "; " + delay;
          o.tipSt = "bottom: calc(" + b.toFixed(1) + "% + 16px)";
        }
        return o;
      });
    },
    get goalSt() { const h = this.h; return "bottom: " + (h.goal / h.max * 100).toFixed(1) + "%"; },
    get bandSt() {
      const h = this.h;
      if (!h.band) return "";
      return "bottom: " + ((h.band[0] - h.lo) / (h.hi - h.lo) * 100).toFixed(1) + "%; height: " + ((h.band[1] - h.band[0]) / (h.hi - h.lo) * 100).toFixed(1) + "%";
    },
    get hAria() { const h = this.h; return h.title + ", son 14 gün. " + h.big.join(" ") + ". " + (h.when || "") + ". " + (h.ref || "") + "."; },

    toggleMiss() { this.missOpen = !this.missOpen; if (this.missOpen) this.missK++; },

    // --- su ------------------------------------------------------------------------------------
    // Su kutusu alttaki satırda (eskiden yuvarlağın sağındaydı); ikisine de bakılır
    waterTile() { return this.d.right.concat(this.d.more).find((t) => t.key === "water") || null; },
    get wLevel() {
      const w = this.waterTile();
      if (!w) return "";
      return "transform: translateY(" + (1 + 74 * (1 - Math.min(w.ml, w.goal) / w.goal)).toFixed(1) + "px)";
    },
    async addWater() {
      const w = this.waterTile();
      if (!w) return;
      const before = w.ml;
      w.ml = before + this.d.waterStep;
      this.adds++;
      this.tween("waterShown", w.ml, 650);
      try {
        const r = await this.post("/api/water", { ml: this.d.waterStep });
        Object.assign(w, { ml: r.tile.ml, value: r.tile.value, when: r.tile.when, sub: r.tile.sub });
        this.d.history.water = r.history;
      } catch (e) {
        w.ml = before;
        this.tween("waterShown", before, 300);
        this.say("Su kaydedilemedi. " + e.message);
      }
    },

    // --- koçun kararını geri alma ve sabah kontrolü -------------------------------------------
    async undo(code) {
      if (this.busy) return;
      this.busy = true;
      this.stopReplay();
      try {
        const r = await this.post("/api/actions/" + this.act.actionId + "/undo", { reason: code });
        if (this.mode === "ans") this.reply = r.message;
        else this.d.coach = r.coach;
        this.d.ready.threshold = r.ready.threshold;
        this.d.chips = r.chips;
        this.d.cards = r.cards;
        this.pill = "undone";
        this.msgK++;
      } catch (e) {
        this.pill = "moved";
        this.say(e.message);
      } finally {
        this.busy = false;
      }
    },
    async runMorning() {
      if (this.busy) return;
      this.busy = true;
      this.thinking = true;
      try {
        await this.post("/api/morning", {});
        window.location.reload();
      } catch (e) {
        this.thinking = false;
        this.busy = false;
        this.say(e.message);
      }
    },

    // --- "Başlarken" kartı -----------------------------------------------------------------------
    get nextStep() { return this.d.cards.start.steps.findIndex((s) => !s.done); },
    focusChat() {
      const box = document.getElementById("cn-q");
      box.focus();
      this.showMessage();
    },
    async firstPlan() {
      if (this.busy) return;
      this.busy = true;
      this.say("Koç haftanı planlıyor. Yarım dakika sürebilir.");
      try {
        await this.post("/api/weekly", { first: true });
        window.location.href = "/takvim";
      } catch (e) {
        this.busy = false;
        this.say(e.message);
      }
    },

    // --- "Nasıl karar verdim?" ------------------------------------------------------------------
    replay() {
      if (this.step >= 0) { this.stopReplay(); return; }
      const steps = this.d.replay.steps;
      if (!steps.length) return;
      this.toDay();
      const go = (i) => {
        if (i >= steps.length) { this._rp = null; this.step = -1; this.msgK++; return; }
        this.step = i; this.msgK++;
        this._rp = this.later(Math.max(1800, 700 + steps[i].text.split(" ").length * 140), () => go(i + 1));
      };
      go(0);
    },
    stopReplay() {
      clearTimeout(this._rp);
      this._rp = null;
      if (this.step >= 0) { this.step = -1; this.msgK++; }
    },

    // --- koça soru ---------------------------------------------------------------------------
    async ask(text) {
      text = (text || "").trim();
      if (!text || this.thinking) return;
      this.stopReplay();
      this.q = text; this.input = ""; this.mode = "ans"; this.reply = ""; this.chatAct = null; this.thinking = true; this.msgK++;
      this.setPill();
      this.showMessage();
      try {
        const r = await this.post("/api/chat", { text });
        this.reply = r.reply;
        this.chatAct = r.action;
        this.merge(r.page);
        this.setPill();
      } catch (e) {
        this.reply = e.message;
      } finally {
        this.thinking = false;
        this.msgK++;
      }
    },
    toDay() { this.mode = "day"; this.q = ""; this.setPill(); this.msgK++; },
    // Soru alttaki kutudan sorulur, cevap yukarıda çekirdeğin altında yazılır: görünmüyorsa oraya kaydır.
    showMessage() {
      const el = this.$root.querySelector(".mbk");
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (r.top < 0 || r.top > window.innerHeight - 120) {
        const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        window.scrollTo({ top: window.scrollY + r.top - 200, behavior: smooth ? "smooth" : "auto" });
      }
    },

    // Sohbetten sonra (ör. öğün kaydı) yalnız değişen kutular güncellenir; diğerlerinin grafiği yeniden çizilmez.
    merge(fresh) {
      const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
      for (const side of ["left", "right", "more"]) {
        const cur = this.d[side], next = fresh[side];
        if (cur.length !== next.length || cur.some((t, i) => t.key !== next[i].key)) { this.d[side] = next; continue; }
        next.forEach((t, i) => {
          if (t.key === "water") { Object.assign(cur[i], { ml: t.ml, value: t.value, when: t.when, sub: t.sub }); return; }
          if (!same(cur[i], t)) cur[i] = t;
        });
      }
      for (const k of Object.keys(fresh.history)) if (!same(this.d.history[k], fresh.history[k])) this.d.history[k] = fresh.history[k];
      for (const k of ["ready", "missing", "chips", "replay", "sync", "cards"]) if (!same(this.d[k], fresh[k])) this.d[k] = fresh[k];
      if (!same(this.d.coach, fresh.coach)) this.d.coach = fresh.coach;
      if (this.d.ready.score != null) this.shown = this.d.ready.score;
    },
  }));
});
