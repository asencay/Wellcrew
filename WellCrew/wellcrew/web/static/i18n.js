/* Türkçe / English düğmesi ve sabit yazıların çevirisi. Dil "wc-lang" çerezinde durur: sunucu sayfanın verisini ve
   koçun cevaplarını (web/i18n.py), bu dosya HTML'de ve JS'te duran yazıları çevirir. Sözlük ortaktır: en.json. */
const EN = /(^|; )wc-lang=en/.test(document.cookie);
const wcNum = (n, digits = 2) => Number(n).toLocaleString(EN ? "en-GB" : "tr-TR", { maximumFractionDigits: digits });

(function () {
  const button = document.getElementById("wc-lang");
  button.textContent = EN ? "TR" : "EN";
  button.setAttribute("aria-label", EN ? "Türkçe" : "English");
  button.addEventListener("click", () => {
    document.cookie = "wc-lang=" + (EN ? "tr" : "en") + "; path=/; max-age=31536000; SameSite=Lax";
    location.reload();
  });
  if (!EN) return;

  const NUMBER = /%?\d+(?:[.,:×x/–-]\d+)*/g, ATTRS = ["placeholder", "aria-label", "title"];
  let words = {};
  function english(text) {
    const core = text.trim(), numbers = core.match(NUMBER) || [];
    const find = (t) => words[t] || words[t.replace(NUMBER, "#")];
    const end = !find(core) && /[.:!]$/.test(core) ? core.slice(-1) : "";        // sondaki nokta sözlükte yazmaz
    let found = find(end ? core.slice(0, -1) : core);
    if (!found) {                                                    // "Hoş geldin, Ahmet" -> "Welcome, Ahmet"
      const sep = [". ", ": ", ", "].find((s) => core.includes(s));
      return sep ? text.split(sep).map(english).join(sep) : text;
    }
    let i = 0;
    found = found.replace(/#(\d)/g, (_, n) => numbers[n - 1]).replace(/#/g, () => numbers[i++]) + end;
    return text.replace(core, () => found);
  }
  function change(node) {
    if (node.nodeType === 3) {
      const text = english(node.nodeValue);
      if (text !== node.nodeValue) node.nodeValue = text;
    } else if (node.nodeType === 1 && node.tagName !== "SCRIPT") {
      for (const a of ATTRS) {
        const old = node.getAttribute(a);
        if (old && english(old) !== old) node.setAttribute(a, english(old));
      }
      node.childNodes.forEach(change);
    }
  }
  const root = document.documentElement;
  root.lang = "en";
  root.style.visibility = "hidden";            // sözlük gelene kadar: Türkçe yazılar bir an görünüp değişmesin
  fetch(document.currentScript.src.replace("i18n.js", "en.json")).then((r) => r.json()).then((dictionary) => {
    words = dictionary;
    document.title = english(document.title);
    change(document.body);
    new MutationObserver((list) => list.forEach((m) => m.type === "childList" ? m.addedNodes.forEach(change) : change(m.target)))
      .observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }).finally(() => { root.style.visibility = ""; });
})();
