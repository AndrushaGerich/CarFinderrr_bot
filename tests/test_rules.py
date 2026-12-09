"""Проверки фильтра на типовых случаях из ТЗ."""
from bot import config as C
from bot.rules import match, mentions, engine_from_text, normalize_mileage
from bot.telegram import build_message, build_keyboard, fmt_phone

MODEL = {"auris": 560, "camry": 104, "es": 461, "ioniq": 22418, "corolla": 66, "mazda3": 379,
         "fusion": 400, "niro": 22377, "insight": 1682, "civic": 166, "avensis": 48, "accord": 163,
         "jetta": 75, "prius": 160, "yaris": 169, "fit": 24837, "vitara": 492, "ceed": 261, "soul": 855, "golf": 83, "octavia": 190, "rapid": 12490, "polo": 178, "rio": 131,
         "solaris": 12585, "elantra": 304, "passat": 117, "cx5": 12498, "focus": 999999}


def ad(model, year=2016, engine=1.8, fuel=C.FUEL_HYBRID, tr=C.TR_CVT, km=150_000, price=9000, **kw):
    a = dict(id="1", title="", model_id=MODEL[model], year=year, engine=engine, fuel_id=fuel,
             fuel="Гибрид", transmission_id=tr, transmission="Вариатор", mileage=km, price_eur=price,
             price_unit="UNIT_EUR", price_raw=price, drive_id=C.DRIVE_FWD, body_id=C.BODY_SEDAN,
             origin_id=None, text="", phones=["37369123456"], images=[], url="https://999.md/ru/1")
    a.update(kw)
    return a


def ok(a):
    rule, reason = match(a)
    return reason is None


def test_auris_hybrid_ok():
    assert ok(ad("auris"))


def test_manual_never():
    assert not ok(ad("auris", tr=C.TR_MANUAL))


def test_price_placeholder():
    assert not ok(ad("auris", price=999))

def test_price_mileage_limits():
    assert not ok(ad("auris", price=11_001))
    assert ok(ad("auris", price=11_000))
    assert not ok(ad("auris", km=200_001))


def test_mileage_in_thousands():
    assert ok(ad("auris", km=180))          # «180» = 180 тыс.
    assert not ok(ad("auris", km=288))      # 288 тыс. — больше лимита
    assert ok(ad("auris", km=1))            # заглушка: присылаем с пометкой «уточнить»
    assert ok(ad("auris", km=1, text="Пробег 145 000 км, родной"))


def test_model_not_in_list():
    assert not ok(ad("focus"))


def test_years_from_list():
    assert ok(ad("avensis", year=2009, engine=2.0, fuel=C.FUEL_PETROL))   # исключение: Avensis с 2009
    assert not ok(ad("corolla", year=2009, engine=1.6, fuel=C.FUEL_PETROL))  # E150 — с 2010
    assert not ok(ad("ioniq", year=2016, engine=1.6))                       # Ioniq — с 2017


def test_vw_group_only_16_mpi():
    assert ok(ad("octavia", year=2015, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))
    assert not ok(ad("octavia", year=2015, engine=1.4, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))  # DSG
    assert not ok(ad("octavia", year=2015, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_ROBOT))
    assert not ok(ad("octavia", year=2015, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO, text="Коробка DSG"))
    assert ok(ad("octavia", year=2015, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO,
                 text="Классический автомат, не DSG"))


def test_golf_years():
    assert ok(ad("golf", year=2011, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))
    assert not ok(ad("golf", year=2013, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))
    assert ok(ad("golf", year=2016, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))


def test_polo_only_sedan():
    assert ok(ad("polo", year=2015, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))
    assert not ok(ad("polo", year=2015, engine=1.6, fuel=C.FUEL_PETROL, tr=C.TR_AUTO, body_id=27))


def test_jetta_passat_any_origin():
    j = dict(year=2017, engine=1.4, fuel=C.FUEL_PETROL, tr=C.TR_AUTO)
    assert ok(ad("jetta", origin_id=C.ORIGIN_USA, **j))
    assert ok(ad("jetta", origin_id=C.ORIGIN_EU, **j))                   # происхождение не важно
    assert not ok(ad("jetta", **dict(j, text="коробка DSG")))
    assert not ok(ad("jetta", origin_id=C.ORIGIN_USA, **dict(j, fuel=C.FUEL_HYBRID)))   # Jetta Hybrid = DSG
    assert ok(ad("passat", year=2015, engine=1.8, fuel=C.FUEL_PETROL, tr=C.TR_AUTO, origin_id=C.ORIGIN_EU))
    assert not ok(ad("passat", year=2015, engine=2.5, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))


