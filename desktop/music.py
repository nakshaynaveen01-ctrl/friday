"""Playing music and videos for real: find the right song, press its own Play button, and only say it plays once Windows hears it.

Every sentence returned here is the truth about what happened, ready to be said out loud."""
import difflib
import os
import re
import threading
import time
import urllib.parse
import webbrowser

import httpx

import hands
import sound
from common import log

BROWSERS = ("brave.exe", "chrome.exe", "msedge.exe", "firefox.exe")
ANY = re.compile(r"^((me|us|a|an|some|any|the|my|good|nice|random|something|anything|other|another|song|songs|music|track|tracks|tune|tunes|spotify|playlist|playlists|from|on|in|of|for|please|one|it|background|app|"
                 r"chill|whatever|you|like|i)\b\W*)*$", re.I)
TAIL = re.compile(r"\W+((on|in|from|using|with|through)\W+(my |the |a )?(spotify|youtube|app|laptop|pc|computer|background|browser)(\W+(app|playlists?))?|for me|please|right now|now|bro|friday)\W*$", re.I)


class Said(str):
    """What really happened, to be spoken instead of a plain "Done"."""


def _words(text):
    return re.sub(r"[^\w]+", " ", str(text).lower()).split()


def _like(want, name):
    """How well a name fits what was asked, 0 to 1. Speech recognition misspells names, so close words count."""
    w, n = _words(want), _words(name)
    if not w or not n:
        return 0.0
    each = [max(difflib.SequenceMatcher(None, a, b).ratio() for b in n) for a in w]
    return sum(x if x > 0.7 else 0 for x in each) / len(w)


def clean(what):
    what = " ".join(str(what or "").split()).strip(" .,!?\"'")
    while True:
        less = TAIL.sub("", what).strip(" .,!?\"'")
        if less == what:
            break
        what = less
    what = re.sub(r"^(me|us)\s+", "", what, flags=re.I)
    what = re.sub(r"^((the|a|an|some|my)\s+)?(song|songs|track|music|video|playlist)\s+(called|named|by|from|of)\s+", "", what, flags=re.I)
    m = re.search(r"\b(?:on|from|in|of) (?:my |the )?(.+) playlists?$", what, re.I)  # "a Hindi song on my Telugu and Hindi playlist"
    what = m[1] if m else what
    return "" if ANY.match(what) or not what else what


def audible(exe, secs=0.5):
    """Is this program making sound? None when Windows can't say."""
    got = sound.heard(secs)
    return None if got is None else any(k in got for k in ((exe,) if isinstance(exe, str) else exe))


def _wait(check, secs):
    end = time.time() + secs
    while True:
        got = check()
        if got or time.time() > end:
            return got
        time.sleep(0.15)


# ---- Spotify ----
def _spotify():
    return next((w[0] for w in hands.windows() if w[2] == "spotify.exe"), 0)


def _scan(h):
    with hands._com():
        try:
            return hands._scan(h)
        except Exception:
            return []


def _now(h):
    """What the player says is on, from the window's title: 'Artist - Song' while playing, the app's name while paused."""
    t = hands._title(h)
    return "" if re.match(r"(spotify( free| premium)?|)$", t, re.I) else t


def _nice(now):
    artist, _, name = now.partition(" - ")
    return f"{name} by {artist}" if name else now


def _bar(found, word):
    """The player bar's own button: it sits right after Previous."""
    for i, e in enumerate(found):
        if e["name"] == "Previous":
            return next((x for x in found[i + 1:i + 3] if x["name"] == word), None)


def _press(h, find, works, secs=5):
    """Press a button and check it worked. Three ways, from the quietest to a real mouse click."""
    for way in ("page", "quiet", "mouse"):  # on Spotify the quiet press never started a song in two real runs, so the posted click goes first and saves 3 s
        e = find(_scan(h))
        if not e:  # it turned into Pause: it may just need a moment to load
            return bool(_wait(works, 4))
        try:
            if way == "quiet":
                hands._quiet(e)
            elif way == "page":
                hands._post(h, e["x"], e["y"])
            elif hands._focus(h):
                time.sleep(0.3)
                e = find(_scan(h)) or e
                hands._hands_off()
                hands._press_mouse(e["x"], e["y"], h)
        except hands.Busy:
            raise
        except ValueError:
            pass
        if _wait(works, min(secs, 4) if way != "quiet" else 3.0):
            log.info("play: worked (%s)", way)
            return True
        log.info("play: no sound after the %s press", way)
    return False


