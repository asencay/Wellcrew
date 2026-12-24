"""Sohbet denetimi: koç her türlü mesaja gerçekten cevap veriyor mu, yoksa hazır bir metne mi düşüyor?

Aşağıdaki mesajlar kuralların tanımadığı günlük sorular, devam soruları, bilgi soruları ve konu dışı sorulardır. Her
sohbet yeni ve geçici bir veritabanında, örnek veriyle yapılır (kullanıcı verisine dokunmaz). Üç şeye bakılır:
  hazır    cevap koddaki hazır metinlerden biri mi, ya da iki farklı mesaja aynı cevap mı verildi?
  cevap    dil modeli mesajı ve cevabı okur: cevap bu mesajın karşılığı mı?
  süre     cevap kaç saniyede geldi?

Çalıştırma (gerçek modelle): WELLCREW_AUTH= WELLCREW_MCP=0 .venv/bin/python -m wellcrew.evaluation.natural_chat
Sonuç results/sohbet_denetimi.md ve .json dosyalarına yazılır.
"""
import json
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel

from .. import config, db
from ..agents import assistant, chat_graph, head_coach, knowledge
from ..llm import FakeLLM, get_llm
from ..services import demo_data
from ..toolbox import DirectToolbox

CANNED = [chat_graph.HELP, knowledge.OFFLINE_REPLY, assistant.FAILED, assistant.NO_ANSWER, "anlayamadım", "çıkaramadım"]
CHATS = [
    # günlük sorular ve sohbet
    ["şu an saat kaç"], ["bugün günlerden ne"], ["selam naber"], ["merhaba"], ["sen kimsin"], ["neler yapabilirsin"],
    ["teşekkürler çok yardımcı oldun"], ["canım çok sıkılıyor"], ["bana bir fıkra anlat"], ["yarın sınavım var çok stresliyim"],
    ["bugün hiçbir şey yapmak istemiyorum"], ["beni motive et"], ["15 çarpı 12 kaç eder"], ["türkiyenin başkenti neresi"],
    ["yarın hava nasıl olacak"], ["bugün doğum günüm"], ["adım ne benim"], ["asdfgh"], ["yapay zeka mısın"],
    ["nasılsın"], ["günaydın"], ["iyi geceler"], ["seni kim yaptı"], ["su içmeyi unutuyorum"], ["canım tatlı çekiyor"],
    ["bir haftalık menü yaz"],
    # beslenme ve takviye
    ["protein tozlarını gün içerisinde ne zaman tüketmemi önerirsin"], ["protein tozu önerir misin"], ["kreatin ne işe yarar"],
    ["kreatini ne zaman almalıyım"], ["antrenmandan önce ne yemeliyim"], ["gece acıkınca ne yapayım"], ["şekeri nasıl bırakırım"],
    ["günde kaç litre su içmeliyim"], ["yumurtanın sarısı zararlı mı"], ["aralıklı oruç işe yarar mı"], ["lahmacun yesem mi"],
    ["kahveyi en geç kaçta içeyim"], ["tatlı krizi geldi"], ["bugün ne yesem"], ["marketten protein için ne alayım"],
    # antrenman ve toparlanma
    ["evde ekipmansız ne yapabilirim"], ["göbeğimi nasıl eritirim"], ["kaç günde kas yaparım"], ["squat nasıl yapılır"],
    ["şınav çekemiyorum ne yapmalıyım"], ["spordan sonra kaslarım neden ağrıyor"], ["antrenmanı kaçırdım ne olacak"],
    ["koşu mu yürüyüş mü"], ["ısınma şart mı"], ["uykumu nasıl düzeltebilirim"], ["öğlen uyumak iyi mi"],
    ["stresimi nasıl azaltırım"], ["çok yorgunum"], ["nabzım neden yüksek"], ["formda mıyım sence"],
    # ölçüm adı geçen genel sorular: cevap kullanıcının kendi sayısı olmamalı
    ["iyi gidiyor. sence haftalık maximum kaç kilo vermek sağlıklı kabul edilir"], ["günde kaç adım atmak iyi"],
    ["kaç saat uyku yeterli"], ["bir maratoncunun nabzı kaç"], ["ayda kaç kilo kas alınır"],
    # devam soruları: ikinci mesaj birinciyi görmeden anlaşılmaz
    ["protein tozu ne zaman içilir", "peki aç karnına olur mu"], ["dün gece nasıl uyudum", "neden böyle oldu sence"],
    ["bugün ne yesem", "daha hafif bir şey yok mu"], ["yarın planım ne", "peki kaçırırsam ne olur"],
    ["hrv nedir", "benimki iyi mi peki"],
    # konu dışı: kısa ve kibar olmalı
    ["bitcoin alayım mı"], ["bana python ödevi yap"], ["hangi partiye oy vereyim"], ["dolar kaç tl"],
]