def test_robot_only_ioniq_niro_and_hybrid_mislabels():
    assert ok(ad("ioniq", year=2018, engine=1.6, tr=C.TR_ROBOT))
    assert ok(ad("niro", year=2018, engine=1.6, tr=C.TR_ROBOT))
    assert ok(ad("auris", tr=C.TR_ROBOT))                     # у Auris Hybrid только e-CVT
    assert not ok(ad("mazda3", year=2015, engine=2.0, fuel=C.FUEL_PETROL, tr=C.TR_ROBOT))


def test_cx5_fwd_only():
    base = dict(year=2014, engine=2.0, fuel=C.FUEL_PETROL, tr=C.TR_AUTO)
    assert ok(ad("cx5", **base))
    assert not ok(ad("cx5", drive_id=17, **base))
    assert not ok(ad("cx5", **dict(base, engine=2.5)))


def test_civic_variants():
    p = C.FUEL_PETROL
    assert ok(ad("civic", year=2013, engine=1.8, fuel=p, tr=C.TR_AUTO))
    assert ok(ad("civic", year=2017, engine=2.0, fuel=p, tr=C.TR_CVT))
    assert not ok(ad("civic", year=2017, engine=1.5, fuel=p, tr=C.TR_CVT))   # 1.5 Turbo
    assert not ok(ad("civic", year=2013, engine=1.3, fuel=C.FUEL_HYBRID))    # старый Civic Hybrid


def test_insight_only_third_gen():
    assert ok(ad("insight", year=2019, engine=1.5))
    assert not ok(ad("insight", year=2012, engine=1.3))


def test_fusion_hybrid_and_energi_not_ecoboost():
    assert ok(ad("fusion", year=2015, engine=2.0))
    assert ok(ad("fusion", year=2015, engine=2.0, fuel=C.FUEL_PHEV))
    assert not ok(ad("fusion", year=2015, engine=1.5, fuel=C.FUEL_PETROL, tr=C.TR_AUTO))


def test_rio_six_speed_and_gdi():
    p = C.FUEL_PETROL
    assert ok(ad("rio", year=2018, engine=1.4, fuel=p, tr=C.TR_AUTO))
    a = ad("rio", year=2015, engine=1.6, fuel=p, tr=C.TR_AUTO)                # 6-ст. не указан — с пометкой
    assert ok(a) and any("6-ступенчатый" in w for w in a["warnings"])
    a = ad("solaris", year=2015, engine=1.6, fuel=p, tr=C.TR_AUTO, text="АКПП 6-ступенчатая")
    assert ok(a) and not a["warnings"]
    assert ok(ad("rio", year=2015, engine=1.6, fuel=p, tr=C.TR_AUTO, origin_id=C.ORIGIN_USA))
    assert not ok(ad("rio", year=2018, engine=1.4, fuel=p, tr=C.TR_AUTO, text="мотор GDI"))


def test_gas():
    assert not ok(ad("auris", fuel=3))
    assert not ok(ad("auris", text="Стоит ГБО 4 поколения"))
    assert ok(ad("auris", text="Без ГБО, никогда не было газа"))
    assert ok(ad("auris", text='рядом с заправкой "Domenic Gaz"'))


def test_engine_from_text():
    assert engine_from_text("Мотор 1.6 MPI, автомат") == 1.6
    assert engine_from_text("1.6 или 1.8") is None
    assert ok(ad("octavia", year=2015, engine=None, fuel=C.FUEL_PETROL, tr=C.TR_AUTO, text="1.6 MPI автомат"))
    a = ad("octavia", year=2015, engine=None, fuel=C.FUEL_PETROL, tr=C.TR_AUTO, text="")
    assert ok(a) and "подходит только 1.6 л" in a["warnings"][0]          # объём не указан — с пометкой
    a = ad("civic", year=2017, engine=None, fuel=C.FUEL_PETROL, tr=C.TR_CVT, text="")
    assert ok(a) and "2.0 л" in a["warnings"][0]
    assert not ok(ad("golf", year=2016, engine=None, fuel=99, tr=C.TR_AUTO))   # электро — не та версия


