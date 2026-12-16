# iPhone'dan otomatik veri aktarımı: hesaplı web sürümü

Giriş açıkken (`WELLCREW_AUTH=google`) her kullanıcının telefonu, Sağlık verisini kendi kişiye özel adresine
gönderir. Bilgisayar, iCloud ya da klasör gerekmez. Tek kullanıcılı (Streamlit) sürümün dosya yolu için
[KESTIRME_REHBERI.md](KESTIRME_REHBERI.md) geçerli.

## Nasıl çalışır?

1. Herkes aynı **WellCrew** kestirmesini kullanır. Kestirmede kimsenin adresi yazmaz.
2. Kullanıcı WellCrew'da **Ayarlar > Hesap > Apple Sağlık**'taki **Bu iPhone'u bağla** düğmesine iPhone'unda
   dokunur. Düğme kestirmeyi kişiye özel adresle bir kez çalıştırır
   (`shortcuts://run-shortcut?name=WellCrew&input=text&text=<adres>`). Kestirme adresi
   **iCloud Drive > Kestirmeler > WellCrew > adres.txt** dosyasına yazar, Sağlık izinlerini sorar ve ilk veriyi
   gönderir.
3. Sonra her sabah ve akşam otomasyon kestirmeyi çalıştırır. Kestirme adresi dosyadan okur, son 3 günün
   ölçümlerini `kod;başlangıç;bitiş;değer;birim;kaynak` satırlarıyla adrese gönderir (`POST /api/saglik/<anahtar>`).
4. Sunucu kısa bir Türkçe cümleyle cevap verir: "WellCrew: 3 günün verisi alındı." Boş veri 422, yanlış adres 404,
   saatte 12'den fazla gönderim 429 alır. Gövde düz metin, dosya, form ya da `{"text": "..."}` olabilir.

Adres yenilenirse (Ayarlar > Hesap > Yenile) eski adres hemen çalışmaz olur; kullanıcı **Bu iPhone'u bağla**'ya
yeniden dokunur.

## Yönetici: kestirmeyi bir kez kur ve paylaş

Web kestirmesi 16 türü ister: koçun kullandığı 9 tür (uyku, HRV, dinlenik nabız, adım, aktif kalori, egzersiz,
mesafe, VO2max, kilo) ve ana ekranda gösterilen 7 ek tür (yürüme nabzı, solunum hızı, kardiyo toparlanma, vücut
yağı, kat, ayakta kalma, farkındalık). Telefonun kaydetmediği tür boş gelir, sorun olmaz; o tür kullanıcının ana
ekranında "Eksik veriler"in altında bekler.

**Yazarak oluşturma (en kolayı, Apple Intelligence ister).** Ayarlar > Hesap > Apple Sağlık > Kurulum >
**Metni kopyala** ile metni al (kod: `metrics.shortcut_description(web=True)`), Kestirmeler'de **+** ile yeni
kestirme aç ve yazı kutusuna yapıştır. Adı **WellCrew** olsun. Oluşan eylemleri aşağıdaki listeyle karşılaştır.

**Kontrol listesi.** Oluşan kestirmede şunlar olmalı:
- En başta **Eğer** (If): **Kestirme Girdisi** *herhangi bir değere sahipse*. İçinde **Dosyayı Kaydet** (Save
  File): Kestirme Girdisi, *Nereye kaydedileceğini sor* kapalı, alt yol `WellCrew/adres.txt`, *Üzerine yaz* açık.
- **Dosya Al** (Get File): klasör Kestirmeler, yol `WellCrew/adres.txt`, *Bulunamazsa hata ver* açık. Ardından
  **URL'leri Girdiden Al** (Get URLs from Input).
- Her tür için bir **Sağlık Örneklerini Bul** (16 tane; tablo aşağıda), her birinin sonuçlarını dolaşan bir
  **tekrar** ve içinde `kod;başlangıç;bitiş;değer;birim;kaynak` satırını yapan bir **Metin**.
