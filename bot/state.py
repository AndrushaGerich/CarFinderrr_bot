"""Что бот уже отправлял. Хранится в state/seen.json и коммитится в репозиторий из GitHub Actions."""
import json
import os
import time

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "state", "seen.json")
FORGET_AFTER_DAYS = 120


class State:
    def __init__(self, path=DEFAULT_PATH):
        self.path = path
        self.ads = {}        # id -> {"p": цена €, "s": подпись, "t": когда отправлено, "l": когда видели}
        self.sigs = {}       # подпись машины -> id (ловим одну машину под разными объявлениями)
        self.initialized = False
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.ads = data.get("ads", {})
            self.sigs = data.get("sigs", {})
            self.initialized = data.get("initialized", bool(self.ads))

    @staticmethod
    def signature(ad):
        phone = (ad.get("phones") or [""])[0]
        return f"{ad.get('model_id')}|{ad.get('year')}|{ad.get('mileage_km')}|{ad.get('engine')}|{phone}"

    def known(self, ad):
        """None — новое; иначе запись о ранее отправленном (по id или по подписи машины)."""
        rec = self.ads.get(ad["id"])
        if rec:
            return rec
        other = self.sigs.get(self.signature(ad))
        return self.ads.get(other) if other else None

    def remember(self, ad, sent=True):
        now = int(time.time())
        sig = self.signature(ad)
        rec = self.ads.get(ad["id"]) or {"t": now if sent else 0}
        rec.update({"p": round(ad["price_eur"]), "s": sig, "l": now})
        self.ads[ad["id"]] = rec
        self.sigs[sig] = ad["id"]

    def touch(self, ad_id):
        if ad_id in self.ads:
            self.ads[ad_id]["l"] = int(time.time())

    def prune(self):
        limit = time.time() - FORGET_AFTER_DAYS * 86400
        for ad_id in [k for k, v in self.ads.items() if v.get("l", 0) < limit]:
            self.ads.pop(ad_id)
        alive = set(self.ads)
        self.sigs = {s: i for s, i in self.sigs.items() if i in alive}

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"initialized": True, "ads": self.ads, "sigs": self.sigs}, f,
                      ensure_ascii=False, indent=0, sort_keys=True)
        os.replace(tmp, self.path)
