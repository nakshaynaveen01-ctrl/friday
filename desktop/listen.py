"""Friday's hearing, all on this PC: what is speech (Silero), what was said (Parakeet v3), whether the sentence is finished, and the names she should know.

Models: NVIDIA Parakeet TDT 0.6B v3 (CC BY 4.0) and Silero VAD (MIT), as ONNX files from huggingface.co/istupakov."""
import difflib
import os
import re
from pathlib import Path

import numpy as np

from common import ROOT, SR

BRAIN = ROOT / "memory" / "pookie-second-brain.md"
KNOWN = ["Friday", "Pookie", "Zenith Club", "Zenith", "ZenBand", "dashcam", "dashcams", "Alibaba", "wristband", "wristbands", "Nifty", "WhatsApp", "YouTube", "Instagram",
         "Vercel", "Razorpay", "Finoci", "Canva", "Claude", "Composio", "Freshness Jelly", "Spotify", "LinkedIn"]
# what short names come out as; too short to guess from spelling alone
ALIASES = [(r"z[ei]n[a-z]{1,5} club", "Zenith Club"), (r"(tether|tetra|teter|tetter)(?= (assignment|college|class|course|project|exam|work))", "Tetr"), (r"b ?m ?t(?= (assignment|class|course|exam))", "BMT"), (r"berry(?= (pitch|deck|idea|app|project))", "Berri"),
           (r"insta gram", "Instagram"), (r"you tube", "YouTube"), (r"whats ?app|what's app", "WhatsApp"), (r"n ?f ?c", "NFC"), (r"reel z", "reels")]
PLAIN = set("canvas canvases fifty cloud clouds clown zen zenit's band bands wrist wristwatch spot spotted frying fried frida brand brands".split())
SOUND = str.maketrans({"z": "s", "c": "k", "q": "k", "v": "w", "j": "g", "f": "p"})


if all((Path.home() / ".cache/huggingface/hub" / f"models--{m}").exists() for m in ("istupakov--parakeet-tdt-0.6b-v3-onnx", "istupakov--silero-vad-onnx", "onnx-community--Kokoro-82M-v1.0-ONNX-timestamped", "pipecat-ai--smart-turn-v3")):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # everything is here already: no need to ask the internet at every start


def _heard_as():
    """Lines like "Heard as: ana bell = Anabel; jeta = Tetr" in the second brain: mishearings that were corrected before."""
    try:
        return [(re.escape(a.strip()).replace(r"\ ", " "), b.strip()) for line in re.findall(r"^Heard as:(.+)$", BRAIN.read_text("utf-8"), re.M)
                for a, _, b in (pair.partition("=") for pair in line.split(";")) if len(a.strip()) > 3 and b.strip()]
    except OSError:
        return []


def _names():
    try:
        m = re.search(r"^Names:(.+)$", BRAIN.read_text("utf-8"), re.M)
        own = [n.strip() for n in m[1].split(",")] if m else []
    except OSError:
        own = []
    every = KNOWN + [n for n in own if len(n) >= 5]
    return sorted(dict.fromkeys(every), key=lambda n: -len(n))


# ---- names by how they sound: "Rianch", "Ryan Stetter" and "Rev Aansh Tetr" are all Reyaansh Tetr ----
CONTACTS = ROOT / "memory" / "desktop" / "contacts.json"  # names seen in her own WhatsApp chat list; stays on this PC
BEFORE_NAME = re.compile(r"(^\W*$|\b(call|calling|phone|ring|dial|message|text|tell|ask|email|e-mail|ping|whatsapp|remind|meet|with|to|from|for|about|and|hi|hey|hello|named|called|by|of|did|has|is|was|where|where's|who|show|open|chat)\W*$)", re.I)  # Phase 4: also at the start of a sentence and after a few more words, so a name said alone or after "open chat" is matched to her contacts too
_CHANGES = (("sch", "s"), ("tch", "s"), ("ph", "f"), ("ck", "k"), ("kh", "k"), ("gh", "g"), ("sh", "s"), ("ch", "s"), ("ts", "s"), ("th", "t"), ("dh", "d"), ("bh", "b"),
            ("ee", "i"), ("oo", "u"), ("aa", "a"))
_LIKE = str.maketrans({"w": "v", "z": "s", "q": "k", "x": "k", "c": "k", "y": "i"})


def skeleton(word):
    """The consonants of a name, with spellings that sound the same made the same: reyaansh, rianch -> rns."""
    w = re.sub(r"[^a-z]", "", word.lower())
    for a, b in _CHANGES:
        w = w.replace(a, b)
    w = w.translate(_LIKE)
    if not w:
        return ""
    out = w[0] + re.sub(r"[aeiou]", "", w[1:])
    return re.sub(r"(.)\1+", r"\1", out)


