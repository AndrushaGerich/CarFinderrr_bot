"""Отправка уведомлений в Telegram."""
import html
import logging
import time
from urllib.parse import quote

import requests

from . import config as C
from .market import market_line
from .source_999 import days_on_sale

log = logging.getLogger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"
CAPTION_LIMIT = 1024


def fmt_int(n):
    return f"{int(round(n)):,}".replace(",", " ")


def days_text(days):
    if days == 0:
        return "с сегодня"
    n = days % 100
    word = "дней" if 11 <= n <= 14 else {1: "день", 2: "дня", 3: "дня", 4: "дня"}.get(days % 10, "дней")
    return f"{days} {word}"


def fmt_phone(p):
    """'37369373281' -> '+373 69 373 281'."""
    d = "".join(ch for ch in str(p) if ch.isdigit())
    if d.startswith("373") and len(d) == 11:
        return f"+373 {d[3:5]} {d[5:8]} {d[8:]}"
    return "+" + d


def build_message(ad, rule, price_drop_from=None):
    e = html.escape
    lines = []
    head = f"{C.PLACE_EMOJI[rule.place]} <b>{e(rule.name)}</b> · {rule.place}-е место"
    if price_drop_from:
        head = f"📉 <b>Цена снижена</b>: {fmt_int(price_drop_from)} → {fmt_int(ad['price_eur'])} €\n" + head
    lines.append(head)
    if ad.get("title") and ad["title"].lower() not in rule.name.lower():
        lines.append(e(ad["title"]))

    price = f"💶 <b>{fmt_int(ad['price_eur'])} €</b>"
    if ad.get("price_unit") == "UNIT_USD":
        price += f" (≈, в объявлении {fmt_int(ad['price_raw'])} $)"
    elif ad.get("price_unit") == "UNIT_MDL":
        price += f" (≈, в объявлении {fmt_int(ad['price_raw'])} лей)"
    lines.append(price)
    if ad.get("market"):
        lines.append(market_line(ad["market"]))
    start = ad.get("price_start")
    if start and ad["price_eur"] < start <= ad["price_eur"] * 2:     # *2 — отсекаем опечатки продавца
        times = ad.get("price_changes", 1)
        lines.append(f"💸 Продавец уже снижал цену: {fmt_int(start)} → {fmt_int(ad['price_eur'])} €"
                     + (f" ({times} раза)" if times > 1 else ""))

    if ad.get("mileage_unknown"):
        km = "<b>пробег не указан</b> — уточнить у продавца"
    else:
        km = f"{fmt_int(ad['mileage_km'])} км"
    if ad.get("mileage_note") and not ad.get("mileage_unknown"):
        km += f" <i>({e(ad['mileage_note'])})</i>"
    days = days_on_sale(ad)
    on_sale = f" · 🗓 в продаже {days_text(days)}" if days is not None else ""
    lines.append(f"📅 {ad['year']} · 🛣 {km}{on_sale}")

    if ad.get("engine") is None:
        tech = ["<b>объём не указан</b>"]
    else:
        tech = [f"{ad['engine']} л" + (" <i>(из текста)</i>" if ad.get("engine_from_text") else "")]
    for k in ("fuel", "transmission", "drive", "body"):
        if ad.get(k):
            tech.append(e(ad[k]))
    if ad.get("power"):
        tech.append(f"{ad['power']} л.с.")
    lines.append("⚙️ " + " · ".join(tech))

    where = [e(ad[k]) for k in ("region", "author") if ad.get(k)]
    if ad.get("origin"):
        where.append("из: " + e(ad["origin"]))
    if ad.get("registration") and ad.get("registration_id") != 18592:
        where.append(e(ad["registration"]))
    lines.append("📍 " + " · ".join(where))

    if ad.get("phones"):
        lines.append("📞 " + ", ".join(fmt_phone(p) for p in ad["phones"]))
    for w in ad.get("warnings") or []:
        lines.append(f"❗ <b>{e(w)}</b>")
    if rule.check:
        lines.append(f"❓ <b>Уточнить:</b> {e(rule.check)}")
    notes = f"⚠️ <b>На что обратить внимание:</b> {e(rule.notes)}" if rule.notes else ""

    text = "\n".join(lines)
    if notes:
        room = CAPTION_LIMIT - len(text) - 2
        if room > 60:
            text += "\n\n" + (notes if len(notes) <= room else notes[:room - 1] + "…")
    return text


