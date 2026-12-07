"""Команды боту: прислать всё, что сейчас есть по марке или модели.

Бот на GitHub Actions не работает постоянно, поэтому команды читаются при каждом запуске
по расписанию (раз в ~10 минут) — ответ приходит с такой задержкой.
"""
import logging
import os
import re

from . import config as C

log = logging.getLogger(__name__)
PAGE = 25          # сколько объявлений присылать за один запрос; дальше — «ещё»

# марка -> слова, по которым её узнаём
BRANDS = {
    "Toyota": ["toyota", "тойота", "таета", "тоета"],
    "Lexus": ["lexus", "лексус"],
    "Hyundai": ["hyundai", "хендай", "хюндай", "хундай", "хёндэ", "хендэ"],
    "Kia": ["kia", "киа"],
    "Mazda": ["mazda", "мазда"],
    "Honda": ["honda", "хонда"],
    "Ford": ["ford", "форд"],
    "Volkswagen": ["volkswagen", "vw", "фольксваген", "фольц", "фольк"],
    "Skoda": ["skoda", "шкода"],
}
# правило -> марка и слова модели
MODELS = {
    "auris_hybrid": ("Toyota", ["auris", "аурис"]),
    "camry_hybrid": ("Toyota", ["camry", "камри"]),
    "es300h": ("Lexus", ["es", "es300h", "ес"]),
    "ioniq_hybrid": ("Hyundai", ["ioniq", "ионик", "айоник"]),
    "ct200h": ("Lexus", ["ct", "ct200h", "ст"]),
    "corolla_e170": ("Toyota", ["corolla", "королла", "корола"]),
    "mazda3_bm": ("Mazda", ["3", "mazda3", "мазда3"]),
    "fusion_hybrid": ("Ford", ["fusion", "фьюжн", "фьюжен", "фюжн"]),
    "niro_hybrid": ("Kia", ["niro", "ниро"]),
    "insight3": ("Honda", ["insight", "инсайт"]),
    "cx3": ("Mazda", ["cx-3", "cx3", "сх3", "сх-3"]),
    "mazda6_gj": ("Mazda", ["6", "mazda6", "мазда6"]),
    "civic": ("Honda", ["civic", "цивик", "сивик"]),
    "avensis_t27": ("Toyota", ["avensis", "авенсис"]),
    "accord": ("Honda", ["accord", "аккорд", "акорд"]),
    "jetta_us": ("Volkswagen", ["jetta", "джетта", "джета"]),
    "chr": ("Toyota", ["c-hr", "chr", "схр", "ц-хр"]),
    "hrv": ("Honda", ["hr-v", "hrv", "хрв"]),
    "rapid": ("Skoda", ["rapid", "рапид"]),
    "polo_sedan": ("Volkswagen", ["polo", "поло"]),
    "rio_solaris_accent": ("Kia", ["rio", "рио", "solaris", "солярис", "accent", "акцент"]),
    "elantra_us": ("Hyundai", ["elantra", "элантра"]),
    "i30": ("Hyundai", ["i30", "ай30"]),
    "golf": ("Volkswagen", ["golf", "гольф"]),
    "octavia": ("Skoda", ["octavia", "октавия"]),
    "passat_us": ("Volkswagen", ["passat", "пассат"]),
    "cx5": ("Mazda", ["cx-5", "cx5", "сх5", "сх-5"]),
}
HIDE_WORDS = {"скрыть кнопки", "скрыть", "hide"}
MENU_WORDS = {"menu", "меню", "кнопки"}
MORE_WORDS = {"ещё", "еще", "more", "дальше", "далее"}
ALL_WORDS = {"все", "всё", "all", "список", "сводка"}

def help_text():
    text = ("Напишите <b>марку</b> или <b>модель</b> — пришлю всё подходящее, что сейчас есть на 999.md.\n"
            "Например: <code>Toyota</code>, <code>Auris</code>, <code>Фьюжн</code>, <code>Lexus CT</code>.\n"
            "<code>ещё</code> — следующая порция, <code>сводка</code> — сколько чего есть.\n"
            "/menu — показать кнопки с марками, «Скрыть кнопки» — убрать их.")
    if not os.environ.get("BOT_SERVER"):          # на GitHub Actions ответ не мгновенный
        text += "\n\n⏱ Бот проверяет сообщения раз в ~10 минут, ответ придёт с такой задержкой."
    return text


