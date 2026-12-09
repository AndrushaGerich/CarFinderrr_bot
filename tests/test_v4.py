"""Диапазоны цены, кнопки, дни в продаже, динамика, тихое добавление новых моделей."""
import time
from bot import config as C
from bot.commands import handle_commands, in_band, compact_line, MAIN_KB
from bot.main import ConsoleSender, make_ctx, announce_new_rules
from bot.market import snapshot, change, dynamics_text
from bot.state import State
from bot.telegram import build_message, days_text

AURIS = next(r for r in C.RULES if r.key == "auris_hybrid")
YARIS = next(r for r in C.RULES if r.key == "yaris_hybrid")


def car(i, price, year=2015, model=560, engine=1.8, days=10, start=None):
    return dict(id=str(i), title="", model_id=model, fuel_id=161, engine=engine, year=year, mileage=150000,
                mileage_km=150000, price_eur=price, price_unit="UNIT_EUR", price_raw=price, phones=["37369000001"],
                images=[], url=f"https://999.md/ru/{i}", fuel="Гибрид", transmission="Вариатор",
                transmission_id=C.TR_CVT, posted_ts=time.time() - days * 86400 - 60, price_start=start)


def test_bands():
    m = [(AURIS, car(1, 5500)), (AURIS, car(2, 6000)), (AURIS, car(3, 6001)), (AURIS, car(4, 10999))]
    assert [a["id"] for _, a in in_band(m, 0, 6000)] == ["1", "2"]
    assert [a["id"] for _, a in in_band(m, 6000, 7000)] == ["3"]
    assert [a["id"] for _, a in in_band(m, 10000, 11000)] == ["4"]


def test_price_menu_and_list(tmp_path, capsys):
    st = State(str(tmp_path / "s.json"))
    m = [(AURIS, car(i, 6000 + i * 10)) for i in range(1, 40)] + [(YARIS, car(99, 5000, model=169, engine=1.5))]
    ctx = make_ctx(st, m, {"chat_id": "42"})
    msg = lambda n, t: {"update_id": n, "message": {"chat": {"id": 42}, "text": t}}
    cb = lambda n, d: {"update_id": n, "callback_query": {"id": "c", "data": d, "message": {"chat": {"id": 42}, "message_id": 1}}}
    handle_commands(ConsoleSender([msg(1, "💶 По цене")]), st, ctx)
    out = capsys.readouterr().out
    assert "Выберите диапазон" in out
    handle_commands(ConsoleSender([cb(2, "pr:6000:7000")]), st, ctx)
    out = capsys.readouterr().out
    assert "39 шт." in out and "10 дн." in out and "Показать с фото (39)" in out
    n = handle_commands(ConsoleSender([cb(3, "prf:0:6000")]), st, ctx)
    assert n == 1 and "Yaris" in capsys.readouterr().out


def test_keyboard_buttons(tmp_path, capsys):
    st = State(str(tmp_path / "s.json"))
    labels = [b["text"] for row in MAIN_KB["keyboard"] for b in row]
    assert labels == ["💶 По цене", "🔥 Выгодные", "⭐ Избранное", "📊 Сводка", "📋 Итоги", "➡️ Ещё"]
    ctx = make_ctx(st, [(AURIS, car(1, 7000))], {"chat_id": "42"})
    handle_commands(ConsoleSender([{"update_id": 1, "message": {"chat": {"id": 42}, "text": "📊 Сводка"}}]), st, ctx)
    assert "подходит объявлений" in capsys.readouterr().out


def test_days_on_sale_in_message():
    a = car(1, 7000, days=21)
    assert "в продаже 21 день" in build_message(a, AURIS)
    assert days_text(0) == "с сегодня" and days_text(12) == "12 дней"


def test_dynamics():
    pool_old = [car(i, 9000, year=2015) for i in range(5)] + [car(10 + i, 10000, year=2016) for i in range(3)]
    pool_new = [car(i, 8550, year=2015, start=9000) for i in range(5)] + [car(10 + i, 9500, year=2016) for i in range(3)]
    trend = {"2026-12-01": snapshot(pool_old), "2026-12-09": snapshot(pool_new)}
    assert trend["2026-12-09"]["auris_hybrid"]["n"] == 8 and trend["2026-12-09"]["auris_hybrid"]["dr"] == 62
    ch = change(trend, "auris_hybrid", 7, "2026-12-09")
    assert round(ch["pct"]) == -5
    text = dynamics_text(trend, "2026-12-09", C.RULES)
    assert "Toyota Auris Hybrid" in text and "7 дн.: 🔻-5%" in text and "снижали цену 62%" in text
    assert change(trend, "auris_hybrid", 30, "2026-12-09") is None          # истории за 30 дней ещё нет


def test_new_models_announced_once(tmp_path, capsys):
    st = State(str(tmp_path / "s.json"))
    m = [(YARIS, car(1, 7000, model=169, engine=1.5)), (AURIS, car(2, 8000))]
    announce_new_rules(ConsoleSender(), st, m)
    out = capsys.readouterr().out
    assert "Список моделей обновлён" in out and "Toyota Yaris Hybrid / Prius C — 1" in out
    assert st.known(m[0][1]) is not None and st.known(m[1][1]) is None   # Yaris отмечен, Auris — обычным порядком
    announce_new_rules(ConsoleSender(), st, m)
    assert capsys.readouterr().out == ""                                 # второй раз — тишина
