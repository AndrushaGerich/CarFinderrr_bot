"""Команды боту: прислать всё, что сейчас есть по марке или модели.

Бот на GitHub Actions не работает постоянно, поэтому команды читаются при каждом запуске
по расписанию (раз в ~10 минут) — ответ приходит с такой задержкой.
"""
import html
import logging
import os
import re

from . import config as C
from .market import DEAL_PCT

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
    "Lincoln": ["lincoln", "линкольн"],
    "Suzuki": ["suzuki", "сузуки"],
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
    "rio_solaris_accent": (("Kia", "Hyundai"), ["rio", "рио", "solaris", "солярис", "accent", "акцент"]),
    "elantra_us": ("Hyundai", ["elantra", "элантра"]),
    "i30": ("Hyundai", ["i30", "ай30"]),
    "golf": ("Volkswagen", ["golf", "гольф"]),
    "octavia": ("Skoda", ["octavia", "октавия"]),
    "passat_us": ("Volkswagen", ["passat", "пассат"]),
    "cx5": ("Mazda", ["cx-5", "cx5", "сх5", "сх-5"]),
    "prius_plus": ("Toyota", ["prius", "приус", "prius+", "prius-v"]),
    "yaris_hybrid": ("Toyota", ["yaris", "ярис", "prius", "приус", "prius-c"]),
    "yaris_petrol": ("Toyota", ["yaris", "ярис"]),
    "auris_petrol": ("Toyota", ["auris", "аурис"]),
    "corolla_e150": ("Toyota", ["corolla", "королла", "корола"]),
    "mazda2_dj": ("Mazda", ["2", "mazda2", "мазда2"]),
    "cmax_hybrid": ("Ford", ["c-max", "cmax", "с-макс", "смакс", "смакс"]),
    "mkz_hybrid": ("Lincoln", ["mkz", "мкз"]),
    "is300h": ("Lexus", ["is", "is300h", "ис"]),
    "sonata_optima_hybrid": (("Hyundai", "Kia"), ["sonata", "соната", "optima", "оптима"]),
    "jazz_fit": ("Honda", ["jazz", "джаз", "fit", "фит"]),
    "vitara": ("Suzuki", ["vitara", "витара"]),
    "fabia": ("Skoda", ["fabia", "фабия"]),
    "ceed": ("Kia", ["ceed", "сид", "сиид", "proceed", "pro_ceed"]),
    "cerato_forte": ("Kia", ["cerato", "церато", "forte", "форте"]),
    "soul": ("Kia", ["soul", "соул"]),
    "creta": ("Hyundai", ["creta", "крета"]),
}


def _brands_of(rule_key):
    b = MODELS.get(rule_key, ((),))[0]
    return {b} if isinstance(b, str) else set(b)
DYN_WORDS = ("динамика", "dynamics", "тренд")
PRICE_WORDS = {"по цене", "цена", "цены", "price"}
FAV_WORDS = {"избранное", "избранные", "fav", "favorites"}
DAY_WORDS = {"итоги", "итоги дня", "сводка дня"}
DEAL_WORDS = {"выгодные", "выгодно", "дешевле рынка", "deals"}
MORE_WORDS = {"ещё", "еще", "more", "дальше", "далее"}
ALL_WORDS = {"все", "всё", "all", "список", "сводка"}
MAIN_KB = {"keyboard": [[{"text": "💶 По цене"}, {"text": "🔥 Выгодные"}],
                        [{"text": "⭐ Избранное"}, {"text": "📊 Сводка"}, {"text": "📋 Итоги"}],
                        [{"text": "➡️ Ещё"}]],
           "resize_keyboard": True, "is_persistent": True}
PRICE_BANDS = [(0, 6000)] + [(lo, lo + 1000) for lo in range(6000, 11000, 1000)]
LIST_CHUNK = 3500            # Telegram: до 4096 символов в сообщении

