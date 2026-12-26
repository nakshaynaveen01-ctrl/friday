"""Spoken requests to send a WhatsApp message, understood without a model: "send Reyaansh a message saying I'm late", "message Priya that dinner is at eight".
Only clear forms count (a name, then a word like saying/that, then the message), so ordinary talk is never taken for a message."""
import re

NAME = r"(?P<n>[A-Za-z][A-Za-z.'-]*(?: [A-Za-z][A-Za-z.'-]*){0,2})"
VIA = r"(?: (?:on|in|via|over|through) whatsapp)?"
LEAD = r"^\W*(?:(?:friday|please|okay|ok|hey|can you|could you|i want you to|i need you to)\W+)*"
SAY = r"(?:,|:|\bsaying\b|\bthat says\b|\band say\b|\band tell (?:him|her|them)\b|\bsay\b|\bthat\b|\bto say\b)\s*"
FORMS = [
    # send / write / drop (a) (whatsapp) (message|text) to NAME (on whatsapp) saying ...
    re.compile(LEAD + r"(?:send|write|drop|shoot)(?: (?:a|an|the))?(?: whatsapp)?(?: (?:message|text|msg|note))?" + VIA + r" to " + NAME + VIA + r"\s*" + SAY + r"(?P<m>.+)$", re.I),
    # send NAME a (whatsapp) message saying ...
    re.compile(LEAD + r"(?:send|write|drop|shoot)(?: whatsapp)? " + NAME + r" (?:a|an) (?:whatsapp )?(?:message|text|msg|note)" + VIA + r"\s*" + SAY + r"(?P<m>.+)$", re.I),
    # message / text / whatsapp NAME saying ...
    re.compile(LEAD + r"(?:message|text|msg|whatsapp)" + r" " + NAME + VIA + r"\s*" + r"(?:,|:|\bsaying\b|\bthat says\b|\band say\b|\bthat\b)\s*(?P<m>.+)$", re.I),
    # tell NAME (on whatsapp) that ...
    re.compile(LEAD + r"tell " + NAME + VIA + r"\s*(?:,|:|\bthat\b)\s*(?P<m>.+)$", re.I),
]
NOT_NAMES = {"me", "us", "you", "him", "her", "them", "it", "this", "that", "my", "the", "a", "an", "everyone", "everybody", "whatsapp"}


def parse(text):
    """(name, message) or None."""
    t = " ".join(str(text).split())
    for form in FORMS:
        m = form.match(t)
        if not m:
            continue
        name, msg = re.sub(r"\s+(?:on|in|via|over|through)\s+whatsapp$", "", m.group("n").strip(" .'-"), flags=re.I), m.group("m").strip(" ,.-")
        first = name.lower().split()[0]
        if first in NOT_NAMES or any(w.lower() in ("whatsapp", "message", "text") for w in name.split()) or len(msg) < 2 or len(name) < 2:
            continue
        # a name followed by words that are really the start of the message ("send Priya a message that ..." is handled above); keep names to what was before the connector
        return name, msg[0].upper() + msg[1:] if msg[0].islower() and not msg.startswith("i'") else msg
    return None


# ---- "send the selected text to my WhatsApp", "send what I copied to Reyaansh on WhatsApp" ----
_COPIED = re.compile(r"\bwhat i(?:'ve| have)?(?: just)? copied\b|\bcopied (?:text|part|bit|words)\b|\b(?:text|part|bit) i(?:'ve| have)?(?: just)? copied\b|\b(?:in|on|from) (?:my|the) clipboard\b", re.I)
_SELECTED = re.compile(r"\b(?:selected|highlighted) (?:text|part|bit|words|lines?|paragraphs?)\b|\bwhat i(?:'ve| have)? (?:selected|highlighted)\b|\b(?:text|part|bit) i(?:'ve| have)? (?:selected|highlighted)\b", re.I)
_MOVE = re.compile(r"\b(?:send|paste|forward|share|drop|put|message|text|whatsapp)\b", re.I)
_NOT = re.compile(r"\b(?:don'?t|do not|never|didn'?t|did (?:you|i)|why|how)\b", re.I)
_MINE = re.compile(r"\b(?:to|in|into|on|onto) (?:my\W+)+(?:own |personal )*(?:whatsapp|chat)\b|\bto (?:me|myself)\b(?: (?:on|in|via) (?:my )?whatsapp)?\W*$", re.I)
_TO = re.compile(r"\bto " + NAME + VIA + r"\W*$", re.I)


def picked(text, people=()):
    """(where the words are: "selected" or "copied", who gets them: a name, or "you" for Pookie's own chat), or None.
    Somebody else only counts when WhatsApp is said or the name is one of Pookie's contacts ("send the selected text to Claude" is not a message)."""
    t = " ".join(str(text).split())
    where = "copied" if _COPIED.search(t) else "selected" if _SELECTED.search(t) else None
    if not where or not _MOVE.search(t) or _NOT.search(t):
        return None
    if _MINE.search(t):
        return where, "you"
    if not (m := _TO.search(t)):
        return None
    name = re.sub(r"\s+(?:on|in|via|over|through)\s+whatsapp$", "", m["n"].strip(" .'-"), flags=re.I)
    if name.lower().split()[0] in NOT_NAMES or not (re.search(r"\bwhatsapp\b", t, re.I) or called(name, people)):
        return None
    return where, name


