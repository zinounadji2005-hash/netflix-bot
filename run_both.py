#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
الملف الوحيد لتشغيل البوتين — Netflix NFToken
================================================

    python run_both.py

يشغّل البوت الأساسي (@Netflix4dzbot) وبوت المطور (@netflixdzadminbot)
في عملية Python واحدة وبحلقة أحداث واحدة، ويُخرج سجلاتهما معاً.

لماذا عملية واحدة؟
    البوتين يتشاركان نفس المجلد (cookies_ready/ — points.json —
    referrals.json). التشغيل في عملية واحدة يضمن رؤية نفس الملفات
    فوراً وبلا تعارض، ويكفيه خدمة (Service) واحدة في Railway
    بأمر التشغيل:  python run_both.py

الإيقاف: SIGTERM (Railway) أو Ctrl+C — يُغلق البوتين بشكل نظيف.
"""

from __future__ import annotations

import asyncio
import signal

from telegram import Update

import admin_bot
import bot

BANNER = "=" * 64


def _print_banners() -> bool:
    """Print startup info for both bots. Returns False if a token is missing."""
    missing = False

    if not bot.BOT_TOKEN or bot.BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        print(BANNER)
        print("MAIN BOT TOKEN MISSING (edit BOT_TOKEN in bot.py)")
        print(BANNER)
        missing = True

    if (
        not admin_bot.ADMIN_BOT_TOKEN
        or admin_bot.ADMIN_BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE"
    ):
        print(BANNER)
        print("ADMIN BOT TOKEN MISSING (edit ADMIN_BOT_TOKEN in admin_bot.py)")
        print(BANNER)
        missing = True

    if missing:
        return False

    bot.ensure_directories()
    print(BANNER)
    print("Netflix NFToken — both bots in one process")
    print(BANNER)
    print(f"Base directory : {bot.BASE_DIR}")
    print(
        f"Queue ready    : {bot.READY_DIR} "
        f"({len(bot.list_cookie_files(bot.READY_DIR))} file(s))"
    )
    print(
        f"Points file    : {bot.POINTS_FILE} "
        f"({len(bot.load_points())} user(s) on record)"
    )
    print(
        f"Main bot       : @{_bot_username(bot.BOT_TOKEN)}  |  "
        f"new-user bonus {bot.DEFAULT_POINTS} pts  |  dev: @{bot.DEV_USERNAME}"
    )
    print(
        f"Admin bot      : @{_bot_username(admin_bot.ADMIN_BOT_TOKEN)}  |  "
        f"allowed IDs: {sorted(admin_bot.ADMIN_IDS)}"
    )
    print(BANNER)
    return True


def _bot_username(token: str) -> str:
    """Extract the bot username from the token prefix (purely cosmetic)."""
    try:
        bot_id = token.split(":", 1)[0]
        return f"bot_id_{bot_id}"
    except Exception:  # noqa: BLE001
        return "unknown"


async def _start(app, label: str) -> None:
    await app.initialize()
    await app.start()
    await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
    print(f"[RUN] {label}: polling started", flush=True)


async def _stop(app, label: str) -> None:
    try:
        if app.updater is not None and app.updater.running:
            await app.updater.stop()
        if app.running:
            await app.stop()
        await app.shutdown()
        print(f"[RUN] {label}: stopped cleanly", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[RUN] {label}: shutdown error: {exc}", flush=True)


async def run() -> int:
    main_app = bot.build_application()
    admin_app = admin_bot.build_application()

    try:
        await _start(main_app, "main bot (@Netflix4dzbot)")
        await _start(admin_app, "admin bot (@netflixdzadminbot)")
    except Exception as exc:  # noqa: BLE001
        print(f"[RUN] startup failed: {exc}", flush=True)
        await _stop(main_app, "main bot")
        await _stop(admin_app, "admin bot")
        return 1

    print("[RUN] both bots are live — send /start to either one", flush=True)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError, ValueError):
            pass  # Windows: Ctrl+C raises KeyboardInterrupt instead

    try:
        await stop_event.wait()
    except asyncio.CancelledError:
        pass

    print("[RUN] shutting down...", flush=True)
    await _stop(admin_app, "admin bot")
    await _stop(main_app, "main bot")
    return 0


def main() -> int:
    if not _print_banners():
        return 1
    try:
        return asyncio.run(run())
    except KeyboardInterrupt:
        print("\n[RUN] interrupted", flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
