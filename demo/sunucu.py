"""Demo videosu için ayrı kopya: örnek veri yüklü, giriş yapılmış tek bir deneme hesabı (Deniz Demo, uydurma).

Kod klasöründe çalıştırılır:
  python sunucu.py hazirla VERI_KLASORU ORNEK.json [HAZIR_CHROMA_KLASORU]   veriyi bir kez hazırlar
  python sunucu.py calistir VERI_KLASORU PORT                               o veriyle siteyi 127.0.0.1'de açar

Canlı siteye ve kimsenin verisine dokunmaz. Saat 30 Aralık 2026, 07:00'de durur (WELLCREW_TODAY).
Yapay zekanın adresi ve anahtarı yalnız ortam değişkenlerinden okunur; hiçbir dosyaya yazılmaz."""
import json, os, shutil, sys
from pathlib import Path

job, data = sys.argv[1], Path(sys.argv[2]).resolve()
port = sys.argv[3] if job == "calistir" else "0"
sys.path.insert(0, os.getcwd())
os.environ.update(WELLCREW_DATA=str(data), WELLCREW_AUTH="google", WELLCREW_TODAY="2026-12-30",
                  WELLCREW_GOOGLE_CLIENT_ID="demo", WELLCREW_GOOGLE_CLIENT_SECRET="demo",
                  WELLCREW_ADMIN_EMAIL="owner@example.com", WELLCREW_PUBLIC_URL=f"http://127.0.0.1:{port}")

if job == "hazirla":
    if data.exists():
        sys.exit(f"{data} zaten var; yeni bir klasör adı ver.")
    data.mkdir(parents=True)
    if len(sys.argv) > 4:
        shutil.copytree(sys.argv[4], data / "chroma")

from wellcrew import accounts

accounts.init()
if job == "hazirla":
    from wellcrew.llm import get_llm
    from wellcrew.services import sample
    from wellcrew.toolbox import get_toolbox
    from wellcrew.web import auth
    # Geçmiş günler hızlı olsun diye araçları doğrudan çağırır (sample.py). Bugünün sabah kontrolü ise sitedeki gibi
    # MCP sunucuları üzerinden çalışsın: videoda gösterilen iş bu.
    direct = sample.head_coach.morning
    sample.head_coach.morning = lambda day, tb, llm, force: direct(day, tb if llm.is_fake and os.getenv("WELLCREW_FAKE_LLM") != "1"
                                                                   or str(day) != "2026-12-30" else get_toolbox(), llm, force)
    accounts.invite("demo@example.com")
    user = accounts.create_user("demo@example.com", "demo", "Deniz Demo")
    accounts.give_consent(user["id"])
    sample.load(accounts.folder(user, own=True), Path(sys.argv[3]).resolve(), get_llm())
    folder = accounts.folder(accounts.get_user(user["id"]))
    ready = {"cookie": [auth.SESSION_COOKIE, accounts.new_session(user["id"])],
             "db": str((folder / "wellcrew.db").relative_to(data))}
    (data / "hazir.json").write_text(json.dumps(ready), encoding="utf-8")
    print("hazır", ready["db"])
else:
    import uvicorn
    from wellcrew.web import server
    uvicorn.run(server.app, host="127.0.0.1", port=int(port), log_level="warning")
