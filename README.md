# Sticker Pack Lock Bot

A Telegram bot that keeps a group's stickers to an **approved whitelist of sticker packs**.
Anything from a pack that isn't approved is deleted the moment it's posted.

Two commands, both for group owner / administrators only:

| Command | What it does |
|---|---|
| `/addpack <link> [<link> ...]` | Approve one or more sticker packs. Also works as a reply to a sticker. |
| `/removepack <link> [<link> ...]` | Remove approved packs. Their stickers are blocked immediately. Also works as a reply to a sticker. |

`/start` opens an animated menu (private chat) with inline buttons: Add to group, How it works,
Commands, Features, About, plus optional Support / Updates links. It is a menu only, not a management command.

Run either command with no arguments to see usage and the group's current approved list.
Accepted formats: `https://t.me/addstickers/Name`, `t.me/addstickers/Name`,
`tg://addstickers?set=Name`, or the bare pack name.

## How it works

- Every incoming sticker message (static, animated `.tgs`, video `.webm`) is checked: its
  `set_name` must be in **that group's** approved list, otherwise the message is deleted.
- Text, photos, videos, documents, GIFs and everything else are never touched.
- Each group has its own independent list, stored in SQLite and kept across restarts.
- Stickers with no pack at all (`set_name` empty) are deleted too, since they can't be approved.
- Groups upgraded to supergroups keep their list automatically.

> **Limitation (Telegram Bot API):** a bot cannot hide members' *personal* sticker packs from
> their native sticker keyboard. Enforcement is server-side: unauthorized stickers are deleted.
>
> **What the bot can do:** pin one approved pack as the group's own **group sticker pack**
> (see below), which Telegram shows in the group's sticker panel for every member.

Custom emoji packs are not sticker messages and aren't affected by this bot.

## Group sticker pack (auto-pinned)

When an admin runs `/addpack`, the bot also sets that pack as the group's sticker pack via
Telegram's `setChatStickerSet`, so it appears in the group's sticker panel for everyone.

- Telegram allows **one** group sticker pack per group. If you add several packs in one command,
  the first becomes the group pack. To switch, run `/addpack` again with the pack you want.
  Other approved packs stay allowed, but members use them via the pack link.
- Removing the pinned pack automatically switches to the newest remaining approved pack, or clears it.
- **Supergroups only**, and the bot needs the **Change group info** admin right (in addition to
  *Delete messages*). If Telegram refuses (e.g. missing right or group not eligible), the pack is
  still approved and the reply says why it couldn't be pinned.
- Disable with `AUTO_GROUP_PACK=false`.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Add the bot to your group and promote it to **admin with "Delete messages" and "Change group info"**.
   (Being an admin also lets it see all messages regardless of privacy mode.)
3. As a group admin, send `/addpack https://t.me/addstickers/YourPack`.

### Behaviour switches (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN` | – | **Required.** |
| `DB_PATH` | `$RAILWAY_VOLUME_MOUNT_PATH/stickerlock.db`, else `./data/stickerlock.db` | SQLite file location. |
| `ENFORCE_ON_ADMINS` | `false` | `false`: owner/admins may send any sticker. `true`: the lock applies to them too. |
| `ALLOW_ALL_WHEN_EMPTY` | `false` | `true`: a group with no approved packs allows all stickers until the first pack is added. Default is strict (no packs = no stickers). |
| `START_IMAGE_URL` | – | Photo / GIF / mp4 (URL or Telegram file_id) shown on the `/start` panel. |
| `SUPPORT_URL` | – | Adds a 💬 Support button to the menu. |
| `UPDATES_URL` | – | Adds a 📢 Updates button to the menu. |
| `DELETE_NOTICE` | `true` | Short self-deleting notice (6 s, max once per user per 30 s) when a sticker is removed. |
| `AUTO_GROUP_PACK` | `true` | Pin the added pack as the group sticker pack. |
| `LOG_LEVEL` | `INFO` | Python logging level. |

## Look & feel

- Animated boot sequence and inline-button menu on `/start`.
- `/addpack` and `/removepack` show animated progress bars and a clean result card with the approved-pack count.
- A welcome card is posted when the bot is added to a group, and again when it is promoted to admin
  (it tells you if the *Delete messages* permission is still missing).
- Bot profile description and command menus are set automatically on startup.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # put your BOT_TOKEN in it
python bot.py
python -m unittest discover -s tests   # run the tests
```

## Deploy on Railway (24/7)

1. Push this repo to GitHub.
2. Railway → **New Project → Deploy from GitHub repo** → pick it.
3. **Variables:** add `BOT_TOKEN`.
4. **Volume (important):** open the service → **Settings → Volumes → Add Volume**, mount path `/data`.
   Railway's disk is wiped on every redeploy; without a volume your approved packs are lost.
   The bot picks the volume up automatically via `RAILWAY_VOLUME_MOUNT_PATH`
   (or set `DB_PATH=/data/stickerlock.db` yourself).
5. The `Procfile` / `railway.json` run it as a long-lived **worker** (`python bot.py`, long polling).
   There is no web port to expose; restarts happen automatically on crash.
6. Check **Deploy Logs** for `Started as @yourbot` and `Using database at /data/stickerlock.db`.

Keep the service to **one replica**: two instances polling the same token will conflict.

## Deploy on Render (alternative)

Create a **Background Worker** (not a Web Service). Build: `pip install -r requirements.txt`,
Start: `python bot.py`. Add `BOT_TOKEN`, attach a **Disk** at `/var/data` and set
`DB_PATH=/var/data/stickerlock.db`.

## Project layout

```
bot.py          entry point, handler wiring
handlers.py     /addpack, /removepack, sticker enforcement
menu.py         /start animation, inline menu, group welcome
ui.py           progress bars + paced status messages
database.py     SQLite layer (per-chat whitelist)
config.py       environment configuration
utils.py        link parsing + message formatting
tests/          unit tests (no network needed)
Procfile, railway.json, requirements.txt, .python-version, .env.example
```
