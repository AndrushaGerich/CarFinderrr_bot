"""Вечерняя сводка: раз в день (по умолчанию в 20:00 по Кишинёву)."""
import datetime as dt
import html
import os
from zoneinfo import ZoneInfo

from . import config as C
from .market import DEAL_PCT


TZ = ZoneInfo(os.environ.get("BOT_TZ", "Europe/Chisinau"))
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
          "октября", "ноября", "декабря"]


def now_local():
    return dt.datetime.now(TZ)


def today():
    return now_local().strftime("%Y-%m-%d")


def _fmt(n):
    return f"{int(round(n)):,}".replace(",", " ")


def evening_text(state, matched):
    day = state.day_stats(today())
    d = now_local()
    lines = [f"📋 <b>Итоги дня, {d.day} {MONTHS[d.month - 1]}</b>", ""]
    lines.append(f"🆕 Новых подходящих объявлений: <b>{day.get('new', 0)}</b>")
    lines.append(f"📉 Снижений цены: <b>{day.get('drops', 0)}</b>")

    gone = day.get("gone", [])
    lines.append(f"❌ Снято с продажи из присланных вам: <b>{len(gone)}</b>")
    for g in gone[:10]:
        days = f", было в продаже ~{g['days']} дн." if g.get("days") is not None else ""
        price = f" · {_fmt(g['p'])} €" if g.get("p") else ""
        lines.append(f"   • {html.escape(g.get('n', ''))} {g.get('y', '')}{price}{days}")
    if len(gone) > 10:
        lines.append(f"   …и ещё {len(gone) - 10}")

    if state.favs:
        alive_ids = {a["id"] for _, a in matched}
        on_sale = sum(1 for i in state.favs if i in alive_ids)
        sold = sum(1 for i in state.favs if state.ads.get(i, {}).get("gone"))
        lines.append(f"⭐ Избранное: {on_sale} в продаже, {sold} снято")

    deals = [(r, a) for r, a in matched if a.get("market") and a["market"]["diff"] <= -DEAL_PCT]
    deals.sort(key=lambda x: x[1]["market"]["diff"])
    if deals:
        lines += ["", "🔥 <b>Сейчас дешевле рынка:</b>"]
        for rule, ad in deals[:5]:
            lines.append(f"   • <a href=\"{ad['url']}\">{html.escape(rule.name)} {ad['year']}</a> — "
                         f"{_fmt(ad['price_eur'])} € ({ad['market']['diff']:.0f}%)")
    moves = []
    from .market import change
    for rule in C.RULES:
        ch = change(state.trend, rule.key, 7, today())
        if ch and abs(ch["pct"]) >= 2 and ch["n_now"] >= 5:
            moves.append((ch["pct"], rule))
    if moves:
        moves.sort(key=lambda x: x[0])
        lines += ["", "📈 <b>Цены за неделю:</b> " + ", ".join(
            f"{r.name.split(' (')[0]} {p:+.0f}%" for p, r in moves[:5]) + " · подробнее — <code>динамика</code>"]
    lines += ["", f"Всего подходит сейчас: {len(matched)}. Команда <code>выгодные</code> — все дешевле рынка на {DEAL_PCT}%+."]
    return "\n".join(lines)


def record_gone(state, ad_id, rec):
    """Запомнить снятое объявление для вечерней сводки."""
    day = state.day_stats(today())
    sent_at = rec.get("t") or rec.get("l")
    days = int((dt.datetime.now().timestamp() - sent_at) / 86400) if sent_at else None
    day.setdefault("gone", []).append({"id": ad_id, "n": rec.get("n", ""), "y": rec.get("y", ""),
                                       "p": rec.get("p"), "days": days})


def summary_due(state, hour):
    """Пора ли отправить вечернюю сводку."""
    day = state.day_stats(today())
    return now_local().hour >= hour and not day.get("sent_summary")

