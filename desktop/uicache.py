"""Button names Friday has seen in the apps she is asked to work in most (WhatsApp, Brave/Chrome, Spotify, File Explorer), kept in memory/desktop/ui-cache.json
on this PC. With the exact name remembered she asks Windows for that one button directly instead of reading the whole window. Only the labels of buttons, tabs,
menu items, check boxes and search boxes are kept: never list rows, chat names, page text or anything with a number in it. A stale name just fails to match and the
full scan is used as before."""
import json
import re
import threading
import time

from common import DATA

APPS = {"whatsapp.root.exe", "brave.exe", "chrome.exe", "spotify.exe", "explorer.exe"}
FILE = DATA / "ui-cache.json"
KEEP = {"button", "tab", "menuitem", "checkbox"}
SEARCHY = re.compile(r"search|find|address|filter", re.I)
MOST = 300
_lock = threading.Lock()
_data, _saved = None, 0.0


def _load():
    global _data
    if _data is None:
        try:
            _data = json.loads(FILE.read_text("utf-8"))
        except (OSError, ValueError):
            _data = {}
    return _data


def keepable(name, kind):
    name = (name or "").strip()
    return 1 < len(name) <= 40 and not re.search(r"\d", name) and (kind in KEEP or kind == "edit" and bool(SEARCHY.search(name)))


def remember(exe, elements, plain):
    """Add the labels of this scan. plain: how names are compared (hands._plainly)."""
    global _saved
    if exe not in APPS:
        return 0
    added = 0
    with _lock:
        mine = _load().setdefault(exe, {})
        for e in elements:
            if keepable(e["name"], e["kind"]):
                key = plain(e["name"])
                if key and key not in mine:
                    mine[key] = {"name": e["name"].strip(), "kind": e["kind"]}
                    added += 1
        while len(mine) > MOST:
            mine.pop(next(iter(mine)))
        if added and time.time() - _saved > 30:
            _saved = time.time()
            try:
                FILE.write_text(json.dumps(_data), "utf-8")
            except OSError:
                pass
    return added


def exact_names(exe, want, plain):
    """The exact labels remembered for this app that match what was said (for asking Windows for them by name)."""
    if exe not in APPS:
        return []
    with _lock:
        mine = _load().get(exe, {})
        return [v["name"] for k, v in mine.items() if k == want or k.startswith(want + " ") or f" {want} " in f" {k} "][:6]
