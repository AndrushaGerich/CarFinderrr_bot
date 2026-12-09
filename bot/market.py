"""Оценка цены относительно рынка.

Для объявления берём похожие машины с 999.md: та же модель, тот же тип топлива и объём,
год ±1, пробег ±40 тыс. км и то же происхождение (США / не США — американские с аукционов дешевле).
Если таких меньше MIN_COMPARABLES, условия по очереди ослабляются (сначала происхождение, потом пробег).
Цена сравнивается с медианой (серединой) их цен. Выборка рынка — до 20 000 €,
обновляется раз в час (см. daemon.py), чтобы дорогие экземпляры тоже учитывались.
"""
import statistics

from .config import ORIGIN_USA
from .rules import normalize_mileage
from .state import State

DEAL_PCT = 15                  # «🔥 выгодно» — дешевле медианы похожих на 15% и больше
MIN_COMPARABLES = 4            # меньше — оценку не показываем, слишком мало данных
MARKET_MAX_PRICE = 20_000
HYBRID_FUELS = {161, 22987, 43424}


def _fuel_group(fuel_id):
    return "hybrid" if fuel_id in HYBRID_FUELS else fuel_id


class Market:
    def __init__(self, pool=None):
        self.groups = {}       # (модель, топливо, объём) -> [(год, цена, пробег, id)]
        self.size = 0
        if pool:
            self.update(pool)

    def update(self, pool):
        groups, seen = {}, set()
        for ad in pool:
            if not ad.get("price_eur") or not ad.get("year") or ad.get("engine") is None:
                continue
            km = ad.get("mileage_km") or normalize_mileage(dict(ad))
            sig = State.signature(dict(ad, mileage_km=km))
            if sig in seen:            # одна машина под несколькими объявлениями
                continue
            seen.add(sig)
            key = (ad.get("model_id"), _fuel_group(ad.get("fuel_id")), ad.get("engine"))
            us = ad.get("origin_id") == ORIGIN_USA
            groups.setdefault(key, []).append((ad["year"], ad["price_eur"], km, ad["id"], us))
        self.groups, self.size = groups, len(seen)

    def estimate(self, ad):
        """{'median': €, 'n': сколько похожих, 'diff': % (минус — дешевле), 'how': по каким признакам} или None."""
        key = (ad.get("model_id"), _fuel_group(ad.get("fuel_id")), ad.get("engine"))
        cands = [c for c in self.groups.get(key, []) if c[3] != ad.get("id") and abs(c[0] - ad["year"]) <= 1]
        km = None if ad.get("mileage_unknown") else ad.get("mileage_km")
        us = ad.get("origin_id") == ORIGIN_USA
        steps = [("пробег ±40 тыс.", 40_000, True), ("пробег ±40 тыс.", 40_000, False),
                 ("пробег ±70 тыс.", 70_000, False), ("", None, False)]
        for how, km_range, same_origin in steps:
            same = [c for c in cands
                    if (not same_origin or c[4] == us)
                    and (km_range is None or km is None or (c[2] and abs(c[2] - km) <= km_range))]
            if len(same) >= MIN_COMPARABLES:
                break
        else:
            return None
        median = statistics.median(c[1] for c in same)
        diff = (ad["price_eur"] - median) / median * 100
        parts = ["год ±1"] + ([how] if how and km is not None else [])
        if same_origin:
            parts.append("тоже из США" if us else "не из США")
        if km is None:
            parts.append("пробег неизвестен — оценка грубая")
        return {"median": median, "n": len(same), "diff": diff, "how": ", ".join(parts)}


def market_line(est):
    """Строка для уведомления."""
    if not est:
        return ""
    m = f"{int(round(est['median'] / 100) * 100):,}".replace(",", " ")
    d = est["diff"]
    if d <= -DEAL_PCT:
        verdict = f"🔥 <b>дешевле рынка на {abs(d):.0f}%</b>"
    elif d <= -5:
        verdict = f"👍 дешевле рынка на {abs(d):.0f}%"
    elif d < 5:
        verdict = "≈ по рынку"
    else:
        verdict = f"дороже рынка на {d:.0f}%"
    return f"📊 {verdict} (медиана ~{m} € по {est['n']} похожим: {est.get('how', 'год ±1')})"


