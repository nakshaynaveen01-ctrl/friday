"""Pookie's reminders and routines: "remind me tomorrow at 9 to check the dashcam", "every weekday at 8 brief me", "in 20 minutes play some music".

Understood without a model, kept in memory/desktop/schedule.json on this PC, and checked every few seconds by the orb. What was missed while the laptop was off is told
(reminders) or done late if it still makes sense. A routine gets no extra rights: anything that goes out to somebody asks for a yes when its time comes."""
import datetime as dt
import json
import re
import threading

from common import DATA, log

FILE = DATA / "schedule.json"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
       "thirty": 30, "forty": 40, "forty five": 45, "forty-five": 45, "sixty": 60, "ninety": 90, "half an": 0.5, "a couple of": 2}
_N = r"(\d+(?:\.\d+)?|half an|a couple of|forty[- ]five|" + "|".join(k for k in sorted(NUM, key=len, reverse=True) if " " not in k and "-" not in k) + ")"
PART = {"morning": 9, "afternoon": 15, "evening": 18, "night": 21, "tonight": 21}
_D = "(" + "|".join(DAYS) + ")"
_M = "(" + "|".join(m + "|" + m[:3] for m in MONTHS) + ")"

EVERY_N = re.compile(rf"\bevery (?:{_N} )?(minutes?|mins?|hours?)\b", re.I)
EVERY = re.compile(rf"\b(?:every|each) (?:single )?(day|morning|afternoon|evening|night|weekday|working day|weekend|{_D[1:-1]})s?((?:\W+(?:and )?(?:{_D[1:-1]})s?)*)\b|\b(daily|everyday)\b", re.I)
IN = re.compile(rf"\b(?:in|after) {_N} ?(minutes?|mins?|hours?|days?|weeks?)\b(?: time)?|\b{_N} (minutes?|mins?|hours?) from now\b", re.I)
CLOCK = re.compile(r"\b(?:(?:at|by|around) )?(?:(half past|half|quarter past|quarter to) (\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b|(\d{1,2})(?:[:.](\d{2}))? ?([ap])\.? ?m\b\.?|(\d{1,2})[:](\d{2})\b|(noon|midday|midnight))", re.I)
BARE = re.compile(r"\b(?:at|by|around) (\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?: o'?clock)?\b(?! ?(?:%|percent|minutes?|hours?|days?|people|times|rupees|dollars|videos|songs|st\b|street))", re.I)
DATE = re.compile(rf"\b(?:on )?(?:the )?(\d{{1,2}})(?:st|nd|rd|th)(?: (?:of )?{_M})?\b|\b(?:on )?{_M} (\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
DAY = re.compile(rf"\b(day after tomorrow|tomorrow|today|tonight)(?:'s)?\b|\b(?:on |this |next |coming )?{_D}\b", re.I)
PARTS = re.compile(r"\b(?:in the |this |at )?(morning|afternoon|evening|night)\b", re.I)

REMIND = re.compile(r"\b(?:remind me|(?:ping|nudge|alert|notify) me|set (?:me )?(?:up )?(?:a |an |another |the |one )?(?:\w+ )?(?:reminder|alarm)s?|(?:a |another |tomorrow'?s |today'?s |my )?reminder (?:is|for|to|that)|don'?t let me forget|wake me(?: up)?)\b", re.I)
VERB = r"(?:open|play|tell|read|check|brief|start|make|write|research|summari[sz]e|give|show|turn|close|pause|send|message|text|go over|run|collect|compare|prepare|update)"
LATE_VERB = r"(?:open|play|tell|read|check|brief|start|summari[sz]e|give|show|turn|close|pause|go over|run)"
LEAD = re.compile(r"^\W*(?:(?:ok|okay|hey|friday|bro|please|can you|could you|will you|i want you to|i need you to|and|then|also|so|uh|um|first thing|first)\b\W*)+", re.I)
FOLLOW = re.compile(r"^\W*(?:(?:okay|ok|uh|um)\W+)*(?:and|then|also|another|one more)\b(?:\W+(?:then|also|uh|um|another|one more|one))*\W*(?:for|to|about|that)?\W+(?P<w>.+)$", re.I)
LIST = re.compile(r"^\W*(?:what|which|show|list|tell me|read|do i have|any)\b.*\b(?:reminders?|scheduled|routines?|alarms?)\b", re.I)
CANCEL = re.compile(r"^\W*(?:please\W+)?(?:cancel|remove|delete|drop|turn off|forget)\W+(?:the |my |that |all |all my |all the )*(?P<w>.*?)\s*\b(?P<k>reminders?|routines?|alarms?|schedules?)\b(?:\W+(?:about|for|to)\W+(?P<w2>.+?))?\W*$|^\W*stop reminding me(?:\W+(?:about|to)\W+(?P<w3>.+?))?\W*$", re.I)
SNOOZE = re.compile(rf"^\W*(?:snooze|remind me again|later)(?: (?:it|that))?(?:\W+(?:for|in)?\W*{_N} ?(minutes?|mins?|hours?))?\W*$", re.I)
MOVE = re.compile(r"^\W*(?:move|change|shift|push|reschedule)\W+(?:the |my )?(?P<w>.*?)\s*\b(?:reminder|routine|alarm)\b(?:\W+(?:about|for|to)\W+(?P<w2>.+?))??\W+(?:to|by)\W+(?P<t>.+?)\W*$", re.I)
SMALL = set("a an the to of in on at for and or my me i it is that this about reminder remind check go going get one set up with".split())


def _num(s):
    s = s.lower()
    return float(s) if re.match(r"\d", s) else float(NUM.get(s, NUM.get(s.replace("-", " "), 1)))


def _hour(h, m, part, day_named, now, date):
    """5 without am or pm: the part of the day if named, else 1 to 6 is the afternoon and 7 to 11 the next one that comes (the morning, for another day)."""
    if h > 12 or h == 0:
        return h % 24, m
    if part:
        return (h % 12 + (12 if part in ("afternoon", "evening") or part in ("night", "tonight") and h != 12 else 0)), m
    if h == 12 or h <= 6:
        return h % 12 + 12, m
    if not day_named and date == now.date() and (h, m) <= (now.hour, now.minute):
        return h + 12, m
    return h, m


def when(text, now):
    """(first time, repeat or None, the text without its time words, was a clock time said), or None. repeat: {"mins": n} or {"days": [0..6], "h": h, "m": m}."""
    spans = []

    def take(m):
        spans.append(m.span())
        return m

    def rest():
        out, at = "", 0
        for a, b in sorted(spans):
            out, at = out + text[at:max(a, at)] + " ", max(b, at)
        return re.sub(r"\s+", " ", out + text[at:]).strip(" ,.;")

    if m := EVERY_N.search(text):
        take(m)
        mins = int(_num(m[1] or "1") * (60 if m[2].lower().startswith("h") else 1))
        return (now + dt.timedelta(minutes=mins), {"mins": mins}, rest(), True) if mins >= 5 else None
    if m := IN.search(text):
        take(m)
        n, unit = _num(m[1] or m[3]), (m[2] or m[4]).lower()
        delta = dt.timedelta(minutes=n) if unit.startswith("min") else dt.timedelta(hours=n) if unit.startswith("h") else dt.timedelta(days=n * (7 if unit.startswith("w") else 1))
        return (now + delta, None, rest(), True) if delta >= dt.timedelta(seconds=30) else None
    days, part, named, date = None, None, False, now.date()
    if m := EVERY.search(text):
        take(m)
        first = (m[1] or "day").lower()
        part = first if first in PART else None
        days = list(range(7)) if part or first == "day" else [0, 1, 2, 3, 4] if first in ("weekday", "working day") else [5, 6] if first == "weekend" else \
            sorted({DAYS.index(d.lower()) for d in re.findall(_D, m[0], re.I)})
        if first == "weekend" or first in DAYS:
            named = True
    elif m := DAY.search(text):
        take(m)
        named, word = True, (m[1] or m[2]).lower()
        if word == "tonight":
            part = "tonight"
        date += dt.timedelta(days={"day after tomorrow": 2, "tomorrow": 1, "today": 0, "tonight": 0}[word] if m[1] else (DAYS.index(word) - now.weekday()) % 7 or 7)
    elif m := DATE.search(text):
        take(m)
        named, day, month = True, int(m[1] or m[4]), (m[2] or m[3] or "")[:3].lower()
        try:
            date = dt.date(now.year, [x[:3] for x in MONTHS].index(month) + 1 if month else now.month, day)
            if date < now.date():
                date = date.replace(year=now.year + 1) if month else (date.replace(day=1) + dt.timedelta(days=32)).replace(day=day)
        except ValueError:
            return None
    if m := PARTS.search(text):
        if not any(a <= m.start() < b for a, b in spans):
            take(m)
        part = part or m[1].lower()
    clock = None
    if m := CLOCK.search(text):
        take(m)
        if m[1]:
            h, mi = int(_num(m[2])), {"half past": 30, "half": 30, "quarter past": 15, "quarter to": 45}[m[1].lower()]
            clock = _hour(h - 1 if m[1].lower() == "quarter to" else h, mi, part, named, now, date)
        elif m[3]:
            clock = int(m[3]) % 12 + (12 if m[5].lower() == "p" else 0), int(m[4] or 0)
        elif m[6]:
            clock = _hour(int(m[6]), int(m[7]), part, named, now, date)
        else:
            clock = (0 if m[8].lower() == "midnight" else 12), 0
    elif m := BARE.search(text):
        take(m)
        clock = _hour(int(_num(m[1])), 0, part, named or bool(days), now, date)
    if not clock and not named and not days and not part:
        return None
    h, mi = clock or (PART.get(part, 9), 0)
    if h > 23 or mi > 59:
        return None
    if days is not None:
        rep = {"days": days, "h": h, "m": mi}
        return after(rep, now), rep, rest(), bool(clock)
    at = dt.datetime.combine(date, dt.time(h, mi))
    if at <= now:
        if named:
            return None if clock else (now + dt.timedelta(hours=1), None, rest(), False)
        at += dt.timedelta(days=1)
    return at, None, rest(), bool(clock)


def after(rep, now):
    """The next time a routine is due after `now`."""
    if "mins" in rep:
        return now + dt.timedelta(minutes=rep["mins"])
    for i in range(8):
        at = dt.datetime.combine(now.date() + dt.timedelta(days=i), dt.time(rep["h"], rep["m"]))
        if at > now and at.weekday() in rep["days"]:
            return at


def parse(text, now, last=None):
    """{"kind": "remind" or "do", "what", "at", "repeat"} for a clear request, else None. last: the reminder set just before, for "and then one for the gym"."""
    t = re.sub(r"\b(?:uh+|um+)\b\W*", "", " ".join(text.split()), flags=re.I)
    t = re.sub(r"\b(alarm|wake me(?: up)?) for (?=\d)", r"\1 at ", t, flags=re.I)
    if len(REMIND.findall(t)) > 1 or len(CLOCK.findall(t)) + len(BARE.findall(CLOCK.sub(" ", t))) > 1 or sum(bool(x.search(t)) for x in (EVERY, EVERY_N, DAY, IN)) > 1:  # two times in one breath: the model sorts out which is which
        return None
    remind, follow = REMIND.search(t), last and FOLLOW.match(t)
    got = when(t, now)
    if remind or follow:
        if not got:
            if not follow or remind or not re.search(r"\b(?:one|another|also|then|and) for\b", t, re.I):
                return None
            got = (last, None, t, True)
        at, rep, what, _clock = got
        if follow and not _clock and last.date() == at.date():
            at = last  # "and gym again tomorrow": the same time as the one before
        what = REMIND.sub(" ", LEAD.sub("", what), 1)
        what = re.sub(r"^(?:\W*(?:and|then|also|uh|um|one|another|more|is|that|for|to|about|of|on|at)\b)+\W*", "", re.sub(r"\s+", " ", what).strip(), flags=re.I)
        what = re.sub(r"(?:\W+(?:to|for|about|at|on|and|please))+\W*$", "", what, flags=re.I).strip(" ,.;-")
        if re.search(r"\bwake me", t, re.I):
            what = what or "wake up"
        if re.search(r"\balarm\b", t, re.I):
            what = what or "your alarm"
        if len(what) < 2:
            return None
        return {"kind": "remind", "what": what[:200], "at": at, "repeat": rep}
    if not got or not got[3] and not got[1]:
        return None
    at, rep, what, _ = got
    what = LEAD.sub("", what).strip(" ,.;")
    first = when(LEAD.sub("", t).split(",")[0][:40], now) and not re.match(VERB, LEAD.sub("", t), re.I)  # the time was said first: "at 6 play ...", "every morning ..."
    if not re.match((VERB if first or rep else LATE_VERB) + r"\b", what, re.I) or len(what.split()) < 2:
        return None
    if not first and not rep and not LEAD.sub("", t).lower().startswith(what.lower()):  # "play the 7 pm news": the time is part of the thing
        return None
    if not first and not rep and re.search(r"\b(?:meeting|event|flight|ticket|match|class|call)\b", what, re.I):  # "tell me about the meeting at 5": the time belongs to the thing
        return None
    return {"kind": "do", "what": what[:300], "at": at, "repeat": rep}


def clock(at):
    return at.strftime("%I:%M %p").lstrip("0").replace(":00", "").lower()


def spoken(at, now, rep=None):
    if rep and "mins" in rep:
        n = rep["mins"]
        return f"every {n // 60} hours" if n % 60 == 0 and n > 60 else "every hour" if n == 60 else f"every {n} minutes"
    if rep:
        d = rep["days"]
        name = "every day" if len(d) == 7 else "every weekday" if d == [0, 1, 2, 3, 4] else "every weekend" if d == [5, 6] else "every " + " and ".join(DAYS[i].title() for i in d)
        return f"{name} at {clock(at)}"
    gap = (at.date() - now.date()).days
    if (at - now).total_seconds() < 3600 * 1.02 and gap == 0:
        n = max(1, round((at - now).total_seconds() / 60))
        return f"in {n} minute{'s' if n != 1 else ''}"
    return f"{'today' if gap == 0 else 'tomorrow' if gap == 1 else at.strftime('%A') if gap < 7 else at.strftime('%d %B').lstrip('0')} at {clock(at)}"


class Schedule:
    def __init__(self, file=None, now=dt.datetime.now):
        self.file, self.now, self.lock = file or FILE, now, threading.RLock()
        self.fired, self.fired_at, self.last, self.last_at = None, None, None, None
        try:
            self.items = [{**i, "at": dt.datetime.fromisoformat(i["at"])} for i in json.loads(self.file.read_text("utf-8"))]
        except (OSError, ValueError, KeyError, TypeError):
            self.items = []

    def _save(self):
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps([{**i, "at": i["at"].isoformat(timespec="seconds")} for i in self.items], ensure_ascii=False, indent=1), "utf-8")
            tmp.replace(self.file)
            return True
        except OSError:
            log.exception("couldn't save the schedule")
            return False

    def add(self, kind, what, at, repeat=None):
        """What to say. Read back from what is really saved."""
        with self.lock:
            if len(self.items) >= 60:
                return "That's sixty already, Pookie. Cancel some first."
            self.items = [i for i in self.items if not (i["what"].lower() == what.lower() and i["at"] == at and i["repeat"] == repeat)] + [{"kind": kind, "what": what, "at": at, "repeat": repeat}]
            self.items.sort(key=lambda i: i["at"])
            if not self._save():
                return "I couldn't save that. Try again?"
            self.last, self.last_at = at, self.now()
        log.info("scheduled: %s%s", kind, ", repeating" if repeat else "")
        w = spoken(at, self.now(), repeat)
        return f"Okay, I'll remind you {w}: {what}." if kind == "remind" else f"Okay, {w} I'll do this: {what}."

    def _find(self, words):
        want = {w for w in re.findall(r"[a-z0-9]+", (words or "").lower()) if w not in SMALL}
        best = max(self.items, key=lambda i: len(want & set(re.findall(r"[a-z0-9]+", i["what"].lower()))), default=None)
        return best if want and best and want & set(re.findall(r"[a-z0-9]+", best["what"].lower())) else None

    def said(self, text):
        """If this is about reminders or routines: deal with it and return what to say. Otherwise None."""
        now = self.now()
        with self.lock:
            if (m := SNOOZE.match(text)) and self.fired and (now - self.fired_at).total_seconds() < 900:
                mins = _num(m[1]) * (60 if m[2].lower().startswith("h") else 1) if m[1] else 10
                return self.add("remind", self.fired, now + dt.timedelta(minutes=mins))
            if m := CANCEL.match(text):
                words = m["w"] or m["w2"] or m["w3"] or ""
                if re.search(r"\ball\b", text, re.I) and not words:
                    n, self.items = len(self.items), []
                    self._save()
                    return f"Cleared all {n}." if n else "There was nothing set."
                item = self._find(words) if words and words.lower() not in ("last", "that") else min(self.items, key=lambda i: i["at"]) if len(self.items) == 1 else next((i for i in self.items if i["at"] == self.last), None)
                if not item:
                    return "I can't find that one. " + self.tell() if self.items else "Nothing is set right now."
                self.items.remove(item)
                self._save()
                return f"Cancelled: {item['what']}."
            if (m := MOVE.match(text)) and (item := self._find(m["w"] or m["w2"]) or (self.items[0] if len(self.items) == 1 else None)) and (got := when(m["t"] if re.search(r"\b(at|in|on|tomorrow|today|every)\b", m["t"], re.I) else "at " + m["t"], now)):
                at, rep = got[0], got[1]
                if item["repeat"] and not rep and "days" in item["repeat"]:
                    rep = {**item["repeat"], "h": at.hour, "m": at.minute}
                    at = after(rep, now)
                elif not rep and not DAY.search(m["t"]) and not DATE.search(m["t"]) and not IN.search(m["t"]):  # only a new time: the same day
                    same = dt.datetime.combine(item["at"].date(), at.time())
                    at = same if same > now else at
                item.update(at=at, repeat=rep)
                self.items.sort(key=lambda i: i["at"])
                self._save()
                return f"Moved: {item['what']}, {spoken(at, now, rep)}."
            if LIST.match(text) and not REMIND.search(text):
                return self.tell()
            recent = self.last if self.last_at and (now - self.last_at).total_seconds() < 90 else None
        got = parse(text, now, recent)
        return self.add(got["kind"], got["what"], got["at"], got["repeat"]) if got else None

    def tell(self, most=5):
        with self.lock:
            now, some = self.now(), self.items[:most]
            if not some:
                return "Nothing is set. Say: remind me tomorrow at nine to, and then what."
            more = len(self.items) - len(some)
            return " ".join(f"{spoken(i['at'], now, i['repeat']).capitalize()}: {i['what']}." for i in some) + (f" And {more} more." if more else "")

    def today(self):
        with self.lock:
            now = self.now()
            return [i for i in self.items if i["at"].date() == now.date() and i["kind"] == "remind"]

    def next(self):
        with self.lock:
            return f"{spoken(self.items[0]['at'], self.now(), self.items[0]['repeat'])}: {self.items[0]['what']}"[:120] if self.items else ""

    def due(self):
        """[(item, seconds late)] whose time has come. Each is handed out once; a routine moves to its next time first, so a crash can't repeat it."""
        with self.lock:
            now = self.now()
            ready = [i for i in self.items if i["at"] <= now]
            if not ready:
                return []
            out = [(dict(i), (now - i["at"]).total_seconds()) for i in ready]
            for i in ready:
                if i["repeat"]:
                    i["at"] = after(i["repeat"], now)
                else:
                    self.items.remove(i)
            self.items.sort(key=lambda i: i["at"])
            self._save()
            return out
