"""Проверка объявления по списку моделей.

match(ad) возвращает (Rule, None), если объявление подходит,
или (Rule|None, "причина отсева"), если нет.
"""
import re

from . import config as C

HYBRID_FUELS = frozenset({C.FUEL_HYBRID, C.FUEL_PHEV, C.FUEL_MILD})

_NEG = re.compile(r"(?:\bне\b|\bнет\b|\bбез\b|\bни\b|\bникогда\b|\bnu\b|\bfără\b|\bfara\b|\bno\b|\bnever\b)"
                  r"[\s,.:;!-]*(?:\S+[\s,.:;!-]+){0,2}$", re.I)

_RULES_BY_MODEL = {}          # одна модель 999 может подходить под несколько правил (Corolla E150/E170…)
for _r in C.RULES:
    for _m in _r.model_ids:
        _RULES_BY_MODEL.setdefault(_m, []).append(_r)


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
    """Проверяет объявление по всем правилам своей модели; подходит первое (порядок — по местам в списке)."""
    rules = _RULES_BY_MODEL.get(ad.get("model_id"))
    if not rules:
        return None, "модель не из списка"
    first = None
    for rule in rules:
        trial = dict(ad)
        reason = _match_rule(trial, rule)
        if reason is None:
            ad.clear()
            ad.update(trial)              # пометки и уточнённые поля от подошедшего правила
            return rule, None
        first = first or (rule, reason)
    return first


def _match_rule(ad, rule):
    # базовые условия
    price = ad.get("price_eur")
    if price is None:
        return "нет цены"
    if price < C.MIN_PRICE_EUR:
        return f"цена-заглушка {price:.0f} €"
    if price > C.MAX_PRICE_EUR:
        return f"цена {price:.0f} €"
    km = normalize_mileage(ad)
    if km is None:
        if not C.SEND_UNKNOWN_MILEAGE:
            return "не указан пробег"
        km = 0
        ad["mileage_unknown"] = True
    ad["mileage_km"] = km
    if km > C.MAX_MILEAGE_KM:
        return f"пробег {km} км"
    year = ad.get("year")
    if not year:
        return "не указан год"

    # коробка
    tr = ad.get("transmission_id")
    if tr == C.TR_MANUAL:
        return "механика"
    if tr not in rule.transmissions:
        return f"коробка «{ad.get('transmission')}»"

    # ГБО
    if ad.get("fuel_id") in C.FUEL_GAS:
        return "ГБО (тип топлива)"
    if mentions(C.GAS_RE, ad.get("text")):
        return "ГБО (в тексте)"

    # мотор: поле пустое — ищем в тексте; не нашли — присылаем с пометкой «уточнить объём»
    warnings = ad["warnings"] = []
    engine = ad.get("engine")
    if engine is None:
        engine = engine_from_text(ad.get("text"))
        if engine is not None:
            ad["engine_from_text"] = True
            ad["engine"] = engine

    # версия (годы + топливо + объём)
    fuel = ad.get("fuel_id")
    ok, allowed = False, set()
    for v in rule.variants:
        y1, y2 = v.years
        y1 = y1 if y1 is not None else C.MIN_YEAR_DEFAULT
        if year < y1 or (y2 is not None and year > y2):
            continue
        if fuel not in v.fuels:
            continue
        if v.engines is not None and engine is None:
            allowed |= set(v.engines)            # объём неизвестен — подойдёт, если он из этого списка
            ok = True
            continue
        if v.engines is not None and engine not in v.engines:
            # у гибрида один-единственный мотор (Auris Hybrid — только 1.8): другой объём — ошибка продавца
            if fuel in HYBRID_FUELS and v.fuels <= HYBRID_FUELS and len(v.engines) == 1:
                right = next(iter(v.engines))
                warnings.append(f"Объём указан {engine} л, а у этой гибридной версии мотор только {right} л — "
                                "уточнить у продавца")
                ok = True
                break
            continue
        ok = True
        break
    if not ok:
        return f"версия не из списка ({year}, {ad.get('fuel')}, {engine} л)"
    if engine is None:
        need = " или ".join(f"{e} л" for e in sorted(allowed)) if allowed else "по списку"
        warnings.append(f"Объём мотора не указан — уточнить: подходит только {need}")

    if rule.drive is not None and ad.get("drive_id") != rule.drive:
        return f"привод «{ad.get('drive')}»"
    if rule.body is not None and ad.get("body_id") != rule.body:
        return f"кузов «{ad.get('body')}»"
    if rule.reject_text and mentions(rule.reject_text, ad.get("text")):
        return "в тексте запрещённая версия (DSG/GDI/турбо/робот)"
    if rule.six_speed_before and year < rule.six_speed_before:
        if not re.search(C.SIX_SPEED_RE, ad.get("text") or "", re.I):
            warnings.append("6-ступенчатый автомат в объявлении не указан — уточнить (4-ступенчатый не брать)")

    return None
