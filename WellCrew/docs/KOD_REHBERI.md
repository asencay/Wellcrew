# WellCrew kod rehberi

Bu rehber kodu sunumda ve sorularda anlatabilmen için yazıldı. Önce büyük resim, sonra her
dosya, en sonda hocanın sorabileceği sorular ve kısa cevapları var.

## 1. Büyük resim

```
Kullanıcı (Streamlit arayüzü: app.py ve wellcrew/ui/)
   |
   v
Baş Koç (agents/head_coach.py)  <- 3 LangGraph iş akışı: sohbet, sabah kontrolü, pazar planlaması
   |-- Veri ajanı         (agents/data_agent.py)
   |-- Kayıt ajanı        (agents/log_agent.py)
   |-- Antrenman ajanı    (agents/training.py)
   |-- Beslenme ajanı     (agents/nutrition.py)
   |-- Toparlanma ajanı   (agents/recovery.py)
   |-- Takvim ajanı       (agents/calendar_agent.py)
   |-- Güvenlik denetçisi (agents/safety.py)
   |
   |  araç çağrıları (MCP protokolü, toolbox.py)
   v
MCP sunucuları: sağlık verisi (mcp_servers/health_server.py), takvim (mcp_servers/calendar_server.py)
   |
   v
SQLite veritabanı (db.py)  +  Google Calendar / Tasks (integrations/google_api.py)

Dil modeli: Ollama'da qwen2.5:7b (llm.py)   Bilgi tabanı: ChromaDB + nomic-embed-text (rag.py)
```

**Temel tasarım kararı:** Dil modeli (LLM) dili anlar ve açıklama yazar; sağlık açısından
önemli kararlar (skor, kalori sınırı, taşıma) kurallarla verilir. Böylece kararlar
tekrarlanabilir, ölçülebilir ve açıklanabilir olur; model "uydurma" yaparsa güvenlik
kararlarını bozamaz.

LLM'in kullanıldığı yerler: cümleyi kayda çevirme (Kayıt), mesajın türünü anlama (Baş Koç),
"bacaklarım ağrıyor"u puana çevirme (Toparlanma), "Diğer" geri alma sebebini kurala çevirme
(Öğrenme), belirsiz belirtilerde acil durum kararı (Güvenlik), soru cevaplama (RAG), sabah
bildiriminde skorun nedenini ve haftalık özetin girişini yazma.

**Kendi verinle ilgili sorular (Veri ajanı):** "Dün kaç adım attım?", "bu hafta nasıl uyudum?",
"en son hangi verilerimi görebiliyorsun?" gibi soruları model değil Veri ajanı cevaplar
(`agents/data_agent.py`). Soru kurallarla tanınır (hangi ölçüm: adım, uyku, HRV...; hangi dönem:
dün, son 7 gün, geçen hafta, 28 ekim...), sayılar sağlık MCP sunucusundan okunur ve kodla
hesaplanır (toplam, ortalama, en iyi gün, hedefe yüzde kaç, 30 günlük normaline göre). "Peki
ya geçen hafta?" gibi kısa devam soruları bir önceki soruya bağlanır. Bunu ekledik, çünkü önceki
sürümde bu sorular "nasıl hissediyorum" bildirimi sanılıyor ve boş bir kayıt yapılıp "Not ettim"
deniyordu. Artık durum bildiriminden bir şey anlaşılamazsa hiçbir şey kaydedilmez.

**Uydurma kontrolü (grounding):** Modelin yazdığı metindeki her sayı, modele verilen bilgilerde de
geçmek zorunda (`head_coach.grounded`). Geçmiyorsa model metni atılır ve hesaplanan hazır metin
kullanılır. Skor, taşınan antrenmanlar ve kalori gibi kesin bilgiler zaten modelden değil,
hesaplamadan gelir; model sadece açıklama cümlesi ekler. Bunu ilk gerçek model denemesinde model
"6 saatten az uyumuşsun" gibi verilmeyen sayılar yazdığı için ekledik. Sabah bildiriminde ayrıca yön
kontrolü var (`head_coach.direction_slip`): model HRV ya da dinlenik nabzı ölçümlerin tersine anlatırsa
(HRV normalin altındayken "HRV'n yüksek" gibi) yine hazır metin kullanılır. Bunu Gemma 3 12B ile yaptığımız
model karşılaştırmasında böyle bir cümle görünce ekledik.

