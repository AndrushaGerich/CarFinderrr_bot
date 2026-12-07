"""Настройки бота и правила отбора моделей.

Правила взяты из документов проекта:
«Подбор авто до 10000 евро - полный список по местам» и «Бот для поиска авто - ТЗ и решения».
Чтобы поменять условия, правьте этот файл.
"""
from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------- базовые условия
MAX_PRICE_EUR = 11_000
MIN_YEAR_DEFAULT = 2010          # если у модели не указан свой год
MAX_MILEAGE_KM = 200_000
USD_TO_EUR = 0.86                # для редких объявлений с ценой в долларах
MDL_TO_EUR = 0.051               # для объявлений в леях
# пробег не указан (заглушка «1», «2») и не найден в тексте: False — не присылать, True — присылать с пометкой
SEND_UNKNOWN_MILEAGE = True

# ---------------------------------------------------------------- 999.md
GRAPHQL_URL = "https://999.md/graphql"
CARS_SUBCATEGORY = 659
AD_URL = "https://999.md/ru/{id}"
IMAGE_URL = "https://i.simpalsmedia.com/999.md/BoardImages/900x900/{name}"

# id полей объявления на 999.md
F = dict(
    offer_type=1, price=2, region=7, text=13, images=14, phones=16, year=19,
    brand=20, model=21, transmission=101, body=102, mileage=104, power=107,
    drive=108, fuel=151, registration=775, author=795, origin=1763,
    generation=2095, engine=2553,
)

# значения полей
OFFER_SELL = 776
TR_AUTO, TR_CVT, TR_ROBOT, TR_MANUAL = 16, 1051, 1054, 4
FUEL_PETROL, FUEL_HYBRID, FUEL_PHEV, FUEL_MILD = 10, 161, 22987, 43424
FUEL_GAS = {3, 159}              # газ/бензин (пропан, метан)
BODY_SEDAN = 6
DRIVE_FWD = 5
ORIGIN_EU, ORIGIN_USA = 29677, 29678

AUTO_OR_CVT = frozenset({TR_AUTO, TR_CVT})
AUTO_CVT_ROBOT = frozenset({TR_AUTO, TR_CVT, TR_ROBOT})
# у гибридов Toyota/Lexus/Ford/Honda только e-CVT; «Робот» в объявлении — ошибка продавца
HYBRID_TR = AUTO_CVT_ROBOT

# ---------------------------------------------------------------- тексты-отсевы
# ГБО — отсев для всех моделей
GAS_RE = (r"\bгбо\b|\bгаз\b|газ[\s/-]*бензин|бензин[\s/-]*газ|пропан|метан|\blpg\b|\bgpl\b|"
          r"gaz[\s/-]*benzin|benzin\w*[\s/-]*gaz|газов\w* оборуд")
# DSG у VW / Skoda (на 999 его почти всегда отмечают как «Автомат»)
DSG_RE = r"\bdsg\b|\bдсг\b|робот|\bdq\s?200\b|\bdq\s?250\b|\bdq\s?381\b"
# прямой впрыск, турбо, роботы DCT у Hyundai / Kia
GDI_RE = r"\bt?-?gdi\b|\bgdi\b|турбо|\bturbo\b|\bt-?gdi\b|\bdct\b|робот"
# упоминание 6-ступенчатого автомата
SIX_SPEED_RE = r"6[\s-]*(ст|ступ|speed|скор|auto|акпп|at\b)|шести\s*ступ"


@dataclass(frozen=True)
class Variant:
    """Разрешённая версия: годы, топливо, объём мотора."""
    years: tuple                               # (min, max); max=None — без ограничения
    fuels: frozenset
    engines: Optional[frozenset] = None        # объёмы в литрах; None — не проверять


@dataclass(frozen=True)
class Rule:
    key: str
    place: int                                 # 1, 2, 3
    name: str                                  # как в списке
    model_ids: tuple                           # id моделей на 999.md
    variants: tuple
    transmissions: frozenset = AUTO_OR_CVT
    drive: Optional[int] = None                # только этот привод
    body: Optional[int] = None                 # только этот кузов
    reject_origin: frozenset = frozenset()     # происхождение, которое не подходит
    reject_text: Optional[str] = None          # regex: если найдено в тексте — отсев
    six_speed_before: Optional[int] = None     # до этого года нужен явный 6-ст. автомат в тексте
    extra_reject: tuple = ()                   # [(fuel|None, engine|None, (y1,y2), origin|None)] — точечные запреты
    notes: str = ""                            # «на что обратить внимание»
    check: str = ""                            # что уточнить у продавца


