#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Netflix NFToken — Telegram Bot
==============================

بوت تلغرام لطابور توليد روابط Netflix NFToken (محرّك iOS API),
يعمل بنفس منطق التطبيق المكتبي السابق (app.py):

  * مجلدات الطابور: cookies_ready/  ->  cookies_used/  ->  cookies_failed/
  * سجل التوليد:   history.log
  * تحليل الكوكيز بصيغ Netscape / JSON / Name=Value
  * التوكن عبر واجهة Netflix iOS الرسمية

التشغيل:
    set TELEGRAM_BOT_TOKEN=123456:ABC...   (أو عدّل BOT_TOKEN بالأسفل)
    python bot.py

نظام النقاط:
    كل مستخدم جديد يحصل على 10 نقاط، ونقطة واحدة تُخصم عند كل توليد ناجح
    (محاولات الفشل مجانية). عند نفاد النقاط يُطلب منه التواصل مع المطور.
    الأرصدة محفوظة في points.json بسيط المفتاح ("<user_id>": <points>)
    ليشاركه بوت المطور (المسؤول) لإعادة شحن الحسابات.
"""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
import shutil
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LinkPreviewOptions,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    Defaults,
    MessageHandler,
    filters,
)
from urllib3.exceptions import InsecureRequestWarning

import storage

# ===========================================================================
# الإعدادات العامة
# ===========================================================================

# توكن البوت من @BotFather (أولوية لمتغير البيئة TELEGRAM_BOT_TOKEN)
BOT_TOKEN: str = (
    os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    or "9015500550:AAGIbq4xadn7jW8wZ8wx_RnMyiyHnS-6KCk"
)

# ===========================================================================
# نظام النقاط
# ===========================================================================

DEFAULT_POINTS = 10                        # نقاط كل مستخدم جديد
REFERRAL_BONUS = 20                        # مكافأة الداعي عن كل دعوة ناجحة
MAX_REFERRALS = 10                         # أقصى عدد دعوات لكل مستخدم
DEV_USERNAME = "zn615"                     # معرّف المطور
DEV_URL = f"https://t.me/{DEV_USERNAME}"

MAX_NOTE_LEN = 300          # أقصى طول للملاحظة المعروضة

# ===========================================================================
# محرّك Netflix iOS API (مطابق للأصل)
# ===========================================================================

API_URL = "https://ios.prod.ftl.netflix.com/iosui/user/15.48"

QUERY_PARAMS = {
    "appVersion": "15.48.1",
    "config": '{"gamesInTrailersEnabled":"false","isTrailersEvidenceEnabled":"false","cdsMyListSortEnabled":"true","kidsBillboardEnabled":"true","addHorizontalBoxArtToVideoSummariesEnabled":"false","skOverlayTestEnabled":"false","homeFeedTestTVMovieListsEnabled":"false","baselineOnIpadEnabled":"true","trailersVideoIdLoggingFixEnabled":"true","postPlayPreviewsEnabled":"false","bypassContextualAssetsEnabled":"false","roarEnabled":"false","useSeason1AltLabelEnabled":"false","disableCDSSearchPaginationSectionKinds":["searchVideoCarousel"],"cdsSearchHorizontalPaginationEnabled":"true","searchPreQueryGamesEnabled":"true","kidsMyListEnabled":"true","billboardEnabled":"true","useCDSGalleryEnabled":"true","contentWarningEnabled":"true","videosInPopularGamesEnabled":"true","avifFormatEnabled":"false","sharksEnabled":"true"}',
    "device_type": "NFAPPL-02-",
    "esn": "NFAPPL-02-IPHONE8%3D1-PXA-02026U9VV5O8AUKEAEO8PUJETCGDD4PQRI9DEB3MDLEMD0EACM4CS78LMD334MN3MQ3NMJ8SU9O9MVGS6BJCURM1PH1MUTGDPF4S4200",
    "idiom": "phone",
    "iosVersion": "15.8.5",
    "isTablet": "false",
    "languages": "en-US",
    "locale": "en-US",
    "maxDeviceWidth": "375",
    "model": "saget",
    "modelType": "IPHONE8-1",
    "odpAware": "true",
    "path": '["account","token","default"]',
    "pathFormat": "graph",
    "pixelDensity": "2.0",
    "progressive": "false",
    "responseFormat": "json",
}

BASE_HEADERS = {
    "User-Agent": "Argo/15.48.1 (iPhone; iOS 15.8.5; Scale/2.00)",
    "x-netflix.request.attempt": "1",
    "x-netflix.request.client.user.guid": "A4CS633D7VCBPE2GPK2HL4EKOE",
    "x-netflix.context.profile-guid": "A4CS633D7VCBPE2GPK2HL4EKOE",
    "x-netflix.request.routing": '{"path":"/nq/mobile/nqios/~15.48.0/user","control_tag":"iosui_argo"}',
    "x-netflix.context.app-version": "15.48.1",
    "x-netflix.argo.translated": "true",
    "x-netflix.context.form-factor": "phone",
    "x-netflix.context.sdk-version": "2012.4",
    "x-netflix.client.appversion": "15.48.1",
    "x-netflix.context.max-device-width": "375",
    "x-netflix.context.ab-tests": "",
    "x-netflix.tracing.cl.useractionid": "4DC655F2-9C3C-4343-8229-CA1B003C3053",
    "x-netflix.client.type": "argo",
    "x-netflix.client.ftl.esn": "NFAPPL-02-IPHONE8=1-PXA-02026U9VV5O8AUKEAEO8PUJETCGDD4PQRI9DEB3MDLEMD0EACM4CS78LMD334MN3MQ3NMJ8SU9O9MVGS6BJCURM1PH1MUTGDPF4S4200",
    "x-netflix.context.locales": "en-US",
    "x-netflix.context.top-level-uuid": "90AFE39F-ADF1-4D8A-B33E-528730990FE3",
    "x-netflix.client.iosversion": "15.8.5",
    "accept-language": "en-US;q=1",
    "x-netflix.argo.abtests": "",
    "x-netflix.context.os-version": "15.8.5",
    "x-netflix.request.client.context": '{"appState":"foreground"}',
    "x-netflix.context.ui-flavor": "argo",
    "x-netflix.argo.nfnsm": "9",
    "x-netflix.context.pixel-density": "2.0",
    "x-netflix.request.toplevel.uuid": "90AFE39F-ADF1-4D8A-B33E-528730990FE3",
    "x-netflix.request.client.timezoneid": "Asia/Dhaka",
}

COOKIE_KEYS = ("NetflixId", "SecureNetflixId", "nfvdid", "OptanonConsent")
REQUIRED_COOKIE = "NetflixId"
SUPPORTED_EXTENSIONS = {".txt", ".json"}

NETSCAPE_BOILERPLATE_MARKERS = (
    "netscape http cookie file",
    "this is a generated file",
    "this file was generated",
    "curl.haxx.se",
    "http://curl.haxx.se",
    "https://curl.haxx.se",
)

JSON_NOTE_KEYS = ("note", "notes", "label", "comment", "description", "title", "info")

requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)


# ===========================================================================
# الاستثناءات
# ===========================================================================


class CookieRejectedError(Exception):
    """Raised when a cookie file is missing NetflixId, invalid, or expired."""


class NetworkRequestError(Exception):
    """Raised when a transient network or server error interrupts the request."""


# ===========================================================================
# المسارات وملفات السجل
# ===========================================================================


def get_base_dir() -> Path:
    """Return the directory beside the executable when frozen, or script otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = get_base_dir()