# ---------------------------------------------------------------- динамика цен
def classify(ad):
    """К какому правилу списка относится машина, без учёта цены (для рынка выше бюджета)."""
    from .config import MIN_PRICE_EUR
    from .rules import match                       # локальный импорт: rules ↔ market
    if (ad.get("price_eur") or 0) < MIN_PRICE_EUR:  # цена-заглушка — не учитываем в рынке
        return None
    rule, reason = match(dict(ad, price_eur=float(MIN_PRICE_EUR)))
    return rule if reason is None else None


def snapshot(pool):
    """Срез рынка: {правило: {"n": сколько, "y": {год: медиана €}, "dr": доля со снижением %, "da": ср. снижение %}}."""
    by_rule = {}
    for ad in pool:
        if not ad.get("price_eur") or not ad.get("year"):
            continue
        rule = classify(ad)
        if rule:
            by_rule.setdefault(rule.key, []).append(ad)
    out = {}
    for key, ads in by_rule.items():
        years = {}
        for a in ads:
            years.setdefault(str(a["year"]), []).append(a["price_eur"])
        drops = [(a["price_start"] - a["price_eur"]) / a["price_start"] * 100 for a in ads
                 if a.get("price_start") and a["price_eur"] < a["price_start"] <= a["price_eur"] * 2]
        out[key] = {"n": len(ads),
                    "y": {y: round(statistics.median(v)) for y, v in years.items() if len(v) >= 2},
                    "dr": round(len(drops) / len(ads) * 100), "da": round(statistics.mean(drops), 1) if drops else 0}
    return out


def change(trend, key, days, today):
    """Изменение медианной цены модели за `days` дней в % (по годам выпуска, которые есть в обоих срезах)."""
    import datetime as dt
    target = (dt.date.fromisoformat(today) - dt.timedelta(days=days))
    older = [d for d in trend if dt.date.fromisoformat(d) <= target]
    if not older or today not in trend:
        return None
    past = trend[max(older)].get(key)
    now = trend[today].get(key)
    if not past or not now:
        return None
    ratios = [now["y"][y] / past["y"][y] - 1 for y in now["y"] if y in past["y"] and past["y"][y]]
    if not ratios:
        return None
    return {"pct": statistics.median(ratios) * 100, "n_now": now["n"], "n_past": past["n"],
            "since": max(older)}


def dynamics_text(trend, today, rules, only_keys=None):
    if today not in trend:
        return "📈 Данных о рынке пока нет — они появятся в течение часа после запуска."
    lines = ["📈 <b>Динамика цен</b> (медиана по годам выпуска, рынок до 20 000 €)", ""]
    first = min(trend)
    for rule in rules:
        if only_keys and rule.key not in only_keys:
            continue
        cur = trend[today].get(rule.key)
        if not cur or cur["n"] < 3:
            continue
        parts = [f"в продаже {cur['n']}"]
        for days in (7, 30):
            ch = change(trend, rule.key, days, today)
            if ch:
                arrow = "🔻" if ch["pct"] <= -1 else "🔺" if ch["pct"] >= 1 else "➖"
                parts.append(f"{days} дн.: {arrow}{ch['pct']:+.0f}% (было {ch['n_past']} шт.)")
        if cur.get("dr"):
            parts.append(f"снижали цену {cur['dr']}% (в ср. −{cur['da']:.0f}%)")
        lines.append(f"<b>{rule.name.split(' (')[0]}</b>: " + " · ".join(parts))
    if len(lines) == 2:
        return "📈 По этой модели сейчас слишком мало объявлений для динамики."
    import datetime as dt
    if (dt.date.fromisoformat(today) - dt.date.fromisoformat(first)).days < 7:
        lines += ["", f"<i>История цен копится с {first}: сравнение за 7 дней появится через неделю, "
                      "за 30 — через месяц. «Снижали цену» — по истории самих объявлений, видно уже сейчас.</i>"]
    return "\n".join(lines)
