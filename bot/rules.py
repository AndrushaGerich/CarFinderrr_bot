"""Проверка объявления по списку моделей.

match(ad) возвращает (Rule, None), если объявление подходит,
или (Rule|None, "причина отсева"), если нет.
"""
import re

from . import config as C

_NEG = re.compile(r"(?:\bне\b|\bнет\b|\bбез\b|\bни\b|\bникогда\b|\bnu\b|\bfără\b|\bfara\b|\bno\b|\bnever\b)"
                  r"[\s,.:;!-]*(?:\S+[\s,.:;!-]+){0,2}$", re.I)

_RULES_BY_MODEL = {}
for _r in C.RULES:
    for _m in _r.model_ids:
        _RULES_BY_MODEL[_m] = _r


def mentions(pattern, text):
    """Есть ли в тексте упоминание, не отрицаемое словами «не», «без», «нет» (до двух слов перед ним)."""
    if not pattern or not text:
        return False
    for m in re.finditer(pattern, text, re.I):
        before = text[max(0, m.start() - 40):m.start()]
        if not _NEG.search(before):
            return True
    return False


_ENGINE_IN_TEXT = re.compile(r"(?<![\d.,])([0-3][.,]\d)(?![\d.,])\s*(?:л\b|l\b|литр|mpi|tsi|tfsi|i-?vtec|vvt|skyactiv|hybrid|гибрид|gdi|tdi|d-4d)?", re.I)


def engine_from_text(text):
    """Ищем объём в тексте, если поле не заполнено. Возвращаем только однозначный вариант."""
    found = {round(float(m.group(1).replace(",", ".")), 1) for m in _ENGINE_IN_TEXT.finditer(text or "")}
    found = {v for v in found if 0.9 <= v <= 3.6}
    return found.pop() if len(found) == 1 else None


_KM_IN_TEXT = re.compile(r"(?:пробег|parcurs|rulaj|mileage)\w*\D{0,15}?(\d{1,3}(?:[ ., ]?\d{3})?)\s*(тыс|т\.|k\b|mii)?",
                         re.I)


def normalize_mileage(ad):
    """На 999 часто пишут пробег в тысячах («200») или ставят заглушку («1»).
    < 10      — заглушка: ищем пробег в тексте;
    10…999    — считаем, что указан в тысячах км.
    Возвращает пробег в км или None."""
    km = ad.get("mileage")
    if km is not None and km >= 1000:
        return km
    if km is not None and km >= 10:
        ad["mileage_note"] = f"в объявлении указано «{km}», считаю как тыс. км"
        return km * 1000
    m = _KM_IN_TEXT.search(ad.get("text") or "")
    if m:
        value = int(re.sub(r"\D", "", m.group(1)))
        if value < 1000:
            value *= 1000
        if value >= 1000:
            ad["mileage_note"] = "пробег взят из текста объявления"
            return value
    return None


def match(ad):
    rule = _RULES_BY_MODEL.get(ad.get("model_id"))
    if rule is None:
        return None, "модель не из списка"

    # базовые условия
    price = ad.get("price_eur")
    if price is None:
        return rule, "нет цены"
    if price > C.MAX_PRICE_EUR:
        return rule, f"цена {price:.0f} €"
    km = normalize_mileage(ad)
    if km is None:
        if not C.SEND_UNKNOWN_MILEAGE:
            return rule, "не указан пробег"
        km = 0
        ad["mileage_unknown"] = True
    ad["mileage_km"] = km
    if km > C.MAX_MILEAGE_KM:
        return rule, f"пробег {km} км"
    year = ad.get("year")
    if not year:
        return rule, "не указан год"

    # коробка
    tr = ad.get("transmission_id")
    if tr == C.TR_MANUAL:
        return rule, "механика"
    if tr not in rule.transmissions:
        return rule, f"коробка «{ad.get('transmission')}»"

    # ГБО
    if ad.get("fuel_id") in C.FUEL_GAS:
        return rule, "ГБО (тип топлива)"
    if mentions(C.GAS_RE, ad.get("text")):
        return rule, "ГБО (в тексте)"

    # мотор
    engine = ad.get("engine")
    if engine is None:
        engine = engine_from_text(ad.get("text"))
        if engine is None:
            return rule, "не удалось определить объём"
        ad["engine_from_text"] = True
        ad["engine"] = engine

    # версия (годы + топливо + объём)
    fuel = ad.get("fuel_id")
    ok = False
    for v in rule.variants:
        y1, y2 = v.years
        y1 = y1 if y1 is not None else C.MIN_YEAR_DEFAULT
        if year < y1 or (y2 is not None and year > y2):
            continue
        if fuel not in v.fuels:
            continue
        if v.engines is not None and engine not in v.engines:
            continue
        ok = True
        break
    if not ok:
        return rule, f"версия не из списка ({year}, {ad.get('fuel')}, {engine} л)"

    if rule.drive is not None and ad.get("drive_id") != rule.drive:
        return rule, f"привод «{ad.get('drive')}»"
    if rule.body is not None and ad.get("body_id") != rule.body:
        return rule, f"кузов «{ad.get('body')}»"
    if ad.get("origin_id") in rule.reject_origin:
        return rule, f"происхождение «{ad.get('origin')}»"
    for r_fuel, r_engine, (r_y1, r_y2), r_origin in rule.extra_reject:
        if ((r_fuel is None or fuel == r_fuel) and (r_engine is None or engine == r_engine)
                and r_y1 <= year <= r_y2 and (r_origin is None or ad.get("origin_id") == r_origin)):
            return rule, "запрещённая версия (по списку)"
    if rule.reject_text and mentions(rule.reject_text, ad.get("text")):
        return rule, "в тексте запрещённая версия (DSG/GDI/турбо/робот)"
    if rule.six_speed_before and year < rule.six_speed_before:
        if not re.search(C.SIX_SPEED_RE, ad.get("text") or "", re.I):
            return rule, f"до {rule.six_speed_before} г. нужен явный 6-ст. автомат в тексте"

    return rule, None
