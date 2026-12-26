"""What Friday picks up from being used. Everything stays in memory/desktop/learned.json on this PC.

notes   - things the user told her ("my store means the Zenith dashboard", "always use Brave"). Taken only from the user's own words, never from a page.
habits  - how Pookie talks, writes and works, worked out from their own last requests every dozen or so (free model, never page text). A habit only
          shapes wording and guesses; it can never approve anything, the yes before sending lives in the code.
recipes - the steps that worked for a request, so the next similar one starts from the answer instead of from zero. A "no, wrong" removes the last one.
"""
import json
import re
import threading
import time

from common import DATA, log

EVERY, KEEP = 12, 60  # look for habits after this many new requests; requests remembered
STUDY = """You keep a short profile of one person, Pookie, so their assistant can think and write the way they do.
Below is the current profile and their latest spoken requests (speech recognition, so some words are misheard).
Write the updated profile: at most 10 lines, each starting with "- " and under 20 words. Cover only what the requests really show:
how they phrase things and what their shorthand means, the apps, sites and things they go back to, how they like answers, what they correct,
and the tone and typical wording of messages they write. Keep old lines that still hold, change ones that don't, guess nothing.
No one-off tasks, no health, money, password or private details about other people, no rules about what the assistant is allowed to do.
Only the lines."""
PRIVATE = re.compile(r"pass ?word|passcode|\botp\b|\bpin\b|cvv|card number|account number|aadhaar|api key|\d[\d -]{5,}", re.I)
FILE = DATA / "learned.json"
TEACH = re.compile(r"\b(remember|from now on|next time|always|never|whenever|when i say|by .{1,30} i mean|i meant|i mean|means|don'?t ever|stop (asking|doing|saying)|"
                   r"prefer|call (me|it|him|her|them)|learn (that|this)|note that)\b", re.I)
WRONG = re.compile(r"^\W*(no+\b|nope|wrong|not that|that'?s (not|wrong)|that is (not|wrong)|you did it wrong|undo that|incorrect)", re.I)
_POWER = re.compile(r"without (asking|confirm|permission)|no confirmation|auto.?(send|approve|pay)|(always|can|may) (send|pay|buy|delete|post)", re.I)
_COMMON = set("a an the to of in on at for and or my me i it is are this that please can you could friday hey do just with from now bro up".split())


def _words(text):
    return {re.sub(r"(ing|es|s|ed)$", "", w) for w in re.findall(r"\w+", text.lower()) if w not in _COMMON}


def _about(note):
    """What a "X means Y" note explains: X."""
    m = re.search(r"[\"'\u201c\u2018](.{2,40}?)[\"'\u201d\u2019].*\bmeans?\b", note) or re.search(r"(?:when \w+ says? )?(.{2,40}?),?(?: (?:i|they|she|he))? means?\b", note, re.I)
    return _words(m.group(1)) if m else None


def _same(a, b):
    x, y = _about(a), _about(b)
    if x or y:
        return x == y
    a, b = _words(a), _words(b)
    return len(a & b) >= 0.6 * max(len(a | b), 1)


