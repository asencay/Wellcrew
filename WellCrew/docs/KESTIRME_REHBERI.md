# iPhone'dan otomatik veri aktarımı (Kestirmeler)

Bu kurulumla iPhone'daki Sağlık verisi her gün kendiliğinden WellCrew'a gelir. Bir kez kurulur.

## Nasıl çalışır?

1. iPhone'daki **WellCrew Sağlık** kestirmesi Sağlık uygulamasından son 3 günün ölçümlerini okur ve
   bir metin dosyasına yazar (örneğin `saglik-2026-10-30.txt`).
2. Dosya **iCloud Drive > Kestirmeler > WellCrew** klasörüne kaydedilir. Bilgisayardaki iCloud
   uygulaması bu klasörü bilgisayara indirir.
3. WellCrew açıkken bu klasöre her dakika bakar, yeni ya da değişen dosyayı okuyup günlük
   ölçümlere ekler. WellCrew kapalıyken gelen dosyalar kaybolmaz; açınca hepsini okur.

Aktarılan 9 ölçüm: uyku (evreleriyle), HRV, dinlenik nabız, adım, aktif kalori, egzersiz
dakikaları, yürüme + koşu mesafesi, VO2max ve kilo. Her birinin ekranda nerede göründüğü ve koçun
ne için kullandığı WellCrew'da **Ayarlar > Telefon** bölümünde yazar. Veri telefondan bilgisayara senin
iCloud hesabın üzerinden gelir; başka bir sunucuya gönderilmez.

## 1. Bilgisayar: iCloud uygulaması (bir kez)

1. Microsoft Store'dan **iCloud** uygulamasını (Apple Inc.) kur.
2. Apple kimliğinle giriş yap, **iCloud Drive** kutusunu işaretle ve **Uygula**'ya bas.
3. Dosya Gezgini'nin solunda **iCloud Drive** görünür (genelde `C:\Users\ahmet\iCloudDrive`).
4. Kestirme telefonda ilk kez çalıştıktan sonra burada Kestirmeler'in klasöründe **WellCrew** klasörü
   belirir. Windows'ta Kestirmeler'in klasörünün adı `iCloud~is~workflow~my~workflows`'dur, yani yol
   `C:\Users\ahmet\iCloudDrive\iCloud~is~workflow~my~workflows\WellCrew` olur. WellCrew bu klasörü
   kendisi bulur. Klasöre sağ tıklayıp **Her zaman bu cihazda tut**'u seç.

## 2. iPhone: kestirmeyi yazarak oluştur

1. **Kestirmeler** uygulamasında sağ üstteki **+**'ya bas.
2. Açılan yazı kutusuna aşağıdaki metni olduğu gibi yapıştır.
3. Oluşan eylemleri aşağıdaki kontrol listesiyle karşılaştır.
4. ▶ ile bir kez çalıştır. Sağlık verisine erişim sorarsa hepsine izin ver.
5. Kestirmenin adını **WellCrew Sağlık** yap.
6. **Dosyalar** uygulamasında **iCloud Drive > Kestirmeler > WellCrew** klasöründeki dosyayı aç.
   Satırlar şuna benzemeli: `adim;2026-10-30T00:00:00+03:00;2026-10-31T00:00:00+03:00;8432;count;`

```
Sağlık uygulamasından son 3 günün verilerini okuyup bir metin dosyasına yazan bir kestirme yap.
Her veri türü için ayrı bir Sağlık Örneklerini Bul eylemi kullan; başlangıç tarihi son 3 gün içinde olsun:
- Uyku Analizi (Sleep Analysis), kod: uyku
- Kalp Atış Hızı Değişkenliği (Heart Rate Variability), kod: hrv
- Dinlenik Kalp Atış Hızı (Resting Heart Rate), kod: nabiz
- Adımlar (Steps), günlere göre gruplanmış, kod: adim
- Aktif Enerji (Active Energy), günlere göre gruplanmış, kod: kalori
- Egzersiz Dakikaları (Exercise Minutes), günlere göre gruplanmış, kod: egzersiz
- Yürüme + Koşu Mesafesi (Walking + Running Distance), günlere göre gruplanmış, kod: mesafe
- VO2 Maks (Kardiyo Formu) (Cardio Fitness (VO2 Max)), kod: vo2
- Kilo (Weight (Body Mass)), kod: kilo
Bulunan her örnek için şu biçimde bir metin satırı oluştur:
kod;başlangıç tarihi;bitiş tarihi;değer;birim;kaynak
Tarihleri saatiyle birlikte ISO 8601 biçiminde yaz. Bütün satırları yeni satırlarla tek bir metinde birleştir. Bu metni iCloud Drive'da Kestirmeler klasörünün içindeki WellCrew klasörüne, adı saglik- ve bugünün tarihi (yyyy-MM-dd) olan bir .txt dosyası olarak kaydet. Nereye kaydedileceğini sorma, aynı adlı dosya varsa üzerine yaz. Sonunda sonuç gösterme.
```

