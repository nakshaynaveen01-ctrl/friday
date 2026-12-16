"""What Friday knows about Pookie's projects and recent days, read fresh from their own notes on this PC each time they change.

Sources: the second brain (Vault/wiki) and the daily log a night job writes. Lines that look like a secret never leave the PC."""
import re
import time
from datetime import date, timedelta
from pathlib import Path

WIKI, LOG = Path.home() / "Vault" / "wiki", Path.home() / ".claude" / "memory" / "daily-log.md"
SECRET = re.compile(r"pass ?(word|code|key)|\btokens?\b|secret|api key|\bkeys?\b|\botp\b|\bcvv\b|\bcard\b|\bbank\b|account number|aadhaar|@\w|\d{7,}", re.I)
RECENT = re.compile(r"yesterday|today|last (week|time|night)|lately|recent|this week|worked on|working on|pending|to.?do|status|update|left to|what's next|whats next|priorit|"
                    r"focus|brief|catch me up|remember|should i|plan|stuck|progress", re.I)
TOPICS = (("Zenith Club.md", r"zenith|zenband|wrist ?band|\bbands?\b|order|presale"), ("Dashcam business.md", r"dash ?cam|fleet|alibaba|supplier"),
          ("Eve trading.md", r"\beve\b|trading|stock|nifty"), ("Internship outreach.md", r"internship|outreach|resume|\bcv\b"),
          ("Studies.md", r"tetr|\bbmt\b|assignment|stud(y|ies)|berri|berry|jelly|exam|class"), ("Friday assistant.md", r"friday.*(work|built|feature)|yourself"),
          ("My Claude setup.md", r"claude"))
_seen = {}


def _read(path):
    try:
        at = path.stat().st_mtime
        if _seen.get(path, (0,))[0] != at:
            _seen[path] = at, "\n".join(x for x in path.read_text("utf-8", "replace").splitlines() if not SECRET.search(x))
        return _seen[path][1]
    except OSError:
        return ""


def recent(days=3, most=1800):
    """The last few days of the log: what was built, decided and is still open."""
    parts = re.split(r"^## (?=\d{4}-\d\d-\d\d)", _read(LOG), flags=re.M)[1:]
    since, out = str(date.today() - timedelta(days=days + 4)), []
    for p in reversed(parts):
        head, _, body = p.partition("\n")
        if head[:10] >= since and len(body.strip()) > 40:
            out.append(f"{head[:10]}:\n" + "\n".join(x[:260] for x in body.strip().splitlines() if x.strip()))
        if len(out) >= days:
            break
    return "\n".join(out)[:most]


def about(text, full=False):
    """Only what fits this message, so the prompt stays small and quick."""
    out = [_read(WIKI / f)[:900] for f, words in TOPICS if re.search(words, text, re.I)][:2]
    if full or RECENT.search(text):
        out.append(f"Their notes from the last days (today is {time.strftime('%Y-%m-%d')}):\n" + recent(3, 2600 if full else 1500))
    return "\n\nFrom Pookie's own notes (facts; say you don't know anything that isn't here):\n" + "\n".join(x for x in out if x) if any(out) else ""
