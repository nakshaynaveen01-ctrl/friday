"""Real phone calls from the orb (Plivo, through the online copy). The numbers Pookie tells her live in a private file on this laptop only.
Nothing is dialled without Pookie's spoken yes with the number read back; the server adds its own limits (5 minutes, 10 calls a day)."""
import json
import re
import time

from common import DATA, log

FILE = DATA / "phone-contacts.json"  # git-ignored; never leaves this laptop except the one number being dialled
SAVE = re.compile(r"^\W*(?:(?:friday|please|okay|ok|hey)\W+)*(?:(?:save|remember|store|add)\s+)?(?P<name>[A-Za-z][A-Za-z .'-]{1,30}?)(?:'s|’s|s)?\s+(?:phone\s+|mobile\s+|cell\s+|contact\s+)?number\s*(?:is|as|:)?\s*(?P<num>\+?[\d][\d ()-]{7,18}\d)\W*$", re.I)
PLAIN = {"my", "your", "the", "this", "that", "his", "her", "their", "our", "friday", "whatsapp", "phone", "mobile", "my own"}
CODES = re.compile(r"^(1800|1860|140|1\d\d$)")


def clean_number(raw, country="91"):
    """+<country><digits> or None. Same rules as the server: no short codes, emergency, toll-free or telemarketing numbers."""
    d = re.sub(r"[^\d+]", "", raw or "")
    if not d:
        return None
    if d.startswith("00"):
        d = "+" + d[2:]
    if not d.startswith("+"):
        d = d.lstrip("0")
        if CODES.match(d):
            return None
        if len(d) == 10:
            d = "+" + country + d
        elif 11 <= len(d) <= 15:
            d = "+" + d
        else:
            return None
    digits = d[1:]
    if not re.fullmatch(r"[1-9]\d{7,14}", digits) or re.match(r"^91(140|1800|1860|1\d\d$)", digits):
        return None
    return "+" + digits


def parse_save(text):
    """("Reyaansh", "+919876543210") when she was told someone's number, else None."""
    m = SAVE.match(text.strip())
    if not m:
        return None
    name, num = m.group("name").strip(" .'-"), clean_number(m.group("num"))
    if not num or name.lower() in PLAIN or len(name) < 2:
        return None
    return name.title() if name.islower() else name, num


def _load():
    try:
        d = json.loads(FILE.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(name, number):
    d = _load()
    d[name.lower()] = {"name": name, "number": number, "at": time.strftime("%Y-%m-%d")}
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(d), "utf-8")


def lookup(name):
    """The saved entry for this name (whole name, or the first name when only one person has it), else None."""
    d, want = _load(), (name or "").lower().strip()
    if want in d:
        return d[want]
    hits = [v for k, v in d.items() if k.split()[0] == want.split()[0]] if want else []
    return hits[0] if len(hits) == 1 else None


def spoken(number):
    """A number as it is read back: +91 98765 43210."""
    m = re.fullmatch(r"\+91(\d{5})(\d{5})", number)
    return f"+91 {m.group(1)} {m.group(2)}" if m else number


def ready(cloud):
    """Is calling set up on the online copy? (cloud: a function(path, body) -> dict or None)"""
    try:
        got = cloud("/api/phone/status", {})
        return bool(got and got.get("ready"))
    except Exception:  # noqa: BLE001
        return False


def dial(cloud, name, number, topic):
    """Ask the online copy to place the call. Returns what to say."""
    try:
        got = cloud("/api/phone/call", {"to": number, "name": name, "topic": topic})
    except Exception as e:  # noqa: BLE001
        log.info("phone: couldn't reach the online copy (%s)", type(e).__name__)
        return "I couldn't reach my online side, so I didn't call."
    if not got:
        return "I couldn't reach my online side, so I didn't call."
    return f"Calling {name} now. I'll text you what they say." if got.get("ok") else str(got.get("error") or "The call didn't start.")[:160]


FOLDER = __import__("os").path.join(__import__("os").path.expanduser("~"), "Documents", "Friday Calls")  # one note per finished call: summary and what was said


def save_record(rec):
    """Write a finished call (from the online copy) as a short markdown note. Returns the path."""
    import os
    os.makedirs(FOLDER, exist_ok=True)
    who = rec.get("name") or rec.get("from") or "unknown"
    stamp = time.strftime("%Y-%m-%d %H%M", time.localtime((rec.get("at") or time.time() * 1000) / 1000))
    safe = re.sub(r"[^\w .-]+", "", who)[:40].strip()
    way = "to" if rec.get("mode") == "out" else "from"
    path = os.path.join(FOLDER, f"{stamp} {way} {safe}.md")
    lines = [f"# {'Call to' if rec.get('mode') == 'out' else 'Message from'} {who}", f"- Topic: {rec.get('topic') or '-'}", f"- Length: {rec.get('seconds', 0)} s", "", "## Summary", rec.get("summary", ""), "", "## What was said"]
    lines += [f"- **{'Friday' if t.get('who') == 'me' else 'Them'}:** {t.get('text', '')}" for t in rec.get("transcript", [])]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path
