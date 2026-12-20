# MK VIDEO TO GIF Telegram Bot — Render Free Web Service

Pyrogram + FFmpeg Telegram video-to-GIF bot. This package is configured for a **Render Free Web Service** (not a paid Background Worker).

## What was adjusted for the free instance

- Render service changed to `web` with a lightweight `/health` HTTP endpoint so the service binds to Render's `PORT`.
- No paid plan or paid persistent disk is configured.
- One conversion at a time.
- Default input limit: 200 MB; default conversion: 10 seconds, 8 FPS, 320 px wide.
- FFmpeg uses one thread and reduced palette settings to lower peak memory use.
- API credentials are no longer embedded in source code; set them as Render environment variables.

**Important limitations:** Render Free Web Services can spin down after about 15 minutes without inbound HTTP traffic. A Telegram bot that only polls Telegram may therefore become unavailable while the web service is asleep; this setup is not guaranteed to run 24/7 for free. Free instances also have limited RAM/CPU. A 200 MB input limit is only an upload cap, not a promise that every 200 MB video can be converted without an out-of-memory restart. Large/long/high-resolution videos may still fail. The free filesystem is temporary: SQLite data (users, settings, channels, statistics) can be lost when the instance restarts or redeploys.

## Deploy

1. Push this folder to your GitHub repository.
2. In Render, choose **New + → Blueprint** and select the repository (or create a **Web Service** from the repo).
3. Ensure the service plan is **Free** and the service type is **Web Service**.
4. Add these environment variables in Render:
   - `API_ID` — from https://my.telegram.org
   - `API_HASH` — from https://my.telegram.org
   - `BOT_TOKEN` — from @BotFather
   - `OWNER_ID` — your numeric Telegram user ID
5. Deploy. Render installs FFmpeg from `apt.txt` and starts `python main.py`.

## Suggested Render settings

- Build command: `pip install -r requirements.txt`
- Start command: `python main.py`
- Health check path: `/health`

## Commands and admin panel

- `/start` — Start bot
- `/help` — Usage
- `/id` — Telegram user ID
- `/admin` — Admin panel (admins only)

The admin panel retains statistics, broadcast, ban/unban, force-join channels, maintenance mode and welcome-text controls. Free-hosting conversion limits are capped at 200 MB, 8 FPS, 320 px and 15 seconds; defaults are 200 MB / 8 FPS / 320 px / 10 seconds.

## Security

Do not commit API credentials or bot tokens to GitHub. If a token was previously exposed, revoke it with @BotFather and use the newly generated token in Render's environment variables.