def help_text():
    text = ("Напишите <b>марку/модель</b> и, если нужно, <b>год</b> и <b>цену</b> — пришлю всё подходящее, "
            "что сейчас есть на 999.md:\n"
            "• <code>Auris</code> · <code>Toyota Auris 2015</code> · <code>Auris 2014-2016</code>\n"
            "• <code>Fusion 2016+</code> · <code>Lexus CT до 9000</code> · <code>Toyota от 2015 до 10000</code>\n\n"
            "💶 <b>По цене</b> — машины по диапазонам: до 6 000, 6–7 тыс. … 10–11 тыс.\n"
            "<code>ещё</code> — следующие 25\n"
            "<code>выгодные</code> — дешевле рынка на 15% и больше\n"
            "<code>избранное</code> — машины, отмеченные ⭐\n"
            "<code>динамика</code> или <code>динамика Auris</code> — как меняются цены\n"
            "<code>сводка</code> — сколько чего есть сейчас · <code>итоги</code> — итоги дня")
    if not os.environ.get("BOT_SERVER"):          # на GitHub Actions ответ не мгновенный
        text += "\n\n⏱ Бот проверяет сообщения раз в ~10 минут, ответ придёт с такой задержкой."
    return text


def _rules_by_brand(brand):
    return [r for r in C.RULES if brand in _brands_of(r.key)]


_YEAR = r"(?:19|20)\d{2}"
_NUM = r"(?<![\w-])(?:\d{1,3}(?:[ .]\d{3})+|\d+)"


def _to_num(raw, k=False):
    n = int(re.sub(r"\D", "", raw))
    return n * 1000 if k else n


def parse_filters(text):
    """Год и цена из запроса. Возвращает (filters, текст без них).
    filters: {'y1','y2','p1','p2'} — любые могут отсутствовать."""
    t = " " + text.lower().replace("–", "-").replace("—", "-") + " "
    f = {}

    def cut(m):
        nonlocal t
        t = t.replace(m.group(0), " ", 1)

    for m in list(re.finditer(rf"\b({_YEAR})\s*-\s*({_YEAR})\b", t)):           # 2014-2016
        f["y1"], f["y2"] = sorted((int(m.group(1)), int(m.group(2)))); cut(m)
    for m in list(re.finditer(rf"\b({_YEAR})\s*\+", t)):                        # 2015+
        f["y1"] = int(m.group(1)); cut(m)
    for m in list(re.finditer(rf"(?:\bот|\bс|>=?)\s*({_NUM})\s*(к|k|тыс)?\s*(€|eur|евро)?(?=\s|$)", t)):
        n = _to_num(m.group(1), bool(m.group(2)))
        if 1990 <= n <= 2035 and not m.group(2) and not m.group(3):
            f["y1"] = n
        elif n >= 500:
            f["p1"] = n
        cut(m)
    for m in list(re.finditer(rf"(?:\bдо|<=?|\bmax|\bмакс\w*)\s*({_NUM})\s*(к|k|тыс)?\s*(€|eur|евро)?(?=\s|$)", t)):
        n = _to_num(m.group(1), bool(m.group(2)))
        if 1990 <= n <= 2035 and not m.group(2) and not m.group(3):
            f["y2"] = n
        elif n >= 500:
            f["p2"] = n
        cut(m)
    for m in list(re.finditer(rf"({_NUM})\s*(к|k)?\s*(€|eur|евро)(?=\s|$)", t)):  # 9000€ — потолок цены
        f["p2"] = _to_num(m.group(1), bool(m.group(2))); cut(m)
    for m in list(re.finditer(rf"\b({_YEAR})\b", t)):                           # просто год
        f["y1"] = f["y2"] = int(m.group(1)); cut(m)
    return f, t.strip()


def filters_label(f):
    parts = []
    if "y1" in f or "y2" in f:
        if f.get("y1") == f.get("y2"):
            parts.append(f"{f['y1']} г.")
        else:
            parts.append(f"{f.get('y1', '…')}–{f.get('y2', '…')} гг.")
    if "p1" in f or "p2" in f:
        p = (f"от {f['p1']:,} " if "p1" in f else "") + (f"до {f['p2']:,} " if "p2" in f else "")
        parts.append(p.replace(",", " ") + "€")
    return ", ".join(parts)


def apply_filters(items, f):
    out = []
    for rule, ad in items:
        y, p = ad.get("year") or 0, ad.get("price_eur") or 0
        if (y < f.get("y1", 0) or y > f.get("y2", 9999) or p < f.get("p1", 0) or p > f.get("p2", 10**9)):
            continue
        out.append((rule, ad))
    return out


