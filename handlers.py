"""Telegram handlers: /addpack, /removepack and sticker enforcement."""
from __future__ import annotations

import asyncio
import html
import logging
import time
from typing import Any, Dict, List, Tuple

from telegram import Update
from telegram.constants import ChatMemberStatus, ChatType, ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import ContextTypes

from config import Config
from database import Database
from ui import DIVIDER, NO_PREVIEW, StatusMessage, progress_text
from utils import format_pack_list, pack_line, parse_pack_names

log = logging.getLogger(__name__)

GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
MAX_PACKS_PER_COMMAND = 10
WARN_COOLDOWN_SECONDS = 600
NOTICE_COOLDOWN_SECONDS = 30
NOTICE_TTL_SECONDS = 6

USAGE_ADD = (
    "➕ <b>Approve a sticker pack</b>\n"
    "<code>/addpack https://t.me/addstickers/PackName</code>\n"
    "Send several links at once, or reply to a sticker with /addpack."
)
USAGE_REMOVE = (
    "➖ <b>Remove a sticker pack</b>\n"
    "<code>/removepack https://t.me/addstickers/PackName</code>\n"
    "Send several links at once, or reply to a sticker with /removepack."
)

_background: set = set()  # keeps references to fire-and-forget tasks


# --------------------------------------------------------------------------- helpers
def _db(context: ContextTypes.DEFAULT_TYPE) -> Database:
    return context.application.bot_data["db"]


def _cfg(context: ContextTypes.DEFAULT_TYPE) -> Config:
    return context.application.bot_data["config"]


async def _reply(update: Update, text: str) -> None:
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, link_preview_options=NO_PREVIEW
    )


def _thread_kwargs(msg: Any) -> Dict[str, int]:
    """Keep bot messages inside the same forum topic as the original message."""
    if getattr(msg, "is_topic_message", False) and getattr(msg, "message_thread_id", None):
        return {"message_thread_id": msg.message_thread_id}
    return {}


def _delete_later(message: Any, delay: float) -> None:
    async def run() -> None:
        await asyncio.sleep(delay)
        try:
            await message.delete()
        except TelegramError:
            pass

    task = asyncio.create_task(run())
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """True for the group owner, administrators and anonymous admins."""
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if msg is None or chat is None:
        return False
    # Anonymous admins post "as the group" (sender_chat == the group itself).
    if msg.sender_chat is not None and msg.sender_chat.id == chat.id:
        return True
    if user is None:
        return False
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
    except TelegramError:
        log.exception("get_chat_member failed in chat %s", chat.id)
        return False
    return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)


async def _admin_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat = update.effective_chat
    if chat is None or chat.type not in GROUP_TYPES:
        await _reply(update, "👥 This command only works inside a group. Add me to your group and make me an admin.")
        return False
    if not await _is_admin(update, context):
        await _reply(update, "⛔ Only the <b>group owner</b> and <b>administrators</b> can use this command.")
        return False
    return True


def _names_from_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> List[str]:
    names = parse_pack_names(" ".join(context.args or []))
    replied = update.effective_message.reply_to_message
    if replied and replied.sticker and replied.sticker.set_name:
        name = replied.sticker.set_name.lower()
        if name not in names:
            names.append(name)
    return names


def _section(title: str, body: str) -> str:
    return f"{title}\n{body}"


# --------------------------------------------------------------------------- group sticker pack
async def _apply_group_pack(context: ContextTypes.DEFAULT_TYPE, chat: Any, set_name: str) -> Tuple[bool, str]:
    """Pin `set_name` as the group's own sticker pack (shows in everyone's sticker panel).

    Telegram only offers this for supergroups, and the bot needs the
    "Change group info" admin right. Returns (ok, reason-if-not-ok).
    """
    if chat.type != ChatType.SUPERGROUP:
        return False, "group sticker packs only work in supergroups"
    try:
        await context.bot.set_chat_sticker_set(chat.id, set_name)
    except Forbidden:
        return False, "I need the <b>Change group info</b> admin permission"
    except BadRequest as exc:
        text = str(exc).lower()
        if "not modified" in text:
            pass  # already the group pack
        elif "right" in text or "administrator" in text or "permission" in text:
            return False, "I need the <b>Change group info</b> admin permission"
        else:
            return False, f"Telegram refused: {html.escape(str(exc))}"
    except TelegramError:
        log.exception("set_chat_sticker_set failed in chat %s", chat.id)
        return False, "Telegram error, try again"
    await asyncio.to_thread(_db(context).set_group_pack, chat.id, set_name)
    return True, ""