READY_DIR = BASE_DIR / "cookies_ready"
USED_DIR = BASE_DIR / "cookies_used"
FAILED_DIR = BASE_DIR / "cookies_failed"
HISTORY_LOG = BASE_DIR / "history.log"
POINTS_FILE = BASE_DIR / "points.json"  # مشارَك مع بوت المطور لإعادة الشحن
REFERRALS_FILE = BASE_DIR / "referrals.json"  # من دعا من (لمرة واحدة لكل مستخدم)


def ensure_directories() -> None:
    for folder in (READY_DIR, USED_DIR, FAILED_DIR):
        folder.mkdir(parents=True, exist_ok=True)


ensure_directories()


# ===========================================================================
# أدوات الملفات والسجل
# ===========================================================================


def read_text_with_fallback(file_path: Path) -> str:
    """Read a text/JSON file cleanly across common Windows/UTF-8 encodings."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return file_path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return file_path.read_text(encoding="utf-8", errors="replace")


def decode_bytes_with_fallback(data: bytes) -> str:
    """Decode raw bytes using the same encoding ladder as files."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def list_cookie_files(folder: Path) -> list[Path]:
    """Return alphabetically sorted .txt and .json files inside folder."""
    if not folder.exists():
        return []
    files = [
        item
        for item in folder.iterdir()
        if item.is_file() and item.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return sorted(files, key=lambda p: (p.name.lower(), p.name))


def user_subdir(base: Path, user_id: int | None) -> Path:
    """Per-user folder: cookies_used/<user_id>/ — used/failed are private per user.

    The ready queue stays shared (single folder) so a file taken by one user
    disappears for everyone else; used/failed are split per user so each one
    sees only their own counts.
    """
    if user_id is None:
        return base
    return base / str(int(user_id))


def count_files_recursive(folder: Path) -> int:
    """Count .txt/.json files in folder and all of its (per-user) subfolders."""
    if not folder.exists():
        return 0
    return sum(
        1
        for item in folder.rglob("*")
        if item.is_file() and item.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def unique_path(dest_dir: Path, name: str) -> Path:
    """Return a non-existing target path inside dest_dir for `name`."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / name
    if not target.exists():
        return target
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = dest_dir / f"{Path(name).stem}_{timestamp}{Path(name).suffix}"
    counter = 1
    while target.exists():
        target = dest_dir / f"{Path(name).stem}_{timestamp}_{counter}{Path(name).suffix}"
        counter += 1
    return target


def move_with_collision_handling(
    src: Path, dest_dir: Path, target_name: str | None = None
) -> Path:
    """Move src into dest_dir with a timestamp suffix if target already exists."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    desired = Path(target_name) if target_name else src
    target = dest_dir / desired.name
    if target.exists():
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = dest_dir / f"{desired.stem}_{timestamp}{desired.suffix}"
        counter = 1
        while target.exists():
            target = dest_dir / f"{desired.stem}_{timestamp}_{counter}{desired.suffix}"
            counter += 1

    shutil.move(str(src), str(target))
    try:
        os.utime(target, None)
    except OSError:
        pass
    return target


def append_history_log(
    log_path: Path, filename: str, note: str, link: str, expiry: str
) -> None:
    """Append a single generation record to history.log."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_note = " ".join(note.split()) if note else "—"
    record = (
        f"[{timestamp}] File: {filename} | Note: {clean_note} | "
        f"Link: {link} | Expires: {expiry}\n"
    )
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(record)


# ===========================================================================
# إدارة النقاط (Firebase + نسخة محلية points.json — انظر storage.py)
# ===========================================================================


def _normalize_points(raw: dict[str, Any]) -> dict[str, int]:
    """Coerce a raw mapping into {"<user_id>": <int points>}."""
    points: dict[str, int] = {}
    for key, value in raw.items():
        try:
            points[str(int(key))] = int(value)
        except (TypeError, ValueError):
            continue
    return points


def load_points() -> dict[str, int]:
    """Read points from Firebase (when configured) or the local mirror."""
    return storage.read_node("points", POINTS_FILE, _normalize_points)


def save_points(points: dict[str, int]) -> None:
    """Write points to the local mirror (always) and Firebase (when configured)."""
    storage.write_node("points", _normalize_points(points), POINTS_FILE)


def ensure_user_points(user_id: int) -> int:
    """Register a brand-new user with the default balance; return the balance."""
    points = load_points()
    key = str(int(user_id))
    if key not in points:
        points[key] = DEFAULT_POINTS
        save_points(points)
    return int(points[key])


def get_points(user_id: int) -> int:
    """Return the current balance (DEFAULT_POINTS for a user never seen)."""
    return int(load_points().get(str(int(user_id)), DEFAULT_POINTS))


def spend_point(user_id: int) -> int:
    """Consume one point after a successful generation; return the new balance."""
    points = load_points()
    key = str(int(user_id))
    balance = max(0, int(points.get(key, DEFAULT_POINTS)) - 1)
    points[key] = balance
    save_points(points)
    return balance


def grant_points(user_id: int, amount: int) -> int:
    """Add (or remove, if negative) points — used by the developer's admin bot."""
    points = load_points()
    key = str(int(user_id))
    balance = max(0, int(points.get(key, DEFAULT_POINTS)) + int(amount))
    points[key] = balance
    save_points(points)
    return balance


def set_points(user_id: int, value: int) -> int:
    """Set an absolute balance — used by the developer's admin bot."""
    points = load_points()
    key = str(int(user_id))
    balance = max(0, int(value))
    points[key] = balance
    save_points(points)
    return balance


# ===========================================================================
# نظام الدعوات (referrals.json: {invitee_id: inviter_id})
# ===========================================================================


def _normalize_referrals(raw: dict[str, Any]) -> dict[str, str]:
    """Coerce a raw mapping into {"<invitee_id>": "<inviter_id>"}."""
    referrals: dict[str, str] = {}
    for invitee, inviter in raw.items():
        try:
            referrals[str(int(invitee))] = str(int(inviter))
        except (TypeError, ValueError):
            continue
    return referrals


def load_referrals() -> dict[str, str]:
    """Read referrals from Firebase (when configured) or the local mirror."""
    return storage.read_node("referrals", REFERRALS_FILE, _normalize_referrals)


def save_referrals(referrals: dict[str, str]) -> None:
    """Write referrals to the local mirror (always) and Firebase (when configured)."""
    storage.write_node("referrals", _normalize_referrals(referrals), REFERRALS_FILE)


def referral_count(inviter_id: int, referrals: dict[str, str] | None = None) -> int:
    """How many successful invitations this user has made."""
    key = str(int(inviter_id))
    refs = referrals if referrals is not None else load_referrals()
    return sum(1 for inviter in refs.values() if inviter == key)


def apply_referral(invitee_id: int, inviter_id: int) -> tuple[str, int]:
    """Record one invitation and reward the inviter with REFERRAL_BONUS points.

    Returns (status, inviter_balance) where status is one of:
      ok | self | already | not_new | inviter_unknown | limit
    """
    invitee = str(int(invitee_id))
    inviter = str(int(inviter_id))
    points = load_points()

    if invitee == inviter:
        return "self", get_points(invitee_id)

    referrals = load_referrals()
    if invitee in referrals:
        return "already", get_points(inviter_id)

    if invitee in points:
        # الحساب كان مسجّلًا قبل الدعوة — الدعوة لا تحتسب
        return "not_new", get_points(inviter_id)

    if inviter not in points:
        return "inviter_unknown", get_points(inviter_id)

    if referral_count(inviter_id, referrals) >= MAX_REFERRALS:
        return "limit", get_points(inviter_id)

    referrals[invitee] = inviter
    save_referrals(referrals)
    balance = grant_points(inviter_id, REFERRAL_BONUS)
    print(
        f"[REFERRAL] invitee={invitee} inviter={inviter} -> +{REFERRAL_BONUS} "
        f"(balance={balance})",
        flush=True,
    )
    return "ok", balance


def parse_referral_arg(args: list[str]) -> int | None:
    """Extract the inviter ID from a deep link argument like 'ref_123456789'."""
    if not args:
        return None
    raw = args[0].strip()
    if not raw.lower().startswith("ref_"):
        return None
    tail = raw[4:]
    return int(tail) if tail.isdigit() else None


# ===========================================================================
# تحليل الكوكيز (مطابق للأصل)
# ===========================================================================


def clean_val(value: str) -> str:
    """Strip surrounding whitespace and paired or trailing quotes from a value."""
    cleaned = value.strip()
    while len(cleaned) >= 2 and (
        (cleaned[0] == '"' and cleaned[-1] == '"')
        or (cleaned[0] == "'" and cleaned[-1] == "'")
    ):
        cleaned = cleaned[1:-1].strip()
    return cleaned.strip('"').strip("'").strip()


def _decode_cookie_value(value: str) -> str:
    cleaned = clean_val(value)
    if "%" in cleaned:
        try:
            return urllib.parse.unquote(cleaned)
        except Exception:
            return cleaned
    return cleaned


def parse_netscape_cookie_line(line: str) -> tuple[dict[str, str], bool]:
    """Parse one Netscape line (tab- or whitespace-separated).

    Returns (cookies_dict, is_netscape_line).
    """
    stripped = line.strip()
    if not stripped:
        return {}, False

    is_httponly = stripped.startswith("#HttpOnly_")
    candidate = stripped[len("#HttpOnly_") :] if is_httponly else stripped

    if candidate.startswith("#"):
        return {}, False

    if "\t" in candidate:
        parts = candidate.split("\t")
        if len(parts) >= 7:
            name = clean_val(parts[5])
            val = clean_val(parts[6])
            return ({name: val} if name and val else {}, True)
        return {}, False

    parts = candidate.split(None, 6)
    if len(parts) >= 7 and (
        parts[1].upper() in ("TRUE", "FALSE")
        or parts[3].upper() in ("TRUE", "FALSE")
        or parts[4].lstrip("-").isdigit()
    ):
        name = clean_val(parts[5])
        val = clean_val(parts[6])
        return ({name: val} if name and val else {}, True)

    return {}, False


def _is_cookie_kv_line(line: str) -> bool:
    """Return True if a plain line looks like Name=Value cookie data rather than a note."""
    if any(re.search(rf"(?<!\w){re.escape(k)}=", line) for k in COOKIE_KEYS):
        return True
    # Semi-colon separated multi-cookie header line such as cL=1; memclid=2
    if re.fullmatch(
        r"[A-Za-z0-9_.-]+=[^;\s]+(?:\s*;\s*[A-Za-z0-9_.-]+=[^;\s]*)+;?",
        line.strip(),
    ):
        return True
    return False


def _clean_comment_note(line: str) -> str | None:
    """Normalize a # comment line, ignoring standard Netscape boilerplate."""
    body = line.lstrip("#").strip()
    if not body or not any(ch.isalnum() for ch in body):
        return None
    lower = body.lower()
    if any(marker in lower for marker in NETSCAPE_BOILERPLATE_MARKERS):
        return None
    return body


def _is_valid_cookie_json(data: Any) -> bool:
    if isinstance(data, dict):
        return True
    if isinstance(data, list):
        return any(isinstance(item, dict) for item in data)
    return False


def _try_parse_json_block(text: str) -> tuple[Any | None, str]:
    """Parse JSON cookie payload even when preceded or followed by note lines.

    Returns (parsed_json_or_None, remaining_non_json_text).
    """
    stripped = text.strip()
    if not stripped:
        return None, ""

    try:
        parsed = json.loads(stripped)
        if _is_valid_cookie_json(parsed):
            return parsed, ""
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", text):
        idx = match.start()
        try:
            obj, end_idx = decoder.raw_decode(text, idx)
        except json.JSONDecodeError:
            continue
        if _is_valid_cookie_json(obj):
            outside_text = f"{text[:idx]}\n{text[end_idx:]}"
            return obj, outside_text

    return None, text


def _extract_cookies_from_json(data: Any) -> tuple[dict[str, str], list[str]]:
    """Extract cookies and any embedded note strings from parsed JSON."""
    cookie_dict: dict[str, str] = {}
    notes: list[str] = []

    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            value = item.get("value")
            if name in COOKIE_KEYS and isinstance(value, str):
                cleaned = clean_val(value)
                if cleaned:
                    cookie_dict[name] = cleaned
    elif isinstance(data, dict):
        for note_key in JSON_NOTE_KEYS:
            note_val = data.get(note_key)
            if isinstance(note_val, str) and note_val.strip():
                notes.append(note_val.strip())

        if any(key in data for key in COOKIE_KEYS):
            for key in COOKIE_KEYS:
                value = data.get(key)
                if isinstance(value, str):
                    cleaned = clean_val(value)
                    if cleaned:
                        cookie_dict[key] = cleaned
        elif isinstance(data.get("cookies"), list):
            for item in data["cookies"]:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                value = item.get("value")
                if name in COOKIE_KEYS and isinstance(value, str):
                    cleaned = clean_val(value)
                    if cleaned:
                        cookie_dict[name] = cleaned

    return cookie_dict, notes


def _extract_notes_from_lines(text: str) -> list[str]:
    """Extract user notes from # comment lines and non-cookie header lines."""
    notes: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#HttpOnly_"):
            continue
        if line.startswith("#"):
            note = _clean_comment_note(line)
            if note:
                notes.append(note)
            continue
        _, is_netscape = parse_netscape_cookie_line(line)
        if is_netscape or _is_cookie_kv_line(line):
            continue
        if any(ch.isalnum() for ch in line):
            notes.append(line)
    return notes


def parse_cookie_file_content(text: str) -> tuple[dict[str, str], str]:
    """Parse cookies (Netscape, JSON, Name=Value) and extract any embedded note.

    Returns (cookie_dict, note_string).
    """
    cookie_dict: dict[str, str] = {}
    notes: list[str] = []

    json_data, remaining_text = _try_parse_json_block(text)
    if json_data is not None:
        json_cookies, json_notes = _extract_cookies_from_json(json_data)
        cookie_dict.update(json_cookies)
        notes.extend(json_notes)
        note_source_text = remaining_text
    else:
        note_source_text = text

    for raw_line in note_source_text.splitlines():
        parsed_line, is_netscape = parse_netscape_cookie_line(raw_line)
        if is_netscape and parsed_line:
            cookie_dict.update(parsed_line)

    for key in COOKIE_KEYS:
        if key in cookie_dict:
            continue
        match = re.search(
            rf"(?<!\w){re.escape(key)}=(?:\"([^\"]*)\"|'([^']*)'|([^;,\s]+))",
            note_source_text,
        )
        if match:
            raw_match = next(grp for grp in match.groups() if grp is not None)
            cleaned = clean_val(raw_match)
            if cleaned:
                cookie_dict[key] = cleaned

    notes.extend(_extract_notes_from_lines(note_source_text))

    # Deduplicate note lines while preserving order
    unique_notes = list(dict.fromkeys(notes))
    return cookie_dict, " | ".join(unique_notes)


def looks_like_cookie_text(text: str) -> bool:
    """Heuristic: does this free-form text contain usable Netflix cookie data?"""
    if not text or not text.strip():
        return False
    if any(re.search(rf"(?<!\w){re.escape(k)}=", text, re.IGNORECASE) for k in COOKIE_KEYS):
        return True
    for raw_line in text.splitlines():
        _, is_netscape = parse_netscape_cookie_line(raw_line)
        if is_netscape:
            return True
    json_data, _ = _try_parse_json_block(text)
    if json_data is not None:
        cookies, _ = _extract_cookies_from_json(json_data)
        if REQUIRED_COOKIE in cookies:
            return True
    return False


# ===========================================================================
# جلب NFToken
# ===========================================================================


def fetch_nftoken(cookie_dict: dict[str, str]) -> tuple[str, int | float | None]:
    """Request an NFToken using decoded NetflixId first, then raw NetflixId fallback."""
    if REQUIRED_COOKIE not in cookie_dict or not cookie_dict[REQUIRED_COOKIE]:
        raise CookieRejectedError(f"Missing required cookie: {REQUIRED_COOKIE}")

    raw_id = clean_val(cookie_dict[REQUIRED_COOKIE])
    decoded_id = _decode_cookie_value(raw_id)

    candidates = [decoded_id]
    if raw_id != decoded_id:
        candidates.append(raw_id)

    last_rejection: CookieRejectedError | None = None

    for idx, candidate in enumerate(candidates):
        has_fallback = idx < len(candidates) - 1
        headers = dict(BASE_HEADERS)
        headers["Cookie"] = f"NetflixId={candidate}"

        try:
            response = requests.get(
                API_URL,
                params=QUERY_PARAMS,
                headers=headers,
                timeout=30,
                verify=False,
            )
        except requests.RequestException as exc:
            raise NetworkRequestError(f"Network request failed: {exc}") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise NetworkRequestError(
                f"Netflix server returned HTTP {response.status_code}."
            )

        if response.status_code >= 400:
            last_rejection = CookieRejectedError(
                f"Cookie rejected by Netflix (HTTP {response.status_code})."
            )
            if has_fallback:
                continue
            raise last_rejection

        try:
            data = response.json()
        except ValueError as exc:
            last_rejection = CookieRejectedError("Invalid JSON response from Netflix.")
            if has_fallback:
                continue
            raise last_rejection from exc

        token_data = (
            (((data.get("value") or {}).get("account") or {}).get("token") or {}).get("default")
            or {}
        )
        if not isinstance(token_data, dict):
            token_data = {}
        token = token_data.get("token")
        expires = token_data.get("expires")

        if token:
            if isinstance(expires, int) and len(str(expires)) == 13:
                expires //= 1000
            return token, expires

        last_rejection = CookieRejectedError("No token returned (expired or invalid session).")

    raise last_rejection or CookieRejectedError("No token returned.")


def build_desktop_link(token: str) -> str:
    return f"https://netflix.com/?nftoken={token}"


def build_mobile_link(token: str) -> str:
    return f"https://netflix.com/unsupported?nftoken={token}"


def format_expiry(expires: int | float | None) -> str:
    if not isinstance(expires, (int, float)):
        return "Unknown"
    try:
        return datetime.fromtimestamp(expires).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(expires)


# ===========================================================================
# معالجة الطابور (منطق app.py بدون الواجهة الرسومية)
# ===========================================================================


def _safe_move(src: Path, dest_dir: Path) -> tuple[bool, str]:
    try:
        move_with_collision_handling(src, dest_dir)
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def process_one_file(path: Path, user_id: int | None = None) -> dict[str, Any]:
    """Process a single cookie file.

    Returns a dict with a `state` key:
      * "ok"       — token generated, moved to cookies_used/<user_id>/
      * "rejected" — moved to cookies_failed/<user_id>/, caller may continue
      * "stopped"  — network/IO problem, file stays where it is, stop the loop
    """
    ensure_directories()
    filename = path.name
    note = ""
    used_dir = user_subdir(USED_DIR, user_id)
    failed_dir = user_subdir(FAILED_DIR, user_id)

    # 1) Read + parse
    try:
        content = read_text_with_fallback(path)
        cookie_dict, note = parse_cookie_file_content(content)
    except Exception as exc:  # noqa: BLE001
        moved, move_err = _safe_move(path, failed_dir)
        if not moved:
            return {
                "state": "stopped",
                "filename": filename,
                "note": "",
                "reason": f"تعذّرت قراءة الملف '{filename}' وتعذّر نقله: {move_err}",
            }
        return {
            "state": "rejected",
            "filename": filename,
            "note": "",
            "reason": f"تعذّرت قراءة الملف: {exc}",
        }

    # 2) Required cookie present?
    if not cookie_dict.get(REQUIRED_COOKIE):
        moved, move_err = _safe_move(path, failed_dir)
        if not moved:
            return {
                "state": "stopped",
                "filename": filename,
                "note": note,
                "reason": f"كوكي {REQUIRED_COOKIE} مفقود وتعذّر نقل الملف: {move_err}",
            }
        return {
            "state": "rejected",
            "filename": filename,
            "note": note,
            "reason": f"كوكي {REQUIRED_COOKIE} مفقود أو غير صالح",
        }

    # 3) Fetch the token
    try:
        token, expires = fetch_nftoken(cookie_dict)
    except CookieRejectedError as exc:
        moved, move_err = _safe_move(path, failed_dir)
        if not moved:
            return {
                "state": "stopped",
                "filename": filename,
                "note": note,
                "reason": f"{exc} — وتعذّر نقل الملف: {move_err}",
            }
        return {
            "state": "rejected",
            "filename": filename,
            "note": note,
            "reason": str(exc),
        }
    except NetworkRequestError as exc:
        return {
            "state": "stopped",
            "filename": filename,
            "note": note,
            "reason": str(exc),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "state": "stopped",
            "filename": filename,
            "note": note,
            "reason": f"خطأ غير متوقع أثناء معالجة '{filename}': {exc}",
        }

    # 4) Success: move to used and append history
    desktop_link = build_desktop_link(token)
    mobile_link = build_mobile_link(token)
    expiry_str = format_expiry(expires)

    try:
        move_with_collision_handling(path, used_dir)
    except Exception as exc:  # noqa: BLE001
        return {
            "state": "stopped",
            "filename": filename,
            "note": note,
            "reason": f"تم توليد التوكن لكن فشل نقل '{filename}' إلى cookies_used/: {exc}",
            "token": token,
            "desktop": desktop_link,
            "mobile": mobile_link,
            "expiry": expiry_str,
        }

    log_warning = ""
    try:
        append_history_log(HISTORY_LOG, filename, note, desktop_link, expiry_str)
    except Exception as log_exc:  # noqa: BLE001
        log_warning = f" (تنبيه: تعذّر الكتابة في history.log: {log_exc})"

    return {
        "state": "ok",
        "filename": filename,
        "note": note,
        "token": token,
        "desktop": desktop_link,
        "mobile": mobile_link,
        "expiry": expiry_str,
        "log_warning": log_warning,
        "skipped": 0,
    }


def process_queue(user_id: int | None = None) -> dict[str, Any]:
    """Process cookies_ready/ until one success or the queue stops.

    Mirrors the desktop worker: skip rejected files, stop on network errors.
    The queue folder is shared — the file a user takes leaves the queue for
    every other user. used/failed results are stored under the user's folder.
    """
    ensure_directories()
    skipped = 0
    while True:
        queued = list_cookie_files(READY_DIR)
        if not queued:
            return {"state": "empty", "skipped": skipped}

        result = process_one_file(queued[0], user_id)
        state = result.get("state")

        if state == "rejected":
            skipped += 1
            continue

        result["skipped"] = skipped
        return result


# ===========================================================================
# أدوات البوت
# ===========================================================================

HELP_TEXT = """ℹ️ <b>أوامر البوت</b>

/start — القائمة الرئيسية ورصيدك
/ref — رابط الدعوة الخاص بك ومكافآتك
/next — توليد رابط من الملف التالي في الطابور
/stats — إحصائيات الطابور ورصيد نقاطك
/id — عرض معرّفك ورصيدك
/help — هذه الرسالة

🪙 <b>نظام النقاط:</b> يبدأ كل مستخدم جديد بـ <b>10 نقاط</b>،
وتنخصم <b>نقطة واحدة</b> عند كل توليد <b>ناجح</b> فقط
(المحاولات الفاشلة مجانية). عند نفاد النقاط تواصل مع المطور 👉 {dev}.

🎁 <b>الدعوات:</b> اربح <b>+{bonus}</b> نقطة عن كل مستخدم جديد تدعوه
عبر رابطك (حتى <b>{max_ref}</b> دعوات) — رابطك في /ref.

📎 <b>طريقة أخرى:</b> أرسل ملف كوكي (<code>.txt</code> أو <code>.json</code>)
أو الصق نص الكوكي مباشرة في المحادثة وسيُعالج فورًا.

📁 الطابور: <code>cookies_ready/</code> ← <code>cookies_used/</code> ← <code>cookies_failed/</code>""".format(
    dev=DEV_USERNAME, bonus=REFERRAL_BONUS, max_ref=MAX_REFERRALS
)

MAIN_KEYBOARD = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("🔗 الرابط التالي", callback_data="next"),
            InlineKeyboardButton("📊 الإحصائيات", callback_data="stats"),
        ],
        [InlineKeyboardButton("🎁 دعوة أصدقاء", callback_data="ref")],
        [InlineKeyboardButton("ℹ️ المساعدة", callback_data="help")],
    ]
)

