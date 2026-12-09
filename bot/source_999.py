"""Загрузка объявлений с 999.md через GraphQL-API, которым пользуется сам сайт."""
import logging
import time

import requests

from . import config as C

log = logging.getLogger(__name__)

_FIELDS = " ".join(f"{name}: feature(id: {fid}) {{ value }}" for name, fid in C.F.items())
SEARCH_QUERY = (
    "query SearchAds($input: Ads_SearchInput!) { searchAds(input: $input) { count ads { id title "
    "posted(input: {}) priceHistory { count history { priceValue priceCurrency } } "
    + _FIELDS + " } } }"
)
STATE_QUERY = ("query AdState($input: AdvertInput!) { advert(input: $input) { id state "
               "price: feature(id: 2) { value } } }")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/124.0 Safari/537.36",
    "Content-Type": "application/json",
    "lang": "ru",
    "Origin": "https://999.md",
    "Referer": "https://999.md/ru/list/transport/cars",
}


def build_filters(max_price=None):
    """Серверный фильтр: грубо отсекает лишнее, точная проверка — в rules.py.
    max_price — потолок цены; для оценки рынка берём выше бюджета."""
    min_year = min([C.MIN_YEAR_DEFAULT] + [v.years[0] for r in C.RULES for v in r.variants])
    return [
        {"filterId": 16, "features": [{"featureId": C.F["offer_type"], "optionIds": [C.OFFER_SELL]}]},
        {"filterId": 1, "features": [{"featureId": C.F["model"], "optionIds": C.ALL_MODEL_IDS}]},
        {"filterId": 9441, "features": [{"featureId": C.F["price"], "range": {"max": max_price or C.MAX_PRICE_EUR},
                                         "unit": "UNIT_EUR"}]},
        {"filterId": 7, "features": [{"featureId": C.F["year"], "range": {"min": min_year}}]},
        {"filterId": 1081, "features": [{"featureId": C.F["mileage"], "range": {"max": C.MAX_MILEAGE_KM},
                                         "unit": "UNIT_KILOMETER"}]},
        {"filterId": 5, "features": [{"featureId": C.F["transmission"],
                                      "optionIds": [C.TR_AUTO, C.TR_CVT, C.TR_ROBOT]}]},
    ]


def _post(session, payload, retries=3):
    for attempt in range(1, retries + 1):
        try:
            r = session.post(C.GRAPHQL_URL, json=payload, headers=HEADERS, timeout=45)
            r.raise_for_status()
            data = r.json()
            if data.get("errors"):
                raise RuntimeError(f"GraphQL errors: {data['errors']}")
            return data["data"]
        except Exception as e:  # noqa: BLE001
            if attempt == retries:
                raise
            log.warning("999.md: попытка %s не удалась (%s), повтор", attempt, e)
            time.sleep(5 * attempt)


def fetch_ads(page_size=100, max_pages=30, max_price=None):
    """Возвращает список объявлений в «плоском» виде (см. flatten)."""
    session = requests.Session()
    filters = build_filters(max_price)
    ads, skip, total = [], 0, None
    for _ in range(max_pages):
        payload = {
            "operationName": "SearchAds",
            "query": SEARCH_QUERY,
            "variables": {"input": {
                "subCategoryId": C.CARS_SUBCATEGORY,
                "source": "AD_SOURCE_DESKTOP",
                "sort": "SORT_ADS_DATE_DESC",
                "pagination": {"limit": page_size, "skip": skip},
                "filters": filters,
            }},
        }
        data = _post(session, payload)["searchAds"]
        total = data["count"]
        batch = data["ads"] or []
        ads.extend(flatten(a) for a in batch)
        skip += len(batch)
        if not batch or skip >= total:
            break
        time.sleep(0.5)
    log.info("999.md: получено %s из %s объявлений", len(ads), total)
    return ads


# ---------------------------------------------------------------- приведение к простому виду
def _v(raw, name):
    f = raw.get(name)
    return None if f is None else f.get("value")


