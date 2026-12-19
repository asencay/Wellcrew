"""WellCrew arayüzü (Streamlit). Çalıştırma: streamlit run app.py  (ya da baslat.bat)

Dört sayfa var (üstteki menü):
- Bugün: koçun kartı (hazırlık skoru ve koçun bugünkü kararı: onayla ya da geri al), dört ölçüm, gelişim
  grafiği; sağda koçla sohbet.
- Takvim: haftanın saatli takvimi, seçilen günün antrenmanı ve menüsü, alışveriş listesi, haftayı planla.
- Kayıtlar: sohbette yazılan antrenman ve öğünler, telefondan gelen ölçümler.
- Ayarlar: profil, telefon bağlantısı, ajanlar (son işte hangi ajanın ne yaptığı), öğrenme ve sistem.

Sayfaların kodu wellcrew/ui klasöründedir.
"""
from pathlib import Path

import streamlit as st

from wellcrew import db
from wellcrew.ui import pages, style

ICON = Path(__file__).parent / "wellcrew" / "web" / "static" / "img" / "icon-192.png"   # yeni sitedeki logo
st.set_page_config(page_title="WellCrew", page_icon=str(ICON), layout="wide")
db.init_db()
style.inject()

page = pages.navigation()
page.run()
