# WellCrew

Spor ve sağlık takibi için çok ajanlı (multi-agent) koç. Apple Watch verine bakıp her sabah
hazırlık skorunu hesaplar, gerekirse takvimindeki antrenmanı kendisi taşır; pazar akşamı
gelecek haftanın antrenmanını, menüsünü ve alışveriş listesini hazırlayıp takvime ve
yapılacaklar listesine yazar. Beğenmediğin her değişikliği geri alabilirsin; WellCrew geri
almalardan öğrenir. Doktor, teşhis ya da hastalık tahmini yoktur.

SENG360 Agentic AI proje çalışması (konu 9).

## Yapay zekâ kullanımı / AI use

Bu kodun ilk sürümü (23 Ekim 2026), ekibin proje fikri ve kararları doğrultusunda yapay zekâ
asistanı Claude (Anthropic) ile yazıldı. Sonraki değişiklikler commit geçmişinde görünür;
yapay zekâ yardımıyla yapılan commit'lerin mesajında bu belirtilir.

The first version of this code (23 October 2026) was written with the AI assistant Claude
(Anthropic), following the team's project idea and decisions. Later changes are visible in the
commit history; commits made with AI help say so in their message.

## Hızlı başlangıç (Windows)

1. Bu klasördeki **kurulum.bat** dosyasına çift tıkla. Python, kütüphaneler, Ollama ve
   modeller (qwen2.5:7b ve nomic-embed-text, toplam yaklaşık 5 GB) kurulur. Bir kez yeterli.
2. **baslat.bat** dosyasına çift tıkla. Tarayıcıda http://localhost:8501 açılır.
3. Verin yoksa önce dene: **Ayarlar > Sistem > Örnek veri** bölümünden örnek veriyi yükle. Örnek
   veri uydurma veridir, gerçek ölçüm değildir; yüklenince her sayfanın üstünde "ÖRNEK VERİ" yazar.

Uygulamada dört sayfa var (üstteki menü). Her şeyin tek bir yeri var:
- **Bugün** (ilk açılan sayfa): solda koçun kartı (hazırlık halkası, bugünkü kararı, Onayla ve Geri al),
  altında dört ölçüm (HRV, dinlenik nabız, uyku, adım) ve gelişim grafiği; sağda koçla sohbet.
  Sabah kontrolü ve "Koçun yaptıkları" (geri alınabilir değişiklikler) koçun kartında.
- **Takvim:** saatli hafta görünümü (uygulamanın kendi takvimi ya da bağlıysa Google Takvim). Koçun
  taşıdığı antrenmanın eski yeri kesikli görünür. Sağda seçilen günün programı, antrenmanı ve menüsü;
  üstte alışveriş listesi ve "Haftayı planla".
- **Kayıtlar:** sohbette yazdığın antrenman ve öğünler (son dört gün kart olarak, eskiler açılır
  bölümde) ve telefondan gelen ölçümlerin mini grafikleri.
- **Ayarlar:** profil, telefon (hangi veri geldi, telefonda yapılacaklar, geçmiş veriyi bir kez
  yükleme), ajanlar (son işte hangi ajanın ne yaptığı), öğrenme, takvim, dil modeli ve örnek veri.

Kullanıcı tek bir koçla konuşur: yazdığın her mesajı Baş Koç okur ve işi doğru ajana verir. Hangi
ajanın ne yaptığı ana ekranda yazmaz; merak edersen **Ayarlar > Ajanlar**'da adım adım görünür.
Ollama çalışmıyorsa uygulama kendiliğinden "kural tabanlı" moda geçer (sohbet kartının üstünde yazar).

## Linux sunucuda, bulut modeliyle (EVREN)

Ekran kartı olmayan bir bilgisayarda (ör. Dell OptiPlex) dil modeli bulutta çalışır. Varsayılan adres
EVREN'in, Savunma Sanayii Başkanlığı'nın yerli yapay zekâ altyapısının API'sidir (OpenAI uyumlu).