# المينيو الدائم أسفل الشاشة (يظهر مع كل رسالة حتى يُخفاه المستخدم)
MAIN_MENU = ReplyKeyboardMarkup(
    [
        [KeyboardButton("🔗 رابط جديد"), KeyboardButton("📊 الإحصائيات")],
        [KeyboardButton("🎁 دعوة أصدقاء"), KeyboardButton("🪙 رصيدي")],
        [KeyboardButton("ℹ️ المساعدة")],
    ],
    resize_keyboard=True,
    is_persistent=True,
)

# نص الزر ← الأمر المقابل (تُعالج في on_text)
MENU_LABELS = {
    "🔗 رابط جديد": "next",
    "📊 الإحصائيات": "stats",
    "🎁 دعوة أصدقاء": "ref",
    "🪙 رصيدي": "id",
    "ℹ️ المساعدة": "help",
}


def esc(value: Any) -> str:
    """HTML-escape a dynamic value for Telegram messages."""
    return html.escape(str(value), quote=False)


def trunc_note(note: str) -> str:
    note = " ".join((note or "").split())
    if not note:
        return "—"
    if len(note) > MAX_NOTE_LEN:
        return note[: MAX_NOTE_LEN - 1] + "…"
    return note


def user_points(update: Update) -> int:
    """Current points balance for the user behind this update."""
    user = update.effective_user
    return get_points(user.id) if user else 0


