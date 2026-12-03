import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from telebot import TeleBot, types, util
from telebot.apihelper import ApiException


MESSAGE_HEADER = "✉️ Новое анонимное сообщение\n\n"


def register_handlers(bot, database, bot_username):
    with database:
        database.execute(
            """CREATE TABLE IF NOT EXISTS users (
                chat_id INTEGER PRIMARY KEY,
                inbox_code TEXT UNIQUE NOT NULL,
                recipient_id INTEGER
            )"""
        )

    def private_chat(message):
        return message.chat.type == "private"

    def set_recipient(chat_id, recipient_id):
        with database:
            database.execute(
                "UPDATE users SET recipient_id = ? WHERE chat_id = ?",
                (recipient_id, chat_id),
            )

    def send_link(chat_id):
        (code,) = database.execute(
            "SELECT inbox_code FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        bot.send_message(
            chat_id,
            "✉️ Твоя ссылка для анонимных сообщений\n"
            f"https://t.me/{bot_username}?start={code}\n\n"
            "Поделись ей, чтобы получать сообщения. Чтобы написать кому-то, "
            "открой его ссылку.",
            link_preview_options=types.LinkPreviewOptions(is_disabled=True),
        )

    def register_user(chat_id):
        with database:
            database.execute(
                "INSERT INTO users (chat_id, inbox_code) VALUES (?, ?) "
                "ON CONFLICT(chat_id) DO NOTHING",
                (chat_id, secrets.token_urlsafe(16)),
            )

    @bot.message_handler(commands=["start"], func=private_chat)
    def start(message):
        chat_id = message.chat.id
        register_user(chat_id)
        set_recipient(chat_id, None)

        code = util.extract_arguments(message.text)
        if not code:
            send_link(chat_id)
            return

        recipient = database.execute(
            "SELECT chat_id FROM users WHERE inbox_code = ?", (code,)
        ).fetchone()
        if recipient is None:
            bot.send_message(chat_id, "Ссылка не найдена. Свою ссылку можно получить через /link.")
            return
        if recipient[0] == chat_id:
            bot.send_message(chat_id, "Это твоя ссылка. Поделись ей, чтобы тебе написали.")
            return

        set_recipient(chat_id, recipient[0])
        bot.send_message(
            chat_id,
            "Напиши одно текстовое сообщение. Получатель увидит только его текст.\n\n"
            "Чтобы отменить отправку, нажми /cancel.",
        )

    @bot.message_handler(commands=["link"], func=private_chat)
    def link(message):
        register_user(message.chat.id)
        send_link(message.chat.id)

    @bot.message_handler(commands=["cancel"], func=private_chat)
    def cancel(message):
        set_recipient(message.chat.id, None)
        bot.send_message(message.chat.id, "Отправка отменена.")

    @bot.message_handler(content_types=util.content_type_media, func=private_chat)
    def deliver(message):
        chat_id = message.chat.id
        if message.text and message.text.startswith("/"):
            bot.send_message(chat_id, "Доступные команды: /start, /link и /cancel.")
            return

        pending = database.execute(
            "SELECT recipient_id FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        if pending is None or pending[0] is None:
            bot.send_message(chat_id, "Открой ссылку получателя. Твоя ссылка доступна через /link.")
            return

        if message.content_type != "text" or not message.text.strip():
            bot.send_message(chat_id, "Отправь текстовое сообщение или нажми /cancel.")
            return

        anonymous_message = MESSAGE_HEADER + message.text
        if len(anonymous_message.encode("utf-16-le")) // 2 > 4096:
            bot.send_message(chat_id, "Сообщение слишком длинное. Сократи его и попробуй снова.")
            return

        try:
            bot.send_message(
                pending[0],
                anonymous_message,
                link_preview_options=types.LinkPreviewOptions(is_disabled=True),
            )
        except (ApiException, OSError):
            bot.send_message(chat_id, "Не удалось доставить сообщение. Попробуй снова или нажми /cancel.")
            return

        set_recipient(chat_id, None)
        bot.send_message(chat_id, "✅ Анонимное сообщение отправлено.")


def main():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Укажи токен от @BotFather в переменной окружения BOT_TOKEN.")

    try:
        bot = TeleBot(token, threaded=False)
        username = bot.get_me().username
        bot.set_my_commands([
            types.BotCommand("start", "Открыть бота"),
            types.BotCommand("link", "Моя ссылка"),
            types.BotCommand("cancel", "Отменить отправку"),
        ])
    except (ValueError, ApiException, OSError):
        raise SystemExit("Не удалось подключиться к Telegram. Проверь BOT_TOKEN и доступ к сети.") from None

    database_path = Path(os.environ.get("BOT_DB_PATH") or "data/bot.sqlite3")
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path)) as database:
        register_handlers(bot, database, username)
        print(f"Бот @{username} запущен.", flush=True)
        bot.infinity_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
