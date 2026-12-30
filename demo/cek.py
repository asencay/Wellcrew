"""Demo videosunun ham çekimi (kesme, yazı ve yan panel sonra başka yerde eklenir).

  python cek.py --app-python VENV/bin/python --code KOD_KLASORU --data HAZIR_VERI --out CIKTI [--only a,b] [--port 8611]

Her sahne, hazırlanmış örnek verinin yeni bir kopyasında oynanır (sunucu.py calistir). Böylece sahneler birbirini
etkilemez ve bozulan sahne tek başına yeniden çekilir (en çok TRIES kez). Site gerçek yapay zekayla çalışır.
Çıktı: CIKTI/<sahne>.mp4 (1920x880, 30 kare/sn, sessiz; sitenin üç sütunlu geniş düzeni 1680 pikselden sonra açılır) ve CIKTI/<sahne>.json (zamanlar, cevaplar, ajan günlüğü).
Yalnız 127.0.0.1'deki kopyayı açar; canlı siteye ve gerçek hesaplara dokunmaz."""
import argparse, base64, json, math, os, re, shutil, sqlite3, subprocess, sys, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

W, H, TRIES = 1920, 880, 4
HERE = Path(__file__).resolve().parent

CURSOR = """
(() => {
  const NS = 'http://www.w3.org/2000/svg';
  let el, x = 1180, y = 800;
  try { [x, y] = JSON.parse(sessionStorage.getItem('demo-cur')) || [x, y]; } catch (e) {}
  const put = () => { if (el) el.style.transform = `translate(${x - 3}px, ${y - 2}px)`; };
  const make = () => {
    if (el || !document.body) return;
    el = document.createElementNS(NS, 'svg');
    el.setAttribute('viewBox', '0 0 24 24'); el.setAttribute('width', '30'); el.setAttribute('height', '30');
    Object.assign(el.style, { position: 'fixed', left: '0', top: '0', zIndex: 2147483647, pointerEvents: 'none',
                              filter: 'drop-shadow(0 2px 3px rgba(0,0,0,.35))' });
    const p = document.createElementNS(NS, 'path');
    p.setAttribute('d', 'M3 2 L3 19 L7.6 14.9 L10.6 21.6 L13.6 20.3 L10.7 13.8 L16.8 13.4 Z');
    p.setAttribute('fill', '#211A2C'); p.setAttribute('stroke', '#FFFFFF'); p.setAttribute('stroke-width', '1.4');
    p.setAttribute('stroke-linejoin', 'round');
    el.appendChild(p); document.body.appendChild(el); put();
  };
  addEventListener('mousemove', (e) => { x = e.clientX; y = e.clientY; put();
    try { sessionStorage.setItem('demo-cur', JSON.stringify([x, y])); } catch (_) {} }, true);
  addEventListener('mousedown', () => {
    const r = document.createElement('div');
    Object.assign(r.style, { position: 'fixed', left: (x - 22) + 'px', top: (y - 22) + 'px', width: '44px', height: '44px',
      borderRadius: '50%', border: '3px solid #D22F62', zIndex: 2147483646, pointerEvents: 'none' });
    document.body.appendChild(r);
    r.animate([{ transform: 'scale(.35)', opacity: .95 }, { transform: 'scale(1.15)', opacity: 0 }],
              { duration: 480, easing: 'ease-out' }).onfinish = () => r.remove();
  }, true);
  if (document.body) make(); else addEventListener('DOMContentLoaded', make);
})();
"""


class Failed(Exception):
    pass


