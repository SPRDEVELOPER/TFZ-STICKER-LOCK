"""/start experience: animated intro, inline menu pages, group-join welcome."""
from __future__ import annotations

import asyncio
import html
import logging
from typing import Optional

from telegram import InlineKeyboardButton as Btn
from telegram import InlineKeyboardMarkup as Markup
from telegram import Message, Update
from telegram.constants import ChatAction, ChatMemberStatus, ChatType, ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import ContextTypes

from config import Config
from ui import DIVIDER, NO_PREVIEW, progress_text

log = logging.getLogger(__name__)
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
VERSION = "1.1"

# ------------------------------------------------------------------ copy
HOME = (
    "✨ <b>Sticker Lock</b> ✨\n"
    f"{DIVIDER}\n"
    "Hey <b>{name}</b>! 👋\n"
    "I keep your group's stickers <b>clean &amp; under control</b>: only "
    "<b>approved sticker packs</b> are allowed, everything else is removed instantly.\n\n"
    "🛡 Separate whitelist for every group\n"
    "⚡ Instant enforcement\n"
    "🎞 Static • Animated • Video stickers\n"
    "💾 Settings saved permanently\n"
    f"{DIVIDER}\n"
    "Tap a button below to get started 👇"
)

HOW = (
    "📖 <b>How it works</b>\n"
    f"{DIVIDER}\n"
    "1️⃣ <b>Add me</b> to your group and make me an admin with the "
    "<b>Delete messages</b> permission.\n\n"
    "2️⃣ <b>Approve packs</b>: an admin sends\n"
    "<code>/addpack https://t.me/addstickers/PackName</code>\n\n"
    "3️⃣ <b>Done!</b> The pack shows up in the group's sticker panel and every sticker is "
    "checked. Approved → stays. Anything else → deleted instantly.\n"
    f"{DIVIDER}\n"
    "💡 <i>Telegram can't hide members' personal packs, so they may still see them, but "
    "unapproved stickers never stay in the chat.</i>"
)

COMMANDS = (
    "🛠 <b>Commands</b>\n"
    "<i>Group owner &amp; admins only</i>\n"
    f"{DIVIDER}\n"
    "➕ <code>/addpack</code> <i>link</i>\n"
    "Approve one or more packs. You can also reply to a sticker with /addpack.\n\n"
    "➖ <code>/removepack</code> <i>link</i>\n"
    "Remove packs. Their stickers are blocked immediately.\n\n"
    "📋 Send either command with no link to see the approved list.\n"
    f"{DIVIDER}\n"
    "Accepted: <code>t.me/addstickers/Name</code> • <code>tg://addstickers?set=Name</code> "
    "• or just the pack name."
)

FEATURES = (
    "🌟 <b>Features</b>\n"
    f"{DIVIDER}\n"
    "🛡 <b>Pack whitelist</b>: unlimited approved packs per group\n"
    "⭐ <b>Group sticker pack</b>: your pack appears in the group's sticker panel\n"
    "👥 <b>Independent groups</b>: every group has its own list\n"
    "⚡ <b>Instant delete</b>: unauthorized stickers vanish immediately\n"
    "🎞 <b>All sticker types</b>: static, animated and video\n"
    "🧩 <b>Non-invasive</b>: text, photos, videos &amp; files are never touched\n"
    "💾 <b>Persistent</b>: survives restarts and redeploys\n"
    "🔔 <b>Friendly notices</b>: short self-deleting message when a sticker is removed"
)

ABOUT = (
    "ℹ️ <b>About Sticker Lock</b>\n"
    f"{DIVIDER}\n"
    f"🔖 Version: <b>{VERSION}</b>\n"
    "🐍 Python • python-telegram-bot • SQLite\n"
    "☁️ Runs 24/7 with long polling\n"
    f"{DIVIDER}\n"
    "Made to keep group chats tidy. 💙"
)

PAGES = {"how": HOW, "cmds": COMMANDS, "feat": FEATURES, "about": ABOUT}

BOOT_FRAMES = [
    "⏳ <b>Booting Sticker Lock</b>",
    "🔐 <b>Securing stickers</b>",
    "🛡 <b>Loading whitelist</b>",
    "✅ <b>Ready!</b>",
]


# ------------------------------------------------------------------ keyboards
def _add_url(context: ContextTypes.DEFAULT_TYPE) -> str:
    return f"https://t.me/{context.bot.username}?startgroup=true&admin=delete_messages+change_info"


def home_markup(cfg: Config, context: ContextTypes.DEFAULT_TYPE) -> Markup:
    rows = [
        [Btn("➕ Add me to your group", url=_add_url(context))],
        [Btn("📖 How it works", callback_data="menu:how"), Btn("🛠 Commands", callback_data="menu:cmds")],
        [Btn("🌟 Features", callback_data="menu:feat"), Btn("ℹ️ About", callback_data="menu:about")],
    ]
    extra = []
    if cfg.support_url:
        extra.append(Btn("💬 Support", url=cfg.support_url))
    if cfg.updates_url:
        extra.append(Btn("📢 Updates", url=cfg.updates_url))
    if extra:
        rows.append(extra)
    return Markup(rows)


def back_markup(context: ContextTypes.DEFAULT_TYPE) -> Markup:
    return Markup(
        [
            [Btn("➕ Add me to your group", url=_add_url(context))],
            [Btn("⬅️ Back to menu", callback_data="menu:home")],
        ]
    )


