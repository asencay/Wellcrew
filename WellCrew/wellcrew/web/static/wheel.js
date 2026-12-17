/* Kaydırmalı sayı çarkı (Ahmet, 17 Aralık 2026): boy, kilo, yaş ve hedef kilo için cetvel. Parmakla sağa sola
   kaydırınca sayı değişir; bırakınca en yakın çizgiye oturur. Artı ve eksi düğmeleri de kalır: onlara basınca
   cetvel yumuşakça kayar. Klavyede sol ve sağ ok tuşları, bilgisayarda fare tekerleği ve sürükleme de çalışır.

   Kullanan sayfa (Ayarlar > Profil ve /hedef) kendi Alpine bileşenine ...wcWheel() ekler. Bileşende this.p (değerler),
   this.st(k) ({min, max, step}) ve this.step(k, yön) bulunur; step() değeri değiştirdikten sonra wheelTo(k) çağırır.
   Cetvel her adımda TICK piksel; büyük çizgi ve sayı MAJOR'daki aralıkla. */

const TICK = 10;
const MAJOR = { age: 5, height_cm: 10, weight_kg: 5, target_weight_kg: 5 };

function wcWheel() {
  return {
    _wh: {},       // k -> kaydırılan öğe
    _whLock: {},   // k -> kodun kaydırdığı hedef (bu sırada gelen kaydırma olayları değeri değiştirmez)
    _whEnd: {},
    _whDrag: null,

    wheelInit(el, k) {
      this._wh[k] = el;
      // ilk çizimde genişlik henüz yok: bir kare sonra yerine otur
      requestAnimationFrame(() => this.wheelTo(k, false));
    },
    wheelIndex(k) {
      const s = this.st(k);
      return Math.round((this.p[k] - s.min) / s.step);
    },
    wheelTo(k, smooth) {
      const el = this._wh[k];
      if (!el || !el.isConnected || this.p[k] == null) return;
      const left = this.wheelIndex(k) * TICK;
      if (Math.abs(el.scrollLeft - left) < 1) return;
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      this._whLock[k] = left;
      el.scrollTo({ left, behavior: smooth && !reduce ? "smooth" : "auto" });
      clearTimeout(this._whEnd[k]);
      this._whEnd[k] = setTimeout(() => { delete this._whLock[k]; }, smooth ? 600 : 60);
    },
    wheelScroll(el, k) {
      if (k in this._whLock) {
        if (Math.abs(el.scrollLeft - this._whLock[k]) < 1) delete this._whLock[k];
        return;
      }
      const s = this.st(k);
      const n = Math.round((s.max - s.min) / s.step);
      const i = Math.min(n, Math.max(0, Math.round(el.scrollLeft / TICK)));
      const v = Math.round((s.min + i * s.step) * 10) / 10;
      if (v !== this.p[k]) {
        this.p[k] = v;
        this.vk[k] = "";           // kaydırırken sayı kaymaz, doğrudan değişir
        this.done = false;
        if (this.wheelChanged) this.wheelChanged(k);
      }
      clearTimeout(this._whEnd[k]);
      // durunca en yakın çizgiye otur (iOS'ta parmak kalkınca da kayma bir süre sürer)
      this._whEnd[k] = setTimeout(() => {
        if (!this._whDrag && Math.abs(el.scrollLeft - i * TICK) >= 1) this.wheelTo(k, true);
      }, 140);
    },
    wheelGrab(k) { delete this._whLock[k]; },
    // fare tekerleği: dikey kaydırmayı yatay çevir (yalnız imleç cetvelin üstündeyken)
    wheelWheel(ev, el) {
      if (Math.abs(ev.deltaY) <= Math.abs(ev.deltaX)) return;
      ev.preventDefault();
      el.scrollLeft += ev.deltaY;
    },
    // bilgisayarda fareyle sürükleme (dokunmatikte tarayıcı kendisi kaydırır)
    wheelDown(ev, el, k) {
      this.wheelGrab(k);
      if (ev.pointerType !== "mouse") return;
      this._whDrag = { x: ev.clientX, left: el.scrollLeft, id: ev.pointerId };
      el.setPointerCapture(ev.pointerId);
      el.classList.add("drag");
    },
    wheelMove(ev, el) {
      if (!this._whDrag || ev.pointerId !== this._whDrag.id) return;
      el.scrollLeft = this._whDrag.left - (ev.clientX - this._whDrag.x);
    },
    wheelUp(ev, el, k) {
      if (!this._whDrag) return;
      this._whDrag = null;
      el.classList.remove("drag");
      this.wheelScroll(el, k);
    },
    wheelKey(ev, k) {
      const dir = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[ev.key];
      if (!dir) return;
      ev.preventDefault();
      this.step(k, dir);
    },
    wheelStyle(k) {
      const s = this.st(k);
      const n = Math.round((s.max - s.min) / s.step);
      const major = (MAJOR[k] || 10) / s.step;               // kaç çizgide bir büyük çizgi
      const first = (Math.ceil(s.min / (MAJOR[k] || 10)) * (MAJOR[k] || 10) - s.min) / s.step;
      return "width: " + (n * TICK + 2) + "px; --t: " + TICK + "px; --mj: " + (major * TICK) + "px; --mo: " + (first * TICK) + "px";
    },
    wheelLabels(k) {
      const s = this.st(k);
      const m = MAJOR[k] || 10;
      const out = [];
      for (let v = Math.ceil(s.min / m) * m; v <= s.max; v += m) out.push({ v, x: ((v - s.min) / s.step) * TICK });
      return out;
    },
  };
}
window.wcWheel = wcWheel;
