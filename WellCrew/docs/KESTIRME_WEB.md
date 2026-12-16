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

En kolayı, çalışan **WellCrew Sağlık** kestirmesinin bir kopyasını değiştirmek: 9 Sağlık eylemi ve satırları
birleştiren kısım aynı kalır, yalnız başı ve sonu değişir.

1. Kestirmeler'de **WellCrew Sağlık**'a basılı tut, **Çoğalt**. Kopyanın adını **WellCrew** yap (düğme kestirmeyi
   bu adla açar).
2. En başa şunları ekle:
   - **Eğer** (If): **Kestirme Girdisi** *herhangi bir değere sahipse*. İçine **Dosyayı Kaydet** (Save File):
     Kestirme Girdisi, *Nereye kaydedileceğini sor* kapalı, alt yol `WellCrew/adres.txt`, *Üzerine yaz* açık.
     *Değilse* kısmı boş kalsın.
   - **Dosya Al** (Get File): klasör Kestirmeler, yol `WellCrew/adres.txt`, *Bulunamazsa hata ver* açık.
   - **URL'leri Girdiden Al** (Get URLs from Input): girdisi bu dosya.
3. Sondaki **Tarihi Biçimlendir** ve **Dosyayı Kaydet** eylemlerini sil. Yerine:
   - **URL İçeriğini Al** (Get Contents of URL): URL olarak yukarıdaki URL'ler; *Yöntem* POST; *İstek Gövdesi*
     **Dosya**, dosya olarak Birleştirilmiş Metin.
   - **Eğer** Kestirme Girdisi *herhangi bir değere sahipse*: **Sonucu Göster** (Show Result), URL İçeriği.
     Böylece yalnız bağlarken sonuç görünür; otomasyon sessiz çalışır.
4. Kestirmenin ayarlarında girdi türü **Metin** olsun; *girdi yoksa* **Devam Et** seçili olsun.
5. WellCrew'da **Bu iPhone'u bağla**'ya dokun. Sorulan her izne **Her Zaman İzin Ver** de. "WellCrew: ... günün
   verisi alındı." görünmeli; Ayarlar > Hesap'ta durum **Bağlı** olmalı.
6. Kestirmeyi paylaş: **Paylaş > iCloud Bağlantısını Kopyala**. Bağlantıyı Ayarlar > Hesap > Apple Sağlık'taki
   yönetici kutusuna yapıştırıp **Kaydet**. Herkes 1. adımda **Kestirmeyi ekle** düğmesini görür. Kestirmede
   senin adresin yok (adres yalnız senin telefonundaki adres.txt dosyasında), paylaşmak güvenli.

Apple Intelligence olan iPhone'larda kestirme yazarak da oluşturulabilir: Ayarlar > Hesap'taki **Metni kopyala**
ile alınan metni Kestirmeler'deki yazı kutusuna yapıştır (metin `metrics.shortcut_description(web=True)`).
Oluşan eylemleri yukarıdaki listeyle karşılaştır.

## Kullanıcı: üç adım (Ayarlar > Hesap > Apple Sağlık > Kurulum)

1. **Kestirmeyi ekle:** iPhone'da bağlantıya dokun, kestirmeyi ekle. Adı WellCrew kalsın.
2. **Bu iPhone'u bağla:** sayfayı iPhone'da açıp düğmeye dokun; her izne **Her Zaman İzin Ver**.
3. **Otomasyon:** Kestirmeler > Otomasyon > yeni **Günün Saati**: her gün 09:00, **Hemen Çalıştır**, kestirme
   WellCrew. Bir tane de 21:00 için.

**Telefon kilitliyken:** iPhone kilitliyken Sağlık verisi şifreli durur ve kestirme okuyamaz (Apple'ın kuralı).
O saatte telefon kilitliyse gönderim bir sonrakine kalır; her seferinde son 3 gün gittiği için veri kaybolmaz.
Sabah verisi sık gecikirse ikinci bir otomasyon eklenebilir: **Uygulama > (sabah ilk açılan uygulama) >
Açıldığında > Hemen Çalıştır > WellCrew**.