def _opt(raw, name):
    """Поле-список: (id, текст) или (None, None)."""
    v = _v(raw, name)
    if isinstance(v, dict):
        return v.get("value"), v.get("translated")
    return None, None


def parse_engine(text):
    """'1.6 л' -> 1.6; 'Электрический' -> None."""
    if not text:
        return None
    try:
        return round(float(text.split()[0].replace(",", ".")), 1)
    except ValueError:
        return None


def price_eur(price):
    if not isinstance(price, dict) or not price.get("value"):
        return None
    unit, value = price.get("unit"), float(price["value"])
    if unit == "UNIT_EUR":
        return value
    if unit == "UNIT_USD":
        return value * C.USD_TO_EUR
    if unit == "UNIT_MDL":
        return value * C.MDL_TO_EUR
    return None


def flatten(raw):
    ad = {"id": str(raw["id"]), "title": raw.get("title", "")}
    for key in ("brand", "model", "generation", "transmission", "fuel", "drive", "body",
                "region", "origin", "author", "registration", "offer_type"):
        ad[key + "_id"], ad[key] = _opt(raw, key)
    ad["engine_text"] = _opt(raw, "engine")[1]
    ad["engine"] = parse_engine(ad["engine_text"])
    ad["year"] = _v(raw, "year")
    km = _v(raw, "mileage") or {}
    ad["mileage"] = km.get("value")
    if km.get("unit") == "UNIT_MILE" and ad["mileage"]:
        ad["mileage"] = round(ad["mileage"] * 1.609)
    power = _v(raw, "power") or {}
    ad["power"] = power.get("value")
    price = _v(raw, "price") or {}
    ad["price_raw"] = price.get("value")
    ad["price_unit"] = price.get("unit")
    ad["price_eur"] = price_eur(price)
    text = _v(raw, "text") or {}
    if isinstance(text, dict):   # у объявления бывает текст на двух языках — проверяем оба
        parts = [text.get("ru"), text.get("ro"), text.get("translated")]
        ad["text"] = "\n".join(dict.fromkeys(p for p in parts if p))
    else:
        ad["text"] = ""
    phones = _v(raw, "phones") or {}
    ad["phones"] = phones.get("phone_numbers", []) if isinstance(phones, dict) else []
    ad["images"] = _v(raw, "images") or []
    ad["url"] = C.AD_URL.format(id=ad["id"])
    # история цены: 999 отдаёт от новой к старой; берём первую (стартовую) цену
    hist = ((raw.get("priceHistory") or {}).get("history")) or []
    prices = [price_eur({"value": h.get("priceValue"), "unit": h.get("priceCurrency")}) for h in hist]
    prices = [p for p in prices if p]
    ad["price_start"] = prices[-1] if prices else None
    ad["price_changes"] = max(0, len(prices) - 1)
    try:                                          # дата публикации (unix-время) → дни в продаже
        ad["posted_ts"] = int(raw.get("posted") or 0) or None
    except (TypeError, ValueError):
        ad["posted_ts"] = None
    return ad


def days_on_sale(ad, now=None):
    ts = ad.get("posted_ts")
    if not ts:
        return None
    return max(0, int(((now or time.time()) - ts) // 86400))


def fetch_states(ids, limit=40):
    """Статус объявлений по id: {id: (state, цена €)}. state: AD_STATE_PUBLIC, AD_STATE_REMOVED…
    Нужен, чтобы отличить «снято с продажи» от «просто не попало в выдачу»."""
    session, out = requests.Session(), {}
    for ad_id in list(ids)[:limit]:
        try:
            data = _post(session, {"operationName": "AdState", "query": STATE_QUERY,
                                   "variables": {"input": {"id": str(ad_id)}}}, retries=2)
        except Exception as e:  # noqa: BLE001
            log.warning("Статус %s не получен: %s", ad_id, e)
            continue
        adv = data.get("advert")
        if adv is None:
            out[str(ad_id)] = ("AD_STATE_REMOVED", None)
            continue
        price = price_eur(((adv.get("price") or {}).get("value")) or {})
        out[str(ad_id)] = (adv.get("state"), price)
        time.sleep(0.2)
    return out
