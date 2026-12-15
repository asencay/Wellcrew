"""Sağlık, takviye ve ilaç sorularını gerçek modelle dener (29 Kasım).
Ayrı bir klasör (deneme_verisi_sohbet) ve demo verisi kullanır; senin verine dokunmaz."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wellcrew import db  # noqa: E402
from wellcrew.agents import head_coach  # noqa: E402
from wellcrew.services import demo_data  # noqa: E402

SORULAR = [
    "Preworkout ile parol beraber alsam sorun olur mu?",
    "Kefir içmem sağlığıma nasıl yararlı olur?",
    "Protein tozu gelişimimi etkiler mi?",
    "Kreatin kullanmalı mıyım?",
    "Bugün ibuprofen ile parolü beraber kullansam nasıl olur?",
    "Akşam kahve içmek uykumu bozar mı?",
    "Bitcoin alayım mı?",
]

db.init_db()
db.set_setting("model", "gemma3:12b")
print("Demo günü:", demo_data.load("normal"))
db.set_setting("model", "gemma3:12b")
print("Model:", db.get_setting("model"))
from wellcrew.llm import get_llm  # noqa: E402
print("Durum:", get_llm().status())
try:
    print("Kisa deneme:", get_llm().chat([{"role": "user", "content": "Tek kelimeyle merhaba de."}], num_predict=10))
except Exception as e:
    print("Model hatasi:", e)
for q in SORULAR:
    s = head_coach.chat(q)
    print("\n=== SORU:", q)
    print("Yol:", " | ".join(s.get("trace", [])[:4]))
    print("CEVAP:", s["reply"])