async def reply(update: Update, text: str, **kwargs: Any):
    """Reply in the right place (message or callback-query message)."""
    if update.callback_query is not None:
        return await update.callback_query.message.reply_text(text, **kwargs)
    if update.message is not None:
        return await update.message.reply_text(text, **kwargs)
    return None


def exhausted_text(balance: int) -> str:
    """Message shown once a user has spent all of their points."""
    return (
        "⛔ <b>نفاد النقاط</b>\n\n"
        f"رصيدك الحالي: <b>{balance}</b> نقطة — لقد استنفدت نقاطك كلها.\n\n"
        f"💡 اكسب <b>+{REFERRAL_BONUS}</b> نقطة عن كل صديق تدعوه "
        f"(حتى <b>{MAX_REFERRALS}</b> دعوات) — اكتب <b>/ref</b> لرابطك.\n\n"
        "أو تواصل مع المطور ليشحن حسابك:\n"
        f'👉 <a href="{DEV_URL}">@{DEV_USERNAME}</a>'
    )


EXHAUSTED_KEYBOARD = InlineKeyboardMarkup(
    [[InlineKeyboardButton(f"📩 تواصل مع @{DEV_USERNAME}", url=DEV_URL)]]
)


async def ensure_points_or_block(update: Update) -> bool:
    """Return True when the user may act; otherwise send the top-up message."""
    user = update.effective_user
    if user is None:
        return False
    balance = get_points(user.id)
    if balance > 0:
        return True
    print(f"[NO-POINTS] id={user.id} username=@{user.username}", flush=True)
    await reply(
        update,
        exhausted_text(balance),
        parse_mode=ParseMode.HTML,
        reply_markup=EXHAUSTED_KEYBOARD,
    )
    return False


