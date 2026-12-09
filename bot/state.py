"""Память бота: что отправлено, избранное, статистика дня. Файл state/seen.json (на сервере — STATE_PATH)."""
import json
import os
import time

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "state", "seen.json")
FORGET_AFTER_DAYS = 120


class State:
    def __init__(self, path=DEFAULT_PATH):
        self.path = path
        # id -> {"p": цена €, "s": подпись, "t": когда отправлено (0 — не отправлялось), "l": когда видели,
        #        "n": название, "y": год, "gone": когда снято, "chk": когда проверяли статус}
        self.ads = {}
        self.sigs = {}       # подпись машины -> id (одна машина под разными объявлениями)
        self.favs = {}       # id -> {"n": название, "p": цена при добавлении, "y": год, "a": когда добавлено}
        self.day = {}        # статистика за день для вечерней сводки
        self.trend = {}      # дата -> срез рынка по моделям (для динамики цен), до 120 дней
        self.initialized = False
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.ads = data.get("ads", {})
            self.sigs = data.get("sigs", {})
            self.favs = data.get("favs", {})
            self.day = data.get("day", {})
            self.trend = data.get("trend", {})
            self.initialized = data.get("initialized", bool(self.ads))

    @property
    def meta(self):
        return self.ads.setdefault("_meta", {})

    @staticmethod
    def signature(ad):
        phone = (ad.get("phones") or [""])[0]
        return f"{ad.get('model_id')}|{ad.get('year')}|{ad.get('mileage_km')}|{ad.get('engine')}|{phone}"

    def known(self, ad):
        """None — новое; иначе запись о ранее виденном (по id или по подписи машины)."""
        rec = self.ads.get(ad["id"])
        if rec:
            return rec
        other = self.sigs.get(self.signature(ad))
        return self.ads.get(other) if other else None

    def remember(self, ad, sent=True, name=None):
        now = int(time.time())
        sig = self.signature(ad)
        rec = self.ads.get(ad["id"]) or {"t": 0}
        if sent and not rec.get("t"):
            rec["t"] = now
        rec.update({"p": round(ad["price_eur"]), "s": sig, "l": now, "y": ad.get("year")})
        if name:
            rec["n"] = name
        rec.pop("gone", None)
        self.ads[ad["id"]] = rec
        self.sigs[sig] = ad["id"]

    def touch(self, ad_id):
        if ad_id in self.ads:
            self.ads[ad_id]["l"] = int(time.time())

    # ---------- избранное
    def toggle_fav(self, ad_id, ad=None, name=None):
        """True — добавлено, False — убрано."""
        if ad_id in self.favs:
            self.favs.pop(ad_id)
            return False
        rec = self.ads.get(ad_id, {})
        self.favs[ad_id] = {"n": name or rec.get("n", ""), "p": (ad or {}).get("price_eur") or rec.get("p"),
                            "y": (ad or {}).get("year") or rec.get("y"), "a": int(time.time())}
        return True

    # ---------- статистика дня
    def day_stats(self, today):
        if self.day.get("date") != today:
            self.day = {"date": today, "new": 0, "drops": 0, "gone": [], "best": [], "sent_summary": False}
        return self.day

    def add_snapshot(self, today, snap):
        self.trend[today] = snap
        for d in sorted(self.trend)[:-FORGET_AFTER_DAYS]:
            self.trend.pop(d)

    def prune(self):
        limit = time.time() - FORGET_AFTER_DAYS * 86400
        for ad_id in [k for k, v in self.ads.items()
                      if k != "_meta" and v.get("l", 0) < limit and k not in self.favs]:
            self.ads.pop(ad_id)
        alive = set(self.ads)
        self.sigs = {s: i for s, i in self.sigs.items() if i in alive}

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"initialized": True, "ads": self.ads, "sigs": self.sigs, "favs": self.favs,
                       "day": self.day, "trend": self.trend}, f, ensure_ascii=False, indent=0, sort_keys=True)
        os.replace(tmp, self.path)