**Sohbetin sınırları:** "Çiğ köfte yesem mi?" gibi yiyecek sorularını model değil Beslenme ajanı
cevaplar (`nutrition.food_advice`): yiyeceğin kalorisini tablodan ya da Open Food Facts'ten bulur,
bugün kaydedilenle ve günlük hedefle karşılaştırır. "Protein için marketten ne önerirsin?" gibi
öneri sorularını da Beslenme ajanı cevaplar (`nutrition.protein_suggestions`): bugün kaydedilen
proteini hedefle karşılaştırır, hazır yenebilen ve protein oranı yüksek yiyecekleri porsiyon başına
protein ve kaloriyle listeler (fiyat bilgisi yoktur). Spor, beslenme ve toparlanma dışındaki
sorulara ("bitcoin alayım mı?") sabit bir "yardımcı olamıyorum" cevabı verilir. Bunları modelin bu
sorulara yanlış, uydurma ya da işe yaramayan genel cevaplar verdiğini gördükten sonra ekledik.

## 2. Üç iş akışı (LangGraph)

LangGraph, ajanların sırasını bir graf olarak yazmayı sağlar: düğümler (node) adımlar, oklar
(edge) sıradır; koşullu oklar karar noktalarıdır. Her düğüm ortak bir "durum" (state)
sözlüğünü okur ve günceller. `trace` alanı her ajanın ne yaptığını tutar; arayüzde
Ayarlar > Ajanlar bölümünde ("Son işte ajanlar ne yaptı?") görünür.

**Sohbet:** `tarama` (Güvenlik) -> acil ise `acil` (antrenmanları iptal, 112 mesajı) ve biter;
değilse `yonlendirme` (Baş Koç, Intent şeması) -> `veri` / `kayit` / `durum` / `soru` / `plan` /
`genel` -> `denetim` (Güvenlik cevabı kontrol eder). Yönlendirmede önce kurallar bakar (veri
sorusu mu, yiyecek sorusu mu); kurallar karar veremezse dil modeline sorulur. Desen: **yetki
devri (delegation)**.

**Sabah kontrolü:** `veri` (Toparlanma: skor ve üst üste düşük gün) -> `karar` (Baş Koç: hafif
hafta mı, taşıma mı, kaçırılan antrenman mı) -> `takvim` (Takvim ajanı MCP ile değiştirir) ->
`kontrol` (Güvenlik: aynı gün iki ağır antrenman var mı) -> `bildirim`. Desenler: **zincirleme
(chaining)** ve **koordinasyon (coordination)**.

**Pazar planlaması:** `gecmis` -> `antrenman` -> `beslenme` -> `denetim` -> (sorun varsa tekrar
`antrenman`, en fazla 3 kez) -> `takvim` -> `alisveris` -> `ozet`. Desen: **yansıtma
(reflection)**: Güvenlik denetçisi planı reddedip düzeltme isteyebilir. Örnek: "4 haftada 15 kg
ver" hedefi önce günde -30 kcal çıkarır; denetçi geri gönderir; ikinci planda açık günde
1100 kcal ile sınırlanır ve kalori 1200'ün altına inmez.

## 3. Dosyalar

