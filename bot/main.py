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
from . import evening
from .commands import handle_commands
from .rules import match
from .source_999 import fetch_ads, fetch_states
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
        for row in (reply_markup or {}).get("inline_keyboard", []):
            print("   [" + "] [".join(b["text"] for b in row) + "]")

    def get_updates(self, offset, wait=0):
        if wait:
            time.sleep(min(wait, 1))      # без Telegram — просто не крутиться вхолостую
        return [u for u in self.updates if u["update_id"] >= offset]

    @staticmethod
    def pause():
        pass

    def answer_callback(self, callback_id, text):
        print("\n=== ОТВЕТ НА КНОПКУ ===\n" + text)

    def edit_keyboard(self, chat_id, message_id, markup):
        print("\n=== КНОПКИ ОБНОВЛЕНЫ ===\n" + str(markup))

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


def track_favorites_and_gone(sender, state, ads, matched):
    """Избранное: любое снижение цены. Присланные и избранные: снято ли с продажи.
    Пропавшее из выдачи проверяем по id (статус AD_STATE_REMOVED и т.п.), а не по одному отсутствию:
    объявление могло просто сместиться между страницами или подняться в цене выше бюджета."""
    by_id = {a["id"]: a for a in ads}
    rules = {a["id"]: r for r, a in matched}
    now = int(time.time())
    # 1) снижение цены в избранном (объявление на месте)
    for ad_id, fav in state.favs.items():
        ad = by_id.get(ad_id)
        if ad and fav.get("p") and ad["price_eur"] <= fav["p"] - 50 and rules.get(ad_id):
            try:
                sender.send_ad(ad, rules[ad_id], price_drop_from=fav["p"])
                sender.pause()
            except Exception:  # noqa: BLE001
                log.exception("Не отправилось снижение цены в избранном %s", ad_id)
            fav["p"] = ad["price_eur"]
            state.remember(ad, name=rules[ad_id].name)       # чтобы обычная проверка не прислала то же ещё раз
            state.day_stats(evening.today())["drops"] += 1
    # 2) кого не видно в выдаче — проверить статус (не чаще раза в час на объявление)
    tracked = {k for k, v in state.ads.items() if k != "_meta" and v.get("t") and not v.get("gone")}
    tracked |= {k for k in state.favs if not state.ads.get(k, {}).get("gone")}
    absent = [k for k in tracked if k not in by_id and now - state.ads.get(k, {}).get("chk", 0) > 3600]
    if not absent:
        return
    for ad_id, (st, price) in fetch_states(absent).items():
        rec = state.ads.setdefault(ad_id, {"t": 0})
        rec["chk"] = now
        fav = state.favs.get(ad_id)
        if st == "AD_STATE_PUBLIC":
            if fav and price and fav.get("p") and price <= fav["p"] - 50:
                sender.send_text(f"📉 <b>Избранное: цена снижена</b> {fav.get('n', '')} {fav.get('y', '')}: "
                                 f"{fav['p']:,.0f} → {price:,.0f} €\n{C.AD_URL.format(id=ad_id)}".replace(",", " "))
                fav["p"] = price
            if price:
                rec["p"] = round(price)
            continue
        rec["gone"] = now
        evening.record_gone(state, ad_id, rec)
        if fav:
            sender.send_text(f"❌ <b>Снято с продажи</b> (избранное): {fav.get('n', '')} {fav.get('y', '')}, "
                             f"{(fav.get('p') or 0):,.0f} €\n{C.AD_URL.format(id=ad_id)}".replace(",", " "))
        log.info("Снято с продажи: %s", ad_id)


# модели, добавленные 09.12.2026 — для первого запуска после обновления (раньше список не запоминался)
ADDED_2026_12_09 = {"prius_plus", "yaris_hybrid", "mazda2_dj", "cmax_hybrid", "mkz_hybrid", "is300h",
                    "sonata_optima_hybrid", "auris_petrol", "corolla_e150", "jazz_fit", "vitara", "fabia",
                    "ceed", "cerato_forte", "soul", "creta", "yaris_petrol"}


def announce_new_rules(sender, state, matched):
    keys_now = sorted(r.key for r in C.RULES)
    old = state.meta.get("rule_keys")
    if old == keys_now:
        return
    if old is None:
        old = [k for k in keys_now if k not in ADDED_2026_12_09]
    new_keys = set(keys_now) - set(old)
    state.meta["rule_keys"] = keys_now
    if not new_keys:
        return
    fresh = [(r, a) for r, a in matched if r.key in new_keys and state.known(a) is None]
    for rule, ad in fresh:
        state.remember(ad, sent=False, name=rule.name)
    counts = collections.Counter(r for r, _ in fresh)
    lines = [f"🆕 <b>Список моделей обновлён</b>: добавлено {len(new_keys)}, по ним сейчас "
             f"<b>{len(fresh)}</b> объявлений.", ""]
    for rule in C.RULES:
        if rule.key in new_keys:
            lines.append(f"{C.PLACE_EMOJI[rule.place]} {rule.name} — {counts.get(rule, 0)}")
    lines += ["", "По одному их присылать не буду. Смотрите через <b>💶 По цене</b> или напишите модель, "
                  "например <code>Yaris</code>. Новые объявления по этим моделям буду присылать как обычно."]
    try:
        sender.send_text("\n".join(lines))
    except Exception:  # noqa: BLE001
        log.exception("Не отправилась сводка по новым моделям")
    log.info("Новые модели: %s, отмечено %s объявлений", sorted(new_keys), len(fresh))


def check_once(sender, state, opt, with_commands=True, market=None):
    """Одна проверка 999.md. Возвращает (код выхода, подходящие, все загруженные).
    market — оценка рынка (bot.market.Market), если есть."""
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
        return 0, None, None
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
    if market is None:                        # без отдельной рыночной выборки — оцениваем по текущей
        from .market import Market
        market = Market(ads)
    for _, ad in matched:
        ad["market"] = market.estimate(ad)

    # ---------- команды боту («Toyota», «Auris», «ещё»…)
    if with_commands:
        handle_commands(sender, state, make_ctx(state, matched, opt))

    # ---------- первый запуск
    if not state.initialized and opt["first_run"] == "summary" and opt["mode"] != "send_all":
        for _, ad in matched:
            state.remember(ad, sent=False)
        sender.send_text(summary_text(matched))
        state.initialized = True
        state.save()
        log.info("Первый запуск: отправлена сводка, %s объявлений отмечены", len(matched))
        return 0, matched, ads

    # ---------- список моделей изменился: объявления по новым моделям — одной сводкой, а не по одному
    announce_new_rules(sender, state, matched)

    # ---------- избранное и снятые с продажи
    try:
        track_favorites_and_gone(sender, state, ads, matched)
    except Exception:  # noqa: BLE001
        log.exception("Ошибка при проверке избранного/снятых")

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
        state.remember(ad, name=rule.name)
        stats = state.day_stats(evening.today())
        stats["drops" if drop_from else "new"] += 1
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
    return (1 if errors and not sent else 0), matched, ads   # если ничего не ушло — запуск будет красным


def make_ctx(state, matched, opt):
    from .market import dynamics_text
    return {"matched": matched, "chat_id": opt["chat_id"], "summary_text": summary_text,
            "evening_text": lambda: evening.evening_text(state, matched),
            "dynamics_text": lambda keys=None: dynamics_text(state.trend, evening.today(), C.RULES, keys)}


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    opt = options()
    sender = make_sender(opt["dry"])
    if sender is None:
        return 2
    code, _, _ = check_once(sender, State(), opt)
    return code


if __name__ == "__main__":
    sys.exit(run())
