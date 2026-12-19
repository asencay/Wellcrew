/* Türkçe / English: sayfadaki sabit yazıları sözlükle çevirir (hoca İngilizce site istedi, 19 Aralık).
   Seçim tarayıcıda saklanır; koçun cevapları için sunucuya X-Lang başlığı gider. */
(function () {
  const EN = {
"Ana sayfa": "Home",
"Takvim": "Calendar",
"Ayarlar": "Settings",
"Örnek veri": "Sample data",
"Saatten son veri": "Last watch data",
"Sen:": "You:",
"Koç düşünüyor": "Coach is thinking",
"Apple Sağlık": "Apple Health",
"Verini ekle": "Add your data",
"Sabah kontrolü": "Morning check",
"Şimdi yap": "Run now",
"Geri al": "Undo",
"Neden?": "Why?",
"Koça sor": "Ask the coach",
"Koça bir şey sor…": "Ask the coach something…",
"Koça yorumlat": "Ask the coach about it",
"Eksik veriler": "Missing data",
"Bu veriler sende henüz yok. Gelmeye başlarsa yukarıda kendi kutusunda görünür.": "You don't have this data yet. When it starts arriving it shows up above in its own tile.",
"Veri yok": "No data",
"Örnek veri: sayılar gerçek değil.": "Sample data: the numbers are not real.",
"Antrenmanlarım": "My workouts",
"Bu hafta": "This week",
"Gelecek hafta": "Next week",
"Değişikliği göster": "Show the change",
"Koç": "Coach",
"Bugün": "Today",
"Dün": "Yesterday",
"Ekle": "Add",
"Ne var?": "What is it?",
"Saat": "Time",
"Süre": "Duration",
"1 saat": "1 hour",
"1,5 saat": "1.5 hours",
"2 saat": "2 hours",
"3 saat": "3 hours",
"30 dk": "30 min",
"45 dk": "45 min",
"Bu bir antrenman": "This is a workout",
"Takvime ekle": "Add to calendar",
"Vazgeç": "Cancel",
"Eklediğin etkinliğe koç dokunmaz; planı ona göre yapar.": "The coach never moves your own events; it plans around them.",
"Bu gün takviminde bir şey yok.": "Nothing on your calendar this day.",
"Menü": "Menu",
"Daha eski günleri göster": "Show older days",
"Antrenman ekle": "Add workout",
"Gün": "Day",
"Tür": "Type",
"Kuvvet": "Strength",
"Kardiyo": "Cardio",
"Hareket": "Exercise",
"Set": "Sets",
"Tekrar": "Reps",
"Kg (varsa)": "Kg (optional)",
"Süre (dk)": "Duration (min)",
"Mesafe km (varsa)": "Distance km (optional)",
"Kaydet": "Save",
"Koç bütün kayıtlarını okur. \"Bench gelişimim nasıl?\" diye sorabilirsin.": "The coach reads all your records. You can ask \"How is my bench going?\"",
"Gelişim": "Progress",
"Örnek veri: takvim ve menü gerçek değil.": "Sample data: the calendar and menu are not real.",
"Ajanlar": "Agents",
"Öğrenme": "Learning",
"Yapay zekâ": "AI",
"Profil": "Profile",
"Hesap": "Account",
"ajan açık": "agents on",
"Hep açık": "Always on",
"Bugünün kaydı": "Today's log",
"Hafıza": "Memory",
"Hafıza açık": "Memory on",
"Hafıza kapalı": "Memory off",
"Hafıza kapalıyken öğrendiği kuralları kullanmaz.": "With memory off the coach ignores the rules it learned.",
"Geri alınan öneriler": "Undone suggestions",
"Öğrendikleri": "What it learned",
"Henüz kural yok. Koçun bir kararını geri aldıkça, nedenine göre kural öğrenir.": "No rules yet. When you undo a coach decision, it learns a rule from your reason.",
"Cinsiyet": "Sex",
"Hedef": "Goal",
"Koçla yeniden belirle": "Set it again with the coach",
"hafta": "weeks",
"Antrenman": "Training",
"Ekipman": "Equipment",
"Gün içinde ne kadar hareketlisin?": "How active are you during the day?",
"Kaydedildi": "Saved",
"Çıkış yap": "Sign out",
"Google Takvim": "Google Calendar",
"Bağlantıyı kes": "Disconnect",
"Kurulum": "Setup",
"Adresini kopyala": "Copy your address",
"Kopyala": "Copy",
"Kopyalandı": "Copied",
"Yenile": "Renew",
"Kestirmeyi ekle": "Add the shortcut",
"Metni kopyala": "Copy the text",
"Son 3 ayını gönder": "Send your last 3 months",
"Son 3 ayı gönder": "Send last 3 months",
"Sabah ve akşam kendisi göndersin": "Let it send every morning and evening",
"Geçmiş veriler": "Older data",
"Dosya yükle": "Upload file",
"Davetliler": "Invited people",
"Katıldı": "Joined",
"Henüz davet yok.": "No invites yet.",
"Davet et": "Invite",
"Sunum görünümü": "Presentation view",
"Verilerim": "My data",
"Verilerin yalnız bu sunucuda, sana ayrılmış bir veritabanında durur.": "Your data stays only on this server, in a database of your own.",
"Yasal metinler": "Legal texts",
"Verilerimi sil": "Delete my data",
"Kalıcı olarak sil": "Delete permanently",
"Saatinin verisine bakan antrenman, uyku ve beslenme koçun.": "Your training, sleep and nutrition coach that reads your watch data.",
"Google ile giriş yap": "Sign in with Google",
"Google'a gidiliyor": "Going to Google",
"Deneme sürümü: yalnız davet edilen Gmail adresleri girebilir.": "Trial version: only invited Gmail addresses can sign in.",
"Aydınlatma metni": "Privacy notice",
"Kullanım şartları": "Terms of use",
"Çerezler": "Cookies",
"Bir ders projesidir.": "A course project.",
"Devam": "Continue",
"Önce cinsiyetini seç.": "Pick your sex first.",
"Hedefin": "Your goal",
"Boyuna ve kilona bakıyorum": "Looking at your height and weight",
"Ne istiyorsun?": "What do you want?",
"Öneri": "Suggested",
"Geri": "Back",
"Haftan": "Your week",
"Seni tanıyalım": "Let's get to know you",
"Koç antrenmanlarını takvimine bu günlere ve saate göre yerleştirir.": "The coach puts your workouts on these days at this time.",
"Hazırsın": "You're ready",
"Ana sayfaya geç": "Go to home",
"Hazır olma": "Readiness",
"Dinlen": "Rest",
"Hafif çalış": "Go light",
"Nasılsın?": "How are you?",
"Henüz gelmedi": "Not here yet",
"Gece saati tak": "Wear the watch at night",
"Saat uyurken ölçer": "Watch measures it in sleep",
"Saat gün boyu ölçer": "Watch measures it all day",
"Telefon ve saat sayar": "Phone and watch count it",
"Saat hesaplar": "Watch calculates it",
"Saat sayar": "Watch counts it",
"Bugün iyiyim": "I feel good today",
"Biraz yorgunum": "I'm a bit tired",
"Kaslarım ağrıyor": "My muscles are sore",
"Bugün ne yesem?": "What should I eat today?",
"Bugün nasılım?": "How am I today?",
"Dün kaç adım attım?": "How many steps yesterday?",
"Neden taşıdın?": "Why did you move it?",
"Neden değiştirdin?": "Why did you change it?",
"Neden ekledin?": "Why did you add it?",
"İyi hissediyorum": "I feel fine",
"Saat uymuyor": "Time doesn't suit me",
"Başka": "Other",
"Dün gece": "Last night",
"Önceki gece": "Night before",
"Su": "Water",
"Yemek": "Food",
"Hedef tamam": "Goal reached",
"Normalin birkaç günde çıkar": "Your normal shows after a few days",
"Uyku": "Sleep",
"Dinlenik nabız": "Resting heart rate",
"Adım": "Steps",
"Aktif kalori": "Active calories",
"Egzersiz": "Exercise",
"Mesafe": "Distance",
"Kilo": "Weight",
"Yürüme nabzı": "Walking heart rate",
"Solunum hızı": "Breathing rate",
"Kardiyo toparlanma": "Cardio recovery",
"Vücut yağı": "Body fat",
"Kat çıkma": "Flights climbed",
"Ayakta kalma": "Stand time",
"Farkındalık": "Mindfulness",
"Durdur": "Stop",
"Nasıl karar verdim?": "How did I decide?",
"Kapat": "Close",
"Gönder": "Send",
"Pzt": "Mon",
"Sal": "Tue",
"Çar": "Wed",
"Per": "Thu",
"Cum": "Fri",
"Cmt": "Sat",
"Paz": "Sun"
};
  const KEY = "wc-lang";
  const lang = () => localStorage.getItem(KEY) || "tr";
  const TR = {};
  for (const k in EN) TR[EN[k]] = k;
  function swap(s, dict) { const t = s.trim(); return t && dict[t] ? s.replace(t, dict[t]) : s; }
  function walk(root, dict) {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) { const v = swap(n.nodeValue, dict); if (v !== n.nodeValue) n.nodeValue = v; }
    (root.querySelectorAll ? root.querySelectorAll("[placeholder],[aria-label]") : []).forEach((el) => {
      ["placeholder", "aria-label"].forEach((a) => { const v = el.getAttribute(a); if (v) { const s = swap(v, dict); if (s !== v) el.setAttribute(a, s); } });
    });
  }
  const _fetch = window.fetch;
  window.fetch = (url, opt) => {
    opt = opt || {};
    if (lang() === "en") opt.headers = Object.assign({}, opt.headers, { "X-Lang": "en" });
    return _fetch(url, opt);
  };
  document.addEventListener("DOMContentLoaded", () => {
    document.documentElement.lang = lang();
    const b = document.createElement("button");
    b.className = "wc-lang"; b.type = "button";
    b.textContent = lang() === "en" ? "TR" : "EN";
    b.setAttribute("aria-label", lang() === "en" ? "Türkçe" : "English");
    b.addEventListener("click", () => { localStorage.setItem(KEY, lang() === "en" ? "tr" : "en"); location.reload(); });
    document.body.appendChild(b);
    if (lang() !== "en") return;
    const run = () => walk(document.body, EN);
    setTimeout(run, 0);
    new MutationObserver((ms) => {
      for (const m of ms) {
        if (m.type === "characterData") { const v = swap(m.target.nodeValue, EN); if (v !== m.target.nodeValue) m.target.nodeValue = v; }
        else m.addedNodes.forEach((x) => x.nodeType === 3 ? (x.nodeValue = swap(x.nodeValue, EN)) : x.nodeType === 1 && walk(x, EN));
      }
    }).observe(document.body, { subtree: true, childList: true, characterData: true });
  });
})();
