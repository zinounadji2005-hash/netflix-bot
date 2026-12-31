#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Netflix NFToken — Admin Bot (بوت المطور)
==========================================

بوت إدارة منفصل يعمل بجانب البوت الأساسي (bot.py) ونفس المجلد، ويقوم ب:

  1) إضافة ملفات كوكي جديدة إلى cookies_ready/ الخاصة بالبوت الأساسي
     (إرسال ملف .txt/.json أو لصق نص الكوكي مباشرة)
  2) إعطاء / تعيين / عرض رصيد النقاط لأي مستخدم عبر معرّفه (ID)
     من خلال ملف points.json المشترك مع البوت الأساسي

الصلاحية: معرّفان فقط (ADMIN_IDS بالأسفل) — أي مستخدم آخر يُرفض.

التشغيل:
    python admin_bot.py
"""

from __future__ import annotations

import io
import os
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ---------------------------------------------------------------------------
# منطق مشترك مع البوت الأساسي (تحليل الكوكيز، الطابور، النقاط)
# ---------------------------------------------------------------------------
from bot import (
    DEFAULT_POINTS,
    READY_DIR,
    SUPPORTED_EXTENSIONS,
    count_files_recursive,
    decode_bytes_with_fallback,
    ensure_directories,
    esc,
    get_points,
    grant_points,
    list_cookie_files,
    load_points,
    looks_like_cookie_text,
    set_points,
    unique_path,
)

# ===========================================================================
# الإعدادات
# ===========================================================================

# توكن بوت المطور من @BotFather (أولوية لمتغير البيئة ADMIN_BOT_TOKEN)
ADMIN_BOT_TOKEN: str = (
    os.environ.get("ADMIN_BOT_TOKEN", "").strip()
    or "9290255368:AAEzZlmX1WwtgFoOA-EnkyRYMjKCs9CvSPc"
)

# المطورون المسموحون وحدهم باستخدام هذا البوت
ADMIN_IDS: set[int] = {
    8971924831,
    8158352038,
}

MAX_LIST_ENTRIES = 50       # أقصى عدد أرصدة تُعرض في /list
MAX_QUEUE_LIST = 25         # أقصى عدد ملفات تُعرض في /queue

HELP_TEXT = """🛠️ <b>بوت المطور — الأوامر</b>

/start — القائمة الرئيسية
/addpoints ID AMOUNT — شحن رصيد مستخدم
مثال: <code>/addpoints 123456 20</code>

/setpoints ID AMOUNT — تعيين الرصيد مباشرة
مثال: <code>/setpoints 123456 0</code>

/balance [ID] — عرض رصيد مستخدم (بدون معرّف = رصيدك)
/list — عرض كل الأرصدة
/queue — عرض ملفات cookies_ready/
/clear — حذف كل ملفات cookies_ready/
/help — هذه الرسالة

📦 <b>طريقة إرسال الكوكيز (الأسلوب الأساسي):</b>
أرسل <b>ملف ZIP</b> يحتوي على ملفات <code>.txt</code>/<code>.json</code> —
يُحذف كل ما هو موجود في <code>cookies_ready/</code> ويُستبدل بملفات الـ ZIP.
(إرسال ملف واحد مباشرة يعمل بنفس الطريقة: استبدال كامل).

