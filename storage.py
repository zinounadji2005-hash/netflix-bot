#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
طبقة التخزين الدائم — Firebase Realtime Database + نسخة محلية احتياطية
========================================================================

المشكلة التي تحلها:
    الملفات المحلية (points.json / referrals.json) تختفي مع كل هجرة إلى
    استضافة جديدة (مثل حساب Railway الجديد كل 30 يومًا) — فيُصفَّر رصيد
    كل المستخدمين وتضيع الدعوات.

الحل:
    حفظ البيانات في Firebase Realtime Database (خطة مجانية: 1GB تخزين،
    100 اتصال متزامن، 10GB تنزيل شهريًا) — البيانات تبقى فوق أي استضافة.

التفعيل (متغيرات بيئة):
    FIREBASE_DB_URL = https://YOUR-PROJECT-default-rtdb.firebaseio.com
    FIREBASE_AUTH   = <DATABASE SECRET>          # اختياري لكن موصى به

    بدون هاتين المتغيرتين يعمل التخزين محليًا كما هو (وضع التطوير).

السلوك:
  * القراءة  : من Firebase إن كان مُفعّلًا، وإلا من الملف المحلي.
  * الكتابة : دائمًا للمحلية (فوري وآمن) + Firebase (مزامنة).
  * الترحيل : أول تشغيل بعد التفعيل — إذا كان Firebase فارغًا والمحلية
              فيها بيانات، تُرفع البيانات المحلية تلقائيًا مرة واحدة.
  * التحمل  : إذا فشل الاتصال بFirebase يقرأ البوت من النسخة المحلية
              ويُنبّه في السجل، ثم يستأنف المزامنة عند عودة الاتصال.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

import requests

# ---------------------------------------------------------------------------
# الإعدادات
# ---------------------------------------------------------------------------

FIREBASE_DB_URL = os.environ.get("FIREBASE_DB_URL", "").strip().rstrip("/")
FIREBASE_AUTH = os.environ.get("FIREBASE_AUTH", "").strip()

REQUEST_TIMEOUT = 15  # ثانية

# لمنع تكرار رسائل التحذير في السجل
_warnings_seen: set[str] = set()


def is_remote_enabled() -> bool:
    """True when a Firebase database URL is configured."""
    return bool(FIREBASE_DB_URL)


def _warn(key: str, message: str) -> None:
    """Print a storage warning once per key (keeps the log readable)."""
    if key in _warnings_seen:
        return
    _warnings_seen.add(key)
    print(f"[STORAGE] {message}", flush=True)


def reset_warnings() -> None:
    """Testing helper: allow warnings to be printed again."""
    _warnings_seen.clear()


# ---------------------------------------------------------------------------
# Firebase Realtime Database (REST API — لا يحتاج أي SDK)
# ---------------------------------------------------------------------------


def _remote_url(node: str) -> str:
    return f"{FIREBASE_DB_URL}/{node}.json"


def _params() -> dict[str, str]:
    return {"auth": FIREBASE_AUTH} if FIREBASE_AUTH else {}


def remote_read(node: str) -> tuple[bool, dict[str, Any] | None]:
    """Read a whole node from Firebase.

    Returns (ok, data):
      * ok=True,  data=dict  → نجاح وفيها بيانات
      * ok=True,  data=None  → نجاح لكن العقدة فارغة/غير موجودة
      * ok=False             → خطأ شبكة/إعداد (يجب الرجوع للمحلية)
    """
    if not is_remote_enabled():
        return False, None
    try:
        response = requests.get(
            _remote_url(node), params=_params(), timeout=REQUEST_TIMEOUT
        )
    except requests.RequestException as exc:
        _warn(f"read:{node}", f"Firebase read failed ({node}): {exc} — using local copy")
        return False, None

    if response.status_code != 200:
        _warn(
            f"read:{node}",
            f"Firebase read returned HTTP {response.status_code} ({node}) — "
            "check FIREBASE_DB_URL / FIREBASE_AUTH",
        )
        return False, None

    try:
        payload = response.json()
    except ValueError:
        _warn(f"read:{node}", f"Firebase returned non-JSON for {node} — using local copy")
        return False, None

    if payload is None:
        return True, None
    if isinstance(payload, dict):
        return True, payload
    _warn(f"read:{node}", f"Firebase returned unexpected type for {node} — using local copy")
    return False, None


def remote_write(node: str, data: dict[str, Any]) -> bool:
    """Replace a whole node in Firebase. Returns True on success."""
    if not is_remote_enabled():
        return False
    try:
        response = requests.put(
            _remote_url(node),
            params=_params(),
            json=data,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        _warn(f"write:{node}", f"Firebase write failed ({node}): {exc} — kept locally")
        return False

    if response.status_code != 200:
        _warn(
            f"write:{node}",
            f"Firebase write returned HTTP {response.status_code} ({node}) — "
            "kept locally, will retry on next change",
        )
        return False
    _warnings_seen.discard(f"write:{node}")
    _warnings_seen.discard(f"read:{node}")
    return True


# ---------------------------------------------------------------------------
# النسخة المحلية (دائمة تعمل بدون إنترنت)
# ---------------------------------------------------------------------------


def _read_local(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_local(path: Path, data: dict[str, Any]) -> None:
    """Atomic local write (tmp file + replace), only when content changed."""
    payload = json.dumps(
        data, ensure_ascii=False, indent=2, sort_keys=True
    )
    try:
        if path.exists() and path.read_text(encoding="utf-8") == payload:
            return
        tmp = path.parent / (path.name + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        _warn(f"local:{path.name}", f"local write failed for {path.name}: {exc}")


# ---------------------------------------------------------------------------
# الواجهة العامة للعقد (node)
# ---------------------------------------------------------------------------


def read_node(
    node: str,
    local_file: Path,
    normalize: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Read a node from Firebase (preferred) or the local mirror.

    One-time migration: when Firebase is empty but the local file has data,
    the local data is uploaded so nothing is lost after a host migration.
    """
    local_raw = _read_local(local_file)
    local = normalize(local_raw) if local_raw else {}

    if not is_remote_enabled():
        return local

    ok, remote = remote_read(node)
    if not ok:
        # انقطاع مؤقت — نعمل من المحلية ونواصل لاحقًا
        return local

    if remote:
        result = normalize(remote)
        _write_local(local_file, result)  # نُبقي النسخة المحلية محدّثة
        return result

    # Firebase فارغ ← رحّل ما في المحلية مرة واحدة
    if local:
        if remote_write(node, local):
            print(
                f"[STORAGE] migrated {node}: {len(local)} entr(ies) uploaded to Firebase",
                flush=True,
            )
        return local

    return {}


def write_node(
    node: str,
    data: dict[str, Any],
    local_file: Path,
) -> None:
    """Write a node to the local mirror first, then to Firebase."""
    _write_local(local_file, data)
    if is_remote_enabled():
        remote_write(node, data)
