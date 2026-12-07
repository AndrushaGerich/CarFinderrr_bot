"""Режим для своего сервера (VPS): бот работает постоянно.

- На сообщения («Toyota», «ещё», /start) отвечает сразу — через «длинный опрос» Telegram.
- 999.md проверяет каждые CHECK_INTERVAL секунд (по умолчанию 300 = 5 минут).

Запуск: python -m bot.daemon  (на сервере — как служба systemd, см. deploy/install.sh)
Переменные окружения — те же, что у bot.main, плюс:
  CHECK_INTERVAL — как часто проверять 999.md, в секундах (по умолчанию 300, минимум 60)
  STATE_PATH     — где хранить состояние (по умолчанию state/seen.json)
"""
import logging
import os
import signal
import sys
import time

from .commands import handle_commands
from .main import check_once, make_sender, options, summary_text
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
    state = State(os.environ.get("STATE_PATH") or DEFAULT_PATH)

    try:
        sender.send_text("🖥 Бот запущен на сервере: новые объявления — каждые "
                         f"{interval // 60} мин, ответы на сообщения — сразу.")
    except Exception:  # noqa: BLE001
        log.exception("Не удалось отправить сообщение о запуске — проверьте токен и chat_id")

    matched, last_check, errors_in_row = [], 0.0, 0
    while not _stop:
        try:
            # 1) пора проверять 999.md?
            if time.time() - last_check >= interval:
                last_check = time.time()
                _, fresh = check_once(sender, state, opt, with_commands=False)
                if fresh is not None:
                    matched = fresh
            # 2) ждём сообщения до 25 с (или меньше, если скоро следующая проверка)
            wait = int(max(1, min(25, interval - (time.time() - last_check))))
            offset = state.ads.setdefault("_meta", {}).get("upd", 0) + 1
            updates = sender.get_updates(offset, wait=wait)
            if updates:
                handle_commands(sender, state, matched, summary_text, opt["chat_id"], updates=updates)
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