def _cfg(context: ContextTypes.DEFAULT_TYPE) -> Config:
    return context.application.bot_data["config"]


# ------------------------------------------------------------------ /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat is None:
        return
    if chat.type == ChatType.PRIVATE:
        await _private_start(update, context)
    elif chat.type in GROUP_TYPES:
        await _group_start(update, context)


async def _safe_edit(msg: Message, text: str) -> None:
    try:
        await msg.edit_text(text, parse_mode=ParseMode.HTML)
    except BadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise
    except TelegramError:
        pass


async def _private_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, user, cfg = update.effective_message, update.effective_user, _cfg(context)
    try:
        await context.bot.send_chat_action(msg.chat_id, ChatAction.TYPING)
    except TelegramError:
        pass

    # Animated boot sequence (a progress bar that fills while the text changes).
    intro: Optional[Message] = None
    try:
        total = len(BOOT_FRAMES)
        intro = await msg.reply_text(
            progress_text(BOOT_FRAMES[0], 0, total), parse_mode=ParseMode.HTML
        )
        for i, frame in enumerate(BOOT_FRAMES[1:], start=1):
            await asyncio.sleep(0.5)
            await _safe_edit(intro, progress_text(frame, i, total - 1))
        await asyncio.sleep(0.5)
    except TelegramError:
        log.debug("intro animation failed", exc_info=True)

    text = HOME.format(name=html.escape(user.first_name if user else "there"))
    markup = home_markup(cfg, context)

    if cfg.start_image_url:
        url = cfg.start_image_url
        try:
            if url.lower().split("?")[0].endswith((".gif", ".mp4")):
                await msg.reply_animation(url, caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
            else:
                await msg.reply_photo(url, caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
            if intro:
                await intro.delete()
            return
        except TelegramError:
            log.warning("Could not send START_IMAGE_URL, falling back to text", exc_info=True)

    if intro:
        try:
            await intro.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=markup,
                                  link_preview_options=NO_PREVIEW)
            return
        except TelegramError:
            pass
    await msg.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup,
                         link_preview_options=NO_PREVIEW)


async def _group_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    markup = Markup([[Btn("⚙️ Open full menu", url=f"https://t.me/{context.bot.username}?start=menu")]])
    await update.effective_message.reply_text(
        "🔒 <b>Sticker Lock is active here.</b>\n"
        "Admins: <code>/addpack &lt;link&gt;</code> approves a pack, "
        "<code>/removepack &lt;link&gt;</code> removes one.",
        parse_mode=ParseMode.HTML,
        reply_markup=markup,
    )


# ------------------------------------------------------------------ inline navigation
async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or not query.data or ":" not in query.data:
        return
    await query.answer()
    page = query.data.split(":", 1)[1]

    if page == "home":
        text = HOME.format(name=html.escape(query.from_user.first_name))
        markup = home_markup(_cfg(context), context)
    elif page in PAGES:
        text, markup = PAGES[page], back_markup(context)
    else:
        return

    message = query.message
    has_media = bool(
        getattr(message, "photo", None) or getattr(message, "animation", None) or getattr(message, "video", None)
    )
    try:
        if has_media:
            await query.edit_message_caption(caption=text, parse_mode=ParseMode.HTML, reply_markup=markup)
        else:
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup,
                                          link_preview_options=NO_PREVIEW)
    except BadRequest as exc:
        if "not modified" not in str(exc).lower():
            log.warning("menu edit failed: %s", exc)


# ------------------------------------------------------------------ added to a group
async def on_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    change = update.my_chat_member
    if change is None or change.chat.type not in GROUP_TYPES:
        return
    old, new = change.old_chat_member.status, change.new_chat_member.status
    joined = old in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED) and new in (
        ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR)
    promoted = old == ChatMemberStatus.MEMBER and new == ChatMemberStatus.ADMINISTRATOR
    if not (joined or promoted):
        return

    can_delete = bool(getattr(change.new_chat_member, "can_delete_messages", False))
    can_info = bool(getattr(change.new_chat_member, "can_change_info", False))
    if new == ChatMemberStatus.ADMINISTRATOR and can_delete and can_info:
        status = "✅ <b>I have the permissions I need. I'm ready!</b>"
    elif new == ChatMemberStatus.ADMINISTRATOR and can_delete:
        status = ("✅ I can delete stickers. Also enable <b>Change group info</b> so I can show "
                  "your approved pack in the group's sticker panel.")
    elif new == ChatMemberStatus.ADMINISTRATOR:
        status = "⚠️ I'm admin, but I still need <b>Delete messages</b> (and <b>Change group info</b>)."
    else:
        status = "⚠️ Please promote me to <b>admin</b> with <b>Delete messages</b> so I can remove unapproved stickers."

    text = (
        "👋 <b>Thanks for adding me!</b>\n"
        f"{DIVIDER}\n"
        "I'm <b>Sticker Lock</b>: only stickers from <b>approved packs</b> are allowed here.\n\n"
        "<b>Quick setup</b>\n"
        "1️⃣ Make me admin (Delete messages + Change group info)\n"
        "2️⃣ Admins send <code>/addpack &lt;pack link&gt;</code>\n"
        f"{DIVIDER}\n{status}"
    )
    markup = Markup([[Btn("📖 How it works", url=f"https://t.me/{context.bot.username}?start=menu")]])
    try:
        await context.bot.send_message(change.chat.id, text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except TelegramError:
        log.info("Could not post welcome in chat %s", change.chat.id)
