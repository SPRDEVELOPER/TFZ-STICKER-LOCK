import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import menu  # noqa: E402
from config import Config  # noqa: E402
from ui import bar, progress_text  # noqa: E402


class MenuTests(unittest.TestCase):
    def ctx(self):
        return NS(bot=NS(username="LockBot"))

    def test_home_markup_buttons(self):
        cfg = Config("t", "x", True, False, "INFO", False, support_url="https://t.me/s", updates_url="https://t.me/u")
        rows = menu.home_markup(cfg, self.ctx()).inline_keyboard
        flat = [b for r in rows for b in r]
        urls = [b.url for b in flat if b.url]
        self.assertIn("https://t.me/LockBot?startgroup=true&admin=delete_messages+change_info", urls)
        self.assertIn("https://t.me/s", urls)
        self.assertEqual({b.callback_data for b in flat if b.callback_data},
                         {"menu:how", "menu:cmds", "menu:feat", "menu:about"})

    def test_optional_buttons_hidden(self):
        cfg = Config("t", "x", True, False, "INFO", False)
        flat = [b for r in menu.home_markup(cfg, self.ctx()).inline_keyboard for b in r]
        self.assertFalse(any(b.url and "t.me/s" in b.url for b in flat))

    def test_every_page_has_back_button(self):
        back = menu.back_markup(self.ctx()).inline_keyboard
        self.assertEqual(back[-1][0].callback_data, "menu:home")
        for page in menu.PAGES.values():
            self.assertLess(len(page), 1024)  # fits a photo caption

    def test_home_fits_caption_and_formats(self):
        self.assertLess(len(menu.HOME.format(name="X")), 1024)

    def test_progress_bar(self):
        self.assertEqual(bar(0, 3), "▱▱▱▱▱▱▱▱")
        self.assertEqual(bar(3, 3), "▰▰▰▰▰▰▰▰")
        self.assertIn("100%", progress_text("t", 3, 3))


if __name__ == "__main__":
    unittest.main()
