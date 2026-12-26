"""Shared paths, settings and the keys Friday already has in .env."""
import os
import ctypes
import json
import logging
import logging.handlers
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "memory" / "desktop"  # git-ignored: settings, voiceprint, log
DATA.mkdir(parents=True, exist_ok=True)
SR = 16000
GPU = Path(__file__).resolve().parent / ".venv" / "gpu"  # Microsoft's onnxruntime-webgpu: the same engine, and it can use the graphics chip too
if GPU.is_dir() and "onnxruntime" not in sys.modules:
    sys.path.insert(0, str(GPU))


def plugged_in():
    """On the battery the graphics chip stays asleep."""
    power = (ctypes.c_ubyte * 12)()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(power)) and power[0] == 1

log = logging.getLogger("friday")
log.setLevel(logging.INFO)
class _Log(logging.handlers.RotatingFileHandler):
    """The orb's log. Two processes share it (the guard that restarts the orb, and the orb), and Windows refuses to rename a file another process holds open:
    a failed rotation used to stop all logging once the file reached its size limit. Now the file simply keeps growing for ten minutes and tries again."""
    retry_at = 0.0

    def shouldRollover(self, record):
        return time.time() >= self.retry_at and super().shouldRollover(record)

    def doRollover(self):
        try:
            super().doRollover()
        except OSError:
            self.retry_at = time.time() + 600
            if self.stream is None:
                self.stream = self._open()


_h = _Log(DATA / os.environ.get("FRIDAY_LOG", "desktop.log"), maxBytes=500_000, backupCount=1, encoding="utf-8", delay=True)  # delay: the guard does not hold the file open unless it has something to say
_h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
log.addHandler(_h)


def _env():
    out = {}
    for line in (ROOT / ".env").read_text("utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip("\"'")
    return out


ENV = _env()
_FILE = DATA / "settings.json"
SETTINGS = {"listening": True, "voice": "en-US-AvaMultilingualNeural", "x": None, "y": None}
try:
    SETTINGS.update(json.loads(_FILE.read_text("utf-8")))
except (OSError, ValueError):
    pass


def save_settings():
    _FILE.write_text(json.dumps(SETTINGS), "utf-8")