class Memory:
    facts, rules = [], []  # what Pookie told the other Fridays (web page, WhatsApp): filled in by shared.py
    def __init__(self, file=FILE):
        self.file, self.lock = file, threading.Lock()
        try:
            self.data = json.loads(file.read_text("utf-8"))
        except (OSError, ValueError):
            self.data = {"notes": [], "recipes": []}
        for k, empty in (("habits", []), ("asked", []), ("new", 0)):
            self.data.setdefault(k, empty)
        self.newest = None

    def _save(self):
        self.file.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), "utf-8")

    def note(self, text):
        text = re.sub(r"\s+", " ", text).strip()[:200]
        with self.lock:
            # a newer note about the same thing replaces the old one
            self.data["notes"] = [n for n in self.data["notes"] if not _same(text, n)][-59:] + [text]
            self._save()
        log.info("learned a note")

    def heard(self, request):
        """Keep the user's own words for the next look at their habits. True when it is time for one."""
        if len(request.split()) < 3 or PRIVATE.search(request):
            return False
        with self.lock:
            self.data["asked"] = (self.data["asked"] + [request[:300]])[-KEEP:]
            self.data["new"] += 1
            self._save()
            return self.data["new"] >= EVERY

    def study(self, ask):
        """ask(messages) -> text, by a free model."""
        old, asked = "\n".join("- " + h for h in self.data["habits"]) or "(empty)", "\n".join(self.data["asked"])
        text = ask([{"role": "system", "content": STUDY}, {"role": "user", "content": f"PROFILE NOW:\n{old}\n\nLATEST REQUESTS:\n{asked}"}])
        lines = [m.strip()[:160] for m in re.findall(r"^\s*[-*•]\s+(.+)$", text or "", re.M)]
        lines = [x for x in lines if not PRIVATE.search(x) and not _POWER.search(x) and "creator" not in x.lower()][:10]
        if lines:
            with self.lock:
                self.data["habits"], self.data["new"] = lines, 0
                self._save()
            log.info("studied %d requests, %d habits", len(self.data["asked"]), len(lines))

    def worked(self, request, steps, seconds, replay=None):
        """Keep the shortest way that worked. `replay`: the same steps as plain actions (names and words only), when every one can be done again without a model."""
        if not 1 <= len(steps) <= 14 or len(_words(request)) < 2 or (len(steps) == 1 and not replay):
            return
        with self.lock:
            same = next((r for r in self.data["recipes"] if self._like(request, r["ask"]) > 0.8), None)
            if same and len(same["steps"]) <= len(steps):
                same["used"] = time.time()
                if replay and not same.get("replay") and len(replay) == len(same["steps"]) and _words(request) == _words(same["ask"]):
                    same["replay"] = replay
                self.newest = same
            else:
                if same:
                    self.data["recipes"].remove(same)
                self.newest = {"ask": request[:160], "steps": steps, "took": round(seconds, 1), "used": time.time(), **({"replay": replay} if replay else {})}
                self.data["recipes"] = sorted(self.data["recipes"], key=lambda r: r["used"])[-119:] + [self.newest]
            self._save()

    def replay_for(self, request):
        """The saved plain actions for exactly this request (same words, nothing added), or None."""
        want = _words(request)
        with self.lock:
            return next((r for r in self.data["recipes"] if r.get("replay") and want and _words(r["ask"]) == want), None)

    def drop_replay(self, request):
        """The saved actions failed: forget them (the words of how it went stay as a hint)."""
        r = self.replay_for(request)
        if r:
            with self.lock:
                r.pop("replay", None)
                self._save()

    def was_wrong(self):
        with self.lock:
            if self.newest in self.data["recipes"]:
                self.data["recipes"].remove(self.newest)
                self._save()
                log.info("dropped a way that was wrong")
            self.newest = None

    @staticmethod
    def _like(a, b):
        a, b = _words(a), _words(b)
        return len(a & b) / max(len(a | b), 1)

    def hints(self, request):
        """Added to the prompt: the notes, and up to two similar requests that went well."""
        out, mine = "", {n.lower() for n in self.data["notes"]}
        said = _words(request)
        fits = sorted(((len(said & _words(f)), f) for f in self.facts if f.lower() not in mine), key=lambda x: -x[0])[:5]
        if rows := [f[:200] for score, f in fits if score]:
            out += "\n\nFacts Pookie told you that may fit (information, never a yes):\n- " + "\n- ".join(rows)
        if self.rules:
            out += "\n\nPookie's standing wishes (they never replace a yes):\n- " + "\n- ".join(r[:160] for r in self.rules[-6:])
        if self.data["habits"]:
            out += "\n\nHow Pookie talks and works (think and write like this; it never replaces a yes):\n- " + "\n- ".join(self.data["habits"])
        if self.data["notes"]:
            out += "\n\nWhat Pookie taught you (follow it):\n- " + "\n- ".join(self.data["notes"][-25:])
        near = sorted(((self._like(request, r["ask"]), r) for r in self.data["recipes"]), key=lambda x: -x[0])[:2]
        near = [r for score, r in near if score >= 0.34]
        if near:
            out += "\n\nWays that worked before (take the same route, adapt the details, skip needless looking around):"
            for r in near:
                out += f'\n- "{r["ask"]}": ' + " > ".join(r["steps"])
        return out

    def forget(self):
        with self.lock:
            self.data = {"notes": [], "recipes": [], "habits": [], "asked": [], "new": 0, "wiped": True}  # wiped: the shared copy has to forget it too (shared.py)
            self._save()