async def edit_status(message, text: str) -> None:
    """Edit a status message, falling back to a new message if editing fails."""
    try:
        await message.edit_text(text, parse_mode=ParseMode.HTML)
    except Exception:  # noqa: BLE001
        await message.reply_text(text, parse_mode=ParseMode.HTML)


def format_result(res: dict[str, Any]) -> str:
    """Render a processing result as HTML for Telegram."""
    state = res.get("state")
    skipped = int(res.get("skipped") or 0)
    skip_txt = (
        f"\n⏭️ تخطّي {skipped} ملف فاشل."
        if skipped
        else ""
    )

    if state == "ok":
        note = esc(trunc_note(res.get("note", "")))
        filename = esc(res.get("filename", "—"))
        desktop = esc(res.get("desktop", ""))
        mobile = esc(res.get("mobile", ""))
        token_raw = res.get("token", "")
        if len(token_raw) > 2000:  # safety cap for Telegram's 4096-char limit
            token_raw = token_raw[:2000] + "…"
        token = esc(token_raw)
        expiry = esc(res.get("expiry", "Unknown"))
        log_warning = esc(res.get("log_warning", ""))
        points_left = res.get("points_left")
        points_txt = (
            f"\n🪙 خُصمت نقطة — رصيدك الآن: <b>{int(points_left)}</b> نقطة."
            if points_left is not None
            else ""
        )
        if points_left is not None and int(points_left) <= 0:
            points_txt += (
                f"\n⚠️ نفدت نقاطك — تواصل مع المطور 👉 "
                f'<a href="{DEV_URL}">@{DEV_USERNAME}</a>'
            )

        return (
            "✅ <b>تم توليد الرابط بنجاح</b>\n\n"
            f"📄 الملف: <code>{filename}</code>\n"
            f"📝 الملاحظة: {note}\n\n"
            f"🖥️ <b>رابط الويب / سطح المكتب:</b>\n<code>{desktop}</code>\n\n"
            f"📱 <b>رابط الجوال:</b>\n<code>{mobile}</code>\n\n"
            f"🔑 <b>التوكن الخام:</b>\n<code>{token}</code>\n\n"
            f"⏱️ ينتهي الصلاحية: <b>{expiry}</b>"
            f"{points_txt}{skip_txt}{log_warning}"
        )

    if state == "rejected":
        filename = esc(res.get("filename", "—"))
        reason = esc(res.get("reason", "سبب غير معروف"))
        return (
            "❌ <b>الملف مرفوض</b>\n\n"
            f"📄 الملف: <code>{filename}</code>\n"
            f"🔎 السبب: {reason}\n"
            "➡️ نُقل الملف إلى <code>cookies_failed/</code>."
            f"{skip_txt}"
        )

    if state == "empty":
        return (
            "🟡 <b>الطابور فارغ</b>\n\n"
            "لا توجد ملفات في <code>cookies_ready/</code>.\n"
            "أرسل ملف كوكي أو الصق نص الكوكي لإضافته."
            f"{skip_txt}"
        )

    # stopped
    filename = esc(res.get("filename", "—"))
    reason = esc(res.get("reason", "خطأ غير معروف"))
    generated = ""
    if res.get("token"):
        generated = (
            f"\n\n🔑 <b>رُبع التوكن رغم الخطأ:</b>\n"
            f"<code>{esc(res['desktop'])}</code>\n"
            f"⏱️ ينتهي: {esc(res.get('expiry', 'Unknown'))}"
        )
    return (
        "⚠️ <b>توقّفت المعالجة</b>\n\n"
        f"📄 الملف: <code>{filename}</code>\n"
        f"🔎 السبب: {reason}\n"
        "📎 الملف ما زال في الطابور — أعد المحاولة لاحقًا باستخدام /next."
        f"{generated}"
    )