async def _group_pack_after_removal(context: ContextTypes.DEFAULT_TYPE, chat: Any) -> str:
    """The pinned pack was removed: switch to the newest remaining pack, or clear it."""
    db = _db(context)
    remaining = await asyncio.to_thread(db.list_packs, chat.id)
    if remaining:
        name, title = remaining[-1]
        ok, _ = await _apply_group_pack(context, chat, name)
        if ok:
            return f"⭐ <b>Group sticker pack</b> switched to {html.escape(title or name)}"
    try:
        await context.bot.delete_chat_sticker_set(chat.id)
    except TelegramError:
        pass
    await asyncio.to_thread(db.clear_group_pack, chat.id)
    return "⭐ <b>Group sticker pack</b> cleared"


# --------------------------------------------------------------------------- /addpack
async def addpack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _admin_gate(update, context):
        return
    chat, user, db = update.effective_chat, update.effective_user, _db(context)

    names = _names_from_command(update, context)
    if not names:
        packs = await asyncio.to_thread(db.list_packs, chat.id)
        await _reply(update, f"{USAGE_ADD}\n{DIVIDER}\n{format_pack_list(packs)}")
        return

    overflow = names[MAX_PACKS_PER_COMMAND:]
    names = names[:MAX_PACKS_PER_COMMAND]

    status = StatusMessage(update)
    await status.start(progress_text("🔎 <b>Verifying sticker pack…</b>", 0, 3))

    added: List[Tuple[str, str]] = []
    existing: List[Tuple[str, str]] = []
    failed: List[Tuple[str, str]] = []

    for name in names:
        try:
            sticker_set = await context.bot.get_sticker_set(name)
        except BadRequest:
            failed.append((name, "pack not found"))
            continue
        except TelegramError:
            log.exception("get_sticker_set failed for %s", name)
            failed.append((name, "Telegram error, try again"))
            continue

        if str(getattr(sticker_set, "sticker_type", "")) == "custom_emoji":
            failed.append((name, "custom emoji packs can't be used as sticker packs"))
            continue

        is_new = await asyncio.to_thread(
            db.add_pack, chat.id, sticker_set.name, sticker_set.title, user.id if user else None
        )
        (added if is_new else existing).append((sticker_set.name.lower(), sticker_set.title))

    await status.frame(progress_text("💾 <b>Saving to whitelist…</b>", 2, 3))

    # Make the (first) approved pack show up in the group's own sticker panel.
    group_line = ""
    target = (added + existing)[0] if (added or existing) else None
    if target and _cfg(context).auto_group_pack:
        ok, why = await _apply_group_pack(context, chat, target[0])
        label = html.escape(target[1] or target[0])
        group_line = (f"⭐ <b>Group sticker pack:</b> {label}\n"
                      "<i>Members will see it in this group's sticker panel.</i>") if ok else (
                      f"⚠️ Approved, but couldn't pin it as the group sticker pack: {why}")

    total = await asyncio.to_thread(db.count_packs, chat.id)
    parts: List[str] = []
    if added:
        parts.append(_section("✅ <b>Pack approved</b>" if len(added) == 1 else "✅ <b>Packs approved</b>",
                              "\n".join(pack_line(n, t) for n, t in added)))
    if existing:
        parts.append(_section("ℹ️ <b>Already approved</b>", "\n".join(pack_line(n, t) for n, t in existing)))
    if failed:
        parts.append(_section(
            "❌ <b>Couldn't add</b>",
            "\n".join(f"• <code>{html.escape(n)}</code>: {html.escape(r)}" for n, r in failed),
        ))
    if overflow:
        parts.append(f"⚠️ Only {MAX_PACKS_PER_COMMAND} packs are processed per command; "
                     f"{len(overflow)} skipped. Send them again.")
    if group_line:
        parts.append(group_line)
    footer = f"🛡 <b>{total}</b> approved pack{'s' if total != 1 else ''} in this group"
    if added:
        footer = "🎉 Members can use these stickers now.\n" + footer
    await status.finish("\n\n".join(parts) + f"\n{DIVIDER}\n{footer}")


