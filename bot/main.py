"""Одна проверка 999.md: найти подходящие объявления и прислать новые в Telegram.

Переменные окружения:
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID — обязательны (кроме DRY_RUN=1)
  REDIRECT_URL   — адрес страницы go.html (GitHub Pages) для кнопок Viber и «Позвонить»; можно не задавать
  MODE           — normal (по умолчанию) | send_all (прислать все текущие подходящие, например для обзора рынка)
  FIRST_RUN      — summary (по умолчанию: при первом запуске только сводка) | send (прислать все сразу)
  MAX_PER_RUN    — сколько объявлений максимум за один запуск (по умолчанию 40, остальные — в следующий раз)
  MIN_PRICE_DROP — на сколько евро должна упасть цена, чтобы прислать повторно (по умолчанию 200)
  DRY_RUN=1      — ничего не отправлять, напечатать в консоль
"""
import collections
import logging
import os
import sys
import time

from . import config as C
from .commands import handle_commands
from .rules import match
from .source_999 import fetch_ads
from .state import State
from .telegram import Telegram, build_message

log = logging.getLogger("bot")


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class ConsoleSender:
    def __init__(self, updates=None):
        self.updates = updates or []

    def send_text(self, text, reply_markup=None):
        print("\n=== СООБЩЕНИЕ ===\n" + text)

    def get_updates(self, offset, wait=0):
        if wait:
            time.sleep(min(wait, 1))      # без Telegram — просто не крутиться вхолостую
        return [u for u in self.updates if u["update_id"] >= offset]

    @staticmethod
    def pause():
        pass

    def send_ad(self, ad, rule, price_drop_from=None):
        print("\n=== ОБЪЯВЛЕНИЕ ===\n" + build_message(ad, rule, price_drop_from) + "\n" + ad["url"])


def summary_text(matched, intro=True):
    by_rule = collections.Counter(rule for rule, _ in matched)
    head = "🤖 <b>Бот запущен.</b> Сейчас" if intro else "📊 Сейчас"
    lines = [f"{head} на 999.md подходит объявлений: <b>{len(matched)}</b>", ""]
    for rule in C.RULES:
        if by_rule.get(rule):
            lines.append(f"{C.PLACE_EMOJI[rule.place]} {rule.name} — {by_rule[rule]}")
    if intro:
        lines += ["", "Они отмечены как просмотренные. Дальше присылаю только <b>новые</b> объявления "
                      "и <b>снижение цены</b>."]
    delay = "" if os.environ.get("BOT_SERVER") else " (ответ — в течение ~10 минут)"
    lines += ["", "Чтобы посмотреть, что есть сейчас, напишите марку или модель, например "
                  f"<code>Toyota</code> или <code>Auris</code>{delay}."]
    return "\n".join(lines)


def make_sender(dry):
    """Telegram-отправитель или None, если настройки неверные."""
    if dry:
        return ConsoleSender()
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.error("Не заданы TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID")
        return None
    if chat.strip().lstrip("-") == token.split(":")[0]:
        log.error("TELEGRAM_CHAT_ID совпадает с id самого бота (число до двоеточия в токене). "
                  "Нужен ВАШ chat_id: напишите боту /start и откройте "
                  "https://api.telegram.org/bot<ТОКЕН>/getUpdates — число в \"chat\":{\"id\": ...}")
        return None
    return Telegram(token, chat, os.environ.get("REDIRECT_URL") or None)


def options():
    return dict(
        dry=os.environ.get("DRY_RUN") == "1",
        mode=os.environ.get("MODE", "normal").strip() or "normal",
        first_run=os.environ.get("FIRST_RUN", "summary").strip() or "summary",
        max_per_run=env_int("MAX_PER_RUN", 40),
        min_drop=env_int("MIN_PRICE_DROP", 200),
        chat_id=os.environ.get("TELEGRAM_CHAT_ID", "dry"),
    )


