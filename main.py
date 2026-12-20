import os
import asyncio
import logging
import sqlite3
import tempfile
import time
from pathlib import Path

from pyrogram import Client, filters, idle
from pyrogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, Message,
    CallbackQuery
)
from pyrogram.errors import UserNotParticipant, RPCError
from pyrogram.enums import ChatMemberStatus

# -------------------- CONFIG --------------------
API_ID = int(os.getenv("API_ID", "34552415"))
API_HASH = os.getenv("API_HASH", "a41d007169ca0f05f8cb99cd1b3273ec")
BOT_TOKEN = os.getenv("BOT_TOKEN", "9032025690:AAEOItbQCxLy8d_l7Zo-qavqlGf6cIGtdS0")
OWNER_ID = int(os.getenv("OWNER_ID", "9102328397"))
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "8546199829").split(",")
    if x.strip().isdigit()
}
if OWNER_ID:
    ADMIN_IDS.add(OWNER_ID)

DB_PATH = os.getenv("DB_PATH", "bot.db")
MAX_INPUT_MB = min(200, max(1, int(os.getenv("MAX_INPUT_MB", "200"))))
DEFAULT_FPS = min(8, max(5, int(os.getenv("DEFAULT_FPS", "8"))))
DEFAULT_WIDTH = min(320, max(160, int(os.getenv("DEFAULT_WIDTH", "320"))))
MAX_DURATION = min(15, max(1, int(os.getenv("MAX_DURATION", "10"))))
MAX_CONCURRENT = 1
BOT_NAME = os.getenv("BOT_NAME", "MK VIDEO TO GIF")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
log = logging.getLogger("mk-gif")
semaphore = asyncio.Semaphore(MAX_CONCURRENT)

if not (API_ID and API_HASH and BOT_TOKEN and OWNER_ID):
    raise RuntimeError("Set API_ID, API_HASH, BOT_TOKEN and OWNER_ID environment variables.")

app = Client(
    "mk_video_to_gif_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    workdir="."
)