🪙 رصيد افتراضي للمستخدم الجديد: <b>{default}</b> نقطة""".format(
    default=DEFAULT_POINTS
)


# ===========================================================================
# أدوات البوت
# ===========================================================================


async def reply(update: Update, text: str, **kwargs: Any):
    """Reply in the right place (message or callback-query message)."""
    if update.callback_query is not None:
        return await update.callback_query.message.reply_text(text, **kwargs)
    if update.message is not None:
        return await update.message.reply_text(text, **kwargs)
    return None


async def require_admin(update: Update) -> bool:
    """Allow only the configured developer IDs; everyone else is rejected."""
    user = update.effective_user
    if user is not None and user.id in ADMIN_IDS:
        return True

    uid = user.id if user is not None else "—"
    uname = f"@{user.username}" if user and user.username else "—"
    print(f"[ADMIN-DENIED] id={uid} username={uname}", flush=True)
    await reply(
        update,
        "⛔ <b>هذا البوت خاص بالمطورين فقط.</b>\n\n"
        f"🆔 معرّفك: <code>{esc(uid)}</code>\n"
        f"👤 {esc(uname)}",
        parse_mode=ParseMode.HTML,
    )
    return False


def parse_two_ints(args: list[str]) -> tuple[int, int] | None:
    """Parse '<id> <amount>' from command arguments; None when invalid."""
    if len(args) < 2:
        return None
    raw_id, raw_amount = args[0], args[1]
    if not raw_id.lstrip("-").isdigit() or not raw_amount.lstrip("-").isdigit():
        return None
    return int(raw_id), int(raw_amount)


# ===========================================================================
# أوامر إدارة النقاط
# ===========================================================================


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return
    ensure_directories()
    user = update.effective_user
    uid = esc(user.id if user else "—")
    ready = len(list_cookie_files(READY_DIR))
    users = len(load_points())

    text = (
        "🛠️ <b>أهلًا بك في بوت المطور</b>\n\n"
        f"🆔 معرّفك: <code>{uid}</code>\n"
        f"🪙 مستخدمون مسجّلون: <b>{users}</b>\n"
        f"📁 ملفات في <code>cookies_ready/</code>: <b>{ready}</b>\n\n"
        "أرسل ملف الكوكي لإضافته، أو استخدم أوامر النقاط أدناه.\n"
        "اكتب /help لعرض كل الأوامر."
    )
    await reply(update, text, parse_mode=ParseMode.HTML)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return
    await reply(update, HELP_TEXT, parse_mode=ParseMode.HTML)


async def cmd_addpoints(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return
    parsed = parse_two_ints(context.args or [])
    if parsed is None:
        await reply(
            update,
            "⚠️ الصيغة: <code>/addpoints ID AMOUNT</code>\n"
            "مثال: <code>/addpoints 123456 20</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    user_id, amount = parsed
    balance = grant_points(user_id, amount)
    sign = "+" if amount >= 0 else ""
    print(f"[GRANT] id={user_id} amount={amount} -> balance={balance}", flush=True)
    await reply(
        update,
        f"✅ <b>تم تعديل الرصيد</b>\n\n"
        f"🆔 المستخدم: <code>{user_id}</code>\n"
        f"🪙 التعديل: <b>{sign}{amount}</b> نقطة\n"
        f"💰 الرصيد الجديد: <b>{balance}</b> نقطة",
        parse_mode=ParseMode.HTML,
    )


async def cmd_setpoints(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return
    parsed = parse_two_ints(context.args or [])
    if parsed is None:
        await reply(
            update,
            "⚠️ الصيغة: <code>/setpoints ID AMOUNT</code>\n"
            "مثال: <code>/setpoints 123456 0</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    user_id, value = parsed
    balance = set_points(user_id, value)
    print(f"[SET] id={user_id} value={value} -> balance={balance}", flush=True)
    await reply(
        update,
        f"✅ <b>تم تعيين الرصيد</b>\n\n"
        f"🆔 المستخدم: <code>{user_id}</code>\n"
        f"💰 الرصيد: <b>{balance}</b> نقطة",
        parse_mode=ParseMode.HTML,
    )


async def cmd_balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return

    args = context.args or []
    if args:
        if not args[0].lstrip("-").isdigit():
            await reply(
                update,
                "⚠️ الصيغة: <code>/balance ID</code>",
                parse_mode=ParseMode.HTML,
            )
            return
        user_id = int(args[0])
    else:
        user_id = update.effective_user.id

    balance = get_points(user_id)
    exists = str(user_id) in load_points()
    status = "مسجّل" if exists else "مستخدم جديد (لم يستخدم البوت بعد)"
    await reply(
        update,
        f"🆔 المستخدم: <code>{user_id}</code>\n"
        f"💰 الرصيد: <b>{balance}</b> نقطة\n"
        f"📌 الحالة: {status}",
        parse_mode=ParseMode.HTML,
    )


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return
    points = load_points()
    if not points:
        await reply(
            update,
            "🟡 لا يوجد مستخدمون مسجّلون بعد في <code>points.json</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    items = sorted(points.items(), key=lambda kv: int(kv[0]))
    shown = items[:MAX_LIST_ENTRIES]
    lines = "\n".join(
        f"• <code>{esc(uid)}</code> — <b>{balance}</b> نقطة"
        for uid, balance in shown
    )
    more = (
        f"\n… و<b>{len(items) - MAX_LIST_ENTRIES}</b> مستخدم آخر."
        if len(items) > MAX_LIST_ENTRIES
        else ""
    )
    total = sum(int(v) for _, v in items)
    text = (
        f"🪙 <b>الأرصدة ({len(items)} مستخدم):</b>\n\n"
        f"{lines}{more}\n\n"
        f"المجموع الكلي: <b>{total}</b> نقطة"
    )
    await reply(update, text, parse_mode=ParseMode.HTML)


async def cmd_queue(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return
    ensure_directories()
    ready = list_cookie_files(READY_DIR)
    counts = (
        f"🟢 جاهزة: <b>{len(ready)}</b>\n"
        f"🔵 مستخدمة (كل المستخدمين): <b>{count_files_recursive(READY_DIR.parent / 'cookies_used')}</b>\n"
        f"🔴 فاشلة (كل المستخدمين): <b>{count_files_recursive(READY_DIR.parent / 'cookies_failed')}</b>"
    )
    if not ready:
        await reply(
            update,
            f"📊 <b>الطابور</b>\n\n{counts}\n\n"
            "🟡 <code>cookies_ready/</code> فارغ — أرسل ملفًا لإضافته.",
            parse_mode=ParseMode.HTML,
        )
        return

    shown = ready[:MAX_QUEUE_LIST]
    listing = "\n".join(
        f"{idx}. <code>{esc(path.name)}</code>"
        for idx, path in enumerate(shown, 1)
    )
    more = (
        f"\n… و<b>{len(ready) - MAX_QUEUE_LIST}</b> ملف آخر."
        if len(ready) > MAX_QUEUE_LIST
        else ""
    )
    await reply(
        update,
        f"📊 <b>الطابور</b>\n\n{counts}\n\n"
        f"🧾 <b>في الانتظار ({len(ready)} ملف):</b>\n\n{listing}{more}",
        parse_mode=ParseMode.HTML,
    )


# ===========================================================================
# إضافة ملفات إلى cookies_ready/
# ===========================================================================


def _sanitize_member_name(name: str) -> str:
    """Flatten a zip member path into a safe file name for the queue."""
    base = Path(name.replace("\\", "/")).name.strip()
    if base in ("", ".", ".."):
        return ""
    return base


def _fix_zip_filename(info: zipfile.ZipInfo) -> str:
    """Decode non-UTF-8 zip entry names produced by some Windows tools."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def _clear_ready() -> int:
    """Delete every queue file in cookies_ready/; return the number removed."""
    ensure_directories()
    removed = 0
    for path in list_cookie_files(READY_DIR):
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def _extract_zip(data: bytes) -> list[tuple[str, str]]:
    """Return [(filename, text), ...] for every .txt/.json file inside the zip."""
    entries: list[tuple[str, str]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = _sanitize_member_name(_fix_zip_filename(info))
            if not name or name.startswith(".") or name.startswith("__"):
                continue
            if Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            try:
                content = decode_bytes_with_fallback(archive.read(info))
            except Exception:  # noqa: BLE001
                continue
            entries.append((name, content))
    return entries


async def _deliver(
    update: Update, entries: list[tuple[str, str]], source: str
) -> None:
    """Replace the whole cookies_ready/ contents with the given files."""
    if not entries:
        await reply(
            update,
            f"❌ لا توجد ملفات كوكي (<code>.txt</code>/<code>.json</code>) {source}.",
            parse_mode=ParseMode.HTML,
        )
        return

    ensure_directories()
    removed = _clear_ready()

    added: list[str] = []
    for name, content in entries:
        target = unique_path(READY_DIR, name)
        target.write_text(content, encoding="utf-8")
        added.append(target.name)

    total = len(list_cookie_files(READY_DIR))
    without_cookie = sum(
        1 for _, content in entries if not looks_like_cookie_text(content)
    )
    warning = (
        f"\n⚠️ <b>{without_cookie}</b> ملف لا يحتوي على <code>NetflixId</code>."
        if without_cookie
        else ""
    )

    print(
        f"[REPLACE] {source} | removed={removed} added={len(added)} ready={total}",
        flush=True,
    )
    await reply(
        update,
        f"✅ <b>تم استبدال محتوى الطابور</b>\n\n"
        f"🗑️ حُذف الملفات القديمة: <b>{removed}</b>\n"
        f"➕ أُضيف: <b>{len(added)}</b> ملف {source}\n"
        f"📁 <code>cookies_ready/</code>: <b>{total}</b> ملف الآن"
        f"{warning}\n\n"
        "البوت الأساسي سيعالجها عند استخدام /next.",
        parse_mode=ParseMode.HTML,
    )


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return

    document = update.message.document
    if document is None:
        return

    filename = document.file_name or "cookie.txt"
    suffix = Path(filename).suffix.lower()
    mime = document.mime_type or ""
    is_zip = suffix == ".zip" or mime in (
        "application/zip",
        "application/x-zip-compressed",
    )

    if (
        not is_zip
        and suffix not in SUPPORTED_EXTENSIONS
        and not mime.startswith("text/")
    ):
        await reply(
            update,
            "❌ صيغة غير مدعومة — أرسل ملف <b>ZIP</b> أو "
            "<code>.txt</code>/<code>.json</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        tg_file = await document.get_file()
        data = bytes(await tg_file.download_as_bytearray())
    except Exception as exc:  # noqa: BLE001
        await reply(
            update, f"⚠️ تعذّر تنزيل الملف: {esc(exc)}", parse_mode=ParseMode.HTML
        )
        return

    if is_zip:
        try:
            entries = _extract_zip(data)
        except zipfile.BadZipFile:
            await reply(
                update, "❌ ملف ZIP غير صالح أو تالف.", parse_mode=ParseMode.HTML
            )
            return
        except Exception as exc:  # noqa: BLE001
            await reply(
                update,
                f"⚠️ تعذّرت قراءة الـ ZIP: {esc(exc)}",
                parse_mode=ParseMode.HTML,
            )
            return
        await _deliver(update, entries, "من الملف المضغوط (zip)")
        return

    name = Path(filename).name or "cookie.txt"
    if Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
        name = f"{Path(name).stem or 'cookie'}.txt"
    text = decode_bytes_with_fallback(data)
    await _deliver(update, [(name, text)], f"من <code>{esc(name)}</code>")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update):
        return

    text = update.message.text or ""
    if not looks_like_cookie_text(text):
        await reply(
            update,
            "🤔 هذه الرسالة ليست كوكي.\n\n"
            "أرسل <b>ملف ZIP</b> أو ملف <code>.txt</code>/<code>.json</code> "
            "أو الصق نص الكوكي (يحتوي على <code>NetflixId=</code>). "
            "اكتب /help للأوامر.",
            parse_mode=ParseMode.HTML,
        )
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    await _deliver(update, [(f"admin_{stamp}.txt", text)], "من النص الملصوق")


# ===========================================================================
# نقطة التشغيل
# ===========================================================================


def build_application() -> Application:
    app = Application.builder().token(ADMIN_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("addpoints", cmd_addpoints))
    app.add_handler(CommandHandler("setpoints", cmd_setpoints))
    app.add_handler(CommandHandler("balance", cmd_balance))
    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("queue", cmd_queue))

    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    return app


def main() -> None:
    if not ADMIN_BOT_TOKEN or ADMIN_BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        print("=" * 64)
        print("ADMIN BOT TOKEN MISSING")
        print("=" * 64)
        print("Set ADMIN_BOT_TOKEN or edit ADMIN_BOT_TOKEN in admin_bot.py")
        return

    ensure_directories()
    print(f"Base directory : {READY_DIR.parent}")
    print(f"Queue ready    : {READY_DIR} ({len(list_cookie_files(READY_DIR))} file(s))")
    print(f"Admin IDs      : {sorted(ADMIN_IDS)}")
    print(f"Users on file  : {len(load_points())}")
    print("Starting admin bot polling...")

    app = build_application()
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
