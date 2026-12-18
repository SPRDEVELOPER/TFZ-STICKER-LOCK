"""Sticker Pack Lock Bot - entry point."""
from __future__ import annotations

import logging

from dotenv import load_dotenv
from telegram import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

load_dotenv()

from config import Config  # noqa: E402  (after load_dotenv)
from database import Database  # noqa: E402
import handlers  # noqa: E402
import menu  # noqa: E402

log = logging.getLogger("stickerlock")


async def post_init(app: Application) -> None:
    me = await app.bot.get_me()
    log.info("Started as @%s (id=%s)", me.username, me.id)
    try:  # command menus: /start for everyone, the two pack commands for group admins
        start_cmd = [BotCommand("start", "Open the Sticker Lock menu")]
        await app.bot.set_my_commands(start_cmd, scope=BotCommandScopeAllPrivateChats())
        await app.bot.set_my_commands(start_cmd, scope=BotCommandScopeAllGroupChats())
        await app.bot.set_my_commands(
            [
                BotCommand("addpack", "Approve a sticker pack (link)"),
                BotCommand("removepack", "Remove an approved sticker pack"),
            ],
            scope=BotCommandScopeAllChatAdministrators(),
        )
        await app.bot.set_my_short_description("🔒 Only approved sticker packs allowed in your group.")
        await app.bot.set_my_description(
            "🔒 Sticker Lock keeps your group's stickers under control.\n\n"
            "Only stickers from approved packs are allowed; everything else is deleted instantly.\n\n"
            "Add me to your group, make me admin (Delete messages), then use /addpack with a pack link."
        )
    except Exception:  # cosmetic only
        log.warning("Could not set bot commands/description", exc_info=True)


async def post_shutdown(app: Application) -> None:
    app.bot_data["db"].close()
    log.info("Database closed. Bye.")


def main() -> None:
    config = Config.from_env()
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=getattr(logging, config.log_level, logging.INFO),
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if config.on_railway_without_volume:
        log.warning(
            "Running on Railway with NO volume attached: the SQLite file will be wiped on every "
            "redeploy. Attach a Volume (see README) to keep approved packs permanently."
        )
    log.info("Using database at %s", config.db_path)

    app = (
        Application.builder()
        .token(config.bot_token)
        .concurrent_updates(True)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.bot_data["config"] = config
    app.bot_data["db"] = Database(config.db_path)

    app.add_handler(CommandHandler("start", menu.start))
    app.add_handler(CallbackQueryHandler(menu.on_callback, pattern=r"^menu:"))
    app.add_handler(ChatMemberHandler(menu.on_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(CommandHandler("addpack", handlers.addpack))
    app.add_handler(CommandHandler("removepack", handlers.removepack))
    app.add_handler(MessageHandler(filters.Sticker.ALL & filters.ChatType.GROUPS, handlers.on_sticker))
    app.add_handler(MessageHandler(filters.StatusUpdate.MIGRATE, handlers.on_migrate))
    app.add_error_handler(handlers.on_error)

    # Stale updates from downtime are dropped on boot.
    app.run_polling(
        allowed_updates=["message", "callback_query", "my_chat_member"],
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
