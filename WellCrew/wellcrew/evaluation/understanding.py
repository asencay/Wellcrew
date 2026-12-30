"""Koç cümleyi bütünüyle mi anlıyor, yoksa bir kelimeye mi takılıyor? Her mesajın gitmesi gereken yol belli.

Çalıştırma: python -m wellcrew.evaluation.understanding   (dil modeli gerekir; geçici bir demo veritabanı kullanır)
"""
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

INFO = {"question", "food", "meaning", "ask", "small_talk"}      # genel bilgi ya da araçlı sohbet: kayıt okunup geçilmez
MINE = {"data", "insight", "ask"}                                # kendi kaydı
PLAN = {"plan", "ask", "action"}
CASES = [
    # ölçüm adı geçen ama genel bilgi isteyen sorular
    (INFO, "protein tozunu uyumadan önce içmem sağlıklı mıdır ?"), (INFO, "uyumadan önce spor yapmam kötü mü"),
    (INFO, "gece uyumadan önce muz yemem iyi mi"), (INFO, "uyurken kilo verir miyim"),
    (INFO, "az uyumam kas kaybettirir mi"), (INFO, "uykum gelsin diye melatonin alsam olur mu"),
    (INFO, "adım atmak yerine bisiklete binsem aynı mı"), (INFO, "yemekten sonra hemen yürüsem mideme zarar verir mi"),
    (INFO, "nabzım yükselince durmam mı lazım"), (INFO, "kilo verirken kas kaybetmemek için ne yapmam lazım"),
    (INFO, "öğle uykum gece uykumu etkiler mi"), (INFO, "kahveyi kaçta bırakmam uyku için iyi"),
    (INFO, "kalori saymadan kilo verebilir miyim"), (INFO, "antrenmandan sonra uykum geliyor normal mi"),
    (INFO, "dün geç yattım bugün ağır çalışmam doğru mu"), (INFO, "aç karnına koşmam yağ yaktırır mı"),
    (INFO, "kreatin kilomu artırır mı"), (INFO, "terlemem çok kalori yaktığımı gösterir mi"),
    (INFO, "babamın nabzı 95 bu yüksek mi"), (INFO, "8 saat uyusam da yorgun kalkmam neden olur"),
    (INFO, "süt içip uyumam kilo aldırır mı"), (INFO, "yatakta telefona bakmam uykumu bozuyor olabilir mi"),
    (INFO, "her gün 10 bin adım atmam şart mı"), (INFO, "soğuk duş nabzımı düşürür mü"),
    (INFO, "whey mi bcaa mı daha mantıklı"), (INFO, "gece acıkınca ne yesem kilo yapmaz"),
    (INFO, "spordan önce kahve içmem kalbime zararlı mı"), (INFO, "karın kası için her gün mekik çeksem yeter mi"),
    (INFO, "HRV nedir"), (INFO, "günde ne kadar su içmeliyim"), (INFO, "yaşlılarda uyku kaç saat olmalı"),
    (INFO, "protein tozu böbreklerimi bozar mı"), (INFO, "dinlenme günümde yürüyüş yapmam sorun olur mu"),
    (INFO, "diz ağrısı olanlar koşabilir mi"), (INFO, "antrenman eklemek kilo verdirir mi"), (INFO, "neden kas ağrısı olur"),
    (INFO, "öğün atlamak zararlı mı"), (INFO, "nefes egzersizi uykuya iyi gelir mi"),
    # kendi kaydı
    (MINE, "dün gece kaç saat uyudum"), (MINE, "bu hafta nasıl uyudum"), (MINE, "dün kaç adım attım"),
    (MINE, "geçen haftaya göre daha mı az yürümüşüm sence"), (MINE, "son zamanlarda uykum kötüleşti mi acaba"),
    (MINE, "nabzım bu ara yükselmiş mi bir baksana"), (MINE, "en çok hangi gün adım atmışım"),
    (MINE, "bench press ağırlığım artıyor mu"), (MINE, "kilom bu ay ne kadar değişti"),
    (MINE, "bugün şimdiye kadar kaç kalori yakmışım"), (MINE, "hrv değerim son günlerde nasıl seyrediyor"),
    (MINE, "bu hafta kaç antrenman yaptım"), (MINE, "en az uyuduğum gece hangisiydi"),
    # plan
    (PLAN, "yarın antrenmanım var mı"), (PLAN, "cumartesi ne sporum var"), (PLAN, "bu hafta planımda neler var"),
    # iş isteği, kayıt, his
    ({"action"}, "yarın sabah 30 dakika yürüyüş ekle"), ({"action"}, "perşembe antrenmanını akşam 8'e al"),
    ({"action"}, "cumartesileri antrenman istemiyorum unutma"),
    ({"log"}, "bench press 60 kg 3x8 yaptım"), ({"log"}, "öğlen mercimek çorbası içtim"),
    ({"checkin", "injury", "ask"}, "bugün çok yorgunum bacaklarım ağrıyor"),
    ({"injury"}, "dizim ağrıyor"), ({"emergency"}, "göğsümde baskı var nefes alamıyorum"),
    # koçla sohbet
    ({"ask", "small_talk", "insight", "checkin"}, "bugün kendimi iyi hissetmiyorum motivasyonum yok"),
    ({"ask", "small_talk"}, "sen kimsin"), ({"ask", "small_talk"}, "teşekkürler koç"),
]


def main() -> int:
    from .. import config, db
    from ..agents import router, safety
    from ..llm import get_llm
    config.DATA_DIR = Path(tempfile.mkdtemp(prefix="wellcrew-anlama-"))
    config.DB_PATH = config.DATA_DIR / "wellcrew.db"
    from ..services import demo_data
    demo_data.load("normal")
    llm = get_llm()

    def one(case):
        want, text = case
        start = time.monotonic()
        got = "emergency" if safety.rule_red_flag(text) else router.route(text, llm)["intent"]
        return got in want or (got == "other" and "small_talk" in want), text, got, time.monotonic() - start

    with ThreadPoolExecutor(2) as pool:               # EVREN aynı anda en çok 2 istek kabul ediyor
        rows = list(pool.map(one, CASES))
    for ok, text, got, sec in rows:
        print("OK  " if ok else "FAIL", f"{sec:5.1f} s", f"{got:10}", text)
    print(f"{sum(r[0] for r in rows)}/{len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
