"""Words Friday keeps mishearing, learned when Pookie corrects her ("no, I said Stick Season"). One "heard = means" per line in memory/desktop/words.txt, on this PC only:
Pookie can open the file and change or delete any line."""
import difflib
import re

from common import DATA, log

FILE = DATA / "words.txt"
HEAD = "# What Friday hears = what you mean. Delete a line to make her forget it, then save.\n"
# A learned word may never turn something into (or out of) an answer, a stop, or something that sends, pays or deletes.
GUARD = re.compile(r"\b(yes|yeah|yep|yup|ya|haan?|sure|ok|okay|no|nope|nah|nahi|not|don'?t|stop|cancel|ruko|bas|wait|sleep|confirm|go ahead|do it|send|pay|buy|sell|order|transfer|delete|erase|friday)\b", re.I)
COMMON = set("""a an the and or but so if to of in on at for from by with as is are was were be been am do does did have has had can could will would should may might must i you he she it we they me him her
us them my your his its our their this that these those here there what which who when where why how all any some more most much many one two three first last next new old good bad great little big long
time day week year today tomorrow tonight morning night now then again just only also very too up down out off over about like want need make made take took get got give go going come came see look find
know think say said tell told ask call play open close show turn put set read write work home school food water phone music song video friend people man woman thing place right left back really well
mean please thanks thank hello hey keep let start help love feel talk hear heard listen message text mail chat page file name word words""".split())
FIX = re.compile(r"^\W*(?:(?:no+|nah|nope|bro|friday|wait|actually|wrong)\W+)*i (?:said|meant|was saying)\W+(?P<right>.+?)(?:\W+not\W+(?P<wrong>.+?))?\W*$", re.I)
WHEN = re.compile(r"^\W*when i say\W+(?P<wrong>.+?)\W+i (?:mean|meant|am saying|'m saying)\W+(?P<right>.+?)\W*$", re.I)
SHOW = re.compile(r"^\W*(?:show|open|list|tell|what|which)\b.*\bwords?\b.*\b(?:learn(?:ed|t)?|corrected)\b", re.I)
FORGET = re.compile(r"^\W*(?:forget|unlearn|delete) the words? (?P<word>.+?)\W*$", re.I)
UNDO = re.compile(r"^\W*(?:no\W+)?(?:forget|unlearn) (?:that|it)(?: word)?\W*$", re.I)


def _bare(t):
    return " ".join(re.findall(r"[a-z0-9']+", t.lower()))


def allowed(heard, means):
    h, m = _bare(heard).split(), _bare(means).split()
    if not h or not m or h == m or len(h) > 5 or len(m) > 6 or GUARD.search(heard) or GUARD.search(means):
        return False
    return not all(w in COMMON for w in h) and len("".join(h)) >= 4


def pairs():
    """[(heard, means)]. Lines Pookie typed are held to the same limits."""
    try:
        lines = FILE.read_text("utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    got = [(a.strip(), b.strip()) for a, eq, b in (x.partition("=") for x in lines if not x.lstrip().startswith("#")) if eq]
    return [(a, b) for a, b in got if allowed(a, b)]


def _write(rows):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(HEAD + "".join(f"{a} = {b}\n" for a, b in rows[-200:]), "utf-8")


def add(heard, means):
    heard, means = _bare(heard), re.sub(r"[^\w' .&+-]", "", means).strip(" .")
    if not allowed(heard, means):
        return False
    _write([p for p in pairs() if _bare(p[0]) != heard] + [(heard, means)])
    log.info("learned a word")
    return True


def remove(word):
    rows, w = pairs(), _bare(word)
    keep = [p for p in rows if w not in (_bare(p[0]), _bare(p[1]))]
    if len(keep) < len(rows):
        _write(keep)
    return len(rows) - len(keep)


def close(a, b):
    from listen import skeleton
    x, y = _bare(a).replace(" ", ""), _bare(b).replace(" ", "")
    if not x or not y:
        return 0.0
    return max(difflib.SequenceMatcher(None, x, y).ratio(), 0.9 * difflib.SequenceMatcher(None, skeleton(x), skeleton(y)).ratio() if min(len(x), len(y)) >= 5 else 0)


def misheard(before, right, wrong=None):
    """Which words of the last sentence were really `right`: (those words, the sentence put right), or None when nothing in it sounds like that."""
    said, n = before.split(), len(right.split())
    best = (0.0, None)
    for size in range(max(1, n - 1), n + 2):
        for i in range(len(said) - size + 1):
            part = " ".join(said[i:i + size])
            score = close(part, right) + (0.3 if wrong and _bare(part) == _bare(wrong) else 0)
            if score > best[0]:
                best = (score, (i, size))
    if best[0] < 0.62:
        return None
    i, size = best[1]
    tail = re.search(r"[.,?!]*$", said[i + size - 1])[0]
    part = " ".join(said[i:i + size])
    return None if _bare(part) == _bare(right) else (_bare(part), " ".join(said[:i] + [right + tail] + said[i + size:]))