def fav_button(ad_id, is_fav):
    return {"text": "★ В избранном" if is_fav else "⭐ В избранное", "callback_data": f"fav:{ad_id}"}


def build_keyboard(ad, redirect_url=None, with_fav=False, is_fav=False):
    first = [{"text": "🔗 Открыть на 999", "url": ad["url"]}]
    if with_fav:                       # кнопка работает только на сервере (там бот слушает нажатия)
        first.append(fav_button(ad["id"], is_fav))
    rows = [first]
    phone = next(iter(ad.get("phones") or []), None)
    if phone:
        digits = "".join(ch for ch in str(phone) if ch.isdigit())
        row = [{"text": "✈️ Telegram", "url": f"https://t.me/+{digits}"}]
        if redirect_url:
            # Telegram не разрешает в кнопках viber:// и tel:, поэтому идём через маленькую страницу-переходник
            row.append({"text": "💜 Viber", "url": f"{redirect_url}?to=viber&n={quote(digits)}"})
            row.append({"text": "📞 Позвонить", "url": f"{redirect_url}?to=tel&n={quote(digits)}"})
        rows.append(row)
    return {"inline_keyboard": rows}


class Telegram:
    def __init__(self, token, chat_id, redirect_url=None, with_fav=False):
        self.token, self.chat_id, self.redirect_url = token, chat_id, redirect_url
        self.with_fav = with_fav
        self.is_fav = lambda ad_id: False      # подменяется в daemon.py, чтобы кнопка показывала состояние
        self.session = requests.Session()

    def _call(self, method, payload, retries=4, timeout=30):
        url = API.format(token=self.token, method=method)
        for attempt in range(retries):
            r = self.session.post(url, json=payload, timeout=timeout)
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if data.get("ok"):
                return data["result"]
            if r.status_code == 429:
                wait = data.get("parameters", {}).get("retry_after", 5)
                log.warning("Telegram просит подождать %s с", wait)
                time.sleep(wait + 1)
                continue
            raise RuntimeError(f"Telegram {method}: {r.status_code} {data.get('description') or r.text[:200]}")
        raise RuntimeError(f"Telegram {method}: превышено число попыток")

    def send_text(self, text, reply_markup=None):
        payload = {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._call("sendMessage", payload)

    def get_updates(self, offset, wait=0):
        """Новые сообщения боту. offset подтверждает, что предыдущие обработаны.
        wait > 0 — «длинный опрос»: Telegram держит запрос до wait секунд, пока не придёт сообщение."""
        return self._call("getUpdates", {"offset": offset, "timeout": wait, "allowed_updates": ["message", "callback_query"]},
                          timeout=wait + 15)

    @staticmethod
    def pause():
        time.sleep(1.2)   # лимит Telegram: ~1 сообщение в секунду в чат

    def answer_callback(self, callback_id, text):
        return self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})

    def edit_keyboard(self, chat_id, message_id, markup):
        return self._call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id,
                                                     "reply_markup": markup})

    def send_ad(self, ad, rule, price_drop_from=None):
        text = build_message(ad, rule, price_drop_from)
        kb = build_keyboard(ad, self.redirect_url, self.with_fav, self.is_fav(ad["id"]))
        if ad.get("images"):
            try:
                return self._call("sendPhoto", {"chat_id": self.chat_id,
                                                "photo": C.IMAGE_URL.format(name=ad["images"][0]),
                                                "caption": text, "parse_mode": "HTML", "reply_markup": kb})
            except RuntimeError as e:
                log.warning("Фото не отправилось (%s), шлю текстом", e)
        return self._call("sendMessage", {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
                                          "reply_markup": kb, "disable_web_page_preview": True})