def tidy(text):
    """Text taken from a page or document, ready to send: plain line ends, no picture marks, no piles of empty lines."""
    t = re.sub(r"[\ufffc\u200b\x00]", "", str(text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n").replace("\xa0", " "))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", t)).strip()


def aloud(message):
    """How the message is read back: in full, or for a long one how long it is and how it starts and ends."""
    w = message.split()
    return message if len(w) <= 45 else f"{len(w)} words, starting with: {' '.join(w[:12])}, and ending with: {' '.join(w[-8:])}"


# ---- while the message is being read back: "change it to ...", "add ...", "no, the other Rahul", "send it to Priya instead" ----
_PRE = r"^\W*(?:(?:no|nope|nah|wait|actually|hold on|yes|yeah|ok|okay|but|and|sorry|friday|please|can you|just)\W+)*"
_IT = r"(?:it|that|this|the (?:message|text)|message|text)"
CHANGE = [re.compile(_PRE + p + r"[\s.]*$", re.I) for p in (
    rf"(?:change|edit|rewrite|update|make) {_IT} (?:to say|to|into|say)\W+(?P<m>.+?)", r"(?:it should |make it |instead )say\W+(?P<m>.+?)", r"say\W+(?P<m>.+?)[\s.,]+instead")]
ADD = [re.compile(_PRE + p + r"(?:\W+(?:to it|to the message|at the end|too|as well))?\W*$", re.I) for p in (
    r"(?:also )?add(?: that)?\W+(?P<m>.+?)", r"also (?:say|tell (?:him|her|them))(?: that)?\W+(?P<m>.+?)")]
OTHER = re.compile(_PRE + r"(?:not (?:him|her|that one|this one|that \w+|this \w+)\W+)?(?:(?:i (?:mean|meant)|to|send it to)\W+)?(?:the )?(?:other|another|different|wrong) (?P<n>one|person|guy|girl|contact|[a-z.'-]+)\W*$", re.I)
TO = re.compile(_PRE + r"(?:(?:send|text|message) (?:it|that|this) )?to " + NAME + r"(?: instead)?\W*$", re.I)
MEANT = re.compile(_PRE + r"i (?:mean|meant)(?: to)? " + NAME + r"\W*$", re.I)
_EMPTY = {"it", "that", "this", "something", "more", "one", "them"}


def edit(text, people=()):
    """What to do with the message being asked about: ("change", new text), ("add", more text), ("other", ""), ("to", name), or None."""
    t = " ".join(str(text).split())
    for forms, what in ((CHANGE, "change"), (ADD, "add")):
        for f in forms:
            if (m := f.match(t)) and m["m"].strip(" .,").lower() not in _EMPTY:
                s = m["m"].strip(" ,")
                return what, s[0].upper() + s[1:] if what == "change" else s
    if OTHER.match(t):
        return "other", ""
    if (m := TO.match(t)) and m["n"].lower().split()[0] not in NOT_NAMES:
        return "to", re.sub(r"\s+instead$", "", m["n"], flags=re.I).strip(" .'-")
    if (m := MEANT.match(t)) and called(m["n"], people):  # "I meant Priya", not "I meant tomorrow"
        return "to", m["n"].strip(" .'-")
    return None


def called(name, people):
    """Pookie's contacts this name can mean. The full name said: only that one."""
    want = re.findall(r"[^\W_]+", name.lower())
    rows = {" ".join(re.findall(r"[^\W_]+", p.lower())): p for p in people}
    if len(want) > 1 and " ".join(want) in rows:
        return [rows[" ".join(want)]]
    return [p for k, p in rows.items() if want and k.split()[:len(want)] == want]


_ORDER = {"first": 0, "1st": 0, "one": 0, "1": 0, "second": 1, "2nd": 1, "two": 1, "2": 1, "third": 2, "3rd": 2, "three": 2, "3": 2, "fourth": 3, "4th": 3, "four": 3, "4": 3}


def pick(text, options):
    """The option that was chosen, by its own words or its place ("the second one"), or None if that isn't clear."""
    said = re.findall(r"[^\W_]+", text.lower())
    if any(w in ("not", "no", "nope", "cancel", "neither", "none") for w in said):
        return None
    for o in options:
        if said == re.findall(r"[^\W_]+", o.lower()):
            return o
    if any(w in _ORDER and w != "one" for w in said):  # "the second one"
        said = [w for w in said if w != "one"]
    words = [set(re.findall(r"[^\W_]+", o.lower())) for o in options]
    own = [w - set().union(*(x for j, x in enumerate(words) if j != i)) for i, w in enumerate(words)]
    hits = [i for i, w in enumerate(own) if w & set(said)]
    if len(hits) == 1:
        return options[hits[0]]
    spots = {_ORDER[w] for w in said if w in _ORDER and not (w == "one" and len(said) > 1)}
    if not hits and len(spots) == 1 and (i := spots.pop()) < len(options):
        return options[i]
    return None
