"""Оценка рынка, фильтры в запросе, избранное, снятые с продажи, вечерняя сводка."""
import bot.main as M
from bot import config as C, evening
from bot.commands import parse_filters, apply_filters, handle_commands
from bot.main import ConsoleSender, summary_text, track_favorites_and_gone, make_ctx
from bot.market import Market, market_line
from bot.state import State
from bot.telegram import build_message


def car(i, price, year=2015, model=560, fuel=161, engine=1.8, km=150000, phone=None):
    return dict(id=str(i), title="", model_id=model, fuel_id=fuel, engine=engine, year=year,
                mileage=km, mileage_km=km, price_eur=price, price_unit="UNIT_EUR", price_raw=price,
                phones=[phone or f"3736900{i:04d}"], images=[], url=f"https://999.md/ru/{i}",
                fuel="Гибрид", transmission="Вариатор")


AURIS = next(r for r in C.RULES if r.key == "auris_hybrid")


def test_market_estimate():
    pool = [car(i, p) for i, p in enumerate([9000, 9500, 10000, 10500, 11000, 9800], start=1)]
    pool.append(car(50, 15000, year=2019))          # другой год — не похожая
    pool.append(car(51, 7000, engine=1.6))          # другой мотор — не похожая
    m = Market(pool)
    me = car(99, 8500)
    est = m.estimate(me)
    assert est["n"] == 6 and 9600 < est["median"] < 10000
    assert est["diff"] < -10 and "дешевле рынка" in market_line(est)
    assert m.estimate(car(98, 8500, model=104)) is None      # мало похожих — без оценки


def test_price_history_line():
    a = car(1, 8500); a.update(price_start=9400, price_changes=1, mileage_km=150000)
    assert "уже снижал цену: 9 400 → 8 500" in build_message(a, AURIS)
    a.update(price_start=850)                                # опечатка продавца (850 → 8500) — не показываем
    assert "снижал" not in build_message(a, AURIS)


def test_filters():
    items = [(AURIS, car(1, 8000, 2014)), (AURIS, car(2, 9500, 2015)), (AURIS, car(3, 10500, 2016))]
    f, _ = parse_filters("Auris 2015+ до 10000")
    assert [a["id"] for _, a in apply_filters(items, f)] == ["2"]
    f, _ = parse_filters("Auris 2014-2016")
    assert len(apply_filters(items, f)) == 3


def test_favorite_button_and_list(tmp_path, capsys):
    st = State(str(tmp_path / "s.json"))
    a = car(7, 9000)
    matched = [(AURIS, a)]
    cq = {"update_id": 1, "callback_query": {"id": "c1", "data": "fav:7", "message": {
        "chat": {"id": 42}, "message_id": 5,
        "reply_markup": {"inline_keyboard": [[{"text": "x", "url": "u"}, {"text": "⭐", "callback_data": "fav:7"}]]}}}}
    ctx = make_ctx(st, matched, {"chat_id": "42"})
    handle_commands(ConsoleSender([cq]), st, ctx)
    assert "7" in st.favs and st.favs["7"]["n"] == AURIS.name
    out = capsys.readouterr().out
    assert "Добавлено в избранное" in out and "В избранном" in out
    handle_commands(ConsoleSender([{"update_id": 2, "message": {"chat": {"id": 42}, "text": "избранное"}}]), st, ctx)
    assert "Избранное</b>: 1" in capsys.readouterr().out


def test_favorite_price_drop_and_gone(tmp_path, capsys, monkeypatch):
    st = State(str(tmp_path / "s.json"))
    a, b = car(7, 9000), car(8, 9900)
    for ad in (a, b):
        st.remember(ad, name=AURIS.name)
        st.toggle_fav(ad["id"], ad, AURIS.name)
    st.remember(car(9, 8000), name=AURIS.name)                # просто присланное, потом снято
    a2 = dict(a, price_eur=8700)                              # избранное подешевело на 300
    monkeypatch.setattr(M, "fetch_states", lambda ids: {i: ("AD_STATE_REMOVED", None) for i in ids})
    track_favorites_and_gone(ConsoleSender(), st, [a2], [(AURIS, a2)])
    out = capsys.readouterr().out
    assert "Цена снижена" in out and "Снято с продажи" in out          # избранное 8 снято — сразу сообщение
    assert st.favs["7"]["p"] == 8700
    assert st.ads["8"].get("gone") and st.ads["9"].get("gone")
    gone = st.day_stats(evening.today())["gone"]
    assert {g["id"] for g in gone} == {"8", "9"}
    text = evening.evening_text(st, [(AURIS, a2)])
    assert "Итоги дня" in text and "Снято с продажи из присланных вам: <b>2</b>" in text


def test_gone_not_rechecked_within_hour(tmp_path, monkeypatch):
    st = State(str(tmp_path / "s.json"))
    st.remember(car(9, 8000), name="x")
    calls = []
    monkeypatch.setattr(M, "fetch_states", lambda ids: calls.append(list(ids)) or {i: ("AD_STATE_PUBLIC", 8000) for i in ids})
    track_favorites_and_gone(ConsoleSender(), st, [], [])
    track_favorites_and_gone(ConsoleSender(), st, [], [])
    assert calls == [["9"]] and not st.ads["9"].get("gone")