def _rules_by_brand(brand):
    return [r for r in C.RULES if MODELS.get(r.key, (None,))[0] == brand]


def parse_query(text):
    """Текст -> список правил (моделей) или None, если не понятно."""
    words = re.findall(r"[\w-]+", text.lower())
    if not words:
        return None
    brand = next((b for b, keys in BRANDS.items() if any(w in keys for w in words)), None)
    rest = [w for w in words if not (brand and w in BRANDS[brand])]
    found = []
    for rule in C.RULES:
        r_brand, keys = MODELS.get(rule.key, (None, []))
        if brand and r_brand != brand:
            continue
        # короткие ключи («3», «6», «es», «ct») — только вместе с маркой
        if any(w in keys and (len(w) > 2 or brand) for w in rest):
            found.append(rule)
    if found:
        return found
    if brand:
        return _rules_by_brand(brand)
    return None


def brand_keyboard():
    names = list(BRANDS)
    rows = [names[i:i + 3] for i in range(0, len(names), 3)] + [["Сводка", "Ещё", "Скрыть кнопки"]]
    return {"keyboard": [[{"text": n} for n in row] for row in rows], "resize_keyboard": True,
            "is_persistent": False}


def handle_commands(sender, state, matched, summary_text, allowed_chat, updates=None):
    """Отвечает на новые сообщения боту. Возвращает число отправленных объявлений.
    updates=None — прочитать самому (GitHub Actions); на сервере их передаёт daemon.py."""
    meta = state.ads.setdefault("_meta", {})
    if updates is None:
        try:
            updates = sender.get_updates(meta.get("upd", 0) + 1)
        except Exception as e:  # noqa: BLE001
            log.warning("Не удалось прочитать сообщения боту: %s", e)
            return 0
    sent = 0
    for upd in updates:
        meta["upd"] = max(meta.get("upd", 0), upd["update_id"])
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        if not text or str(msg.get("chat", {}).get("id")) != str(allowed_chat):
            continue                                    # чужие чаты игнорируем
        log.info("Команда: %s", text)
        low = text.lower().lstrip("/")
        if low in ("start", "help", "помощь"):
            sender.send_text(help_text(), reply_markup=brand_keyboard())
            continue
        if low in HIDE_WORDS:
            sender.send_text("Кнопки скрыты. Вернуть — /menu", reply_markup={"remove_keyboard": True})
            continue
        if low in MENU_WORDS:
            sender.send_text("Выберите марку:", reply_markup=brand_keyboard())
            continue
        if low in ALL_WORDS:
            sender.send_text(summary_text(matched, intro=False))
            continue
        if low in MORE_WORDS:
            keys, offset = meta.get("q_rules"), meta.get("q_off", 0)
            if not keys:
                sender.send_text("Сначала напишите марку или модель.")
                continue
            rules = [r for r in C.RULES if r.key in keys]
            label = meta.get("q_label", "")
        else:
            rules = parse_query(text)
            if not rules:
                sender.send_text("Не понял марку или модель 🤔\n\n" + help_text(), reply_markup=brand_keyboard())
                continue
            offset, label = 0, text
        keys = {r.key for r in rules}
        items = [(r, a) for r, a in matched if r.key in keys]
        items.sort(key=lambda x: (x[0].place, x[1]["price_eur"]))
        page = items[offset:offset + PAGE]
        if not items:
            names = ", ".join(r.name for r in rules)
            sender.send_text(f"По запросу «{label}» сейчас ничего подходящего нет.\nИщу среди: {names}.")
            meta.pop("q_rules", None)
            continue
        if not page:
            sender.send_text(f"По «{label}» больше ничего нет — показано всё ({len(items)}).")
            continue
        sender.send_text(f"🔎 <b>{label}</b>: найдено {len(items)}, показываю "
                         f"{offset + 1}–{offset + len(page)} (сначала 🥇, дешевле — выше).")
        for rule, ad in page:
            try:
                sender.send_ad(ad, rule)
                state.remember(ad)
                sent += 1
            except Exception:  # noqa: BLE001
                log.exception("Не отправилось %s", ad["id"])
            sender.pause()
        left = len(items) - offset - len(page)
        if left > 0:
            sender.send_text(f"Ещё {left}. Напишите <b>ещё</b>, чтобы продолжить.")
        meta.update({"q_rules": sorted(keys), "q_off": offset + len(page), "q_label": label})
    return sent