**Kontrol listesi.** Oluşan kestirmede şunlar olmalı:
- 9 tane **Sağlık Örneklerini Bul** eylemi. Her birinde tek tür ve "son 3 gün" filtresi olmalı;
  Adımlar, Aktif Enerji, Egzersiz Dakikaları ve Yürüme + Koşu Mesafesi'nde gruplama **Gün** olmalı.
- Her birinin sonuçlarını tek tek dolaşan bir **tekrar** eylemi. İçinde
  `kod;başlangıç;bitiş;değer;birim;kaynak` satırını yapan bir **Metin** olmalı.
- Bütün satırları alt alta birleştiren bir **Metni Birleştir** eylemi.
- **Dosyayı Kaydet** eylemi: klasör WellCrew, dosya adı `saglik-` ile bugünün tarihi.
  **Nereye kaydedileceğini sor** kapalı, **Üzerine yaz** açık olmalı.

Bir şey yanlışsa ne değişeceğini yazarak düzelttirebilir ya da eylemi elle değiştirebilirsin.
Yazarak oluşturma beta bir özelliktir ve Apple Intelligence ister. Olmazsa aşağıdaki elle kurulumu
kullan.

## 3. Otomasyon: her gün kendiliğinden çalışsın

1. Kestirmeler > **Otomasyon** sekmesi > **+**.
2. **Günün Saati** seç: 09:00, **Her Gün**. **Hemen Çalıştır**'ı seç, bildirimi kapat ve
   **WellCrew Sağlık** kestirmesini seç.
3. Aynısını 21:00 için bir kez daha yap.

Sabah çalışması gecenin uykusunu ve HRV'yi getirir, akşam çalışması günün adımlarını tamamlar.

**Telefon kilitliyken:** iPhone kilitliyken Sağlık verisi kilitli olur ve kestirme okuyamayabilir.
Dosyanın saati değişmiyorsa bir de **Uygulama** tetikleyicisi kur. Örneğin **WhatsApp >
Açıldığında > Hemen Çalıştır > WellCrew Sağlık**. Böylece telefonu açıp WhatsApp'a girdiğinde
veri gider.

## 4. WellCrew'da gör

1. baslat.bat ile WellCrew'u aç, üstteki menüden **Ayarlar** sayfasına git ve **Telefon** sekmesini aç.
2. **Telefon aktarımı** kartında klasörün yolu ve dosya sayısı yazmalı. **Şimdi kontrol et**'e bas.
3. Aşağıdaki **Telefondan gelen 9 veri** kartlarında her ölçümün yanında **✓ geliyor** ya da
   **henüz gelmedi** yazar. Gelmeyen ölçümün kartında ne yapman gerektiği yazar.
4. **Bugün** sayfası bu veriyle dolar. Bugün sayfasındaki sohbete "en son hangi verilerimi
   görebiliyorsun?" yazarsan koç da aynı listeyi söyler.

Telefon aktarımı kullanılıyorsa sabah kontrolü (07:00) bugünün uykusu ya da HRV'si gelene kadar
bekler, en geç 10:00'da çalışır.

Klasör bulunamazsa Dosya Gezgini'nde WellCrew klasörünü aç, adres çubuğundaki yolu kopyala ve
**Klasör yolu** kutusuna yapıştır.

## Elle kurulum (yazarak oluşturma işe yaramazsa)

Eylemleri Kestirmeler'in arama kutusuna "sağlık", "tekrarla", "değişken", "birleştir",
"tarih" ve "kaydet" yazarak bulabilirsin.

1. **Sağlık Örneklerini Bul** (Find Health Samples): Tür **Adımlar**, filtre
   **Başlangıç Tarihi son 3 gün içinde**, gruplama **Gün**.
