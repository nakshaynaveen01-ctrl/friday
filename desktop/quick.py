"""Simple one-step commands that need no thinking: done at once, without asking a model."""
import re
import time

import files
import hands
import music

SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "instagram": "instagram.com", "linkedin": "linkedin.com",
         "github": "github.com", "reddit": "reddit.com", "twitter": "x.com", "x": "x.com", "amazon": "amazon.in", "flipkart": "flipkart.com",
         "alibaba": "alibaba.com", "canva": "canva.com", "google maps": "google.com/maps", "maps": "google.com/maps", "google calendar": "calendar.google.com",
         "calendar": "calendar.google.com", "google drive": "drive.google.com", "netflix": "netflix.com", "wikipedia": "wikipedia.org"}
KEYS = [(r"(pause|play|resume|unpause|continue|stop)( (it|this|that|the (music|song|video)))?", "toggle", 1, ""),
        (r"(next|skip)( (it|this|song|track|this song|the song))?", "nexttrack", 1, ""),
        (r"(previous|last|go back a) (song|track)", "prevtrack", 1, ""),
        (r"(turn )?(the )?(volume|sound)( it)? up|turn it up|louder|increase (the )?volume", "volumeup", 6, "Louder."),
        (r"(turn )?(the )?(volume|sound)( it)? down|turn it down|quieter|softer|(decrease|lower|reduce) (the )?volume", "volumedown", 6, "Quieter."),
        (r"(un)?mute( (it|this|the (sound|volume|video)))?", "volumemute", 1, "Done.")]
POLITE = re.compile(r"\b(please|pls|bro|friday|for me|right now|can you|could you|will you|just|quickly)\b", re.I)


NTH = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}
VERB = r"(?:click|press|tap|hit|type|open|launch|go to|scroll|play|pause|select|choose)"
BACK = {"go back": "Back", "go forward": "Forward", "refresh": "Reload", "reload": "Reload", "refresh the page": "Reload", "reload the page": "Reload",
        "open a new tab": "New Tab", "new tab": "New Tab"}


def steps(text):
    """The whole request as ready-made steps [(what to say, what to do, does it open something)], or None if it needs thinking."""
    out = []
    for part in re.split(rf",?\s+(?:and then|then|and)\s+(?={VERB}\b)", text.strip(), flags=re.I):
        step = _touch(part) or plan(part)
        if not step:
            return None
        out.append((*step, bool(re.match(r"\W*(please |can you |just )*(open|launch|start|go to)\b", part, re.I))))
    return out


def _touch(text):
    """Clicking and typing on what is already on the screen."""
    t = re.sub(r"\s+", " ", POLITE.sub(" ", text.lower())).strip(" ,.!?")
    raw = re.sub(r"^\W*((please|pls|bro|friday|just|can you|could you|will you)\W+)*", "", text, flags=re.I).strip()  # typed words stay exactly as said
    if t in BACK:
        return "", lambda yes=False: hands.click_named(BACK[t], yes=yes)
    m = re.fullmatch(r"(?:press|hit)(?: the)? (enter|escape|esc|tab|space|page down|page up|down|up)(?: key| button)?", t)
    if m:
        return "", lambda yes=False: hands.press_keys(m[1].replace(" ", ""), yes=yes)
    m = re.fullmatch(r"type (.+?)(?: (?:in|into|inside) (?:the |that )?(.+?)(?: (?:box|field|bar))?)?(?: and (?:press|hit) enter)?[.!?]?", raw, re.I)
    if m:
        enter = bool(re.search(r" and (press|hit) enter\W*$", raw, re.I))

        def write(yes=False):
            if not yes:
                hands.type_named(m[1].strip("\"'“”"), m[2] or "")
            if enter:
                hands.press_keys("enter", yes=yes)
            return "Typed it."
        return "", write
    m = re.fullmatch(r"(?:click|press|tap|hit|select|choose)(?: on)?(?: the| that| this)? (?:(first|second|third|fourth|1st|2nd|3rd|4th) )?(.+?)(?: (?:button|link|tab|option|icon))?", t)
    if m and len(m[2].split()) <= 8 and m[2] not in ("it", "this", "that", "here", "there", "one", "link", "button", "video", "result"):
        return "", lambda yes=False: hands.click_named(m[2], NTH.get(m[1], 0), yes=yes)
    return None