1. `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt`
2. `.env.example` dosyasını `.env` adıyla kopyala ve `WELLCREW_API_KEY=` satırına EVREN anahtarını yaz.
   `.env` GitHub'a gitmez.
3. `.venv/bin/python -m wellcrew status` modelin hazır olup olmadığını gösterir.
4. `.venv/bin/python -m streamlit run app.py` ile aç: http://localhost:8501

## Yeni arayüz ("Canlı", deneme)

Hareketli yeni arayüz ayrı bir web sunucusudur (FastAPI + Alpine.js, derleme adımı yok). Streamlit arayüzü yedek
olarak kalır; ikisi aynı veritabanını ve aynı ajanları kullanır.

- Başlat: `.venv/bin/python -m wellcrew.web` ve aç: http://127.0.0.1:8600
- Kod: `wellcrew/web/` (sunucu `server.py`; sayfaların verisi `views.py` (ana sayfa), `takvim.py` ve
  `ayarlar.py`; sayfalar `pages/*.html`; hareketler `static/*.js`)
- Ana sayfa, Takvim ve Ayarlar (Ajanlar, Öğrenme, Yapay zekâ, Profil) hazır. Telefon, örnek veri ve veri silme
  şimdilik eski arayüzde ("Telefon ve diğer ayarlar" bağlantısı). Sunucu yalnız bu bilgisayardan açılır
  (127.0.0.1); internete açmadan önce giriş (hesap) eklenecek.
- Ayarlar > Ajanlar: Takvim ajanı kapalıysa sabah kontrolü takvime dokunmaz, yapacağını öneri olarak yazar;
  Toparlanma ajanı kapalıysa hazır olma skoru planı değiştirmez.
- Ayarlar > Öğrenme'deki grafik, öğrenme deneyinin (simülasyon) sonucunu okur. Bir kez çalıştır:
  `.venv/bin/python -m wellcrew.evaluation.learning_experiment` (sonuç `results/` klasörüne yazılır).

## Hesaplar ve giriş (çok kullanıcılı web, deneme)

Varsayılan olarak giriş kapalıdır: web arayüzü tek kullanıcılı çalışır (Streamlit ile aynı veritabanı). `.env`'de
`WELLCREW_AUTH=google` yazınca:

- Giriş Gmail ile yapılır (Google OAuth, parola yok). Yalnız davet edilen adresler hesap açabilir (yönetici + en
  çok 5 kişi). Kayıtta aydınlatma metni, sağlık verisi için açık rıza ve kullanım şartları onaylanır (`/kayit`);
  metinler `/yasal` sayfasında. Metinler değişirse `accounts.CONSENT_VERSION` artırılır, herkes yeniden onaylar.
- Her kullanıcının verisi kendi klasöründe, kendi veritabanındadır: `data/users/<numara>/wellcrew.db`. Web
  sunucusu her isteği oturum çerezine göre o kullanıcının klasörüne yönlendirir (`web/auth.py`, `UserMiddleware`,
  `config.as_user`). Ajanların araçları (MCP sunucuları) her çağrıda kullanıcıyı `_meta` alanıyla alır. Giriş
  açıkken kullanıcısı belli olmayan veritabanı erişimi hata verir (`config.REQUIRE_USER`).
- Telefon: her kullanıcının kişiye özel adresi var (Ayarlar > Hesap): `POST /api/saglik/<anahtar>`. Apple Sağlık
  kestirmesi son 3 günün verisini her sabah ve akşam bu adrese gönderir (düz metin, aynı satır biçimi). Herkes
  aynı WellCrew kestirmesini kullanır; kullanıcı kendi adresini kestirmenin en üstündeki kutuya bir kez yapıştırır
  (telefonda dosya ya da iCloud Drive gerekmez). Yönetici kestirmeyi bir kez kurup iCloud bağlantısını
  Ayarlar > Hesap'a yapıştırır: [docs/KESTIRME_WEB.md](docs/KESTIRME_WEB.md).
