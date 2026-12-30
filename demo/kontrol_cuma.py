"""Aynı isteği gerçek modelle, her seferinde temiz bir örnek veri kopyasında dener.
Kullanım (kod klasöründe): python kontrol_cuma.py ORNEK.json KAC_KEZ"""
import os, shutil, sys, tempfile, time
from datetime import timedelta
from pathlib import Path
sys.path.insert(0, os.getcwd())
os.environ["WELLCREW_TODAY"] = "2026-12-30"
tmp = Path(tempfile.mkdtemp(prefix="cuma-"))
os.environ["WELLCREW_DATA"] = str(tmp / "data"); os.environ["WELLCREW_AUTH"] = ""
from wellcrew import clock, config, db
from wellcrew.agents import head_coach
from wellcrew.llm import FakeLLM, get_llm
from wellcrew.services import sample
from wellcrew.toolbox import DirectToolbox
from wellcrew.web import i18n

home = tmp / "user"; home.mkdir()
sample.load(home, Path(sys.argv[1]), FakeLLM())
llm, tb = get_llm(), DirectToolbox()
assert not llm.is_fake
MESAJLAR = ["yarınki tempolu yürüyüşümü cuma gününe alır mısın ?", "Move tomorrow's walk to Friday"]
for text in MESAJLAR:
    good = 0
    for i in range(int(sys.argv[2])):
        copy = tmp / f"kopya{i}"; shutil.rmtree(copy, ignore_errors=True); shutil.copytree(home / "ornek", copy)
        with config.as_user(copy):
            before = {e["id"]: e for e in db.events_between("2026-12-30", "2027-01-20")}
            t0 = time.time()
            s = head_coach.chat(i18n.turkish(text, llm), tb, llm)
            moved = [(e["title"], e["start"]) for e in db.events_between("2026-12-30", "2027-01-20")
                     if e["id"] not in before or e["start"] != before[e["id"]]["start"]]
        ok = len(moved) == 1 and "Tempolu" in moved[0][0] and moved[0][1].startswith("2027-01-01")
        good += ok
        print("DOĞRU " if ok else "YANLIŞ", f"{time.time() - t0:.0f} sn", moved, "|", s["reply"].replace("\n", " / "))
        for t in s["trace"]:
            print("      ", t[:230])
    print(f"== {text}: {good}/{sys.argv[2]}\n")
shutil.rmtree(tmp, ignore_errors=True)
