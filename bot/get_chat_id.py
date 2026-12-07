"""Узнать chat_id: напишите своему боту /start, затем запустите
    TELEGRAM_BOT_TOKEN=123:ABC python -m bot.get_chat_id
"""
import os
import sys

import requests


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if not token:
        print("Укажите токен: TELEGRAM_BOT_TOKEN=... python -m bot.get_chat_id")
        return 1
    data = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=30).json()
    if not data.get("ok"):
        print("Ошибка:", data.get("description"))
        return 1
    chats = {}
    for upd in data["result"]:
        msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
        chat = msg.get("chat")
        if chat:
            chats[chat["id"]] = chat.get("title") or chat.get("username") or chat.get("first_name")
    if not chats:
        print("Сообщений нет. Напишите боту /start (или добавьте его в группу) и запустите ещё раз.")
        return 1
    for cid, name in chats.items():
        print(f"chat_id = {cid}   ({name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