async def send_result(update: Update, message, res: dict[str, Any]) -> None:
    """Edit the status message into the final result (with a URL button if possible)."""
    text = format_result(res)
    if res.get("state") == "ok" and res.get("desktop"):
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("🌐 فتح رابط الويب", url=res["desktop"])]]
        )
        try:
            await message.edit_text(
                text, parse_mode=ParseMode.HTML, reply_markup=keyboard
            )
            return
        except Exception:  # noqa: BLE001
            pass
    await edit_status(message, text)


# ===========================================================================
# المعالجات (Handlers)
# ===========================================================================

PROCESS_LOCK = asyncio.Lock()


async def run_queue_job(update: Update, status_message) -> None:
    """Run the queue worker in a thread, spend a point on success, report."""
    user = update.effective_user
    uid = user.id if user is not None else None
    async with PROCESS_LOCK:
        try:
            result = await asyncio.to_thread(process_queue, uid)
        except Exception as exc:  # noqa: BLE001
            await edit_status(status_message, f"⚠️ <b>خطأ:</b> {esc(exc)}")
            return
        if result.get("state") == "ok" and user is not None:
            result["points_left"] = await asyncio.to_thread(spend_point, user.id)
    await send_result(update, status_message, result)


async def run_single_file_job(update: Update, status_message, path: Path) -> None:
    """Process one specific file in a thread, spend a point on success, report."""
    user = update.effective_user
    uid = user.id if user is not None else None
    async with PROCESS_LOCK:
        try:
            result = await asyncio.to_thread(process_one_file, path, uid)
        except Exception as exc:  # noqa: BLE001
            await edit_status(status_message, f"⚠️ <b>خطأ:</b> {esc(exc)}")
            return
        if result.get("state") == "ok" and user is not None:
            result["points_left"] = await asyncio.to_thread(spend_point, user.id)
    if result.get("state") == "rejected":
        result.setdefault("skipped", 0)
    await send_result(update, status_message, result)