- Bütün satırları alt alta birleştiren **Metni Birleştir**.
- **URL İçeriğini Al** (Get Contents of URL): URL olarak yukarıdaki URL'ler; *Yöntem* POST; *İstek Gövdesi*
  **Dosya**, dosya olarak birleştirilmiş metin.
- Sonda **Eğer** Kestirme Girdisi *herhangi bir değere sahipse*: **Sonucu Göster** (Show Result), URL İçeriği.
  Böylece yalnız bağlarken sonuç görünür; otomasyon sessiz çalışır.
- Kestirmenin ayarlarında girdi türü **Metin**, *girdi yoksa* **Devam Et**.

**Elle kurulum.** Çalışan **WellCrew Sağlık** kestirmesini çoğalt (basılı tut > **Çoğalt**), adını **WellCrew**
yap. Başına yukarıdaki **Eğer**, **Dosya Al** ve **URL'leri Girdiden Al** eylemlerini ekle; sondaki **Tarihi
Biçimlendir** ve **Dosyayı Kaydet** yerine **URL İçeriğini Al** ve **Sonucu Göster**'i koy. 7 ek tür için
[KESTIRME_REHBERI.md](KESTIRME_REHBERI.md)'deki "Elle kurulum"un 1-3. adımlarını (Bul, Tekrarla, Metin,
Değişkene Ekle) tekrarla:

| Sağlık türü | Kod | Gruplama |
|---|---|---|
| Yürüme Kalp Atış Hızı Ortalaması (Walking Heart Rate Average) | yurume_nabiz | yok |
| Solunum Hızı (Respiratory Rate) | solunum | yok |
| Kardiyo Toparlanma (Cardio Recovery) | kardiyo_toparlanma | yok |
| Vücut Yağ Yüzdesi (Body Fat Percentage) | yag | yok |
| Çıkılan Kat (Flights Climbed) | kat | Gün |
| Ayakta Kalma Süresi (Stand Time) | ayakta | Gün |
| Farkındalık Dakikaları (Mindful Minutes) | farkindalik | yok (süre başlangıç-bitişten hesaplanır) |

**Sına ve paylaş.**
1. WellCrew'da **Bu iPhone'u bağla**'ya dokun. Sorulan her izne **Her Zaman İzin Ver** de. "WellCrew: ... günün
   verisi alındı." görünmeli; Ayarlar > Hesap'ta durum **Bağlı** olmalı.
2. **Paylaş > iCloud Bağlantısını Kopyala**. Bağlantıyı Ayarlar > Hesap > Apple Sağlık'taki yönetici kutusuna
   yapıştırıp **Kaydet**. Herkes 1. adımda **Kestirmeyi ekle** düğmesini görür. Kestirmede senin adresin yok
   (adres yalnız senin telefonundaki adres.txt dosyasında), paylaşmak güvenli.

## Kullanıcı: üç adım (Ayarlar > Hesap > Apple Sağlık > Kurulum)

1. **Kestirmeyi ekle:** iPhone'da bağlantıya dokun, kestirmeyi ekle. Adı WellCrew kalsın.
2. **Bu iPhone'u bağla:** sayfayı iPhone'da açıp düğmeye dokun; her izne **Her Zaman İzin Ver**.
3. **Otomasyon:** Kestirmeler > Otomasyon > yeni **Günün Saati**: her gün 09:00, **Hemen Çalıştır**, kestirme
   WellCrew. Bir tane de 21:00 için.

**Telefon kilitliyken:** iPhone kilitliyken Sağlık verisi şifreli durur ve kestirme okuyamaz (Apple'ın kuralı).
O saatte telefon kilitliyse gönderim bir sonrakine kalır; her seferinde son 3 gün gittiği için veri kaybolmaz.
Sabah verisi sık gecikirse ikinci bir otomasyon eklenebilir: **Uygulama > (sabah ilk açılan uygulama) >
Açıldığında > Hemen Çalıştır > WellCrew**.
