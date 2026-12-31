#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مشغّل البوتين في خدمة واحدة (Railway)
======================================

لماذا ملف واحد؟
    البوت الأساسي وبوت المطور يتشاركان نفس المجلد
    (cookies_ready/ — points.json — referrals.json).
    كل خدمة Railway لها نظام ملفات منفصل، فإذا شغّلتهما في
    خدمتين لن يصل ملف الكوكي الذي يرفعه المطور إلى البوت الأساسي.

السلوك:
  * يشغّل bot.py و admin_bot.py كعميلين منفصلين.
  * يطبع مخرجاتهما مباشرة إلى سجل الخدمة.
  * إذا توقف أحدهما يُوقف الآخر ويعيد الكود 1 ← Railway
    يعيد التشغيل تلقائيًا (هذا السلوك المطلوب عند الأخطاء).
"""

from __future__ import annotations

import subprocess
import sys
import time

SCRIPTS = ["bot.py", "admin_bot.py"]


def main() -> int:
    procs: dict[str, subprocess.Popen] = {}
    for script in SCRIPTS:
        procs[script] = subprocess.Popen([sys.executable, "-u", script])
        print(f"[RUN] started {script} (pid {procs[script].pid})", flush=True)

    try:
        while True:
            time.sleep(5)
            for script, proc in procs.items():
                code = proc.poll()
                if code is not None:
                    print(
                        f"[RUN] {script} exited with code {code} — "
                        "stopping the other and exiting so Railway restarts us",
                        flush=True,
                    )
                    for other in procs.values():
                        if other.poll() is None:
                            other.terminate()
                    # انتظر قليلًا للإغلاق النظيف ثم أعد الكود
                    time.sleep(3)
                    for other in procs.values():
                        if other.poll() is None:
                            other.kill()
                    return code if code else 1
    except KeyboardInterrupt:
        for proc in procs.values():
            if proc.poll() is None:
                proc.terminate()
        return 0


if __name__ == "__main__":
    sys.exit(main())