def _referral_note(status: str, inviter_balance: int) -> str:
    """HTML note prepended to /start when the user arrived through a ref link."""
    if status == "ok":
        return (
            f"🎁 <b>تم احتساب الدعوة!</b> أضفنا <b>+{REFERRAL_BONUS}</b> نقطة "
            f"لرصيد الداعي — رصيده الآن <b>{inviter_balance}</b> نقطة.\n\n"
        )
    notes = {
        "self": "⚠️ لا يمكنك الدعوة بنفسك.\n\n",
        "already": "⚠️ تم تسجيل هذه الدعوة مسبقًا.\n\n",
        "not_new": "⚠️ هذا الحساب كان مسجّلًا من قبل — الدعوة لا تحتسب.\n\n",
        "inviter_unknown": "⚠️ الداعي غير مسجّل في البوت.\n\n",
        "limit": (
            f"⚠️ بلغ الداعي الحد الأقصى من الدعوات ({MAX_REFERRALS}) — "
            "لم تُحتسب الدعوة.\n\n"
        ),
    }
    return notes.get(status, "")


async def _notify_inviter(
    context: ContextTypes.DEFAULT_TYPE, inviter_id: int, balance: int
) -> None:
    """Tell the inviter that a friend just joined and earned them points."""
    try:
        await context.bot.send_message(
            chat_id=inviter_id,
            text=(
                "🎉 <b>دعوة جديدة محتسبة!</b>\n\n"
                f"أضفنا <b>+{REFERRAL_BONUS}</b> نقطة إلى رصيدك — رصيدك الآن "
                f"<b>{balance}</b> نقطة.\n"
                f"📨 دعواتك: <b>{referral_count(inviter_id)}</b> / {MAX_REFERRALS}"
            ),
            parse_mode=ParseMode.HTML,
        )
    except Exception:  # noqa: BLE001 — المستخدم قد يكون حظر البوت
        pass