JUNK = re.compile(r"\b(karaoke|cover|tribute|instrumental|8d|slowed|sped up|reverb|lullaby|piano version|made famous)\b", re.I)


def _artists(found, i):
    """The artists listed with the song whose Play button is found[i]: the links right after it (the first is the title itself)."""
    out, j = [], i + 1
    while j < len(found) and j < i + 8 and found[j]["kind"] == "link":
        out.append(found[j]["name"])
        j += 1
    return out[1:]


def _base(title):
    """A song's own name: without ' - Remastered 2009', ' - 2022 Mix', '(feat. ...)' and the like."""
    return re.sub(r"\s+[-\u2013(].*$", "", title).strip() or title


def _best(found, want, playlist):
    """The Play button that belongs to what was asked, and its score. The artist counts: "Eleanor Rigby by the Beatles" is not Cody Fry's Eleanor Rigby."""
    songs = [(i, e) for i, e in enumerate(found) if e["kind"] == "button" and re.match(r"Play .+", e["name"])]
    if playlist:
        songs = [(i, e) for i, e in songs if " by " not in e["name"]] or songs
    else:
        songs = [(i, e) for i, e in songs if " by " in e["name"]] or songs
    want = re.sub(r"\b(song|songs|playlist|album|the|by)\b", " ", want, flags=re.I)

    def fit(name):
        """Spotify's buttons are often just the title ("Play Believer") with the artist elsewhere, so a title wholly inside what was said ("Believer Imagine Dragons") counts as a good match."""
        like = _like(want, name)
        n, w = _words(name), _words(want)
        whole = bool(n) and all(any(difflib.SequenceMatcher(None, a, b).ratio() > 0.85 for b in w) for a in n)
        return max(like, 0.5 + 0.5 * like) if whole else like

    def artist_part(i):
        names = _artists(found, i)
        words = [w for n in names for w in _words(n) if w not in ("the", "and", "feat", "ft")]
        if not words:
            return None
        w = _words(want)
        return sum(any(difflib.SequenceMatcher(None, a, b).ratio() > 0.85 for b in w) for a in words) / len(words)

    scored = []
    for k, (i, e) in enumerate(songs):
        name = e["name"][5:]
        title = fit(_base(name)) if not playlist else fit(name)
        art = None if playlist else artist_part(i)
        score = title if art is None else 0.6 * title + 0.4 * art  # when the artist is listed it decides between songs with the same name
        if not playlist and JUNK.search(name + " " + " ".join(_artists(found, i))) and not JUNK.search(want):
            score -= 0.3  # a karaoke or tribute version is not what was asked
        scored.append((score, -k, e))
    top = max(scored, key=lambda x: (round(x[0], 1), x[1]), default=None)  # equally good: Spotify's own first choice
    return (top[2], top[0]) if top else (None, 0)


def _keep_back(front, done, secs=25):
    """Spotify pulls itself to the front when it is sent a search or starts a song. While Friday works on it, give the screen straight back to what Pookie was in
    (about a fifth of a second of flicker, not a window on top for ten seconds). Stops if Pookie goes somewhere else, or when the work is done."""
    spotify = _spotify()
    end = time.time() + secs
    while not done.is_set() and time.time() < end:
        spotify = spotify or _spotify()
        now = hands.u32.GetForegroundWindow()
        if now == spotify and spotify and hands.u32.IsWindow(front):
            hands._focus(front)
            log.info("music: Spotify took the screen, gave it back")
        elif now not in (front, spotify, 0) and time.time() > end - secs + 2:
            return  # Pookie moved to another window: leave them there
        time.sleep(0.15)