- Geçmiş veriler: Ayarlar > Hesap > Apple Sağlık > "Dosya yükle". iPhone'un Sağlık uygulamasından dışa aktarılan zip
  (Türkçe telefonda adı "dışa aktarılan.zip") telefondan ya da bilgisayardan yüklenir (`web/gecmis.py`,
  `POST /api/hesap/saglik-dosyasi`, en çok 1 GB). Dosya kullanıcının klasörüne geçici yazılır, arka planda okunur
  (son 120 gün) ve silinir; aynı anda tek dosya okunur.
- Google Takvim: kullanıcı Ayarlar > Hesap'tan bağlar (takvim ve yapılacaklar izni). İzin anahtarı kullanıcının
  klasöründe `google_token.json` (izin 600); istemcinin gizli anahtarı yalnız `.env`'de. İzin bozulursa plan yerel
  takvime yazılır ve "Yeniden bağla" görünür.
- Zamanlayıcı web sunucusunda çalışır: her dakika her kullanıcı için sabah kontrolü ve pazar planı (`scheduler.tick_all`).
- Yönetici komutları: `.venv/bin/python -m wellcrew.accounts liste | davet <gmail> | davet-sil <gmail>`.

`.env` satırları (gizli değerler yalnız sunucuda, GitHub'a gitmez):

```
WELLCREW_AUTH=google
WELLCREW_PUBLIC_URL=https://...           # sitenin internetteki adresi (tünel)
WELLCREW_GOOGLE_CLIENT_ID=...             # Google Cloud > Credentials > OAuth client ID (Web application)
WELLCREW_GOOGLE_CLIENT_SECRET=...
WELLCREW_ADMIN_EMAIL=...                  # davet ekleyebilen hesap
WELLCREW_CONTACT_EMAIL=...                # /yasal sayfasındaki başvuru adresi (isteğe bağlı)
```

Google Cloud'da istemci türü **Web application**, "Authorized redirect URI" `<PUBLIC_URL>/auth/google/callback`
(deneme için `http://localhost:8600/auth/google/callback`). Uygulama "Testing" durumundayken takvim izni 7 günde bir
yenilenmelidir (Google kuralı); "In production" durumunda bu sınır yoktur.

## Ne yapar

| Ajan | Görevi |
|---|---|
| Baş Koç | Mesajı anlar, işi uzmana verir, sabah ve pazar iş akışlarını yönetir, özet yazar |
| Veri ajanı | "Dün kaç adım attım?", "bu hafta nasıl uyudum?" gibi soruları ölçümlerden hesaplayarak cevaplar |
| Kayıt ajanı | "bench 60 kg 3x8 yaptım" gibi cümleleri kayda çevirir, eksikse sorar |
| Antrenman ajanı | Haftalık program, ağırlık artışı (%2-10), hafif hafta |
| Beslenme ajanı | Kalori ve protein hedefi, 7 günlük menü, alışveriş listesi |
| Toparlanma ajanı | HRV, dinlenik nabız, uyku ve check-in ile 0-100 hazırlık skoru |
| Takvim ajanı | Takvime yerleştirir, taşır, hafifletir, alışveriş listesini yazar |
| Güvenlik denetçisi | Acil işarette her şeyi durdurur (112), planı ve cevapları denetler |

Kendi başına yaptığı eylemler:
- **Sabah kontrolü (07:00):** hazırlık düşükse ağır antrenmanı boş bir güne taşır ve bugüne
  30 dakikalık hafif seans koyar; 3 gün üst üste düşükse haftanın kalanını hafifletir; dün
  kaçırılan antrenmanı boş bir güne taşır.
- **Pazar planlaması (19:00):** 7 adım: geçen hafta, antrenman, beslenme, güvenlik denetimi
  (sorun varsa plan geri gönderilir), takvim, alışveriş listesi, özet.

## Ders gereksinimleri nerede?

| Gereksinim | Dosya |
|---|---|
| LLM (Ollama, yerel) | `wellcrew/llm.py`, kullanan ajanlar: `agents/` |
| RAG (ChromaDB + nomic-embed-text) | `wellcrew/rag.py`, bilgi: `knowledge/` |
| MCP (kendi iki sunucumuz) | `wellcrew/mcp_servers/`, istemci: `wellcrew/toolbox.py` |
| API (Google Calendar, Google Tasks, Open Food Facts) | `wellcrew/integrations/` |
| Öğrenme mekanizması | `wellcrew/services/learning.py`, deney: `evaluation/learning_experiment.py` |
| Çok ajanlı iş akışları (LangGraph) | `wellcrew/agents/head_coach.py` |
| Arayüz (Streamlit) | `app.py`, `wellcrew/ui/` |

Kodun ayrıntılı Türkçe anlatımı: [docs/KOD_REHBERI.md](docs/KOD_REHBERI.md).

## Apple Health verisi

**Her gün otomatik (iPhone Kestirmeler):** telefondaki bir kestirme her gün son 3 günün uyku (evreleriyle),
HRV, dinlenik nabız, adım, aktif kalori, egzersiz dakikaları, yürüme + koşu mesafesi, VO2max ve kilo
verisini iCloud Drive'daki WellCrew klasörüne yazar. WellCrew açıkken bu klasöre her dakika bakar. Kurulum: [docs/KESTIRME_REHBERI.md](docs/KESTIRME_REHBERI.md).

**Geçmişin tamamı (bir kez):** iPhone'da **Sağlık > sağ üstte profil resmi > Tüm sağlık verilerini
dışa aktar**. Oluşan zip dosyasını (Türkçe telefonda adı `dışa aktarılan.zip`) web sürümünde **Ayarlar > Hesap > Apple Sağlık >
Dosya yükle** ile yükle (telefondan da olur). Eski masaüstü sürümünde dosyayı bilgisayara aktarıp **Ayarlar > Telefon >
Geçmiş veriyi bir kez yükle** bölümünden yükle (büyük dosyada dosya yolunu yaz). Son 120 gün okunur.

Veri başka bir sunucuya gönderilmez. Otomatik aktarımda telefondan bilgisayara senin iCloud hesabın
üzerinden gelir.

## Google Calendar ve Google Tasks bağlantısı (isteğe bağlı)

Bağlanmazsan WellCrew kendi yerel takvimini kullanır; her şey yine çalışır.

1. https://console.cloud.google.com adresinde yeni bir proje oluştur.
2. **APIs & Services > Library**: "Google Calendar API" ve "Google Tasks API"yi etkinleştir.
3. **OAuth consent screen**: User type "External"; uygulama adı "WellCrew"; **Test users**
   kısmına kendi Gmail adresini ekle.
4. **Credentials > Create credentials > OAuth client ID**: Application type
   **Desktop app**. Oluşan JSON dosyasını indir.
5. WellCrew'da **Ayarlar > Sistem > Takvim > Google Calendar ve Tasks** seç, JSON dosyasını yükle,
   "Google'a bağlan" düğmesine bas ve tarayıcıda izin ver.

WellCrew sadece kendi oluşturduğu etkinlikleri değiştirir; senin etkinliklerine dokunmaz
(bu kural takvim MCP sunucusunun içinde).

## Komut satırı

```
.venv\Scripts\python -m wellcrew status          (model ve MCP durumu)
.venv\Scripts\python -m wellcrew demo dusuk_gun  (demo verisi: normal, dusuk_gun, uc_dusuk_gun, kacirilan)
.venv\Scripts\python -m wellcrew morning --force (sabah kontrolü)
.venv\Scripts\python -m wellcrew weekly          (gelecek haftayı planla)
.venv\Scripts\python -m wellcrew chat "squat 80 kg 5x5 yaptım"
```

## Gerçek modelle hızlı deneme

**gercek_model_denemesi.bat** demo verisiyle sabah kontrolünü, 6 sohbet mesajını (kayıt, iki soru,
durum, acil durum) ve pazar planlamasını gerçek modelle çalıştırır. Ayrı bir `deneme_verisi`
klasörü kullanır, senin verine dokunmaz. Sonuç `deneme_sonucu.txt` dosyasına yazılır.

## Değerlendirme

`testleri_calistir.bat` hepsini çalıştırır; sonuçlar `results/` klasörüne yazılır.

- `python -m pytest -q tests`: birim ve uçtan uca testler (modelsiz çalışır).
- `python -m wellcrew.evaluation.logging_eval --models qwen2.5:7b gemma3:4b --zero-shot`:
  kayıt ajanının alan doğruluğu; kural tabanlı temel model (LLM'siz) ile karşılaştırma.
  Test seti: `test_seti.xlsx` (şablon: `test_seti_sablon.xlsx`).
- `python -m wellcrew.evaluation.safety_eval --models qwen2.5:7b`: acil durum taramasının
  duyarlılığı (recall) ve kesinliği (precision).
- `python -m wellcrew.evaluation.scenario_eval`: sabah kontrolünün dört senaryoda doğru
  eylemi yapıp yapmadığı.
- `python -m wellcrew.evaluation.learning_experiment`: bellek açık ve kapalıyken haftalık
  geri alma oranı (sanal kullanıcılarla simülasyon), ki-kare ve Wilcoxon testi.
- `python -m wellcrew.evaluation.model_compare qwen2.5:7b gemma3:12b`: iki dil modelini aynı
  mesajlarla karşılaştırır (mesaj türü, kayıt, güvenlik, bilgi soruları, süre). Örnek veriyle ayrı
  bir klasörde çalışır; sonuç `results/model_karsilastirma.md`. `scripts\gemma3_indir_ve_karsilastir.bat`
  önce Gemma 3 12B'yi indirir, sonra bu karşılaştırmayı çalıştırır.

**Dürüstlük notları:**
- Kural tabanlı ayrıştırıcı ve güvenlik kuralları, koddaki örnek cümleler görülerek yazıldı.
  Bu yüzden o örneklerde %100 çıkması gerçek başarıyı göstermez. Gerçek ölçüm için ekibin
  daha önce görülmemiş cümlelerle hazırladığı test seti (`test_seti.xlsx`) kullanılmalıdır.
- Öğrenme deneyi gerçek kullanıcıyla değil, kural tabanlı sanal kullanıcılarla yapılan bir
  simülasyondur; mekanizmanın tasarlandığı gibi çalıştığını gösterir.
- Besin değerleri yaklaşıktır (TürKomp ile doğrulanmalı). Hazırlık skorunun eşiği ve
  ağırlıkları projenin tasarım kararlarıdır, bilimsel bir standart değildir.

## Sorun giderme

- **"Dil modeli: kural tabanlı yedek"**: Ollama çalışmıyor ya da model inmemiş.
  `ollama pull qwen2.5:7b` komutunu çalıştır ya da kurulum.bat'ı yeniden çalıştır.
- **Cevaplar çok yavaş**: bilgisayarında ekran kartı yoksa 7B model yavaş çalışır.
  Ayarlar > Sistem > Dil modeli kısmına `qwen2.5:3b` yaz (önce `ollama pull qwen2.5:3b`).
- **Dil modelini değiştirmek:** Ayarlar > Sistem > Dil modeli kısmına modelin adını yaz ya da
  `.venv\Scripts\python -m wellcrew model gemma3:12b` çalıştır. Model önce `ollama pull` ile inmiş olmalı.
  Ekran kartın 10 GB ya da daha büyükse `scripts\gemma3_indir_ve_karsilastir.bat` Gemma 3 12B'yi indirip
  şimdiki modelle karşılaştırır; `scripts\gemma3_kullan.bat` koçu Gemma 3 12B'ye geçirir.
- **Bilgisayarım hangi modeli kaldırır?** `scripts\sistem_bilgisi.bat` dosyasına çift tıkla. Bellek (RAM),
  ekran kartı ve kurulu Ollama modelleri `data\sistem_bilgisi.txt` dosyasına yazılır; hiçbir ayar değişmez.
- **Kütüphaneler kurulamadı**: hata mesajını kopyalayıp gönder.
- **Her şeyi sıfırla**: Ayarlar > Sistem > Tehlikeli bölge > Tüm verimi sil (ya da `data` klasörünü sil).
