/* WellCrew giriş ve kayıt sayfaları (yalnız giriş açıkken). Sayfanın verisi HTML'e gömülüdür (<script id="wc-data">).
   Giriş düğmesi düz bir bağlantıdır: Google'a gider. Kayıt sayfası onayları sunucuya yazar ve sunucunun verdiği
   adrese geçer (Google Takvim izni ya da Ayarlar > Profil). */

const ITEMS = [
  { k: "aydinlatma", a: "aydinlatma", req: true, t: "Aydınlatma metnini okudum", s: "Hangi veriyi neden işlediğimizi ve haklarını anlatır." },
  { k: "saglik", a: "acik-riza", req: true, t: "Sağlık verilerim için açık rıza veriyorum", s: "Uyku, nabız, HRV, adım ve kilo gibi veriler yalnız koçluk için işlenir." },
  { k: "sartlar", a: "kullanim", req: true, t: "Kullanım şartlarını kabul ediyorum", s: "WellCrew tıbbi tavsiye vermez; bir ders projesidir." },
  { k: "takvim", a: "yurt-disi", req: false, t: "Antrenmanlarım Google Takvim'ime yazılsın", s: "Başlıklar ve saatler Google'ın yurt dışındaki sunucularına gider." },
];

document.addEventListener("alpine:init", () => {
  Alpine.data("giris", () => ({
    d: JSON.parse(document.getElementById("wc-data").textContent),
    going: false,
    start(ev) {
      if (!this.d.ready) { ev.preventDefault(); return; }
      this.going = true;      // ajanlar ortada toplanır; sayfa Google'a geçer
    },
  }));

  Alpine.data("kayit", () => ({
    d: JSON.parse(document.getElementById("wc-data").textContent),
    v: { aydinlatma: false, saglik: false, sartlar: false, takvim: false },
    busy: false,
    toast: "",
    get items() { return ITEMS.filter((c) => c.req || (this.d.calendar && !this.d.update)); },
    get first() { return (this.d.name || "").trim().split(/\s+/)[0] || ""; },
    get ok() { return this.v.aydinlatma && this.v.saglik && this.v.sartlar; },
    say(text) {
      this.toast = text;
      clearTimeout(this._t);
      this._t = setTimeout(() => { this.toast = ""; }, 4200);
    },
    async post(url, body) {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "X-WellCrew": "1" }, body: JSON.stringify(body || {}) });
      let data = null;
      try { data = await res.json(); } catch (e) { /* cevap JSON değil */ }
      if (data && data.next && res.status === 401) { location.href = data.next; return null; }
      if (!res.ok) throw new Error(data && typeof data.detail === "string" ? data.detail : "Sunucuya ulaşılamadı. Biraz sonra tekrar dene.");
      return data;
    },
    async send() {
      if (!this.ok || this.busy) return;
      this.busy = true;
      try {
        const r = await this.post("/api/kayit", this.v);
        if (r) location.href = r.next;
      } catch (e) {
        this.say(e.message);
        this.busy = false;
      }
    },
    async cancel() {
      this.busy = true;
      try { await this.post("/api/cikis"); } catch (e) { /* yine de girişe dön */ }
      location.href = "/giris";
    },
  }));
});