# --------------------------------------------------------------------------- /removepack
async def removepack(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _admin_gate(update, context):
        return
    chat, db = update.effective_chat, _db(context)

    names = _names_from_command(update, context)
    if not names:
        packs = await asyncio.to_thread(db.list_packs, chat.id)
        await _reply(update, f"{USAGE_REMOVE}\n{DIVIDER}\n{format_pack_list(packs)}")
        return

    status = StatusMessage(update)
    await status.start(progress_text("🧹 <b>Removing sticker pack…</b>", 0, 3))

    removed: List[str] = []
    missing: List[str] = []
    for name in names[:MAX_PACKS_PER_COMMAND]:
        ok = await asyncio.to_thread(db.remove_pack, chat.id, name)
        (removed if ok else missing).append(name)

    await status.frame(progress_text("🔒 <b>Updating lock…</b>", 2, 3))

    group_note = ""
    if removed:
        pinned = await asyncio.to_thread(db.get_group_pack, chat.id)
        if pinned and pinned in {n.lower() for n in removed}:
            group_note = await _group_pack_after_removal(context, chat)

    total = await asyncio.to_thread(db.count_packs, chat.id)
    parts: List[str] = []
    if removed:
        parts.append(_section("🗑 <b>Removed</b>", "\n".join(f"• <code>{html.escape(n)}</code>" for n in removed)))
    if missing:
        parts.append(_section("ℹ️ <b>Not in the approved list</b>",
                              "\n".join(f"• <code>{html.escape(n)}</code>" for n in missing)))
    if group_note:
        parts.append(group_note)
    footer = f"🛡 <b>{total}</b> approved pack{'s' if total != 1 else ''} left in this group"
    if removed:
        footer = "🚫 Stickers from removed packs are now blocked.\n" + footer
    await status.finish("\n\n".join(parts) + f"\n{DIVIDER}\n{footer}")


# --------------------------------------------------------------------------- enforcement
async def on_sticker(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat = update.effective_message, update.effective_chat
    if msg is None or msg.sticker is None or chat is None or chat.type not in GROUP_TYPES:
        return

    cfg, db = _cfg(context), _db(context)
    set_name = msg.sticker.set_name  # None for stickers with no pack (e.g. detached/deleted sets)

    # Static, animated and video stickers all expose set_name the same way.
    if set_name and await asyncio.to_thread(db.is_approved, chat.id, set_name):
        return
    if cfg.allow_all_when_empty and await asyncio.to_thread(db.count_packs, chat.id) == 0:
        return
    if cfg.exempt_admins and await _is_admin(update, context):
        return

    try:
        await msg.delete()
    except TelegramError as exc:
        log.warning("Could not delete sticker in chat %s: %s", chat.id, exc)
        await _warn_missing_rights(chat.id, context, msg)
        return

    await _notify_removed(update, context, cfg)


async def _notify_removed(update: Update, context: ContextTypes.DEFAULT_TYPE, cfg: Config) -> None:
    """Short, self-deleting, rate-limited notice so members know why the sticker vanished."""
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not cfg.delete_notice or user is None or user.is_bot or msg.sender_chat is not None:
        return
    seen: Dict[Tuple[int, int], float] = context.application.bot_data.setdefault("notice_at", {})
    now = time.monotonic()
    if now - seen.get((chat.id, user.id), -1e9) < NOTICE_COOLDOWN_SECONDS:
        return
    if len(seen) > 5000:
        seen.clear()
    seen[(chat.id, user.id)] = now
    try:
        note = await context.bot.send_message(
            chat.id,
            f"🚫 {user.mention_html()}, that sticker pack isn't approved in this group.",
            parse_mode=ParseMode.HTML,
            **_thread_kwargs(msg),
        )
    except TelegramError:
        return
    _delete_later(note, NOTICE_TTL_SECONDS)


async def _warn_missing_rights(chat_id: int, context: ContextTypes.DEFAULT_TYPE, msg: Any = None) -> None:
    """Tell the group (at most once per cooldown) that the bot can't delete messages."""
    last = context.application.bot_data.setdefault("warned_at", {})
    now = time.monotonic()
    if now - last.get(chat_id, -WARN_COOLDOWN_SECONDS) < WARN_COOLDOWN_SECONDS:
        return
    last[chat_id] = now
    try:
        await context.bot.send_message(
            chat_id,
            "⚠️ I can't delete unauthorized stickers. Please make me an admin with the "
            "<b>Delete messages</b> permission.",
            parse_mode=ParseMode.HTML,
            **_thread_kwargs(msg),
        )
    except TelegramError:
        pass


async def on_migrate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Group upgraded to supergroup: keep its whitelist."""
    msg = update.effective_message
    if msg and msg.migrate_to_chat_id:
        await asyncio.to_thread(_db(context).migrate_chat, msg.chat_id, msg.migrate_to_chat_id)
        log.info("Migrated whitelist %s -> %s", msg.chat_id, msg.migrate_to_chat_id)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception while processing update", exc_info=context.error)