def parse_query(text):
    """Текст -> список правил (моделей) или None, если не понятно. Год и цену сюда не передавать."""
    words = re.findall(r"[\w-]+", text.lower())
    if not words:
        return None
    brand = next((b for b, keys in BRANDS.items() if any(w in keys for w in words)), None)
    rest = [w for w in words if not (brand and w in BRANDS[brand])]
    found = []
    for rule in C.RULES:
        keys = MODELS.get(rule.key, ((), []))[1]
        if brand and brand not in _brands_of(rule.key):
            continue
        # короткие ключи («3», «6», «es», «ct») — только вместе с маркой
        if any(w in keys and (len(w) > 2 or brand) for w in rest):
            found.append(rule)
    if found:
        return found
    if brand:
        return _rules_by_brand(brand)
    return None


def _send_page(sender, state, items, offset, header):
    page = items[offset:offset + PAGE]
    sender.send_text(f"{header}: найдено {len(items)}, показываю {offset + 1}–{offset + len(page)}.")
    sent = 0
    for rule, ad in page:
        try:
            sender.send_ad(ad, rule)
            state.remember(ad, name=rule.name)
            sent += 1
        except Exception:  # noqa: BLE001
            log.exception("Не отправилось %s", ad["id"])
        sender.pause()
    left = len(items) - offset - len(page)
    if left > 0:
        sender.send_text(f"Ещё {left}. Напишите <b>ещё</b>, чтобы продолжить.")
    return sent, offset + len(page)


def _fmt(n):
    return f"{int(round(n)):,}".replace(",", " ")


def band_label(lo, hi):
    return f"до {_fmt(hi)} €" if lo == 0 else f"{lo // 1000}–{hi // 1000} тыс. €"


def in_band(matched, lo, hi):
    items = [(r, a) for r, a in matched if lo < a["price_eur"] <= hi or (lo == 0 and a["price_eur"] <= hi)]
    items.sort(key=lambda x: (x[0].place, x[1]["price_eur"]))
    return items


def price_menu(sender, matched):
    buttons = []
    for lo, hi in PRICE_BANDS:
        n = len(in_band(matched, lo, hi))
        buttons.append({"text": f"{band_label(lo, hi)} · {n}", "callback_data": f"pr:{lo}:{hi}"})
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    sender.send_text("💶 <b>Выберите диапазон цены</b> — рядом с каждым видно, сколько машин из вашего списка "
                     "сейчас продаётся:", reply_markup={"inline_keyboard": rows})


def compact_line(rule, ad):
    from .source_999 import days_on_sale        # локальный импорт, чтобы не было циклов
    km = ad.get("mileage_km")
    km_txt = "пробег ?" if ad.get("mileage_unknown") or not km else f"{round(km / 1000)} тыс. км"
    days = days_on_sale(ad)
    days_txt = f" · {days} дн." if days is not None else ""
    flag = ""
    est = ad.get("market")
    if est and est["diff"] <= -DEAL_PCT:
        flag = f" 🔥{est['diff']:.0f}%"
    elif est and est["diff"] <= -5:
        flag = f" 👍{est['diff']:.0f}%"
    warn = " ❗" if ad.get("warnings") else ""
    name = html.escape(rule.name.split(" (")[0])
    return (f"<a href=\"{ad['url']}\">{name} {ad['year']}</a> · <b>{_fmt(ad['price_eur'])} €</b> · "
            f"{km_txt}{days_txt}{flag}{warn}")


def send_band_list(sender, matched, lo, hi):
    items = in_band(matched, lo, hi)
    if not items:
        sender.send_text(f"💶 {band_label(lo, hi)}: сейчас ничего подходящего нет.")
        return
    head = (f"💶 <b>{band_label(lo, hi)}</b> — {len(items)} шт. Сначала 🥇, внутри — дешевле выше.\n"
            "<i>дн. — сколько дней в продаже · 🔥/👍 — дешевле рынка · ❗ — есть что уточнить</i>")
    chunks, cur, place = [], head, None
    for rule, ad in items:
        line = ""
        if rule.place != place:
            place = rule.place
            line += f"\n\n{C.PLACE_EMOJI[place]} <b>{place}-е место</b>"
        line += "\n" + compact_line(rule, ad)
        if len(cur) + len(line) > LIST_CHUNK:
            chunks.append(cur)
            cur = line.lstrip("\n")
        else:
            cur += line
    chunks.append(cur)
    for i, text in enumerate(chunks):
        markup = None
        if i == len(chunks) - 1:
            markup = {"inline_keyboard": [[{"text": f"📸 Показать с фото ({len(items)})",
                                             "callback_data": f"prf:{lo}:{hi}"}]]}
        sender.send_text(text, reply_markup=markup)


