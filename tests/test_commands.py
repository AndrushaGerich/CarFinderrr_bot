"""Команды боту: распознавание марок/моделей и выдача порциями."""
from bot.commands import parse_query, handle_commands, PAGE
from bot.main import ConsoleSender, summary_text
from bot.state import State
from bot import config as C


def keys(text):
    r = parse_query(text)
    return sorted(x.key for x in r) if r else None


def test_brand_and_model():
    assert "auris_petrol" in keys("Toyota") and "yaris_hybrid" in keys("Toyota") and len(keys("Toyota")) == 10
    assert keys("тойота") == keys("Toyota")
    assert keys("Auris") == ["auris_hybrid", "auris_petrol"]
    assert keys("фьюжн") == ["fusion_hybrid"]
    assert keys("Lexus CT") == ["ct200h"]
    assert keys("Mazda 3") == ["mazda3_bm"]
    assert keys("Mazda") == sorted(["mazda3_bm", "cx3", "mazda6_gj", "cx5", "mazda2_dj"])
    assert keys("солярис") == ["rio_solaris_accent"]
    assert keys("3") is None and keys("привет") is None
    assert keys("Yaris") == ["yaris_hybrid", "yaris_petrol"]
    assert keys("Corolla") == ["corolla_e150", "corolla_e170"]
    assert "sonata_optima_hybrid" in keys("Kia") and "sonata_optima_hybrid" in keys("Hyundai")
    assert "rio_solaris_accent" in keys("Hyundai")
    assert keys("Lincoln") == ["mkz_hybrid"] and keys("Lexus IS") == ["is300h"]


def test_every_rule_searchable():
    from bot.commands import MODELS
    assert {r.key for r in C.RULES} <= set(MODELS)


def fake_ad(i, rule_key, price):
    rule = next(r for r in C.RULES if r.key == rule_key)
    ad = dict(id=str(i), title="", model_id=rule.model_ids[0], year=2015, engine=1.8, mileage_km=150000,
              price_eur=price, price_unit="UNIT_EUR", phones=["37369000000"], images=[], url="u",
              fuel="Гибрид", transmission="Вариатор")
    return rule, ad


def test_handle_pages(tmp_path, capsys):
    matched = [fake_ad(i, "auris_hybrid", 5000 + i) for i in range(PAGE + 5)] + [fake_ad(999, "camry_hybrid", 9000)]
    st = State(str(tmp_path / "s.json"))
    upd = lambda n, t: {"update_id": n, "message": {"chat": {"id": 42}, "text": t}}
    sender = ConsoleSender([upd(1, "/start"), upd(2, "Auris"), upd(3, "ещё"), upd(4, "ещё"),
                            {"update_id": 5, "message": {"chat": {"id": 7}, "text": "Auris"}}])
    ctx = {"matched": matched, "chat_id": "42", "summary_text": summary_text, "evening_text": lambda: "итоги"}
    n = handle_commands(sender, st, ctx)
    out = capsys.readouterr().out
    assert n == PAGE + 5                       # 25 + 5, чужой чат проигнорирован
    assert "найдено 30" in out and "больше ничего нет" in out
    assert st.ads["_meta"]["upd"] == 5
    assert st.known(matched[0][1]) is not None  # показанное не придёт повторно как «новое»
