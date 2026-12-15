"""Open Food Facts API: paketli ürünlerin besin değerleri (açık ve ücretsiz veri tabanı).

WellCrew'un kendi tablosunda olmayan bir yiyecek kaydedilince buradan aranır. Sadece yiyeceğin
adı gönderilir; kullanıcının hiçbir kişisel verisi gönderilmez. Sonuçlar tekrar sorulmasın diye
yerel veritabanında saklanır. İnternet yoksa sessizce None döner.
"""
import os

import requests

from .. import db

URL = "https://world.openfoodfacts.org/cgi/search.pl"
HEADERS = {"User-Agent": "WellCrew/1.0 (ogrenci projesi)"}


def lookup(name: str, timeout=6) -> dict | None:
    if os.getenv("WELLCREW_OFFLINE") == "1":
        return None
    cache = db.get_setting("off_cache", {})
    if name in cache:
        return cache[name]
    try:
        r = requests.get(URL, params={"search_terms": name, "search_simple": 1, "action": "process", "json": 1,
                                      "page_size": 5, "fields": "product_name,nutriments"},
                         headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        products = r.json().get("products", [])
    except Exception:
        return None
    result = None
    for p in products:
        n = p.get("nutriments", {})
        if n.get("energy-kcal_100g") is not None and n.get("proteins_100g") is not None:
            result = {"product": p.get("product_name") or name, "kcal_100g": float(n["energy-kcal_100g"]),
                      "protein_100g": float(n["proteins_100g"])}
            break
    cache[name] = result
    db.set_setting("off_cache", cache)
    return result