| Dosya | Ne yapar |
|---|---|
| `app.py` | Streamlit arayüzünün giriş noktası: temayı yükler ve dört sayfanın menüsünü kurar (ilk açılan sayfa Bugün) |
| `wellcrew/ui/pages.py` | Dört sayfa. Bugün: koçun kartı (hazırlık halkası, bugünkü karar, Onayla, Geri al, sabah kontrolü, koçun yaptıkları), dört ölçüm kartı, gelişim grafiği; sağda sohbet. Takvim: saatli hafta görünümü (çakışan etkinlikler yan yana, taşınan antrenmanın eski yeri kesikli), seçilen günün programı, antrenmanı ve menüsü, alışveriş listesi, haftayı planla. Kayıtlar: son 14 günün şeridi, son dört günün antrenman ve öğün kartları, günlük kalori çubukları, ölçümlerin mini grafikleri. Ayarlar: profil, telefon (gelen 9 veri, telefonda yapılacaklar, geçmiş veri), ajanlar, öğrenme, sistem |
| `wellcrew/ui/chat.py` | Bugün sayfasının sağındaki sohbet ve Ayarlar > Ajanlar bölümü: son işte (sohbet, sabah kontrolü, haftalık plan) hangi ajanın ne yaptığını adım adım gösterir |
| `wellcrew/ui/widgets.py` | Halka, çubuk, mini grafik (sparkline), haftalık sütunlar, uyku evreleri: hepsi HTML/SVG olarak çizilir |
| `wellcrew/ui/dashboard.py` | Bugün sayfasının sayıları (en son değer, 7 günlük ortalamaya göre fark, haftanın günleri, koçun kararı); çizim yapmaz, test edilebilir |
| `wellcrew/ui/style.py` | Açık tema (renk düzeni Mürdüm; düzenler ve değerler `tokens.py`'de), kartlar ve animasyonlar (CSS). Her ölçümün kendi rengi var (HRV, nabız, uyku, adım...); renkler renk körlüğü ve okunurluk için kontrol edildi (`tests/test_renkler.py`); durum renkleri (yeşil, sarı, kırmızı) hep bir yazıyla birlikte |
| `wellcrew/ui/tokens.py` | Renk, boşluk, köşe, yazı ve gölge değerleri tek yerde; CSS ve grafikler buradan okur |
| `wellcrew/ui/icons.py` | Emoji yerine kullanılan çizgi ikonlar (Lucide, SVG) |
| `wellcrew/metrics.py` | Telefondan gelen 16 ölçümün tek listesi (ilk 9'u koçun kararlarında kullanılır, diğer 7'si ana ekranda gösterilir): Sağlık'taki adı, kodu, birimi, rengi, hedefi, ekranda nerede göründüğü, koçun ne için kullandığı. Kestirme metni de buradan üretilir |
| `wellcrew/agents/data_agent.py` | Veri ajanı: kendi verinle ilgili soruları tanır, dönemi bulur, sayıları MCP'den okuyup hesaplar |
| `wellcrew/config.py` | Dosya yolları, model adı, eşikler (READINESS_LOW=45, MIN_KCAL=1200 ...) |
| `wellcrew/clock.py` | "Bugün"; demo ve testlerde tarih değiştirilebilir |
| `wellcrew/db.py` | SQLite tabloları ve okuma/yazma fonksiyonları |
| `wellcrew/schemas.py` | Modelin dolduracağı formlar (Entry, Intent, CheckinParse, FeedbackRule, SafetyReview) |
| `wellcrew/llm.py` | Ollama bağlantısı; `structured()` modeli forma uyan JSON'a zorlar, bozuksa bir kez daha dener. `FakeLLM` modelsiz yedek |
| `wellcrew/rule_parser.py` | FakeLLM'in kuralları (regex). Değerlendirmede "LLM'siz temel model" |
| `wellcrew/catalog.py` | Hareketler, antrenman şablonları, besinler (100 g değerleri), yemekler |
| `wellcrew/rag.py` | Bilgi tabanı: parçalara bölme, embedding, ChromaDB, arama, kaynak gösterme |
| `wellcrew/toolbox.py` | MCP istemcisi: iki sunucuyu ayrı program olarak açar, araç çağırır |
| `wellcrew/mcp_servers/*.py` | Kendi MCP sunucularımız (FastMCP). Takvim sunucusu kullanıcının etkinliklerine dokunmayı reddeder |
| `wellcrew/services/health.py` | Kayıt ve haftalık özet hesapları |
| `wellcrew/services/calendar.py` | Yerel ve Google takvim, boş saat bulma |
| `wellcrew/services/learning.py` | Geri almalardan kural çıkarma, kısıtlar, haftalık geri alma oranı |
| `wellcrew/services/actions.py` | Geri alma: değişikliği tersine çevirir ve öğrenmeye haber verir |
| `wellcrew/services/plan_edits.py` | "Bu yemeği istemiyorum", "Bu hareketi yapamıyorum" |
| `wellcrew/services/demo_data.py` | Örnek veri ve 4 senaryo. Örnek veri modu kapalıyken örnek kayıtlar hiçbir yerde gösterilmez; "Örnek verileri temizle" önce veritabanının yedeğini alır |
| `wellcrew/integrations/` | Apple Health içe aktarma (export.zip), iPhone Kestirmeler dosyalarını okuma (`shortcuts_sync.py`), Google API, Open Food Facts |
| `wellcrew/scheduler.py` | 07:00 ve pazar 19:00'da iş akışlarını kendiliğinden başlatır; her dakika telefondan gelen dosyalara bakar, telefon verisi kullanılıyorsa sabah kontrolü bugünün uykusunu en geç 10:00'a kadar bekler |
| `wellcrew/evaluation/` | Kayıt doğruluğu, güvenlik, senaryolar, öğrenme deneyi, iki dil modelinin karşılaştırması (`model_compare.py`) |
| `tests/` | 101 test (pytest), modelsiz çalışır. Arayüz testleri her sayfayı açar, Bugün sayfasındaki sohbete soru sorar, sohbette yazılan antrenmanın Kayıtlar sayfasında göründüğüne ve takvimin koçun taşıdığı antrenmanı doğru çizdiğine bakar |
| `knowledge/` | RAG için 5 Türkçe özet, her birinin sonunda kaynaklar |

## 4. Önemli hesaplar

**Hazırlık skoru (agents/recovery.py):** Son 30 günün ortalaması ve standart sapmasıyla z-skoru
hesaplanır: z = (bugün - ortalama) / standart sapma.
- HRV puanı = 65 + 15 x z (HRV düşükse puan düşer)
- Dinlenik nabız puanı = 65 - 15 x z (nabız yüksekse puan düşer)
- Uyku puanı = 100 x (saat - 4) / 4 (4 saat 0, 8 saat 100)
- Check-in puanı = 85 - 15 x (ağrı - 1) - 10 x (stres - 1) + 7,5 x (ruh hâli - 3)
- Skor = ağırlıklı ortalama (HRV 0,35, nabız 0,20, uyku 0,25, check-in 0,20); eksik veri varsa
  ağırlıklar kalanlara bölünür. 0-100 arasına sıkıştırılır. Eşik 45 + öğrenilen ayar.

**Kalori (agents/nutrition.py):** Mifflin-St Jeor: erkek 10 x kilo + 6,25 x boy - 5 x yaş + 5.
Hareket katsayısı (1,375 / 1,55 / 1,725) ile çarpılır. Kilo verme -500 kcal (hedef verilirse
hedefe göre, en fazla 1100), kas +250. Protein 1,6 g/kg (kilo vermede 1,8).

**İlerleme (agents/training.py):** Son kayıtta hedef tekrara ulaşıldıysa ağırlık yaklaşık %5
artar (2,5 kg'ye yuvarlanır, en az 1,25 kg). Hafif haftada set 1 azalır, ağırlık %10 düşer.

**Öğrenme (services/learning.py):** Geri alma sebebi + bağlam (gün, saat dilimi, yemek,
hareket) kaydedilir. Aynı sebep aynı bağlamda 2 kez olunca kural olur ("Akşam saatlerine
antrenman koyma"). Yemek, hareket ve "kendimi iyi hissediyorum" hemen kural olur. "Diğer"
seçilip yazılan sebep dil modeliyle kurala çevrilir ("9'dan önce koyma" -> earliest_hour 9).

## 5. Hocanın sorabileceği sorular

**Ajanlar gerçekten kendi başına eylem yapıyor mu?** Evet. Sabah kontrolü ve pazar
planlaması zamanlayıcıyla kullanıcı bir şey demeden çalışır ve takvime yazar; acil durum
mesajında Güvenlik denetçisi günün antrenmanlarını iptal eder. Her eylem kayıtlıdır ve geri
alınabilir.

**MCP nedir, sizde ne işe yarıyor?** Model Context Protocol: ajanların araçlara standart bir
yolla erişmesini sağlayan protokol. Biz iki sunucu yazdık; ajanlar veritabanına ve takvime
doğrudan değil, bu sunucuların araçları (log_workout, free_slots, move_event ...) üzerinden
erişir. Güvenlik kuralı (sadece kendi etkinliklerini değiştirme) sunucunun içinde olduğu için
hiçbir ajan onu atlayamaz.

**RAG nasıl çalışıyor?** Bilgi dosyaları başlıklara göre parçalara bölünür, her parça
nomic-embed-text ile vektöre çevrilip ChromaDB'ye yazılır. Soru da vektöre çevrilir ve anlamca en
yakın 8 parça bulunur. Sonra bu 8 parça, sorudaki kelimelerle örtüşmeye göre yeniden sıralanır
(hibrit arama) ve en iyi 3'ü modele "sadece bunlara dayanarak cevap ver" talimatıyla verilir.
Yeniden sıralama gerekti, çünkü nomic-embed-text İngilizce ağırlıklı bir model ve Türkçe soruda
ilk denemede yanlış parçayı getirdi ("haftada ne kadar kardiyo" sorusuna uyku bölümü). Cevabın
altında kaynak dosya ve bölüm yazılır.

**Öğrenme nasıl ölçülüyor?** Haftalık geri alma oranı (geri alınan eylem / toplam eylem).
Simülasyonda sanal kullanıcılar bellek açık ve kapalı iki kez denenir; ki-kare ve Wilcoxon
testiyle karşılaştırılır. Bu bir simülasyondur, gerçek kullanıcı çalışması değildir.

**Neden kural tabanlı bir yedek var?** İki sebep: Ollama çalışmazsa uygulama durmasın, ve
değerlendirmede LLM'in katkısını görmek için LLM'siz bir temel model (baseline) gereksin.

**Acil durum kuralları Türkçe karakter olmadan da çalışıyor mu?** Evet. Mesaj ve kurallar
karşılaştırılmadan önce sadeleştirilir (ğ->g, ş->s, ı->i ...), böylece "gogsumde baski var" da
yakalanır (`rule_parser.fold`).

**Doktor ya da hastalık tahmini var mı?** Yok. Güvenlik denetçisi teşhis koymaz; acil
işarette antrenmanı durdurur ve 112'yi aramasını söyler. Cevaplarda teşhis ifadesi varsa
cevap güvenli bir metinle değiştirilir.

**Veri nereye gidiyor?** Hiçbir yere. Model, veritabanı ve vektör veritabanı bilgisayarda
çalışır. Google'a sadece takvim etkinliği ve alışveriş maddesi yazılır; Open Food Facts'e
sadece yiyecek adı sorulur. iPhone'dan otomatik aktarım kullanılırsa sağlık verisi telefondan
bilgisayara kullanıcının kendi iCloud hesabı üzerinden gelir.

**Sohbette "dün kaç adım attım" sorusunu kim cevaplıyor?** Veri ajanı. Dil modeli bu sayıları
hesaplamaz; soruyu kurallarla tanıyıp sağlık MCP sunucusundan okuduğumuz ölçümlerle cevap
veriyoruz. Böylece model bir sayı uyduramaz. Model açıkken de aynı cevap çıkar.

**Telefondaki veri bilgisayara nasıl geliyor?** iPhone'daki bir Kestirmeler otomasyonu her gün
son 3 günün ölçümlerini bir metin dosyasına yazar ve iCloud Drive'a kaydeder; iCloud uygulaması
dosyayı bilgisayara indirir, zamanlayıcı her dakika klasöre bakıp yeni dosyayı okur
(`integrations/shortcuts_sync.py`). Bilgisayarda bir sunucu açıp telefonun oraya göndermesi de
mümkündü, ama bu bilgisayarın açık ve aynı Wi-Fi'da olmasını ve dışarıya bir kapı (port) açmayı
gerektirirdi. Dosya yolunda WellCrew yine sadece bilgisayarın içinden erişilebilir kalır. Bir günün
değeri, o günün sadece bir kısmını içeren daha yeni bir dosya yüzünden küçülmez (adım, kalori ve uyku
için büyük olan, ortalamalar için daha çok örnekten hesaplanan değer kalır).