def _spotify_play(want, playlist):
    front, h = hands.u32.GetForegroundWindow(), _spotify()
    done = threading.Event()
    if front and front != h:
        threading.Thread(target=_keep_back, args=(front, done), daemon=True).start()
    if not h:
        if not hands.find_app("Spotify", exact=True):
            return None
        hands.open_app("Spotify")
        h = _wait(_spotify, 10)
        if not h:
            return Said("Spotify didn't open, so nothing is playing.")
        _wait(lambda: len(_scan(h)) > 30, 10)
    small = hands.u32.IsIconic(h)
    if small:
        hands.u32.ShowWindow(h, 4)  # its buttons only answer while it isn't minimised
        time.sleep(0.4)
    try:
        return _spotify_do(h, want, playlist)
    finally:
        done.set()
        if small:
            hands.u32.ShowWindow(h, 7)
        if front and front != h and hands.u32.GetForegroundWindow() == h:
            hands._focus(front)


def _spotify_do(h, want, playlist):
    on = lambda: bool(_now(h)) and audible("spotify.exe", 0.4) is not False  # noqa: E731
    if not want:
        if on():
            return Said(f"{_nice(_now(h))} is already playing.")
        find = lambda f: None if _bar(f, "Pause") else _bar(f, "Play") or next((e for e in f if e["kind"] == "button" and re.match(r"Play\b", e["name"])), None)  # noqa: E731
        if _press(h, find, on):
            return Said(f"Playing {_nice(_now(h))}.")
        return _no_sound(h)

    playing_title = _now(h).split(" - ", 1)[-1]
    if on() and not playlist and _like(want, _now(h)) >= 0.85 and _like(playing_title, want) >= 0.85:  # both ways: "Stick Season" is not "Stick Season (Her Version)" by someone else
        return Said(f"{_nice(_now(h))} is already playing.")
    was, name = _now(h), ""

    # their own playlists and albums first: they are in the list on the left
    mine = [(_like(re.sub(r"\b(playlist|my|the|songs?)\b", " ", want, flags=re.I), e["name"].split(" Playlist •")[0]), e) for e in _scan(h) if e["kind"] == "button" and " Playlist •" in e["name"]]
    top = max(mine, key=lambda m: m[0], default=(0, None))
    if top[1] and top[0] >= (0.6 if playlist else 0.95) and (playlist or len(_words(want)) > 1):
        name = top[1]["name"].split(" Playlist •")[0].removesuffix(" Pinned").strip()
        hands._quiet(top[1])
        button = lambda f: next((e for e in f if e["name"] == f"Play {name}" and e["kind"] == "button"), None)  # noqa: E731
        paused = lambda f: next((e for e in f if e["name"] == f"Pause {name}"), None)  # noqa: E731
        _wait(lambda: button(_scan(h)) or paused(_scan(h)), 5)
        if paused(_scan(h)) and on():
            return Said(f"Your {name} playlist is already playing.")
        if button(_scan(h)):
            if _press(h, button, lambda: on() and (paused(_scan(h)) or _now(h) != was)):
                return Said(f"Playing your {name} playlist. First up, {_nice(_now(h))}.")
            return _no_sound(h)

    first = _scan(h)
    plays = lambda f: [e["name"] for e in f if re.match(r"(Play|Pause) .+", e["name"])]  # noqa: E731
    before = plays(first)
    was_box = next((e["value"] for e in first if e["name"] == "What do you want to play?"), "")
    same_search = _words(was_box) == _words(want)  # the page already shows this very search
    os.startfile("spotify:search:" + urllib.parse.quote(want))
    seen, began_wait = [], time.time()

    def results():
        f = _scan(h)
        box = next((e["value"] for e in f if e["name"] == "What do you want to play?"), "")
        now = plays(f)
        # the search box changes at once but the rows arrive a moment later: wait until the rows are new (and have stopped changing), or were already the right ones
        fresh = now != before or same_search
        steady = bool(seen) and seen[-1] == now
        seen.append(now)
        box_ok = _words(urllib.parse.unquote_plus(box)) == _words(want) or time.time() - began_wait > 4  # (after 4 s the rows alone are enough: the box can show the words differently)
        return f if len(now) >= 2 and box_ok and fresh and steady else None
    if _wait(results, 9):
        time.sleep(0.2)
    found = _scan(h)
    card = None if playlist else _card(found)
    end_card = time.time() + 2.5
    while not card and not playlist and time.time() < end_card:  # the rows are drawn first and the Top result card a moment later
        time.sleep(0.25)
        found = _scan(h)
        card = _card(found)
    if card:  # Spotify's own "Top result" card: that is the one to play
        return _play_card(h, card, on, was)
    button, score = _best(found, want, playlist)
    guess = False
    if not button or score < 0.4:
        # not sure which one is meant: Spotify's own search is fuzzy and its first result is usually the song, so play that and say so
        button, guess = _top(found), True
        if not button or not (now_rows := plays(found)) or (now_rows == before and not same_search):
            return Said(f"I couldn't find {want} on Spotify, so nothing new is playing.")
    name = button["name"][5:]
    title = name.rsplit(" by ", 1)[0]
    right = (lambda: on() and _now(h) != was) if playlist else (lambda: on() and (_like(title, _now(h)) >= 0.6 or re.match(r"advertisement", _now(h), re.I)))
    if _press(h, lambda f: next((e for e in f if e["name"] == button["name"]), None), right):
        if guess:
            return Said(f"I wasn't sure which one you meant, so I played Spotify's top result: {name}.")
        return Said(f"There's an ad first, then {name}." if re.match(r"advertisement", _now(h), re.I) else f"Playing {name}.")
    return _no_sound(h)