def check_once(sender, state, opt, with_commands=True):
    """Одна проверка 999.md. Возвращает (код выхода, список подходящих) — список нужен для команд."""
    meta = state.ads.setdefault("_meta", {"fail": 0, "l": int(time.time())})  # служебная запись

    # ---------- загрузка
    try:
        ads = fetch_ads()
    except Exception as e:  # noqa: BLE001
        meta["fail"] = meta.get("fail", 0) + 1
        meta["l"] = int(time.time())
        log.error("Не удалось загрузить 999.md (%s подряд): %s", meta["fail"], e)
        if meta["fail"] == 3 or (meta["fail"] > 3 and meta["fail"] % 36 == 0):
            try:
                sender.send_text(f"⚠️ Бот не может загрузить 999.md уже {meta['fail']} раз подряд.\n"
                                 f"<code>{str(e)[:300]}</code>")
            except Exception:  # noqa: BLE001
                log.exception("и в Telegram тоже не отправилось")
        state.save()
        return 0, None
    if meta.get("fail", 0) >= 3:
        sender.send_text("✅ Доступ к 999.md восстановлен, бот снова работает.")
    meta["fail"], meta["l"] = 0, int(time.time())

    # ---------- фильтр
    matched, rejected = [], collections.Counter()
    seen_sigs = set()
    for ad in ads:
        rule, reason = match(ad)
        if reason:
            rejected[reason.split(" (")[0]] += 1
            continue
        sig = State.signature(ad)
        if sig in seen_sigs:          # та же машина повторно в выдаче
            continue
        seen_sigs.add(sig)
        matched.append((rule, ad))
    matched.sort(key=lambda x: (x[0].place, x[1]["price_eur"]))
    log.info("Подходит: %s; отсеяно: %s", len(matched), dict(rejected.most_common(8)))

    # ---------- команды боту («Toyota», «Auris», «ещё»…)
    if with_commands:
        handle_commands(sender, state, matched, summary_text, opt["chat_id"])

    # ---------- первый запуск
    if not state.initialized and opt["first_run"] == "summary" and opt["mode"] != "send_all":
        for _, ad in matched:
            state.remember(ad, sent=False)
        sender.send_text(summary_text(matched))
        state.initialized = True
        state.save()
        log.info("Первый запуск: отправлена сводка, %s объявлений отмечены", len(matched))
        return 0, matched

    # ---------- рассылка
    sent, errors = 0, 0
    for rule, ad in matched:
        rec = state.known(ad)
        drop_from = None
        if opt["mode"] == "send_all":
            pass
        elif rec is None:
            pass                                           # новое объявление
        elif rec.get("p") and rec["p"] - ad["price_eur"] >= opt["min_drop"]:
            drop_from = rec["p"]                           # цена снизилась
        else:
            if ad["price_eur"] > (rec.get("p") or 0):
                state.remember(ad, sent=False)             # цена выросла — просто запоминаем
            state.touch(ad["id"])
            continue
        if sent >= opt["max_per_run"]:
            continue                                       # остальные — в следующий раз
        try:
            sender.send_ad(ad, rule, drop_from)
        except Exception:  # noqa: BLE001
            log.exception("Не отправилось объявление %s", ad["id"])
            errors += 1
            if errors >= 3 and sent == 0:
                log.error("Telegram отклоняет все сообщения — проверьте TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID")
                break
            continue
        state.remember(ad)
        sent += 1
        sender.pause()                                     # лимит Telegram: ~1 сообщение в секунду в чат

    left = sum(1 for _, ad in matched if state.known(ad) is None)
    if left:
        log.info("Ещё %s новых объявлений будут отправлены в следующий раз", left)
    state.initialized = True
    state.prune()
    state.ads.setdefault("_meta", meta)
    state.save()
    log.info("Отправлено: %s, ошибок: %s", sent, errors)
    return (1 if errors and not sent else 0), matched   # если ничего не ушло — запуск будет красным


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    opt = options()
    sender = make_sender(opt["dry"])
    if sender is None:
        return 2
    code, _ = check_once(sender, State(), opt)
    return code


if __name__ == "__main__":
    sys.exit(run())