def plan(text):
    """(what to say, what to do) for a simple command, or None if it needs thinking."""
    t = re.sub(r"^((and|so|then|ok|okay|now|uh|um)\b[ ,]*)+", "", re.sub(r"\s+", " ", POLITE.sub(" ", text.lower())).strip(" ,.!?"))
    if re.fullmatch(r"(what('s| is) the time|what time is it|time|tell me the time)( now)?", t):
        return time.strftime("It's %I:%M %p.").replace(" 0", " "), None
    if re.fullmatch(r"(what('s| is) (the |today's )?date|what day is it|what('s| is) today)( today)?", t):
        return time.strftime("It's %A, %d %B.").replace(" 0", " "), None
    for pattern, key, times, say in KEYS:
        if re.fullmatch(pattern, t):
            if key == "toggle":
                return "", music.pause if re.match(r"pause|stop", t) else music.resume
            if key.endswith("track"):
                return "", lambda: music.skip(key)
            return say, lambda: hands.press_keys(key, times)
    if re.fullmatch(r"(play|resume|start)( (the|my|some))? (music|song|video)", t) and not re.search(r"\b(some|my)\b", t):
        return "", music.resume
    m = re.fullmatch(r"(?:i want (?:you )?to |go |open (?:spotify|youtube) and )?(?:play|put on)(?: me| us)? (.+)", t)
    if m and not re.search(r"^(it|this|that|these|those|here|there|with|the (one|ones|first|second|third|next|last|other|same))\b|\b(game|chess|cards|movie|film|episode|netflix|prime|tab|screen|role|hard|around|along|reminder|voice)\b", m[1]) \
            and not re.search(r" (and|then|after|but) (?=(open|send|then|tell|search|write|turn|set|pause|close|click|message|remind)\b)", m[1]):
        return "", lambda: music.play(m[1], said=text)
    m = re.fullmatch(r"scroll (up|down)( (a bit|more|a little|a lot))?", t)
    if m:
        return "", lambda: hands.scroll(m[1], 12 if m[3] == "a lot" else 6)
    if re.search(r" (and|then|after|but) ", f" {t} "):
        return None
    m = re.fullmatch(r"(?:search|find|show me)(?: (?:on )?(youtube|maps))?(?: for)? (.+?)(?: (?:on|in) (youtube|maps))?", t)
    if m and (m[1] or m[3]) and 2 < len(m[2]) < 80:  # other searches are done in the background, and answered out loud
        site = m[1] or m[3]
        return f"Searching for {m[2]}.", lambda: hands.search_web(m[2], site)
    if re.fullmatch(r"(i want to |i need to |let me |let's )?(record|film) (my ?self|my face|a video of (me|my ?self|my face))( for (a|my|the) video)?", t):
        return "Opening the camera. Switch it to video and press record.", lambda: hands.open_app("Camera")
    m = re.fullmatch(r"(?:open|launch|start|go to)(?: up)?(?: the| my)? (.+?)(?: (?:app|website|site))?", t)
    if m:
        folder = next((k for k in files.ROOTS if re.fullmatch(rf"{k.lower().rstrip('s')}s?( folder)?", m[1])), None)
        if folder:
            return f"Opening {folder}.", lambda: files.show(folder)
        if m[1] in SITES:
            return f"Opening {m[1].title().replace('Youtube', 'YouTube')}.", lambda: hands.open_url(SITES[m[1]])
        app = hands.find_app(m[1], exact=True)
        if app:
            return f"Opening {app}.", lambda: hands.open_app(app)
    return None