CARD = re.compile(r"(Song|Album|Playlist|Artist|Podcast|Episode|Profile|Single|EP|Show)\b\s*(?:\u2022\s*(.*))?$")


def _card(found):
    """Spotify's "Top result" card at the top of a search: {button, title, kind, by}. Its big green button is named just "Play" (no song name), which is why it was never seen
    before: the rows below it are named "Play <song>". The card sits right after the filter chips (All, Songs, Albums ... Genres & Moods)."""
    chips = [i for i, e in enumerate(found) if e["name"] in ("Genres & Moods", "Audiobooks", "Profiles", "Podcasts & Shows")]
    start = max(chips, default=-1)
    for i in range(start + 1, min(start + 16, len(found))):
        e = found[i]
        m = CARD.match(e["name"]) if e["kind"] == "dataitem" else None
        if not m:
            continue
        btn = next((x for x in found[i:i + 10] if x["kind"] == "button" and x["name"] in ("Play", "Pause")), None)
        title = next((found[j]["name"] for j in range(i - 1, max(i - 6, start), -1) if found[j]["kind"] == "link"), "")
        return {"button": btn, "title": title, "kind": m[1], "by": (m[2] or "").strip()} if btn and title else None
    return None


def _play_card(h, card, on, was):
    title, kind, by = card["title"], card["kind"], card["by"]
    label = f"{title} by {by}" if kind == "Song" and by else title
    if card["button"]["name"] == "Pause" and on():
        return Said(f"{label} is already playing.")
    right = (lambda: on() and _like(title, _now(h)) >= 0.6) if kind == "Song" else (lambda: on() and _now(h) != was)
    find = lambda f: (lambda c: c["button"] if c and c["button"]["name"] == "Play" else None)(_card(f))  # noqa: E731
    if _press(h, find, right):
        return Said(f"Playing {label}.")
    return _no_sound(h)


def _top(found):
    """Spotify's first result on a search page: the first Play button that belongs to a result row."""
    return next((e for e in found if e["kind"] == "button" and re.match(r"Play .+", e["name"])), None)


def _no_sound(h):
    if _now(h) and audible("spotify.exe", 1) is False:
        return Said("Spotify says it's playing, but no sound is coming out of the laptop. It may be playing on another device.")
    return Said("I pressed Play in Spotify, but it didn't start. Nothing new is playing.")


