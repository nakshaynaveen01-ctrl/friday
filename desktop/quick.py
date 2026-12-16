"""Simple one-step commands that need no thinking: done at once, without asking a model."""
import re
import time

import hands

SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "instagram": "instagram.com", "linkedin": "linkedin.com",
         "github": "github.com", "reddit": "reddit.com", "twitter": "x.com", "x": "x.com", "amazon": "amazon.in", "flipkart": "flipkart.com",
         "alibaba": "alibaba.com", "canva": "canva.com", "google maps": "google.com/maps", "maps": "google.com/maps", "google calendar": "calendar.google.com",
         "calendar": "calendar.google.com", "google drive": "drive.google.com", "netflix": "netflix.com", "wikipedia": "wikipedia.org"}
KEYS = [(r"(pause|play|resume|unpause|continue|stop)( (it|this|that|the (music|song|video)))?", "playpause", 1, "Okay."),
        (r"(next|skip)( (it|this|song|track|this song|the song))?", "nexttrack", 1, "Next one."),
        (r"(previous|last|go back a) (song|track)", "prevtrack", 1, "Going back one."),
        (r"(turn )?(the )?(volume|sound)( it)? up|turn it up|louder|increase (the )?volume", "volumeup", 6, "Louder."),
        (r"(turn )?(the )?(volume|sound)( it)? down|turn it down|quieter|softer|(decrease|lower|reduce) (the )?volume", "volumedown", 6, "Quieter."),
        (r"(un)?mute( (it|this|the (sound|volume|video)))?", "volumemute", 1, "Done.")]
POLITE = re.compile(r"\b(please|pls|bro|friday|for me|right now|can you|could you|will you|just|quickly)\b", re.I)


def plan(text):
    """(what to say, what to do) for a simple command, or None if it needs thinking."""
    t = re.sub(r"\s+", " ", POLITE.sub(" ", text.lower())).strip(" ,.!?")
    if re.fullmatch(r"(what('s| is) the time|what time is it|time|tell me the time)( now)?", t):
        return time.strftime("It's %I:%M %p.").replace(" 0", " "), None
    if re.fullmatch(r"(what('s| is) (the |today's )?date|what day is it|what('s| is) today)( today)?", t):
        return time.strftime("It's %A, %d %B.").replace(" 0", " "), None
    for pattern, key, times, say in KEYS:
        if re.fullmatch(pattern, t):
            return say, lambda: hands.press_keys(key, times)
    m = re.fullmatch(r"scroll (up|down)( (a bit|more|a little|a lot))?", t)
    if m:
        return "", lambda: hands.scroll(m[1], 12 if m[3] == "a lot" else 6)
    if re.search(r" (and|then|after|but) ", f" {t} "):
        return None
    m = re.fullmatch(r"(?:search|find|show me)(?: (?:on )?(youtube|maps))?(?: for)? (.+?)(?: (?:on|in) (youtube|maps))?", t)
    if m and (m[1] or m[3]) and 2 < len(m[2]) < 80:  # other searches are done in the background, and answered out loud
        site = m[1] or m[3]
        return f"Searching for {m[2]}.", lambda: hands.search_web(m[2], site)
    m = re.fullmatch(r"(?:open|launch|start|go to)(?: up)?(?: the| my)? (.+?)(?: (?:app|website|site))?", t)
    if m:
        if m[1] in SITES:
            return f"Opening {m[1].title().replace('Youtube', 'YouTube')}.", lambda: hands.open_url(SITES[m[1]])
        app = hands.find_app(m[1], exact=True)
        if app:
            return f"Opening {app}.", lambda: hands.open_app(app)
    return None
