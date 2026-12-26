"""Apps Friday stays out of because Pookie said so: "never look at my WhatsApp", "you can look at WhatsApp again", "what don't you look at".
She doesn't read, picture, click or type in them. This list only adds to what is always off limits (hands.BLOCK_APPS, hands.PRIVATE); it can't open those up."""
import re

from common import SETTINGS

DEFAULT = ["Proton Mail", "Phone Link"]  # private mail, and texts from the phone (sign-in codes too)
EXES = {"phone link": "phoneexperiencehost", "microsoft teams": "ms-teams", "file explorer": "explorer"}  # programs that are not called what the app is called
_PRE = r"^\W*(?:(?:hey|ok|okay|friday|please|and|also|from now on|i want you to)\W+)*"
_APP = r"(?:at |in |into |on )?(?:my |the )?(?P<a>[\w][\w .&'+-]{1,30}?)(?: (?:app|window|chats?|messages))?"
_END = r"(?: (?:again|ever|any ?more|ever again|please|from now on))*\W*$"
HIDE = [re.compile(_PRE + p + _END, re.I) for p in (
    r"(?:never|don'?t|do not|stop)(?: ever)? (?:look(?:ing)?|read(?:ing)?|see(?:ing)?|peek(?:ing)?|go(?:ing)?) " + _APP, r"stay (?:out of|away from) " + _APP, r"keep out of " + _APP)]
SHOW = re.compile(_PRE + r"(?:you (?:can|may)|it'?s (?:ok|okay|fine) (?:for you )?to) (?:look|read|see|use|go)(?: at)? " + _APP + _END, re.I)
LIST = re.compile(_PRE + r"(?:(?:what|which)(?: apps?)? (?:don'?t you|do you not|can'?t you|are you not allowed to) (?:look at|see|read)|(?:what|which)(?: apps?)? (?:do|are) you (?:stay(?:ing)? out of|hid(?:e|ing))|(?:what|which) apps are (?:private|hidden))\W*$", re.I)


def hidden():
    return list(SETTINGS.get("private_apps", DEFAULT))


def _plain(text):
    return " ".join(re.findall(r"[^\W_]+", str(text).lower()))


def match(title, exe=""):
    """The hidden app this window belongs to, or "". By its program, or by a whole part of its title ("Inbox - Proton Mail - Brave"), so a page that only mentions the name is fine."""
    parts = [_plain(re.sub(r"^\W*\(\d+\+?\)", "", p)) for p in re.split(r"\s[-|:\u2013\u2014\u2022]\s", str(title))]
    prog = re.sub(r"[\W_]+", "", str(exe).lower().rsplit(".exe", 1)[0].split(".root")[0])
    for app in hidden():
        want = _plain(app)
        if want and (prog in (want.replace(" ", ""), re.sub(r"\W", "", EXES.get(want, "-"))) and prog or any(p == want or p == want + " web" for p in parts)):
            return app
    return ""


def said(text, find):
    """(what to say, the new list or None) when this is about what she may look at, else None. find(name): the real app or site name, or None ("don't look at me" is not an app)."""
    t = " ".join(str(text).split())
    now = hidden()
    if LIST.match(t):
        return ("I stay out of " + ", ".join(now) + ", and always out of passwords, banks, terminals and Claude." if now else "Only passwords, banks, terminals and Claude."), None
    if m := SHOW.match(t):
        want = _plain(m["a"])
        fits = [a for a in now if _plain(a) == want] or [a for a in now if want in _plain(a).split()]
        app = fits[0] if len(fits) == 1 else None
        return (f"Okay, I can look at {app} again.", [a for a in now if a != app]) if app else None
    for form in HIDE:
        if m := form.match(t):
            app = find(m["a"].strip())
            if not app:  # clearly an app, but not one that is known: never let it sound as if it worked
                known = re.search(r"\b(?:my (?!screen|face|eyes|laptop|computer|phone\b)\w|\w+ (?:app|window)\W*$)", t, re.I)
                return (f"I don't know an app called {m['a'].strip()}, so nothing is hidden. Say its name the way the Start menu shows it.", None) if known else None
            if app in now:
                return f"I already stay out of {app}.", None
            more = " That also means no messages or calls there for you." if app == "WhatsApp" else " That also means I can't play music there." if app == "Spotify" else ""
            return f"Okay, I'll stay out of {app}.{more} Say: you can look at {app} again, to undo it.", now + [app]
    return None