def _edits(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _same_sound(a, b):
    if not a or not b or a == b:
        return a == b and len(a) >= 3
    return len(a) >= 5 and len(b) >= 5 and _edits(a, b) <= 1


def contacts():
    try:
        import json
        return [n for n in json.loads(CONTACTS.read_text("utf-8")) if isinstance(n, str)]
    except (OSError, ValueError):
        return []


def remember_contacts(found):
    """Add names seen in the chat list (kept locally, newest last, at most 300)."""
    import json
    have = contacts()
    new = [n for n in found if n and n not in have]
    if new:
        CONTACTS.parent.mkdir(parents=True, exist_ok=True)
        CONTACTS.write_text(json.dumps((have + new)[-300:]), "utf-8")
    return len(new)


def names_in(rows):
    """Person names from WhatsApp chat-list rows like "Reyaansh Tetr 9:29 pm hello": what comes before the time. Groups and system text are skipped."""
    out = []
    for r in rows:
        m = re.match(r"^(.{2,40}?)\s+(?:\d{1,2}:\d{2}\s?(?:am|pm)|yesterday|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2}/\d{1,2}/\d{2,4})\b", r.strip(), re.I)
        n = (m.group(1) if m else "").strip()
        if n and "|" not in n and not re.search(r"unread|muted|group|status|channel|community|meta ai|you$|\d{4}", n, re.I) and 1 <= len(n.split()) <= 3 and re.fullmatch(r"[A-Za-z][A-Za-z .'-]+", n):
            out.append(n)
    return out


def fix_people(text, people=None):
    """After "call", "tell", "message"...: a word that sounds like one of her people's names becomes that name ("call Rianch" -> "call Reyaansh")."""
    people = people if people is not None else contacts() + [n for n in _names() if n[:1].isupper() and " " not in n and n not in KNOWN]
    first = {}
    for full in people:
        f = full.split()[0]
        first.setdefault(skeleton(f), (f, full))
    fulls = {skeleton(full.replace(" ", "")): full for full in people if " " in full}
    if not first:
        return text
    exact = {n.lower() for p in people for n in p.split()}
    words = text.split()
    i = 0
    while i < len(words):
        if not BEFORE_NAME.search(" ".join(words[max(i - 3, 0):i])):
            i += 1
            continue
        done = False
        for size in (3, 2, 1):
            part = words[i:i + size]
            bare = "".join(re.sub(r"[^A-Za-z]", "", w) for w in part)
            if len(part) < size or len(bare) < 4 or bare.lower() in PLAIN or (size == 1 and bare.lower() in exact):
                continue
            tail = re.search(r"([.,?!;:]*)$", part[-1])[1]
            sk = skeleton(bare)
            hit = next((full for k, full in fulls.items() if size > 1 and _same_sound(sk, k)), None) or next((f for k, (f, _) in first.items() if size == 1 and _same_sound(sk, k)), None)
            if hit and hit.lower() != bare.lower():
                words[i:i + size] = [hit + tail]
                done = True
                break
        i += 1
    return " ".join(words)


def fix_names(text, names=None):
    """"Zenit Club" -> "Zenith Club", "dash cam" -> "dashcam", "Anabell" -> "Anabel": only near misses of names Pookie really uses."""
    import words as learned
    for wrong, right in ALIASES + _heard_as() + [(re.escape(a).replace(r"\ ", " "), b) for a, b in learned.pairs()]:
        text = re.sub(rf"\b{wrong}\b", right, text, flags=re.I)
    words = text.split()
    for name in names or _names():
        target = re.sub(r"\W", "", name.lower())
        for size in {len(name.split()), len(name.split()) + 1}:
            i = 0
            while i + size <= len(words):
                part = words[i:i + size]
                bare = re.sub(r"[^\w]", "", "".join(part).lower())
                bare = bare[:-1] if part[-1].lower().rstrip(".,?!").endswith(("'s", "’s")) else bare
                tail = re.search(r"((?:['’]s)?[.,?!;:]*)$", part[-1])[1]
                if bare and bare != target and bare not in PLAIN and bare[0].translate(SOUND) == target[0].translate(SOUND) and not (size > len(name.split()) and bare[:len(part[0])] == target):
                    close = difflib.SequenceMatcher(None, bare, target).ratio()
                    if close >= (0.82 if size == len(name.split()) else 0.93) and abs(len(bare) - len(target)) <= 2 and not (bare + "s" == target or target + "s" == bare):
                        words[i:i + size] = [name + tail]
                elif bare == target and size > 1 and len(name.split()) < size:
                    words[i:i + size] = [name + tail]
                i += 1
    return " ".join(words)


# a thought that isn't finished: wait for the rest instead of answering half of it
HANGING = re.compile(r"\b(and|or|but|so|because|cause|if|when|that|which|who|the|a|an|my|your|to|for|of|in|on|at|with|from|about|like|um|uh|is|are|was|can you|i want|i need|then|also|into|by|aur|ki|ka|ke|ko|toh|mujhe)[.,…]*$|[,…-]$|\.\.\.$", re.I)


def finished(text):
    return bool(text) and not HANGING.search(text.strip()) and text.strip()[-1] in ".?!"


class Vad:
    """Is someone speaking? Looks at the sound itself, not at how loud it is."""

    def __init__(self):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        self.net = ort.InferenceSession(hf_hub_download("istupakov/silero-vad-onnx", "silero_vad.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])
        self.level, self.last = 0.02, 0.0
        self.reset()

    def reset(self):
        self.state, self.before, self.rest = np.zeros((2, 1, 128), np.float32), np.zeros(64, np.float32), np.zeros(0, np.float32)

    def __call__(self, chunk):
        """The chance (0 to 1) that this chunk of the microphone has speech in it."""
        x = chunk.astype(np.float32) / 32768.0
        loud = float(np.sqrt(np.mean(x * x)))
        self.level = max(self.level * 0.995, loud, 0.004)  # laptop mics are quiet: bring speech up to a normal level
        x, best = np.concatenate([self.rest, np.clip(x * min(0.1 / self.level, 12), -1, 1)]), 0.0
        while len(x) >= 512:
            out, self.state = self.net.run(None, {"input": np.concatenate([self.before, x[:512]])[None], "state": self.state, "sr": np.array(SR, np.int64)})
            self.before, x, best = x[448:512], x[512:], max(best, float(out[0, 0]))
        self.rest, self.last = x, best
        return best


def closest(audio, low=0.4, high=0.6, hop=320):
    """Fade out everything clearly quieter than the loudest voice, so friends or a video in the background aren't read instead of Pookie."""
    n = len(audio) // hop
    if n < 10:
        return audio
    loud = np.convolve(np.sqrt(np.mean(audio[:n * hop].reshape(n, hop) ** 2, axis=1)), np.ones(5) / 5, "same")
    keep = np.clip((loud / max(float(np.percentile(loud, 95)), 1e-5) - low) / (high - low), 0, 1)
    keep = np.array([keep[max(0, i - 6):i + 7].max() for i in range(n)])  # hold 0.12 s, so soft beginnings and endings of words stay
    return (audio[:n * hop] * np.repeat(np.convolve(keep, np.ones(3) / 3, "same"), hop)).astype(np.float32)


class Listener:
    """Speech to text."""

    def __init__(self):
        import onnx_asr
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 8  # a fifth quicker than 4
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")  # don't keep the processor busy while waiting
        opts.enable_cpu_mem_arena = False
        opts.add_session_config_entry("session.x64quantprecision", "1")  # without this the small version of the model writes nonsense on this AMD chip
        self.model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", quantization="int8", providers=["CPUExecutionProvider"], sess_options=opts)
        self.timed = self.model.with_timestamps()

    def __call__(self, audio):
        for before, after in ((0.15, 0.35), (0.4, 0.6)):  # a very short word sometimes needs more silence around it
            x = np.concatenate([np.zeros(int(before * SR), np.float32), audio.astype(np.float32), np.zeros(int(after * SR), np.float32)])
            text = re.sub(r"\s+", " ", self.model.recognize(x, sample_rate=SR) or "").strip()
            if text and not re.search(r"[^\x00-ɏ -⃿]", text):
                return fix_people(fix_names(text))
        return ""

    def where(self, audio, phrase):
        """The piece of audio in which this phrase was said, without what others said before and after it. None if it isn't found."""
        r = self.timed.recognize(closest(audio.astype(np.float32)), sample_rate=SR)
        found = phrase.search(r.text or "")
        if not found or not r.tokens:
            return None
        at, start, end = 0, None, None
        for token, when in zip(r.tokens, r.timestamps):
            if start is None and at + len(token) > found.start():
                start = when
            if at < found.end():
                end = when
            at += len(token)
        cut = audio[int(max(start - 0.1, 0) * SR):int((end + 0.35) * SR)]
        return cut if len(cut) > 0.6 * SR else None
