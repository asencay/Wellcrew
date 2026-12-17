# iPhone'dan otomatik veri aktarımı: hesaplı web sürümü

Giriş açıkken (`WELLCREW_AUTH=google`) her kullanıcının telefonu, Sağlık verisini kendi kişiye özel adresine
gönderir. Bilgisayar, iCloud Drive ya da klasör gerekmez; iCloud depolama satın almak da gerekmez. Tek kullanıcılı
(Streamlit) sürümün dosya yolu için [KESTIRME_REHBERI.md](KESTIRME_REHBERI.md) geçerli.

## Nasıl çalışır?

1. Herkes aynı **WellCrew** kestirmesini kullanır. Paylaşılan kestirmenin en üstündeki Metin kutusunda
   `ADRESİNİ BURAYA YAPIŞTIR` yazar; kimsenin adresi yoktur.
2. Kullanıcı kendi adresini (**Ayarlar > Hesap > Apple Sağlık > Kurulum**, 1. adım) kopyalar ve kestirmenin en
   üstündeki kutuya bir kez yapıştırır. Adres kestirmenin içinde durur; telefonda dosya tutulmaz.
3. **Son 3 ayı gönder** düğmesi (`shortcuts://run-shortcut?name=WellCrew&input=text&text=gecmis`) kestirmeyi bir
   kez çalıştırır: Sağlık izinlerini sorar, girdi `gecmis` olduğu için son 90 günü gönderir ve sunucunun cevabını
   gösterir. Geçmiş için bilgisayar ya da dosya gerekmez; tek dokunuş yeter. (Girdi `dene` ya da başka bir metin
   olursa son 3 gün gider ve cevap yine gösterilir.)
4. Sonra her sabah ve akşam otomasyon kestirmeyi girdisiz çalıştırır. Kestirme son 3 günün ölçümlerini
   `kod;başlangıç;bitiş;değer;birim;kaynak` satırlarıyla adrese gönderir (`POST /api/saglik/<anahtar>`) ve hiçbir
   şey göstermez.
5. Sunucu kısa bir Türkçe cümleyle cevap verir: "WellCrew: 3 günün verisi alındı." Boş veri 422, yanlış adres 404,
   saatte 12'den fazla gönderim 429 alır. Gövde düz metin, dosya, form ya da `{"text": "..."}` olabilir.

Adres yenilenirse (Ayarlar > Hesap > Yenile) eski adres hemen çalışmaz olur; kullanıcı yenisini kestirmenin en
üstündeki kutuya yeniden yapıştırır.

Son 90 gün kestirmeyle gelir (3. adım). Solunum hızı gece boyunca çok sık ölçüldüğü için 90 günde binlerce satır
olur ve kestirmeyi dakikalarca uzatır; o tür her zaman son 3 gündür. Daha eski veriler ve Apple Watch
antrenmanları için Sağlık uygulamasının dışa aktardığı zip bir kez yüklenebilir: Ayarlar > Hesap > Apple Sağlık >
**Geçmiş veriler > Dosya yükle** (isteğe bağlı). Sunucu en çok 8 MB gövde ve 6 milyon karakter kabul eder; son
90 gün genelde 1-2 MB tutar.

## Yönetici: kestirmeyi bir kez kur ve paylaş

Web kestirmesi 16 türü ister: koçun kullandığı 9 tür (uyku, HRV, dinlenik nabız, adım, aktif kalori, egzersiz,
mesafe, VO2max, kilo) ve ana ekranda gösterilen 7 ek tür (yürüme nabzı, solunum hızı, kardiyo toparlanma, vücut
yağı, kat, ayakta kalma, farkındalık). Telefonun kaydetmediği tür boş gelir, sorun olmaz; o tür kullanıcının ana
ekranında "Eksik veriler"in altında bekler. İlk sürümde yalnız 9 temel tür de yeter.

**Yazarak oluşturma (en kolayı, Apple Intelligence ister).** Ayarlar > Hesap > Apple Sağlık > Kurulum >
**Metni kopyala** ile metni al (kod: `metrics.shortcut_description(web=True)`), Kestirmeler'de **+** ile yeni
kestirme aç ve yazı kutusuna yapıştır. Adı **WellCrew** olsun. Oluşan eylemleri aşağıdaki listeyle karşılaştır.