def V(y1, y2, fuels, engines=None):
    return Variant((y1, y2), frozenset(fuels), frozenset(engines) if engines else None)


P, H, PH = FUEL_PETROL, FUEL_HYBRID, FUEL_PHEV
# у Toyota/Lexus/Ford/Honda тех лет нет мягких и подключаемых (кроме Fusion Energi) версий:
# «Мягкий гибрид» / «Плагин-гибрид» в объявлении — ошибка продавца, это обычный гибрид
HX = (FUEL_HYBRID, FUEL_PHEV, FUEL_MILD)

RULES: tuple = (
    # ------------------------------------------------------------ 🥇 первое место
    Rule("auris_hybrid", 1, "Toyota Auris Hybrid", (560,), (V(2010, 2018, HX, [1.8]),),
         transmissions=HYBRID_TR,
         notes="Высоковольтная батарея (диагностика по блокам), помпа, клапан EGR, вентилятор "
               "охлаждения батареи. Лучше 2013+. Универсал Touring Sports самый практичный"),
    Rule("camry_hybrid", 1, "Toyota Camry Hybrid (XV50)", (104,), (V(2012, 2017, HX, [2.5]),),
         transmissions=HYBRID_TR,
         notes="Батарея, помпа охлаждения инвертора. Обычно из США — VIN по Carfax и аукционам. "
               "Багажник меньше из-за батареи"),
    Rule("es300h", 1, "Lexus ES 300h", (461,), (V(2013, 2018, HX, [2.5]),),
         transmissions=HYBRID_TR,
         notes="Батарея, помпа охлаждения инвертора. Обычно из США — VIN по Carfax и аукционам. "
               "Багажник меньше из-за батареи"),
    Rule("ioniq_hybrid", 1, "Hyundai Ioniq Hybrid / Plug-in", (22418,), (V(2017, 2021, [H, PH], [1.6]),),
         transmissions=AUTO_CVT_ROBOT,
         notes="Батарея, робот без рывков при трогании, нагар на клапанах (прямой впрыск). Чаще из США"),
    Rule("ct200h", 1, "Lexus CT 200h", (12453,), (V(2011, 2017, HX, [1.8]),),
         transmissions=HYBRID_TR,
         notes="Батарея, EGR. Жёсткая подвеска, маленький багажник"),
    Rule("corolla_e170", 1, "Toyota Corolla (E170)", (66,), (V(2013, 2018, [P], [1.6, 1.8]),),
         notes="Замена масла в вариаторе каждые 60 тыс. км, помпа, расход масла. Если из США — проверка VIN",
         check="Коробка — вариатор (у некоторых американских 2014 г. бывает 4-ст. автомат)"),
    Rule("mazda3_bm", 1, "Mazda 3 (BM)", (379,), (V(2013, 2018, [P], [2.0]),),
         notes="Нагар на клапанах (неровный холостой ход), аккумулятор для i-stop, экран Mazda Connect, "
               "подвеска, ржавчина у машин из США и Канады"),

    # ------------------------------------------------------------ 🥈 второе место
    Rule("fusion_hybrid", 2, "Ford Fusion Hybrid (США)", (400,), (V(2013, 2020, HX, [2.0]),),
         transmissions=HYBRID_TR,
         notes="Батарея и её вентилятор (забивается пылью), история по VIN. Energi (плагин-гибрид) — "
               "маленький багажник. Версии с EcoBoost не брать"),
    Rule("niro_hybrid", 2, "Kia Niro Hybrid / Plug-in", (22377,), (V(2017, 2021, [H, PH], [1.6]),),
         transmissions=AUTO_CVT_ROBOT,
         notes="Батарея, работа робота, нагар на клапанах"),
    Rule("insight3", 2, "Honda Insight (3-е поколение)", (1682,), (V(2019, None, HX, [1.5]),),
         transmissions=HYBRID_TR,
         notes="В бюджете почти только с аукционной историей — проверить характер аварии и качество ремонта"),
    Rule("cx3", 2, "Mazda CX-3", (19316,), (V(2015, None, [P], [2.0]),),
         notes="То же, что у Mazda 3: нагар на клапанах, аккумулятор i-stop, ржавчина у машин из США. "
               "Тесный задний ряд"),
    Rule("mazda6_gj", 2, "Mazda 6 (GJ)", (147,), (V(2013, None, [P], [2.0, 2.5]),),
         notes="То же, что у Mazda 3. 2.0 экономичнее (~7 л), 2.5 — 8–9 л"),
    Rule("civic", 2, "Honda Civic", (166,), (V(2012, 2015, [P], [1.8]), V(2016, None, [P], [2.0])),
         notes="Масло в вариаторе каждые 40–50 тыс. км, конденсатор кондиционера (Civic 10)"),
    Rule("avensis_t27", 2, "Toyota Avensis (T27)", (48,), (V(2009, 2018, [P], [1.6, 1.8, 2.0]),),
         notes="Расход масла у моторов 2009–2011"),
    Rule("accord", 2, "Honda Accord", (163,), (V(2014, 2017, HX, [2.0]), V(2013, 2017, [P], [2.4])),
         transmissions=HYBRID_TR,
         notes="Масло в вариаторе у 2.4"),
    Rule("jetta_us", 2, "VW Jetta (США)", (75,), (V(2016, 2018, [P], [1.4]),),
         reject_origin=frozenset({ORIGIN_EU}), reject_text=DSG_RE,
         notes="Утечки охлаждающей жидкости (помпа, термостат), история по VIN",
         check="Коробка — классический 6-ст. автомат, не DSG"),
    Rule("chr", 2, "Toyota C-HR", (22240,), (V(2017, None, HX, [1.8]), V(2017, None, [P], [2.0])),
         transmissions=HYBRID_TR,
         notes="Батарея у гибрида, масло в вариаторе. Гибрид вписывается в бюджет на пределе"),
    Rule("hrv", 2, "Honda HR-V", (217,), (V(2016, None, [P], [1.8]),),
         notes="Масло в вариаторе каждые 40–50 тыс. км"),

    # ------------------------------------------------------------ 🥉 третье место
    Rule("rapid", 3, "Skoda Rapid", (12490,), (V(2012, 2019, [P], [1.6]),), reject_text=DSG_RE,
         notes="Только 1.6 MPI + 6-ст. автомат",
         check="Коробка — классический автомат, не DSG"),
    Rule("polo_sedan", 3, "VW Polo седан", (178,), (V(2010, None, [P], [1.6]),),
         body=BODY_SEDAN, reject_text=DSG_RE,
         notes="Только 1.6 MPI + 6-ст. автомат (~7 л)",
         check="Коробка — классический автомат, не DSG"),
    Rule("rio_solaris_accent", 3, "Kia Rio / Hyundai Solaris / Accent", (131, 12585, 227),
         (V(2010, None, [P], [1.4, 1.6]),), reject_text=GDI_RE, six_speed_before=2017,
         extra_reject=((None, 1.6, (2012, 2017), ORIGIN_USA),),   # американский Rio/Accent 1.6 GDI
         notes="Эндоскопия цилиндров (задиры), катализатор. Лучше 2017+",
         check="6-ст. автомат, не 4-ст."),
    Rule("elantra_us", 3, "Hyundai Elantra (США, AD)", (304,), (V(2016, 2020, [P], [2.0]),),
         reject_text=GDI_RE,
         notes="Эндоскопия цилиндров, катализатор; у версий с ключом нет иммобилайзера"),
    Rule("i30", 3, "Hyundai i30", (709,), (V(2012, 2017, [P], [1.4, 1.6]),), reject_text=GDI_RE,
         notes="Эндоскопия цилиндров, катализатор",
         check="Мотор MPI (не GDI), коробка 6-ст. автомат (не DCT)"),
    Rule("golf", 3, "VW Golf", (83,), (V(2010, 2012, [P], [1.6]), V(2015, None, [P], [1.6])),
         reject_text=DSG_RE,
         notes="Стук поршней на холодную у 1.6 MPI 2013–2015",
         check="Коробка — классический автомат Aisin, не DSG"),
    Rule("octavia", 3, "Skoda Octavia", (190,), (V(2010, None, [P], [1.6]),), reject_text=DSG_RE,
         notes="Только 1.6 MPI + 6-ст. автомат (~8 л)",
         check="Коробка — классический автомат, не DSG"),
    Rule("passat_us", 3, "VW Passat (США)", (117,), (V(2014, None, [P], [1.8]),),
         reject_origin=frozenset({ORIGIN_EU}), reject_text=DSG_RE,
         notes="1.8 TSI + 6-ст. автомат (7,5–8 л)",
         check="Американская версия с классическим автоматом, не европейский B7 с DSG"),
    Rule("cx5", 3, "Mazda CX-5", (12498,), (V(2012, None, [P], [2.0]),), drive=DRIVE_FWD,
         notes="Только 2.0 с передним приводом (7,5–8 л)"),
)

ALL_MODEL_IDS = sorted({m for r in RULES for m in r.model_ids})
PLACE_EMOJI = {1: "🥇", 2: "🥈", 3: "🥉"}