def handle_callback(sender, state, cq, lookup, allowed_chat, matched=None):
    """Нажатия кнопок: ⭐ избранное, диапазоны цены."""
    data = cq.get("data") or ""
    msg = cq.get("message") or {}
    if str(msg.get("chat", {}).get("id")) != str(allowed_chat):
        return 0
    if data.startswith(("pr:", "prf:")):
        kind, lo, hi = data.split(":")
        lo, hi = int(lo), int(hi)
        try:
            sender.answer_callback(cq["id"], band_label(lo, hi))
        except Exception:  # noqa: BLE001
            pass
        if kind == "pr":
            send_band_list(sender, matched or [], lo, hi)
            return 0
        items = in_band(matched or [], lo, hi)
        if not items:
            sender.send_text("В этом диапазоне сейчас пусто.")
            return 0
        n, off = _send_page(sender, state, items, 0, f"💶 <b>{band_label(lo, hi)}</b>")
        state.meta.update({"q_ids": [a["id"] for _, a in items], "q_off": off, "q_label": band_label(lo, hi)})
        return n
    if not data.startswith("fav:"):
        return 0
    ad_id = data[4:]
    rule, ad = lookup.get(ad_id, (None, None))
    name = rule.name if rule else state.ads.get(ad_id, {}).get("n", "")
    added = state.toggle_fav(ad_id, ad, name)
    try:
        sender.answer_callback(cq["id"], "⭐ Добавлено в избранное" if added else "Убрано из избранного")
        markup = msg.get("reply_markup") or {"inline_keyboard": []}
        for row in markup.get("inline_keyboard", []):
            for i, b in enumerate(row):
                if b.get("callback_data") == data:
                    row[i] = {"text": "★ В избранном" if added else "⭐ В избранное", "callback_data": data}
        sender.edit_keyboard(msg["chat"]["id"], msg["message_id"], markup)
    except Exception:  # noqa: BLE001
        log.exception("Не удалось обновить кнопку избранного")
    return 0


def send_favorites(sender, state, lookup):
    if not state.favs:
        sender.send_text("В избранном пока пусто. Нажмите ⭐ под объявлением, чтобы добавить.")
        return 0
    sender.send_text(f"⭐ <b>Избранное</b>: {len(state.favs)}")
    sent, lines = 0, []
    for ad_id, fav in sorted(state.favs.items(), key=lambda x: x[1].get("a", 0)):
        rule, ad = lookup.get(ad_id, (None, None))
        rec = state.ads.get(ad_id, {})
        if ad and rule:
            sender.send_ad(ad, rule)
            sender.pause()
            sent += 1
        elif rec.get("gone"):
            lines.append(f"❌ {fav.get('n', '')} {fav.get('y', '')} — снято с продажи · {C.AD_URL.format(id=ad_id)}")
        else:
            lines.append(f"• {fav.get('n', '')} {fav.get('y', '')} — сейчас не в выдаче (цена вне бюджета?) · "
                         f"{C.AD_URL.format(id=ad_id)}")
    if lines:
        sender.send_text("\n".join(lines))
    return sent