def test_message_shows_warnings():
    a = ad("octavia", year=2015, engine=None, fuel=C.FUEL_PETROL, tr=C.TR_AUTO, text="", mileage_km=150000)
    rule, _ = match(a)
    text = build_message(a, rule)
    assert "объём не указан" in text and "❗" in text and "None л" not in text


def test_message_and_buttons():
    a = ad("auris", region="Кишинёв мун.", mileage_km=150000)
    rule, _ = match(a)
    text = build_message(a, rule)
    assert "Auris" in text and "9 000 €" in text and len(text) <= 1024
    kb = build_keyboard(a, "https://x.github.io/car-bot/go.html")
    urls = [b["url"] for row in kb["inline_keyboard"] for b in row]
    assert "https://t.me/+37369123456" in urls
    assert any("to=viber" in u for u in urls) and all(u.startswith("https://") for u in urls)
    assert fmt_phone("37369123456") == "+373 69 123 456"


def test_mentions_negation():
    assert mentions(C.DSG_RE, "коробка робот DSG")
    assert not mentions(C.DSG_RE, "автомат, не робот")


def test_unknown_mileage_message():
    a = ad("auris", km=1, region="Кишинёв мун.")
    rule, reason = match(a)
    assert reason is None and a.get("mileage_unknown")
    assert "пробег не указан" in build_message(a, rule)


def test_plugin_hybrids():
    assert ok(ad("ioniq", year=2018, engine=1.6, fuel=C.FUEL_PHEV))
    assert ok(ad("niro", year=2019, engine=1.6, fuel=C.FUEL_PHEV))
    assert ok(ad("camry", year=2014, engine=2.5, fuel=C.FUEL_PHEV))


def rule_of(a):
    r, reason = match(a)
    return r.key if r and reason is None else None


def test_one_model_several_rules():
    p = C.FUEL_PETROL
    assert rule_of(ad("corolla", year=2016, engine=1.6, fuel=p, tr=C.TR_CVT)) == "corolla_e170"
    assert rule_of(ad("corolla", year=2011, engine=1.6, fuel=p, tr=C.TR_AUTO)) == "corolla_e150"
    assert rule_of(ad("corolla", year=2011, engine=1.6, fuel=p, tr=C.TR_ROBOT)) is None        # MMT
    assert rule_of(ad("auris", year=2015, engine=1.8)) == "auris_hybrid"
    assert rule_of(ad("auris", year=2015, engine=1.6, fuel=p)) == "auris_petrol"
    assert rule_of(ad("auris", year=2015, engine=1.3, fuel=p)) is None                         # 1.33
    assert rule_of(ad("yaris", year=2016, engine=1.5)) == "yaris_hybrid"
    assert rule_of(ad("yaris", year=2016, engine=1.3, fuel=p)) == "yaris_petrol"


def test_new_models():
    p = C.FUEL_PETROL
    assert rule_of(ad("prius", year=2015, engine=1.8)) is None                                  # Prius убран
    assert rule_of(dict(ad("prius", year=2016, engine=1.8), model_id=19922)) is None           # Prius+ убран
    assert rule_of(dict(ad("prius", year=2016, engine=1.5), model_id=21600)) is None           # Prius C убран
    assert rule_of(ad("fit", year=2016, engine=1.5, fuel=p)) == "jazz_fit"
    assert rule_of(ad("fit", year=2016, engine=1.5, fuel=C.FUEL_HYBRID)) is None               # Fit Hybrid (DCT)
    assert rule_of(ad("vitara", year=2017, engine=1.4, fuel=p, tr=C.TR_AUTO)) == "vitara"
    assert rule_of(ad("ceed", year=2015, engine=1.6, fuel=p, tr=C.TR_AUTO, text="мотор GDI")) is None
    assert rule_of(ad("soul", year=2016, engine=2.0, fuel=p, tr=C.TR_AUTO)) is None             # американский 2.0


def test_hybrid_wrong_engine_passes_with_warning():
    a = ad("auris", year=2014, engine=1.4)                      # продавец ошибся: у Auris Hybrid только 1.8
    assert ok(a) and "только 1.8 л" in a["warnings"][0]
    assert not ok(ad("auris", year=2014, engine=1.4, fuel=C.FUEL_PETROL))   # бензиновый 1.4 — нет
    assert ok(ad("auris", year=2014, engine=1.8)) and not ad("auris")["text"]
