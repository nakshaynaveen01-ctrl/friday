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