def build_ref_link(bot_username: str, user_id: int) -> str:
    return f"https://t.me/{bot_username}?start=ref_{user_id}"


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None:
        return

    # دعوة عميقة: /start ref_<id_الداعي>
    referral_note = ""
    inviter_id = parse_referral_arg(context.args or [])
    if inviter_id is not None:
        status, inviter_balance = apply_referral(user.id, inviter_id)
        referral_note = _referral_note(status, inviter_balance)
        if status == "ok":
            await _notify_inviter(context, inviter_id, inviter_balance)

    balance = ensure_user_points(user.id)
    uid = esc(user.id)
    uname = esc(f"@{user.username}" if user.username else "—")
    ready = len(list_cookie_files(READY_DIR))
    ref_link = build_ref_link(context.bot.username, user.id)

    text = (
        "👋 <b>أهلًا بك في بوت Netflix NFToken</b>\n\n"
        "أنا أحوّل ملفات الكوكي إلى روابط تسجيل دخول (NFToken) عبر واجهة Netflix iOS.\n\n"
        f"{referral_note}"
        f"🆔 معرّفك: <code>{uid}</code>  •  {uname}\n"
        f"🪙 رصيدك: <b>{balance}</b> نقطة "
        "(تنخصم نقطة واحدة عند كل توليد ناجح فقط)\n"
        f"📁 ملفات في الطابور: <b>{ready}</b>\n\n"
        f"🎁 اربح <b>+{REFERRAL_BONUS}</b> نقطة عن كل صديق تدعوه — رابطك:\n"
        f"<code>{esc(ref_link)}</code>\n\n"
        "استخدم الأزرار بالأسفل أو أرسل ملف الكوكي مباشرة.\n"
        f"عند نفاد النقاط تواصل مع المطور 👉 "
        f'<a href="{DEV_URL}">@{DEV_USERNAME}</a>'
    )
    keyboard = EXHAUSTED_KEYBOARD if balance <= 0 else MAIN_KEYBOARD
    await reply(update, text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
    await reply(
        update,
        "👇 <b>القائمة السريعة</b> — اختر من الأزرار أسفل الشاشة:",
        parse_mode=ParseMode.HTML,
        reply_markup=MAIN_MENU,
    )


async def cmd_ref(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None:
        return

    balance = ensure_user_points(user.id)
    count = referral_count(user.id)
    remaining = max(0, MAX_REFERRALS - count)
    link = build_ref_link(context.bot.username, user.id)
    share_link = (
        "https://t.me/share/url?url="
        + urllib.parse.quote(link, safe="")
        + "&text="
        + urllib.parse.quote("انضم إلى بوت NFToken واحصل على 10 نقاط مجانًا:")
    )

    text = (
        "🎁 <b>رابط الدعوة الخاص بك</b>\n\n"
        f"<code>{esc(link)}</code>\n\n"
        f"🪙 رصيدك: <b>{balance}</b> نقطة\n"
        f"📨 دعواتك المحتسبة: <b>{count}</b> / {MAX_REFERRALS} "
        f"(متبقٍ <b>{remaining}</b>)\n\n"
        f"كل مستخدم جديد يفتح الرابط يبدأ بـ <b>{DEFAULT_POINTS}</b> نقاط، "
        f"وأنت تربح <b>+{REFERRAL_BONUS}</b> نقطة فورًا.\n"
        "شارك الرابط مع أصدقائك!"
    )
    keyboard = InlineKeyboardMarkup(
        [[InlineKeyboardButton("📤 مشاركة الرابط", url=share_link)]]
    )
    await reply(update, text, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, HELP_TEXT, parse_mode=ParseMode.HTML)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None:
        return
    balance = ensure_user_points(user.id)
    uid = esc(user.id)
    uname = esc(f"@{user.username}" if user.username else "—")
    await reply(
        update,
        f"🆔 معرّفك: <code>{uid}</code>\n"
        f"👤 {uname}\n"
        f"🪙 رصيد نقاطك: <b>{balance}</b> نقطة",
        parse_mode=ParseMode.HTML,
    )


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    ensure_directories()
    user = update.effective_user
    uid = user.id if user is not None else None
    ready = len(list_cookie_files(READY_DIR))
    used = len(list_cookie_files(user_subdir(USED_DIR, uid)))
    failed = len(list_cookie_files(user_subdir(FAILED_DIR, uid)))
    balance = user_points(update)
    text = (
        "📊 <b>إحصائيات الطابور</b>\n\n"
        f"🟢 جاهزة (<code>cookies_ready/</code>): <b>{ready}</b>\n"
        f"🔵 مستخدمة (خاصة بك): <b>{used}</b>\n"
        f"🔴 فاشلة (خاصة بك): <b>{failed}</b>\n\n"
        f"🪙 رصيد نقاطك: <b>{balance}</b> نقطة"
    )
    await reply(update, text, parse_mode=ParseMode.HTML, reply_markup=MAIN_KEYBOARD)


async def cmd_next(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_points_or_block(update):
        return
    ensure_directories()
    if not list_cookie_files(READY_DIR):
        await reply(
            update,
            "🟡 <b>الطابور فارغ</b> — لا توجد ملفات في <code>cookies_ready/</code>.\n"
            "أرسل ملف كوكي أو الصق نص الكوكي لإضافته.",
            parse_mode=ParseMode.HTML,
            reply_markup=MAIN_KEYBOARD,
        )
        return

    status = await reply(
        update,
        "⏳ <b>جارٍ معالجة الطابور...</b> أتحقق من الملفات عبر Netflix iOS API.",
        parse_mode=ParseMode.HTML,
    )
    if status is None:
        return
    await run_queue_job(update, status)


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None:
        return
    try:
        await query.answer()
    except Exception:  # noqa: BLE001
        pass

    data = query.data or ""
    if data == "next":
        await cmd_next(update, context)
    elif data == "stats":
        await cmd_stats(update, context)
    elif data == "ref":
        await cmd_ref(update, context)
    elif data == "help":
        await reply(update, HELP_TEXT, parse_mode=ParseMode.HTML)


async def _save_and_process(update: Update, raw_text: str, filename: str) -> None:
    """Persist incoming cookie text into the queue and process it immediately."""
    ensure_directories()
    name = Path(filename).name or "pasted_cookie.txt"
    if Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
        name = f"{Path(name).stem or 'cookie'}.txt"

    target = unique_path(READY_DIR, name)
    target.write_text(raw_text, encoding="utf-8")

    status = await reply(
        update,
        f"⏳ <b>جارٍ التحقق من</b> <code>{esc(target.name)}</code> "
        "عبر Netflix iOS API...",
        parse_mode=ParseMode.HTML,
    )
    if status is None:
        return
    await run_single_file_job(update, status, target)


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    document = update.message.document
    if document is None:
        return

    if not await ensure_points_or_block(update):
        return

    filename = document.file_name or "cookie.txt"
    suffix = Path(filename).suffix.lower()
    is_text_mime = (document.mime_type or "").startswith("text/")
    if suffix not in SUPPORTED_EXTENSIONS and not is_text_mime:
        await reply(
            update,
            "❌ صيغة غير مدعومة — أرسل ملف <code>.txt</code> أو <code>.json</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    try:
        tg_file = await document.get_file()
        data = await tg_file.download_as_bytearray()
    except Exception as exc:  # noqa: BLE001
        await reply(update, f"⚠️ تعذّر تنزيل الملف: {esc(exc)}", parse_mode=ParseMode.HTML)
        return

    text = decode_bytes_with_fallback(bytes(data))
    if not looks_like_cookie_text(text):
        await reply(
            update,
            "❌ لم أجد بيانات كوكي صالحة داخل هذا الملف "
            f"(مطلوب <code>{REQUIRED_COOKIE}</code>).",
            parse_mode=ParseMode.HTML,
        )
        return

    await _save_and_process(update, text, filename)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text or ""

    # أزرار المينيو الدائم أسفل الشاشة
    action = MENU_LABELS.get(text.strip())
    if action == "next":
        await cmd_next(update, context)
        return
    if action == "stats":
        await cmd_stats(update, context)
        return
    if action == "ref":
        await cmd_ref(update, context)
        return
    if action == "id":
        await cmd_id(update, context)
        return
    if action == "help":
        await cmd_help(update, context)
        return

    if not looks_like_cookie_text(text):
        await reply(
            update,
            "🤔 لم أفهم هذه الرسالة ككوكي.\n\n"
            "أرسل ملف <code>.txt</code>/<code>.json</code> أو الصق نص الكوكي "
            "(يحتوي على <code>NetflixId=</code>). اكتب /help للأوامر.",
            parse_mode=ParseMode.HTML,
        )
        return

    if not await ensure_points_or_block(update):
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    await _save_and_process(update, text, f"pasted_{stamp}.txt")


# ===========================================================================
# نقطة التشغيل
# ===========================================================================


def build_application() -> Application:
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .defaults(
            Defaults(
                parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        )
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("ref", cmd_ref))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("next", cmd_next))

    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    return app


def main() -> None:
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        print("=" * 64)
        print("BOT TOKEN MISSING")
        print("=" * 64)
        print("1) Talk to @BotFather on Telegram -> /newbot -> copy the token")
        print("2) Either set the environment variable:")
        print("       set TELEGRAM_BOT_TOKEN=123456:ABC-DEF...")
        print("   or edit BOT_TOKEN at the top of bot.py")
        print("3) Then run:  python bot.py")
        print()
        print("Every new user starts with 10 points (see DEFAULT_POINTS in bot.py).")
        print("Balances live in points.json — the admin bot tops them up.")
        return

    ensure_directories()
    print(f"Base directory : {BASE_DIR}")
    print(f"Queue ready    : {READY_DIR} ({len(list_cookie_files(READY_DIR))} file(s))")
    print(f"Points file    : {POINTS_FILE} ({len(load_points())} user(s) on record)")
    print(f"New-user bonus : {DEFAULT_POINTS} points  |  dev: @{DEV_USERNAME}")
    print("Starting polling...")

    app = build_application()
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    # شغّل البوتين معاً (الأساسي + بوت المطور) في نفس العملية،
    # حتى لو كان أمر التشغيل على السيرفر هو python bot.py.
    # إن تعذّر تحميل البوت الإداري، شغّل البوت الأساسي وحده.
    try:
        import run_both
    except Exception as exc:  # noqa: BLE001
        print(
            f"[BOOT] admin bot unavailable ({exc}); starting main bot only",
            flush=True,
        )
        main()
    else:
        raise SystemExit(run_both.main())
