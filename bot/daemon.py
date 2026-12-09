"""Режим для своего сервера (VPS): бот работает постоянно.

- На сообщения («Toyota», «ещё», /start) отвечает сразу — через «длинный опрос» Telegram.
- 999.md проверяет каждые CHECK_INTERVAL секунд (по умолчанию 300 = 5 минут).

Запуск: python -m bot.daemon  (на сервере — как служба systemd, см. deploy/install.sh)
Переменные окружения — те же, что у bot.main, плюс:
  CHECK_INTERVAL — как часто проверять 999.md, в секундах (по умолчанию 300, минимум 60)
  STATE_PATH     — где хранить состояние (по умолчанию state/seen.json)
  SUMMARY_HOUR   — во сколько присылать вечернюю сводку, по Кишинёву (по умолчанию 20; -1 — не присылать)
  MARKET_REFRESH — как часто обновлять выборку для оценки рынка, в секундах (по умолчанию 3600)
"""
import logging
import os
import signal
import sys
import time

from . import evening
from .commands import MAIN_KB, handle_commands
from .main import check_once, make_ctx, make_sender, options
from .market import MARKET_MAX_PRICE, Market, snapshot
from .source_999 import fetch_ads
from .state import DEFAULT_PATH, State

log = logging.getLogger("bot.daemon")
_stop = False


def _on_signal(*_):
    global _stop
    _stop = True
    log.info("Получен сигнал остановки, завершаю после текущего шага")


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ["BOT_SERVER"] = "1"
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    opt = options()
    sender = make_sender(opt["dry"])
    if sender is None:
        return 2
    interval = max(60, int(os.environ.get("CHECK_INTERVAL", "300")))
    summary_hour = int(os.environ.get("SUMMARY_HOUR", "20"))
    market_every = max(600, int(os.environ.get("MARKET_REFRESH", "3600")))
    state = State(os.environ.get("STATE_PATH") or DEFAULT_PATH)
    if hasattr(sender, "with_fav"):
        sender.with_fav = True
        sender.is_fav = lambda ad_id: ad_id in state.favs

    try:
        sender.send_text("🖥 Бот запущен на сервере: новые объявления — каждые "
                         f"{interval // 60} мин, ответы на сообщения — сразу. /help — что я умею.",
                         reply_markup=MAIN_KB)
    except Exception:  # noqa: BLE001
        log.exception("Не удалось отправить сообщение о запуске — проверьте токен и chat_id")

    market, market_at = Market(), 0.0
    matched, last_check, errors_in_row = [], 0.0, 0
    while not _stop:
        try:
            # 1) раз в час — выборка до 20 000 € для оценки «дешевле/дороже рынка»
            if time.time() - market_at >= market_every:
                market_at = time.time()
                try:
                    pool = fetch_ads(max_price=MARKET_MAX_PRICE, max_pages=60)
                    market.update(pool)
                    state.add_snapshot(evening.today(), snapshot(pool))      # для динамики цен
                    state.save()
                    log.info("Рынок обновлён: %s машин", market.size)
                except Exception:  # noqa: BLE001
                    log.exception("Не удалось обновить рынок, оставляю прежнюю выборку")
            # 2) пора проверять 999.md?
            if time.time() - last_check >= interval:
                last_check = time.time()
                _, fresh, _ = check_once(sender, state, opt, with_commands=False,
                                         market=market if market.size else None)
                if fresh is not None:
                    matched = fresh
            # 3) вечерняя сводка
            if summary_hour >= 0 and matched and evening.summary_due(state, summary_hour):
                sender.send_text(evening.evening_text(state, matched))
                state.day_stats(evening.today())["sent_summary"] = True
                state.save()
            # 4) ждём сообщения до 25 с (или меньше, если скоро следующая проверка)
            wait = int(max(1, min(25, interval - (time.time() - last_check))))
            offset = state.meta.get("upd", 0) + 1
            updates = sender.get_updates(offset, wait=wait)
            if updates:
                handle_commands(sender, state, make_ctx(state, matched, opt), updates=updates)
                state.save()
            errors_in_row = 0
        except Exception:  # noqa: BLE001
            errors_in_row += 1
            log.exception("Ошибка в основном цикле (%s подряд)", errors_in_row)
            time.sleep(min(300, 10 * errors_in_row))   # сеть пропала — подождать и продолжить
    state.save()
    log.info("Остановлен")
    return 0


if __name__ == "__main__":
    sys.exit(run())