class Scene:
    """Bir sahnenin çekimi: sunucuyu yeni bir veri kopyasıyla açar, ekranı kaydeder, olayların zamanını yazar."""

    def __init__(self, args, name, attempt):
        self.args, self.name = args, name
        self.dir = args.out / "work" / f"{name}-{attempt}"
        shutil.rmtree(self.dir, ignore_errors=True)
        (self.dir / "frames").mkdir(parents=True)
        shutil.copytree(args.data, self.dir / "data")
        self.ready = json.loads((self.dir / "data" / "hazir.json").read_text())
        self.db = self.dir / "data" / self.ready["db"]
        self.url = f"http://127.0.0.1:{args.port}"
        self.events, self.frames, self.pos, self.recording = [], [], (1180, 800), False

    # --- sunucu ve tarayıcı ---------------------------------------------------------------------
    def __enter__(self):
        self.log_file = open(self.dir / "sunucu.log", "w")
        self.server = subprocess.Popen([self.args.app_python, str(HERE / "sunucu.py"), "calistir",
                                        str(self.dir / "data"), str(self.args.port)],
                                       cwd=self.args.code, stdout=self.log_file, stderr=subprocess.STDOUT)
        for _ in range(120):
            if self.server.poll() is not None:
                raise RuntimeError(f"sunucu açılmadı, bak: {self.dir / 'sunucu.log'}")
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(self.url + "/giris", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        self.pw = sync_playwright().start()
        extra = {"executable_path": self.args.chromium} if self.args.chromium else {}
        self.browser = self.pw.chromium.launch(args=["--no-sandbox", "--hide-scrollbars", "--force-color-profile=srgb",
                                                     "--no-proxy-server"], **extra)
        ctx = self.browser.new_context(viewport={"width": W, "height": H}, locale="en-GB", bypass_csp=True)
        ctx.add_cookies([{"name": "wc-lang", "value": "en", "url": self.url},
                         {"name": self.ready["cookie"][0], "value": self.ready["cookie"][1], "url": self.url}])
        ctx.add_init_script(CURSOR)
        self.page = ctx.new_page()
        self.cdp = ctx.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._frame)
        return self

    def __exit__(self, *_):
        for close in (self.browser.close, self.pw.stop):
            try:
                close()
            except Exception:
                pass
        self.server.terminate()
        try:
            self.server.wait(15)
        except subprocess.TimeoutExpired:
            self.server.kill()
        self.log_file.close()

    def _frame(self, e):
        if not self.recording:
            return
        path = self.dir / "frames" / f"{len(self.frames):06d}.jpg"
        path.write_bytes(base64.b64decode(e["data"]))
        self.frames.append((e["metadata"]["timestamp"], path))
        try:
            self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
        except Exception:
            pass

    def start(self):
        """Sayfa açıldıktan sonra kaydı başlatır."""
        self.recording = True
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 94, "maxWidth": W, "maxHeight": H})
        self.wait(250)
        self.mark("start")

    def stop(self):
        self.wait(300)
        self.mark("end")
        self.recording = False
        self.cdp.send("Page.stopScreencast")

    # --- olaylar --------------------------------------------------------------------------------
    def mark(self, kind, **data):
        self.events.append({"t": time.time(), "kind": kind, **data})

    def wait(self, ms):
        self.page.wait_for_timeout(ms)

    def box(self, name, locator):
        """Bir parçanın ekrandaki yerini yazar (sonra videoda çerçeve çizmek için)."""
        b = locator.first.bounding_box()
        if b:
            self.mark("box", name=name, box=[round(b[k], 1) for k in ("x", "y", "width", "height")])
        else:
            self.mark("nobox", name=name)

    def message(self):
        """Koçun ekrandaki mesajı (kelimeler ayrı parçalar olduğu için boşlukla birleştirilir)."""
        return self.page.evaluate("""() => [...document.querySelectorAll('.msg .ln')].map((p) =>
            [...p.querySelectorAll('.wd')].map((w) => w.textContent).join(' ')).join('\\n')""")

    def move(self, x, y):
        x0, y0 = self.pos
        ms = max(380, min(950, 260 + math.hypot(x - x0, y - y0) * 0.75))
        t0 = time.time()
        while True:
            p = min(1, (time.time() - t0) * 1000 / ms)
            e = p * p * (3 - 2 * p)
            self.page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e)
            if p >= 1:
                break
            self.wait(10)
        self.pos = (x, y)

    def go(self, locator, dx=0.5, dy=0.5):
        b = locator.first.bounding_box()
        if not b:
            raise Failed(f"ekranda yok: {locator}")
        self.move(b["x"] + b["width"] * dx, b["y"] + b["height"] * dy)

    def click(self, locator, name=""):
        self.go(locator)
        self.wait(160)
        self.mark("click", name=name)
        self.page.mouse.down()
        self.wait(70)
        self.page.mouse.up()

    def scroll(self, locator, top=90, ms=900):
        """Parça ekranın üstünden `top` piksel aşağıda kalacak kadar yumuşakça kaydırır."""
        self.page.evaluate("""([el, top, ms]) => new Promise((done) => {
            const from = scrollY, max = document.documentElement.scrollHeight - innerHeight;
            const to = Math.max(0, Math.min(max, from + el.getBoundingClientRect().top - top)), t0 = performance.now();
            const step = (now) => { const p = Math.min(1, (now - t0) / ms), e = p < .5 ? 4*p*p*p : 1 - Math.pow(-2*p + 2, 3) / 2;
              scrollTo(0, from + (to - from) * e); if (p < 1) requestAnimationFrame(step); else done(); };
            requestAnimationFrame(step); })""", [locator.first.element_handle(), top, ms])

    # --- sohbet ---------------------------------------------------------------------------------
    def chat(self, text, chip=False, hold=2600):
        """Soruyu yazar (ya da hazır düğmeye basar), cevabı bekler. Dönen: cevap metni."""
        page = self.page
        before = self.last_run("chat")
        if chip:
            self.click(page.locator(".chips .chip", has_text=text), "chip")
        else:
            self.click(page.locator("#cn-q"), "input")
            self.wait(250)
            self.mark("typing", text=text)
            page.keyboard.type(text, delay=42)
            self.wait(550)
            page.keyboard.press("Enter")
        self.mark("sent", text=text)
        try:
            page.wait_for_selector(".msg .dots", timeout=4000)
        except Exception:
            pass
        page.wait_for_function("() => !document.querySelector('.msg .dots')", timeout=150000)
        self.mark("answer")
        self.wait(1700)
        reply = self.message()
        self.mark("shown", text=reply)
        self.box("answer", page.locator(".msg"))
        self.wait(hold)
        self.log("chat", before)
        return reply

    # --- ajan günlüğü ve denetim ------------------------------------------------------------------
    def rows(self, sql, *args):
        c = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in c.execute(sql, args)]
        finally:
            c.close()

    def last_run(self, graph):
        r = self.rows("SELECT run_id FROM agent_log WHERE graph=? ORDER BY id DESC LIMIT 1", graph)
        return r[0]["run_id"] if r else None

    def log(self, graph, before=None):
        """O işin ajan günlüğü (yan panelde gösterilecek gerçek satırlar)."""
        run = self.last_run(graph)
        if run == before:
            raise Failed("ajan günlüğünde yeni iş yok")
        rows = self.rows("SELECT node, text, ms FROM agent_log WHERE run_id=? ORDER BY id", run)
        self.mark("log", graph=graph, rows=rows)
        return rows

    def need(self, ok, what):
        self.mark("check", what=what, ok=bool(ok))
        if not ok:
            raise Failed(what)

    def save(self, ok, error=""):
        """Kareleri videoya çevirir. Olay zamanları videonun başından saniyeye çevrilir."""
        if len(self.frames) < 2:
            raise RuntimeError("hiç kare gelmedi")
        t0 = self.frames[0][0]
        end = max(self.events[-1]["t"], self.frames[-1][0] + 0.05)
        times = [t for t, _ in self.frames] + [end]
        with open(self.dir / "frames.txt", "w") as f:
            for (t, path), nxt in zip(self.frames, times[1:]):
                f.write(f"file '{path}'\nduration {max(0.001, nxt - t):.4f}\n")
            f.write(f"file '{self.frames[-1][1]}'\n")
        out = self.args.out / f"{self.name}.mp4"
        subprocess.run([self.args.ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(self.dir / "frames.txt"),
                        "-vf", "scale=in_color_matrix=bt601:in_range=pc:out_color_matrix=bt709:out_range=tv:"
                               "flags=accurate_rnd+full_chroma_int+full_chroma_inp+bitexact,fps=30,format=yuv420p",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-colorspace", "bt709",
                        "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
                        "-map_metadata", "-1", str(out)], check=True)
        for e in self.events:
            e["t"] = round(e["t"] - t0, 3)
        gaps = [b - a for a, b in zip(times, times[1:])]
        info = {"scene": self.name, "ok": ok, "error": error, "frames": len(self.frames), "seconds": round(end - t0, 2),
                "fps": round(len(self.frames) / (end - t0), 1), "events": self.events}
        (self.args.out / f"{self.name}.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
        shutil.rmtree(self.dir / "frames", ignore_errors=True)
        return info


# --- sahneler -------------------------------------------------------------------------------------

def home(s):
    s.page.goto(s.url + "/")
    s.page.wait_for_selector("#cn-q")


def open_calendar(s):
    s.page.goto(s.url + "/takvim")
    s.page.wait_for_selector("[data-ev]")
    s.page.evaluate("scrollTo(0, 165)")                   # akşam saatleri de görünsün
    s.wait(2600)


def card(s, title):
    return s.page.locator("section.cd").filter(has=s.page.get_by_role("heading", name=title, exact=True))


def morning(s):
    """07:00: koç bir şey sorulmadan ağır antrenmanı taşımış. Neden taşıdığını soruyoruz."""
    s.page.goto(s.url + "/ayarlar")                      # kayıt ana sayfa açılırken başlasın diye önce başka sayfa
    s.wait(1200)
    s.start()
    home(s)
    s.mark("home")
    s.wait(4200)
    s.log("morning")
    s.box("dial", s.page.locator(".core"))
    s.box("message", s.page.locator(".msg"))
    s.box("pill", s.page.locator(".mbk .pill:visible"))
    text = s.message()
    s.mark("text", text=text)
    s.need("Full body B" in text and "tomorrow" in text, "ana sayfada taşıma yazıyor")
    s.wait(5200)
    r = s.chat("Why did you move it?", chip=True, hold=5200)
    s.need("23" in r, "gerekçede skor var")


def calendar(s):
    """Takvim: değişiklik nerede; kullanıcı tek tıkla geri alır ve nedenini söyler."""
    open_calendar(s)
    s.start()
    s.wait(1500)
    s.click(s.page.get_by_role("button", name="Show the change"), "show")
    s.wait(3000)
    undo = s.page.get_by_role("button", name="Undo", exact=True)
    s.box("undo", undo)
    s.wait(1600)
    s.click(undo, "undo")
    s.wait(1700)
    chips = s.page.locator(".mv .chip:visible, .mva .chip:visible, .pnl .chip:visible, .chip:visible")
    s.mark("reasons", items=chips.all_inner_texts())
    s.box("reasons", chips)
    s.wait(1500)
    s.click(chips, "reason")
    s.wait(4200)
    s.need(s.rows("SELECT 1 FROM actions WHERE status='undone' AND undone_at LIKE '2026-12-30%'"), "geri alındı")


def week(s):
    """Gelecek hafta: Baş Koç işi uzmanlara bölüyor."""
    before = s.last_run("weekly")
    open_calendar(s)
    s.start()
    s.wait(900)
    s.click(s.page.get_by_role("tab", name="Next week"), "next")
    s.wait(1900)
    s.click(s.page.get_by_role("button", name="Plan the week"), "plan")
    s.mark("sent", text="Plan the week")
    s.wait(900)
    s.page.wait_for_function("() => ![...document.querySelectorAll('button.pr')].some(b => b.disabled)", timeout=180000)
    s.page.wait_for_selector(".k-training, .k-strength, [data-ev]", timeout=20000)
    s.mark("answer")
    s.wait(3800)
    s.log("weekly", before)
    s.mark("planned", events=s.page.locator("[data-ev]").count())
    days = s.page.locator(".dh")
    s.click(days.nth(1), "day")
    s.wait(1500)
    s.box("menu", s.page.get_by_text("Menu", exact=True))
    s.wait(4200)


def walk(s):
    """Sohbet: model araçları kendi seçip takvimi MCP ile değiştiriyor."""
    home(s)
    s.wait(3000)
    s.start()
    s.wait(700)
    r = s.chat("Move tomorrow's walk to Friday", hold=3600)
    moved = s.rows("SELECT start FROM events WHERE kind='cardio' AND created_by_agent=1 AND start LIKE '2027-01-01%'")
    left = s.rows("SELECT start FROM events WHERE kind='cardio' AND created_by_agent=1 AND start LIKE '2026-12-31%' "
                  "AND coalesce(intensity,'') != 'iptal'")
    s.need(moved and not left, "yürüyüş cumaya taşındı")
    s.need("Friday" in r or "1 January" in r, "cevap cumayı söylüyor")
    s.click(s.page.get_by_role("link", name="Calendar", exact=True).first, "calendar")
    s.page.wait_for_selector("[data-ev]")
    s.mark("calendar")
    s.wait(1500)
    s.scroll(s.page.locator(".dh").first, 130, 700)
    s.wait(500)
    s.box("friday", s.page.locator(".dc").nth(4).locator("[data-ev]").filter(has_text="walk"))
    s.wait(3400)


BEANS = ["Please remember that I don't like green beans.", "I don't like green beans, can you remember that?",
         "Remember that I don't like green beans, and take them out of my menu.", "I don't like green beans. Please remember that."]


def beans(s, sentence=0):
    """Uzun süreli hafıza: sevmediği yemek hatırlanır, sağdaki menü hemen değişir."""
    home(s)
    s.wait(3000)
    menu, knows = card(s, "Today's menu"), card(s, "What the coach knows")
    dinner = menu.locator("li").filter(has_text="Dinner")
    old = menu.inner_text()
    s.start()
    s.mark("menu_before", text=old)
    s.box("dinner", dinner)
    s.wait(2200)
    r = s.chat(BEANS[sentence], hold=600)
    new = menu.inner_text()
    s.mark("menu_after", text=new)
    s.box("dinner2", dinner)
    s.wait(3400)
    s.scroll(knows, 640, 1000)
    s.wait(300)
    s.box("dinner3", dinner)
    s.box("knows", knows)
    s.mark("knows", text=knows.inner_text())
    s.need("Green beans" in old and "Green beans" not in new, "akşam yemeği değişti")
    s.need(not r.lower().startswith("thought"), "cevabın başında modelin iç notu yok")
    s.need("green beans" in knows.inner_text().lower(), "koçun bildiklerinde var")
    s.wait(3600)


QUESTIONS = ["How many hours of sleep does an adult need?", "How can I fall asleep more easily?",
             "Is it healthy to drink coffee before a workout?"]
MORE = ["How can I fall asleep more easily?", "Why is warming up before exercise important?",
        "How much salt per day is healthy?"]


OWN = {"data": "How did I sleep this week?", "data2": "How did my sleep change this week?",
       "data3": "Is my sleep getting better or worse?", "data4": "What was my average sleep this week?"}


def data(s):
    """Kendi verisi: Veri ajanı ölçümleri MCP ile okur, sayıları kod hesaplar."""
    home(s)
    s.wait(3000)
    s.start()
    s.wait(700)
    r = s.chat(OWN[s.name], hold=5200)
    s.need(re.search(r"\d", r) and "h" in r, "cevapta uyku süresi var")


def health(s, question=0):
    """RAG: cevap sağlık belgelerinden gelir, kaynağı yazılır."""
    home(s)
    s.wait(3000)
    s.start()
    s.wait(700)
    r = s.chat((MORE if s.name == "health2" else QUESTIONS)[question], hold=6500)
    s.need("Source:" in r, "kaynak yazıyor")
    s.need(len(r) < 620, "cevap kısa")


def snack(s):
    """API: paketli yiyeceğin besin değeri Open Food Facts'ten gelir."""
    home(s)
    s.wait(3000)
    s.start()
    s.wait(700)
    r = s.chat("I ate a 50 gram Snickers", hold=3600)
    cache = s.rows("SELECT value FROM settings WHERE key='off_cache'")
    s.mark("api", cache=cache[0]["value"] if cache else None)
    s.need("kcal" in r, "kalori yazıyor")
    s.need(cache and "nicker" in cache[0]["value"], "değer Open Food Facts'ten geldi")


def learning(s):
    """Öğrenme: kural, onu doğuran iki geri alma ve kuraldan sonraki seçim."""
    home(s)
    s.wait(2500)
    did, knows = card(s, "What the coach did"), card(s, "What the coach knows")
    s.scroll(knows, 660, 10)
    s.wait(500)
    s.start()
    s.wait(900)
    s.box("rule", knows.locator("li").filter(has_text="No workouts on Saturday"))
    s.wait(4200)
    s.click(did.get_by_role("button", name="Show all"), "all")
    s.wait(700)
    rows = {n: did.locator("li").filter(has_text=t) for n, t in
            (("first", "Saturday 5 December"), ("second", "Saturday 12 December"), ("after", "Sunday 27 December"))}
    for name, row in rows.items():
        s.mark("row", name=name, n=row.count(), text=row.first.inner_text() if row.count() else "")
        s.need(row.count() == 1, f"listede var: {name}")
    s.scroll(rows["after"], 60, 1700)
    s.wait(400)
    for name, row in rows.items():
        s.box(name, row)
    s.wait(9000)


def pain(s):
    """Güvenlik: acil belirtide bütün ajanlar durur."""
    home(s)
    s.wait(3000)
    s.start()
    s.wait(700)
    r = s.chat("I have chest pain", hold=4600)
    s.need("112" in r, "112 yazıyor")


def settings(s):
    """Kontrol kullanıcıda: koçun kendi başına değiştirmesi kapatılabilir, veriler silinebilir."""
    s.page.goto(s.url + "/ayarlar")
    s.wait(1800)
    s.start()
    s.wait(900)
    toggle = s.page.get_by_text("The coach may change my plan on its own")
    s.box("toggle", toggle.locator("xpath=ancestor::*[2]"))
    s.go(toggle, 0.95, 1.6)
    s.wait(3600)
    s.click(s.page.get_by_role("tab", name="Account"), "account")
    s.wait(1600)
    delete = s.page.get_by_role("button", name=re.compile("Delete my data|Delete"))
    s.mark("buttons", items=s.page.locator("button:visible").all_inner_texts())
    s.box("delete", delete)
    s.go(delete)
    s.wait(3600)


SCENES = {"morning": morning, "calendar": calendar, "week": week, "walk": walk, "beans": beans, "data": data,
          "data2": data, "data3": data, "data4": data,
          "health": health, "health2": health, "snack": snack, "learning": learning, "pain": pain, "settings": settings}


def shoot(args, name):
    for attempt in range(1, TRIES + 1):
        with Scene(args, name, attempt) as s:
            ok, error = True, ""
            try:
                for path in ("/", "/takvim"):             # çeviriler hazır olsun, sayfalar kayıtta beklemesin
                    s.page.goto(s.url + path)
                    s.wait(1500)
                SCENES[name](s, attempt - 1) if name.startswith(("health", "beans")) else SCENES[name](s)
            except Exception as e:
                ok, error = False, f"{type(e).__name__}: {e}"[:400]
                try:
                    s.page.screenshot(path=str(args.out / f"{name}-hata-{attempt}.png"))
                except Exception:
                    pass
            s.stop()
            info = s.save(ok, error)
        print(f"{name} deneme {attempt}: {'TAMAM' if ok else 'OLMADI ' + error} | {info['seconds']} sn, "
              f"{info['fps']} kare/sn", flush=True)
        for e in info["events"]:
            if e["kind"] == "shown":
                print("   >", e["text"].replace("\n", " / ")[:300], flush=True)
        if ok:
            return True
        for suffix in (".mp4", ".json"):
            (args.out / (name + suffix)).rename(args.out / f"{name}-olmadi-{attempt}{suffix}")
        time.sleep(3)
    return False


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--app-python", required=True)
    p.add_argument("--code", type=Path, required=True)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--only", default="")
    p.add_argument("--port", type=int, default=8611)
    p.add_argument("--chromium", default="")
    p.add_argument("--ffmpeg", default="")
    a = p.parse_args()
    a.code, a.data, a.out = a.code.resolve(), a.data.resolve(), a.out.resolve()
    if not a.ffmpeg:
        import imageio_ffmpeg
        a.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    a.out.mkdir(parents=True, exist_ok=True)
    names = [n for n in a.only.split(",") if n] or list(SCENES)
    bad = [n for n in names if not shoot(a, n)]
    print("BİTTİ. Olmayan sahneler:", bad or "yok")