**Kontrol listesi.** Oluşan kestirmede şunlar olmalı:
- En başta bir **Metin** (Text): içinde yalnız `ADRESİNİ BURAYA YAPIŞTIR`.
- **Eğer** (If): Metin *şunu içermiyorsa* `/api/saglik/` ise **Uyarı Göster** (Show Alert): "Önce adresini
  yapıştır: Kestirmeler'de WellCrew'u aç ve en üstteki kutuya WellCrew'daki Ayarlar > Hesap > Apple Sağlık
  adresini yapıştır." ve **Kestirmeyi Durdur** (Stop This Shortcut).
- **Gün sayısı** değişkeni: **Eğer** Kestirme Girdisi *şudur* `gecmis` ise **Değişken Ayarla** Gün sayısı = 90,
  **Değilse** Gün sayısı = 3.
- Her tür için bir **Sağlık Örneklerini Bul** (tablo aşağıda): *Başlangıç Tarihi son* **Gün sayısı** *gün içinde*
  (Solunum Hızı'nda hep son 3 gün); her birinin sonuçlarını dolaşan bir **tekrar** ve içinde
  `kod;başlangıç;bitiş;değer;birim;kaynak` satırını yapan bir **Metin**.
- Bütün satırları alt alta birleştiren **Metni Birleştir**.
- **URL İçeriğini Al** (Get Contents of URL): URL olarak en baştaki Metin; *Yöntem* POST; *İstek Gövdesi*
  **Dosya**, dosya olarak birleştirilmiş metin.
- Sonda **Eğer** Kestirme Girdisi *herhangi bir değere sahipse*: **Sonucu Göster** (Show Result), URL İçeriği.
  Böylece yalnız sitedeki "Son 3 ayı gönder" düğmesiyle çalışınca sonuç görünür; otomasyon sessiz çalışır.
- Kestirmenin ayarlarında girdi türü **Metin**, *girdi yoksa* **Devam Et**.

**Elle kurulum.** Çalışan **WellCrew Sağlık** kestirmesini çoğalt (basılı tut > **Çoğalt**), adını **WellCrew**
yap. Başına yukarıdaki **Metin** ve **Eğer** eylemlerini ekle; sondaki **Tarihi Biçimlendir** ve **Dosyayı
Kaydet** yerine **URL İçeriğini Al** ve **Sonucu Göster**'i koy. İstersen 7 ek tür için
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

**Paylaş, sonra kendi adresini yapıştır.**
1. En üstteki kutuda hâlâ `ADRESİNİ BURAYA YAPIŞTIR` yazarken **Paylaş > iCloud Bağlantısını Kopyala**.
   Bağlantıyı Ayarlar > Hesap > Apple Sağlık'taki yönetici kutusuna yapıştırıp **Kaydet**. Herkes 2. adımda
   **Kestirmeyi ekle** düğmesini görür. iCloud bağlantısı paylaşıldığı anın kopyasıdır; sonra yaptığın değişiklik
   ona geçmez.
2. Sonra kendi kopyanda kutuya kendi adresini yapıştır ve **Son 3 ayı gönder** ile dene. "WellCrew: ... günün
   verisi alındı." görünmeli (yaklaşık 89 gün); Ayarlar > Hesap'ta durum **Bağlı** olmalı.

## Kullanıcı: dört adım (Ayarlar > Hesap > Apple Sağlık > Kurulum)

1. **Adresini kopyala.**
2. **Kestirmeyi ekle, adresini yapıştır:** bağlantıya dokun, kestirmeyi ekle (adı WellCrew kalsın). Kestirmeler'de
   kestirmenin üstündeki **⋯** düğmesine dokun, en üstteki `ADRESİNİ BURAYA YAPIŞTIR` yazısını silip adresini
   yapıştır, **Bitti**.
3. **Son 3 ayını gönder:** sayfayı iPhone'da açıp **Son 3 ayı gönder**'e dokun; her izne **Her Zaman İzin Ver**.
   Bir iki dakika sürebilir; ekran açık kalsın.
4. **Otomasyon:** Kestirmeler > Otomasyon > yeni **Günün Saati**: her gün 09:00, **Hemen Çalıştır**, kestirme
   WellCrew. Bir tane de 21:00 için.

**Telefon kilitliyken:** iPhone kilitliyken Sağlık verisi şifreli durur ve kestirme okuyamaz (Apple'ın kuralı).
O saatte telefon kilitliyse gönderim bir sonrakine kalır; her seferinde son 3 gün gittiği için veri kaybolmaz.
Sabah verisi sık gecikirse ikinci bir otomasyon eklenebilir: **Uygulama > (sabah ilk açılan uygulama) >
Açıldığında > Hemen Çalıştır > WellCrew**.