# ---- YouTube ----
def _first_video(want):
    r = httpx.get("https://www.youtube.com/results", params={"search_query": want}, timeout=8, follow_redirects=True,
                  headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36", "Accept-Language": "en"})
    m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', r.text)
    return (m[1], m[2].encode().decode("unicode_escape", "ignore") if "\\" in m[2] else m[2]) if m else (None, "")


def _tab():
    """The browser window whose front tab is a video."""
    return next((w[0] for w in hands.windows() if w[2] in BROWSERS and re.search(r"youtube|netflix|prime video|vimeo|spotify", w[1], re.I)), 0)


def _video_button(f):
    return next((e for e in f if e["kind"] == "button" and re.match(r"play\b(?!.*(next|all|list))", e["name"], re.I)), None)


def _youtube_play(want):
    try:
        vid, title = _first_video(want)
    except Exception:
        return Said("I couldn't reach YouTube, so nothing is playing.")
    if not vid:
        return Said(f"I couldn't find {want} on YouTube.")
    h = _spotify()
    if h and _now(h) and audible("spotify.exe", 0.3):  # two songs at once helps nobody
        hands.press_keys("playpause")
    webbrowser.open(f"https://www.youtube.com/watch?v={vid}")
    ok = lambda: audible(BROWSERS, 0.4)  # noqa: E731
    if _wait(ok, 9) or _tab() and _press(_tab(), _video_button, ok):
        return Said(f"Playing {re.sub(r'[|(].*', '', title).strip() or want}.")
    return Said("The video is open, but I can't hear it yet. It may need one click on the page.")


# ---- what Friday calls ----
COULDNT = re.compile(r"^I couldn't find", re.I)  # only "not found": a song that was found but would not start is not sent to YouTube
LAST = None  # set below: the private note of the last request


def _note(what, where, said, want, out, took):
    """Keep the last request and what happened in a small private file on this laptop (overwritten each time), so a failure can be understood afterwards."""
    try:
        import json
        from common import DATA
        (DATA / "music-last.json").write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what, "where": where, "said": said[:200], "searched_for": want,
                                                          "result": str(out)[:240], "seconds": round(took, 1)}), "utf-8")
    except Exception:  # noqa: BLE001
        pass


def play(what="", where="", said=""):
    began = time.time()
    both = f"{what} {where} {said}".lower()
    want = clean(what)
    if "youtube" in both or re.search(r"\bvideo\b", both) and "spotify" not in both:
        if want:
            return _youtube_play(want)
        return resume()
    out = _spotify_play(want, bool(re.search(r"\bplaylist\b", both)))
    out = out or (_youtube_play(want) if want else Said("What should I play?"))
    out = _once_more(out, want, both, began)
    if want and COULDNT.search(out) and not re.search(r"spotify", said, re.I):  # not on Spotify, and Pookie did not insist on it: just play it
        yt = _youtube_play(want)
        if yt and not COULDNT.search(yt) and not re.search(r"^I couldn't|can't hear it yet", yt):
            out = Said("It wasn't on Spotify, so I put it on YouTube. " + yt)
    _note(what, where, said, want, out, time.time() - began)
    return out


NOT_PLAYING = re.compile(r"didn't start|no sound is coming|can't hear it yet|didn't open", re.I)


def _once_more(out, want, both, began=0.0):
    """Nothing audible on the speakers: try once more, then say plainly that it isn't playing. Not for "another device": that needs Pookie."""
    if not want or not NOT_PLAYING.search(out) or "another device" in out:
        return out
    if began and time.time() - began > 12:  # a slow failure is not tried again: that doubled the wait (F121: 53 s)
        log.info("music: not audible after %d s, not trying again", time.time() - began)
        return out
    log.info("music: not audible, trying once more")
    again = _spotify_play(want, bool(re.search(r"\bplaylist\b", both))) if "youtube" not in both else _youtube_play(want)
    return again if again and not NOT_PLAYING.search(again) else Said(f"I tried twice, but {want} isn't playing. {out}")


def resume():
    """'Play it': start what is on pause. Never switches off what is already playing."""
    if sound.heard(0.5):
        return Said("It's already playing.")
    hands.press_keys("playpause")
    if _wait(lambda: sound.heard(0.4), 2.5):
        return Said("Playing.")
    h = _tab()
    if h and _press(h, _video_button, lambda: audible(BROWSERS, 0.4), 3):
        return Said("Playing.")
    if _spotify():
        return _spotify_play("", False)
    raise hands.Unsure("play")


def pause():
    if sound.heard(0.5) == {}:
        return Said("Nothing is playing.")
    for _ in range(2):
        hands.press_keys("playpause")
        if _wait(lambda: sound.heard(0.4) in ({}, None), 2):
            return Said("Paused.")
    return Said("I pressed pause, but something is still making sound.")


def skip(key):
    h = _spotify()
    was = _now(h) if h else ""
    hands.press_keys(key)
    if was and _wait(lambda: _now(h) not in ("", was), 3):
        return Said(f"{_nice(_now(h))}.")
    return Said("That didn't change the song." if was else "Skipped.")