2. **Her Biriyle Tekrarla** (Repeat with Each), girdisi Sağlık Örnekleri. İçine bir **Metin** koy:
   `adim;Başlangıç Tarihi;Bitiş Tarihi;Değer;Birim;Kaynak`. Buradaki altı alan yazı değil, tekrar
   öğesinin alanlarıdır: Tekrar Öğesi değişkenini koy, üstüne dokunup alanı seç.
3. Metinden hemen sonra (tekrarın içinde) **Değişkene Ekle** (Add to Variable): değişken adı **Satırlar**.
4. 1-3. adımları diğer 8 tür için de yap. Kodlar ve gruplama aşağıdaki tabloda.
5. **Metni Birleştir** (Combine Text): Satırlar, ayırıcı **Yeni Satırlar**.
6. **Tarihi Biçimlendir** (Format Date): Geçerli Tarih, **Özel** biçim `yyyy-MM-dd`.
7. **Dosyayı Kaydet** (Save File): Birleştirilmiş Metin. **Nereye kaydedileceğini sor** kapalı,
   alt yol `WellCrew/saglik-` + Biçimlendirilmiş Tarih + `.txt`, **Üzerine yaz** açık.

| Sağlık türü | Kod | Gruplama |
|---|---|---|
| Uyku Analizi | uyku | yok |
| Kalp Atış Hızı Değişkenliği | hrv | yok |
| Dinlenik Kalp Atış Hızı | nabiz | yok |
| Adımlar | adim | Gün |
| Aktif Enerji | kalori | Gün |
| Egzersiz Dakikaları | egzersiz | Gün |
| Yürüme + Koşu Mesafesi | mesafe | Gün |
| VO2 Maks (Kardiyo Formu) | vo2 | yok |
| Kilo | kilo | yok |

## Dosya biçimi

Her satır bir ölçümdür: `kod;başlangıç;bitiş;değer;birim;kaynak`. Kod yerine Sağlık'taki tür adı
(örneğin "Dinlenik Kalp Atış Hızı") da yazılabilir.
- Tarih ISO 8601 (`2026-10-30T07:12:00+03:00`) ya da telefonun gösterdiği biçimde
  (`30 Eki 2026 07:12`) olabilir. Sayılarda virgül de nokta da olabilir.
- Uyku satırının değeri uyku evresidir (Çekirdek, Derin, REM, Uyanık, Yatakta). Yatakta ve
  Uyanık uykuya sayılmaz. Uyku, uyanılan güne yazılır. Evreler Bugün sayfasındaki Uyku kartında
  ayrı ayrı görünür.
- Adım, kalori, egzersiz ve mesafe günlük toplamdır. HRV, nabız ve VO2max günlük ortalamadır.
  Kilo o günün en son tartısıdır.
- Birimler çevrilir: kJ kaloriye, metre ve mil kilometreye, pound kilograma.
- Aynı ölçüm hem iPhone'dan hem saatten gelirse büyük olan alınır.
- Bir günün değeri, o günün sadece bir kısmını içeren daha yeni bir dosya yüzünden küçülmez.
- "Son 3 gün" penceresi en eski günü yarıdan kesebilir. Bu yüzden dosyanın tarihinden 2 günden
  daha eski olan gün atlanır; o gün önceki günlerin dosyalarında tam olarak gelmiştir.

## Neler gelmez?

- **Antrenman kayıtları ve eski veriler.** Geçmişin tamamı için **Ayarlar > Telefon > Geçmiş veri**
  bölümünden export.zip'i bir kez yükle.
- **Koçun kullanmadığı türler** (kan oksijeni, gürültü vb.). Dosyada olsalar da atlanır; WellCrew
  bunları "tanınmayan türler" olarak gösterir.

## Sorun giderme

- **Klasör bulunamadı:** iCloud uygulaması kurulu ve iCloud Drive açık mı? Kestirme en az bir kez
  çalıştı mı? Değilse yolu elle yaz.
- **Dosya güncellenmiyor:** Telefon kilitliyken kestirme veriyi okuyamamış olabilir; Uygulama
  tetikleyicisini ekle. iCloud'un bilgisayara eşitlemesi birkaç dakika sürebilir.
- **"satır okunamadı" ya da "tanınmayan türler" uyarısı:** Dosyanın ilk satırlarına bak. Biçim
  yukarıdakinden farklıysa kestirmeyi düzelt ya da okuyan kodu
  (`wellcrew/integrations/shortcuts_sync.py`) güncelle.
- **Uyku gelmiyor:** Dosyada `uyku` satırı var mı, değerinde uyku evresi yazıyor mu? Saatte uyku
  takibi açık olmalı.