# -------------------- DATABASE --------------------
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            first_name TEXT,
            username TEXT,
            joined_at INTEGER,
            banned INTEGER DEFAULT 0,
            conversions INTEGER DEFAULT 0
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY, value TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS channels (
            chat_id TEXT PRIMARY KEY, label TEXT
        )""")
        defaults = {
            "force_join": "0",
            "maintenance": "0",
            "welcome": "👋 Welcome to **MK VIDEO TO GIF**!\n\nSend me a video and I will convert it into a GIF.",
            "max_input_mb": str(MAX_INPUT_MB),
            "max_duration": str(MAX_DURATION),
            "fps": str(DEFAULT_FPS),
            "width": str(DEFAULT_WIDTH),
        }
        for k, v in defaults.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))

def get_setting(key, default=""):
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

def set_setting(key, value):
    with db() as con:
        con.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )

def add_user(user):
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id,first_name,username,joined_at) VALUES(?,?,?,?)",
            (user.id, user.first_name or "", user.username or "", int(time.time()))
        )
        con.execute(
            "UPDATE users SET first_name=?, username=? WHERE user_id=?",
            (user.first_name or "", user.username or "", user.id)
        )

def is_banned(user_id):
    with db() as con:
        row = con.execute("SELECT banned FROM users WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["banned"])

def set_ban(user_id, value):
    with db() as con:
        con.execute("UPDATE users SET banned=? WHERE user_id=?", (int(value), user_id))

def add_conversion(user_id):
    with db() as con:
        con.execute("UPDATE users SET conversions=conversions+1 WHERE user_id=?", (user_id,))

def all_user_ids():
    with db() as con:
        return [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE banned=0")]

def stats():
    with db() as con:
        users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        banned = con.execute("SELECT COUNT(*) n FROM users WHERE banned=1").fetchone()["n"]
        conversions = con.execute("SELECT COALESCE(SUM(conversions),0) n FROM users").fetchone()["n"]
    return users, banned, conversions

def channels():
    with db() as con:
        return [dict(r) for r in con.execute("SELECT chat_id,label FROM channels")]

def add_channel(chat_id, label):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO channels(chat_id,label) VALUES(?,?)",
                    (str(chat_id), label))

def remove_channel(chat_id):
    with db() as con:
        con.execute("DELETE FROM channels WHERE chat_id=?", (str(chat_id),))

# -------------------- KEYBOARDS --------------------
def home_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📖 How to use", callback_data="howto"),
         InlineKeyboardButton("⚙️ Settings", callback_data="user_settings")],
        [InlineKeyboardButton("ℹ️ About", callback_data="about"),
         InlineKeyboardButton("👑 Admin", callback_data="admin_home")]
    ])

def admin_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Statistics", callback_data="a_stats"),
         InlineKeyboardButton("📢 Broadcast", callback_data="a_broadcast")],
        [InlineKeyboardButton("🚫 Ban user", callback_data="a_ban"),
         InlineKeyboardButton("✅ Unban user", callback_data="a_unban")],
        [InlineKeyboardButton("➕ Add force-join", callback_data="a_addch"),
         InlineKeyboardButton("➖ Remove channel", callback_data="a_delch")],
        [InlineKeyboardButton("📋 Channel list", callback_data="a_channels"),
         InlineKeyboardButton("🔒 Force-join", callback_data="a_togglefj")],
        [InlineKeyboardButton("🛠 Maintenance", callback_data="a_togglemaint"),
         InlineKeyboardButton("🎛 Limits", callback_data="a_limits")],
        [InlineKeyboardButton("✏️ Welcome text", callback_data="a_welcome")],
        [InlineKeyboardButton("⬅️ Home", callback_data="home")]
    ])

def back_admin():
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Admin panel", callback_data="admin_home")]])

def is_admin(user_id):
    return user_id in ADMIN_IDS

async def check_join(user_id):
    if get_setting("force_join", "0") != "1":
        return True
    required = channels()
    if not required:
        return True
    for item in required:
        try:
            member = await app.get_chat_member(item["chat_id"], user_id)
            if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED):
                return False
        except UserNotParticipant:
            return False
        except Exception as e:
            log.warning("Force-join check failed for %s: %s", item["chat_id"], e)
            return False
    return True

async def join_keyboard():
    rows = []
    for item in channels():
        try:
            chat = await app.get_chat(item["chat_id"])
            link = chat.invite_link or (f"https://t.me/{chat.username}" if chat.username else None)
            if link:
                rows.append([InlineKeyboardButton(f"Join {item['label']}", url=link)])
        except Exception:
            pass
    rows.append([InlineKeyboardButton("🔄 I've joined", callback_data="check_join")])
    return InlineKeyboardMarkup(rows)

async def require_join(message):
    if await check_join(message.from_user.id):
        return True
    await message.reply_text(
        "🔐 **Join the required channel(s) first**, then tap I've joined.",
        reply_markup=await join_keyboard()
    )
    return False

# -------------------- COMMANDS --------------------
@app.on_message(filters.private & filters.command("start"))
async def start(_, message: Message):
    user = message.from_user
    add_user(user)
    if is_banned(user.id):
        return await message.reply_text("⛔ You are blocked from using this bot.")
    if get_setting("maintenance", "0") == "1" and not is_admin(user.id):
        return await message.reply_text("🛠 Bot is under maintenance. Please try again later.")
    if not await require_join(message):
        return
    await message.reply_text(
        get_setting("welcome"),
        reply_markup=home_kb(),
        disable_web_page_preview=True
    )

@app.on_message(filters.private & filters.command("help"))
async def help_cmd(_, message):
    await message.reply_text(
        "📖 **How to convert**\n\n"
        "1. Send a video as a file or video.\n"
        "2. Reply with `/convert` or simply send the video.\n"
        "3. The bot creates a GIF and sends it back.\n\n"
        "Optional command: `/convert 00:00:02 5` means start at 2 seconds and make a 5-second GIF."
    )

@app.on_message(filters.private & filters.command("admin"))
async def admin_cmd(_, message):
    if not is_admin(message.from_user.id):
        return await message.reply_text("⛔ Admin only.")
    await message.reply_text("👑 **MK Admin Control Panel**", reply_markup=admin_kb())

@app.on_message(filters.private & filters.command("id"))
async def id_cmd(_, message):
    await message.reply_text(f"Your Telegram ID: `{message.from_user.id}`")

# -------------------- CALLBACKS --------------------
@app.on_callback_query()
async def callbacks(_, query: CallbackQuery):
    uid = query.from_user.id
    data = query.data or ""
    if data == "check_join":
        if await check_join(uid):
            await query.message.edit_text("✅ Subscription verified!\n\nSend me a video to convert.", reply_markup=home_kb())
        else:
            await query.answer("You haven't joined all required channels yet.", show_alert=True)
        return
    if data == "home":
        return await query.message.edit_text(get_setting("welcome"), reply_markup=home_kb())
    if data == "howto":
        return await query.message.edit_text(
            "📖 **How to use**\n\nSend a video in this private chat. "
            "The bot will convert it to GIF. For a custom clip, reply to the video with:\n"
            "`/convert 00:00:03 6`",
            reply_markup=home_kb()
        )
    if data == "about":
        return await query.message.edit_text(
            "✨ **MK VIDEO TO GIF**\nFast video-to-GIF converter powered by FFmpeg.",
            reply_markup=home_kb()
        )
    if data == "user_settings":
        return await query.message.edit_text(
            f"🎛 Current defaults\nFPS: `{get_setting('fps')}`\nWidth: `{get_setting('width')}` px\n"
            f"Max clip: `{get_setting('max_duration')}` sec",
            reply_markup=home_kb()
        )
    if data.startswith("admin") or data.startswith("a_"):
        if not is_admin(uid):
            return await query.answer("Admin only.", show_alert=True)
    if data == "admin_home":
        return await query.message.edit_text("👑 **Admin Control Panel**", reply_markup=admin_kb())
    if data == "a_stats":
        u, b, c = stats()
        return await query.message.edit_text(
            f"📊 **Bot statistics**\n\n👥 Users: `{u}`\n🚫 Banned: `{b}`\n🎞 Conversions: `{c}`",
            reply_markup=back_admin()
        )
    if data == "a_channels":
        items = channels()
        body = "\n".join([f"• `{x['chat_id']}` — {x['label']}" for x in items]) or "No channels added."
        return await query.message.edit_text("📋 **Force-join channels**\n\n" + body, reply_markup=back_admin())
    if data == "a_togglefj":
        new = "0" if get_setting("force_join") == "1" else "1"
        set_setting("force_join", new)
        return await query.message.edit_text(f"🔒 Force-join is now **{'ON' if new == '1' else 'OFF'}**.", reply_markup=admin_kb())
    if data == "a_togglemaint":
        new = "0" if get_setting("maintenance") == "1" else "1"
        set_setting("maintenance", new)
        return await query.message.edit_text(f"🛠 Maintenance is now **{'ON' if new == '1' else 'OFF'}**.", reply_markup=admin_kb())
    prompts = {
        "a_broadcast": "Send the message you want to broadcast to all users.",
        "a_ban": "Send the numeric Telegram user ID to ban.",
        "a_unban": "Send the numeric Telegram user ID to unban.",
        "a_addch": "Send channel ID (example: -1001234567890) and a label separated by `|`. Add the bot as an administrator in that channel.",
        "a_delch": "Send the channel ID to remove.",
        "a_limits": "Send limits in this format: `MAX_MB FPS WIDTH MAX_SECONDS` (example: `200 8 320 10`). Free hosting maximums: 200 MB, 8 FPS, 320 px, 15 seconds.",
        "a_welcome": "Send the new welcome message. Markdown is supported."
    }
    if data in prompts:
        pending[uid] = data
        return await query.message.reply_text(prompts[data], reply_markup=back_admin())
    await query.answer()

pending = {}

@app.on_message(filters.private & filters.text & ~filters.command(["start", "help", "admin", "id"]))
async def admin_text(_, message: Message):
    uid = message.from_user.id
    if uid not in pending:
        return
    if not is_admin(uid):
        pending.pop(uid, None)
        return
    action = pending.pop(uid)
    value = message.text.strip()
    try:
        if action == "a_broadcast":
            sent = failed = 0
            status = await message.reply_text("📢 Broadcasting...")
            for user_id in all_user_ids():
                try:
                    await app.send_message(user_id, value)
                    sent += 1
                except Exception:
                    failed += 1
                await asyncio.sleep(0.04)
            return await status.edit_text(f"✅ Broadcast finished.\nSent: `{sent}`\nFailed: `{failed}`")
        if action in ("a_ban", "a_unban"):
            target = int(value)
            set_ban(target, action == "a_ban")
            return await message.reply_text(f"✅ User `{target}` {'banned' if action == 'a_ban' else 'unbanned'}.", reply_markup=admin_kb())
        if action == "a_addch":
            chat_id, label = [x.strip() for x in value.split("|", 1)]
            add_channel(chat_id, label)
            return await message.reply_text("✅ Channel saved. Ensure the bot is an administrator there.", reply_markup=admin_kb())
        if action == "a_delch":
            remove_channel(value)
            return await message.reply_text("✅ Channel removed.", reply_markup=admin_kb())
        if action == "a_limits":
            mb, fps, width, duration = map(int, value.split())
            if not (1 <= mb <= 200 and 5 <= fps <= 8 and 160 <= width <= 320 and 1 <= duration <= 15):
                raise ValueError("Free hosting limits: size 1-200 MB, FPS 5-8, width 160-320, duration 1-15 sec.")
            for k, v in (("max_input_mb", mb), ("fps", fps), ("width", width), ("max_duration", duration)):
                set_setting(k, v)
            return await message.reply_text("✅ Limits updated.", reply_markup=admin_kb())
        if action == "a_welcome":
            set_setting("welcome", value)
            return await message.reply_text("✅ Welcome message updated.", reply_markup=admin_kb())
    except Exception as e:
        await message.reply_text(f"❌ Could not complete: `{e}`", reply_markup=admin_kb())

# -------------------- CONVERSION --------------------
def parse_convert_args(text):
    parts = (text or "").split()
    start = parts[1] if len(parts) > 1 else "0"
    duration = int(parts[2]) if len(parts) > 2 else int(get_setting("max_duration", str(MAX_DURATION)))
    return start, duration

def is_video(message):
    return bool(
        message.video or message.animation or
        (message.document and (message.document.mime_type or "").startswith("video/"))
    )

@app.on_message(filters.private & (filters.video | filters.animation | filters.document))
async def video_handler(_, message: Message):
    if not message.from_user:
        return
    add_user(message.from_user)
    uid = message.from_user.id
    if is_banned(uid):
        return await message.reply_text("⛔ You are blocked from using this bot.")
    if get_setting("maintenance", "0") == "1" and not is_admin(uid):
        return await message.reply_text("🛠 Bot is under maintenance.")
    if not await require_join(message):
        return
    if not is_video(message):
        return await message.reply_text("⚠️ Please send a video file.")
    media = message.video or message.animation or message.document
    size_mb = media.file_size / (1024 * 1024)
    max_mb = int(get_setting("max_input_mb", str(MAX_INPUT_MB)))
    if size_mb > max_mb:
        return await message.reply_text(f"❌ File is {size_mb:.1f} MB. Current limit: {max_mb} MB.")
    status = await message.reply_text("⏳ Video received. Preparing your GIF...")
    async with semaphore:
        with tempfile.TemporaryDirectory(prefix="mkgif_") as td:
            src = str(Path(td) / "input_video")
            out = str(Path(td) / "output.gif")
            try:
                await app.download_media(message, file_name=src)
                # Default conversion: first N seconds. Reply /convert with custom start + duration
                start, duration = "0", int(get_setting("max_duration", str(MAX_DURATION)))
                if message.caption and message.caption.startswith("/convert"):
                    try:
                        start, duration = parse_convert_args(message.caption)
                    except Exception:
                        pass
                duration = max(1, min(duration, int(get_setting("max_duration", str(MAX_DURATION)))))
                fps = int(get_setting("fps", str(DEFAULT_FPS)))
                width = int(get_setting("width", str(DEFAULT_WIDTH)))
                vf = f"fps={fps},scale={width}:-1:flags=fast_bilinear,split[s0][s1];[s0]palettegen=max_colors=96[p];[s1][p]paletteuse=dither=none"
                cmd = [
                    "ffmpeg", "-y", "-threads", "1", "-filter_threads", "1",
                    "-filter_complex_threads", "1", "-ss", start, "-i", src,
                    "-t", str(duration), "-an", "-sn", "-dn", "-filter_complex", vf,
                    "-loop", "0", out
                ]
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
                )
                _, err = await proc.communicate()
                if proc.returncode != 0 or not os.path.exists(out):
                    log.error("FFmpeg error: %s", err.decode(errors="ignore")[-1500:])
                    return await status.edit_text("❌ Conversion failed. Please try another video.")
                gif_size = os.path.getsize(out)
                if gif_size > 50 * 1024 * 1024:
                    return await status.edit_text(
                        "⚠️ GIF is larger than Telegram's normal bot upload limit (50 MB). "
                        "Try a shorter clip, lower FPS, or smaller width."
                    )
                await message.reply_animation(
                    animation=out,
                    caption="✨ **GIF converted successfully!**\nPowered by MK VIDEO TO GIF"
                )
                add_conversion(uid)
                await status.delete()
            except Exception as e:
                log.exception("Conversion failed")
                await status.edit_text(f"❌ Error: `{str(e)[:250]}`")

# -------------------- STARTUP --------------------
async def health_client(reader, writer):
    try:
        request = await asyncio.wait_for(reader.readline(), timeout=5)
        while True:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            if line in (b"\r\n", b"\n", b""):
                break
        path = request.decode("latin-1", errors="ignore").split(" ")[1] if request else "/"
        if path in ("/", "/health"):
            body = b"MK VIDEO TO GIF bot is running"
            status = b"200 OK"
        else:
            body = b"Not Found"
            status = b"404 Not Found"
        writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Type: text/plain\r\nContent-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass

async def main():
    init_db()
    port = int(os.getenv("PORT", "10000"))
    server = await asyncio.start_server(health_client, "0.0.0.0", port)
    log.info("Health server listening on port %s", port)
    try:
        await app.start()
        me = await app.get_me()
        log.info("Bot started as @%s", me.username)
        await idle()
    finally:
        await app.stop()
        server.close()
        await server.wait_closed()

if __name__ == "__main__":
    app.run(main())
