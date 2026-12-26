"""When Friday stops. Only a WHOLE sentence that is a stop word cancels a task ("stop", "cancel", "ruko", "bas", with "please", "it", "now" around it).
The same word inside a longer sentence ("please stop the music", "I can't stop laughing") never cancels. Every stop is written, with the exact words, to
memory/desktop/stops.log on this PC (never uploaded) so the real cause of a stop can be read afterwards."""
import logging
import logging.handlers
import os
import re
import time

from common import DATA

_F = r"(friday|fridey|freunde?|freddy|fridays|fri day|fryday|freeday|frida|friede?y)"
CANCEL = re.compile(r"^\W*((okay|ok|hey|please|friday)\W+)*(stop|cancel|ruko|bas)(\W+(it|that|now|please|friday))*\W*$", re.I)
NAMED = re.compile(rf"^\W*((hey|hi|ok|okay|yo)\W+)?{_F}\b", re.I)  # said "Friday" first


def is_cancel(text):
    return bool(CANCEL.match(text or ""))


def addressed(text):
    """While Friday speaks, only talk that starts with her name or is a bare stop word is for her."""
    return bool(NAMED.match(text or "")) or is_cancel(text)


def needs_restart(age, alive, limit=10):
    """The watchdog's question: has the listening loop died, or not been seen for more than `limit` seconds?"""
    return (not alive) or age > limit


_log = logging.getLogger("friday.stops")
if not _log.handlers:
    _h = logging.handlers.RotatingFileHandler(DATA / ("stops.log" if not os.environ.get("FRIDAY_LOG") else "test-stops.log"), maxBytes=300_000, backupCount=1, encoding="utf-8")
    _h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    _log.addHandler(_h)
    _log.setLevel(logging.INFO)
    _log.propagate = False


def log_stop(kind, text="", **context):
    """kind: cancel, sleep, esc, click, supersede, watchdog. text: the exact words that caused it. context: what Friday was doing at that moment."""
    ctx = " ".join(f"{k}={v}" for k, v in context.items())
    _log.info("%s | %r | %s", kind, (text or "")[:200], ctx)
