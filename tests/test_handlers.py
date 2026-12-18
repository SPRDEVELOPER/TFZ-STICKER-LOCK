import asyncio
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telegram.constants import ChatMemberStatus, ChatType  # noqa: E402

import handlers  # noqa: E402
import ui  # noqa: E402

ui.StatusMessage.MIN_GAP = 0  # no pacing in tests
from config import Config  # noqa: E402
from database import Database  # noqa: E402


def make_ctx(db, status=ChatMemberStatus.MEMBER, exempt_admins=True, allow_empty=False):
    cfg = Config("t", ":memory:", exempt_admins, allow_empty, "INFO", False, delete_notice=False)
    bot = NS(get_chat_member=AsyncMock(return_value=NS(status=status)),
             get_sticker_set=AsyncMock(return_value=NS(name="Cats_By_Bot", title="Cats", sticker_type="regular")),
             send_message=AsyncMock(), set_chat_sticker_set=AsyncMock(), delete_chat_sticker_set=AsyncMock())
    app = NS(bot_data={"db": db, "config": cfg})
    return NS(application=app, bot=bot, args=[])


def make_update(chat_id=-1, sticker_set="x", sender_chat=None):
    sent = NS(edit_text=AsyncMock(), delete=AsyncMock())
    msg = NS(sticker=NS(set_name=sticker_set), delete=AsyncMock(), reply_text=AsyncMock(return_value=sent),
             sender_chat=sender_chat, reply_to_message=None)
    return NS(effective_message=msg, effective_chat=NS(id=chat_id, type=ChatType.SUPERGROUP),
              effective_user=NS(id=5)), msg


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def run_(self, coro):
        return asyncio.run(coro)

    def test_unapproved_deleted_approved_kept(self):
        ctx = make_ctx(self.db)
        upd, msg = make_update(sticker_set="Other")
        self.run_(handlers.on_sticker(upd, ctx))
        msg.delete.assert_awaited()

        self.db.add_pack(-1, "other", "O", 1)
        upd, msg = make_update(sticker_set="OTHER")
        self.run_(handlers.on_sticker(upd, ctx))
        msg.delete.assert_not_awaited()

    def test_no_set_name_deleted(self):
        upd, msg = make_update(sticker_set=None)
        self.run_(handlers.on_sticker(upd, make_ctx(self.db)))
        msg.delete.assert_awaited()

    def test_remove_takes_effect_immediately(self):
        self.db.add_pack(-1, "a", "A", 1)
        ctx = make_ctx(self.db, status=ChatMemberStatus.ADMINISTRATOR, exempt_admins=False)
        ctx.args = ["https://t.me/addstickers/a"]
        upd, _ = make_update()
        self.run_(handlers.removepack(upd, ctx))
        upd, msg = make_update(sticker_set="a")
        self.run_(handlers.on_sticker(upd, ctx))
        msg.delete.assert_awaited()

    def test_non_admin_cannot_add(self):
        ctx = make_ctx(self.db, status=ChatMemberStatus.MEMBER)
        ctx.args = ["https://t.me/addstickers/Cats_By_Bot"]
        upd, _ = make_update()
        self.run_(handlers.addpack(upd, ctx))
        self.assertEqual(self.db.count_packs(-1), 0)

    def test_admin_add_and_isolation(self):
        ctx = make_ctx(self.db, status=ChatMemberStatus.OWNER)
        ctx.args = ["https://t.me/addstickers/Cats_By_Bot"]
        upd, _ = make_update(chat_id=-1)
        self.run_(handlers.addpack(upd, ctx))
        self.assertTrue(self.db.is_approved(-1, "cats_by_bot"))
        self.assertFalse(self.db.is_approved(-2, "cats_by_bot"))

    def test_addpack_pins_group_sticker_pack(self):
        ctx = make_ctx(self.db, status=ChatMemberStatus.OWNER)
        ctx.args = ["https://t.me/addstickers/Cats_By_Bot"]
        upd, _ = make_update(chat_id=-1)
        self.run_(handlers.addpack(upd, ctx))
        ctx.bot.set_chat_sticker_set.assert_awaited_once_with(-1, "cats_by_bot")
        self.assertEqual(self.db.get_group_pack(-1), "cats_by_bot")

    def test_readd_existing_pack_repins_it(self):
        self.db.add_pack(-1, "cats_by_bot", "Cats", 1)
        ctx = make_ctx(self.db, status=ChatMemberStatus.OWNER)
        ctx.args = ["Cats_By_Bot"]
        upd, _ = make_update(chat_id=-1)
        self.run_(handlers.addpack(upd, ctx))
        ctx.bot.set_chat_sticker_set.assert_awaited_once()

    def test_failure_to_pin_does_not_block_approval(self):
        from telegram.error import BadRequest
        ctx = make_ctx(self.db, status=ChatMemberStatus.OWNER)
        ctx.bot.set_chat_sticker_set = AsyncMock(side_effect=BadRequest("Not enough rights"))
        ctx.args = ["Cats_By_Bot"]
        upd, _ = make_update(chat_id=-1)
        self.run_(handlers.addpack(upd, ctx))
        self.assertTrue(self.db.is_approved(-1, "cats_by_bot"))
        self.assertIsNone(self.db.get_group_pack(-1))

    def test_removing_pinned_pack_switches_to_remaining(self):
        self.db.add_pack(-1, "old", "Old", 1)
        self.db.add_pack(-1, "newer", "Newer", 1)
        self.db.set_group_pack(-1, "newer")
        ctx = make_ctx(self.db, status=ChatMemberStatus.OWNER)
        ctx.args = ["newer"]
        upd, _ = make_update(chat_id=-1)
        self.run_(handlers.removepack(upd, ctx))
        ctx.bot.set_chat_sticker_set.assert_awaited_once_with(-1, "old")
        self.assertEqual(self.db.get_group_pack(-1), "old")

    def test_removing_last_pinned_pack_clears_group_pack(self):
        self.db.add_pack(-1, "only", "Only", 1)
        self.db.set_group_pack(-1, "only")
        ctx = make_ctx(self.db, status=ChatMemberStatus.OWNER)
        ctx.args = ["only"]
        upd, _ = make_update(chat_id=-1)
        self.run_(handlers.removepack(upd, ctx))
        ctx.bot.delete_chat_sticker_set.assert_awaited_once_with(-1)
        self.assertIsNone(self.db.get_group_pack(-1))

    def test_admin_exemption_flag(self):
        ctx = make_ctx(self.db, status=ChatMemberStatus.ADMINISTRATOR, exempt_admins=True)
        upd, msg = make_update(sticker_set="zzz")
        self.run_(handlers.on_sticker(upd, ctx))
        msg.delete.assert_not_awaited()
        ctx = make_ctx(self.db, status=ChatMemberStatus.ADMINISTRATOR, exempt_admins=False)
        upd, msg = make_update(sticker_set="zzz")
        self.run_(handlers.on_sticker(upd, ctx))
        msg.delete.assert_awaited()


if __name__ == "__main__":
    unittest.main()