def handle_commands(sender, state, ctx, updates=None):
    """Отвечает на сообщения и нажатия кнопок. Возвращает число отправленных объявлений.
    ctx: matched — подходящие сейчас [(rule, ad)], chat_id, summary_text(matched, intro), evening_text().
    updates=None — прочитать самому (GitHub Actions); на сервере их передаёт daemon.py."""
    meta = state.meta
    matched, allowed_chat = ctx["matched"], ctx["chat_id"]
    if updates is None:
        try:
            updates = sender.get_updates(meta.get("upd", 0) + 1)
        except Exception as e:  # noqa: BLE001
            log.warning("Не удалось прочитать сообщения боту: %s", e)
            return 0
    lookup = {ad["id"]: (rule, ad) for rule, ad in matched}
    sent = 0
    for upd in updates:
        meta["upd"] = max(meta.get("upd", 0), upd["update_id"])
        if upd.get("callback_query"):
            sent += handle_callback(sender, state, upd["callback_query"], lookup, allowed_chat, matched)
            continue
        msg = upd.get("message") or {}
        text = (msg.get("text") or "").strip()
        if not text or str(msg.get("chat", {}).get("id")) != str(allowed_chat):
            continue                                    # чужие чаты игнорируем
        log.info("Команда: %s", text)
        low = re.sub(r"^[^\w/]+", "", text.lower()).strip().lstrip("/")   # «💶 По цене» → «по цене»
        if low in ("start", "help", "помощь", "menu", "меню"):
            sender.send_text(help_text(), reply_markup=MAIN_KB)
            continue
        if low in PRICE_WORDS:
            price_menu(sender, matched)
            continue
        if low.startswith(DYN_WORDS) and ctx.get("dynamics_text"):
            rest = low.split(maxsplit=1)[1] if " " in low else ""
            rules = parse_query(rest) if rest else None
            if rest and not rules:
                sender.send_text("Не понял модель. Пример: <code>динамика Auris</code> или просто <code>динамика</code>.")
                continue
            sender.send_text(ctx["dynamics_text"]({r.key for r in rules} if rules else None))
            continue
        if low in ALL_WORDS:
            sender.send_text(ctx["summary_text"](matched, intro=False))
            continue
        if low in DAY_WORDS and ctx.get("evening_text"):
            sender.send_text(ctx["evening_text"]())
            continue
        if low in FAV_WORDS:
            sent += send_favorites(sender, state, lookup)
            continue
        if low in DEAL_WORDS:
            items = [(r, a) for r, a in matched if a.get("market") and a["market"]["diff"] <= -DEAL_PCT]
            items.sort(key=lambda x: x[1]["market"]["diff"])
            if not items:
                sender.send_text(f"Сейчас нет объявлений дешевле рынка на {DEAL_PCT}% и больше.")
                meta.pop("q_ids", None)
                continue
            n, off = _send_page(sender, state, items, 0, f"🔥 <b>Дешевле рынка на {DEAL_PCT}%+</b> (самые выгодные — первыми)")
            sent += n
            meta.update({"q_ids": [a["id"] for _, a in items], "q_off": off, "q_label": "выгодные"})
            continue
        if low in MORE_WORDS:
            ids, offset = meta.get("q_ids"), meta.get("q_off", 0)
            if not ids:
                sender.send_text("Сначала напишите марку или модель.")
                continue
            items = [lookup[i] for i in ids if i in lookup]
            if offset >= len(items):
                sender.send_text(f"По «{meta.get('q_label', '')}» больше ничего нет — показано всё.")
                continue
            n, off = _send_page(sender, state, items, offset, f"🔎 <b>{meta.get('q_label', '')}</b>")
            sent += n
            meta["q_off"] = off
            continue

        filters, rest = parse_filters(text)
        rules = parse_query(rest)
        if not rules:
            sender.send_text("Не понял марку или модель 🤔\n\n" + help_text())
            continue
        keys = {r.key for r in rules}
        items = apply_filters([(r, a) for r, a in matched if r.key in keys], filters)
        items.sort(key=lambda x: (x[0].place, x[1]["price_eur"]))
        base = rules[0].name if len(rules) == 1 else rest.strip().title()
        label = base + (f" · {filters_label(filters)}" if filters else "")
        if not items:
            names = ", ".join(r.name for r in rules)
            sender.send_text(f"По запросу «{label}» сейчас ничего подходящего нет.\nИщу среди: {names}.")
            meta.pop("q_ids", None)
            continue
        n, off = _send_page(sender, state, items, 0, f"🔎 <b>{label}</b>")
        sent += n
        meta.update({"q_ids": [a["id"] for _, a in items], "q_off": off, "q_label": label})
    return sent