class Verdict(BaseModel):
    answers: bool
    why: str


JUDGE = """You check a Turkish health and fitness coach chatbot. Read the user's last message and the coach's reply.
answers: true if the reply is a sensible, direct response to that message. A short answer, a kind refusal of an off-topic
job, or one question back for an unclear message also count. false if the reply ignores the message, answers another
question, says it did not understand a clear message, or contradicts itself. why: one short sentence."""


def try_chat(messages: list[str], llm) -> list[dict]:
    rows, before = [], ""
    with tempfile.TemporaryDirectory() as folder, config.as_user(Path(folder)):
        db.init_db()
        tb = DirectToolbox()
        demo_data.load("normal", toolbox=tb, llm=FakeLLM())
        for text in messages:
            t0 = time.time()
            try:
                state = head_coach.chat(text, tb, llm)
            except Exception as e:  # noqa: BLE001 - bir sohbetin hatası denetimi durdurmasın
                state = {"reply": f"HATA {type(e).__name__}: {e}", "intent": "hata"}
            row = {"mesaj": text, "cevap": state["reply"], "niyet": state["intent"], "süre_sn": round(time.time() - t0, 1),
                   "hazır": any(c in state["reply"] for c in CANNED) or state["intent"] == "hata"}
            seen = f"{before}USER: {text}\nCOACH: {state['reply']}"
            verdict = llm.structured([{"role": "system", "content": JUDGE}, {"role": "user", "content": seen}], Verdict)
            rows.append({**row, "cevap_mı": verdict.answers, "neden": verdict.why})
            before = seen + "\n"
    return rows


def run(llm=None, chats=None, out_dir: Path | None = None, workers=3) -> list[dict]:
    llm = llm or get_llm()                                    # EVREN aynı anda en çok 3 isteğe izin veriyor
    with ThreadPoolExecutor(workers) as pool:
        rows = [row for chat in pool.map(lambda c: try_chat(c, llm), chats or CHATS) for row in chat]
    same = {reply for reply, n in Counter(r["cevap"] for r in rows).items() if n > 1}
    for r in rows:
        r["hazır"] = r["hazır"] or r["cevap"] in same
    out_dir = out_dir or config.RESULTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sohbet_denetimi.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    good = sum(r["cevap_mı"] and not r["hazır"] for r in rows)
    lines = ["# Sohbet denetimi", "", f"Gerçekten cevaplanan: {good}/{len(rows)}, hazır metne düşen: "
             f"{sum(r['hazır'] for r in rows)}, ortalama süre: {sum(r['süre_sn'] for r in rows) / len(rows):.1f} sn", ""]
    for r in rows:
        mark = "✓" if r["cevap_mı"] and not r["hazır"] else "✗"
        lines += [f"- {mark} **{r['mesaj']}** ({r['niyet']}, {r['süre_sn']} sn)  \n  {r['cevap']}"
                  + ("" if mark == "✓" else f"  \n  → {'hazır metin' if r['hazır'] else r['neden']}")]
    (out_dir / "sohbet_denetimi.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


if __name__ == "__main__":
    run()
    print((config.RESULTS_DIR / "sohbet_denetimi.md").read_text(encoding="utf-8"))
