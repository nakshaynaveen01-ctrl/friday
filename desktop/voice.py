"""Friday's ears (offline Whisper, wake phrase, voice lock) and mouth."""
import collections
import io
import queue
import re
import threading
import time
import wave

import httpx
import numpy as np
import sounddevice as sd

import listen
import turn
import voice_id
from barge import Barge, power
from blob import BANDS, bands
from common import ENV, ROOT, SETTINGS, SR, log
from tts import RATE, Voice, pieces, spread

CHUNK = 1280  # 80 ms
_F = r"(friday|fridey|freunde?|freddy|fridays|fri day|fryday|freeday|frida|friede?y|friday's)"
WAKE = re.compile(rf"\b((wake|woke|make|walk|week|wait|we'?ll|break) ?(up|of|a|cup)|wake|hey|hay|hi|hello|ok|okay)\W+{_F}\b\W*|\b{_F}\W+wake ?up\b\W*"
                  rf"|^\W*{_F}\W+(?=(open|play|pause|search|find|show|tell|what|who|when|where|how|can|could|check|read|send|remind|close|call|stop|turn)\b)"
                  rf"|^\W*(a|eh|ay|they|high|hate|say|and)\W+{_F}\b\W*|^\W*friday\W*$", re.I)
STRICT = re.compile(rf"\b(hey|hay|hi|hello|ok|okay|wake ?up)\W+{_F}\b", re.I)  # during a full-screen video only the real thing counts
NAMES = "Friday, Pookie, Zenith Club, dashcam, Alibaba, NFC wristband, Tetr, Eve, Nifty, WhatsApp, YouTube, Instagram, Vercel, Canva."
try:  # people and projects she talks about, from the private second brain
    NAMES += " " + re.search(r"^Names:(.+)$", (ROOT / "memory" / "pookie-second-brain.md").read_text("utf-8"), re.M).group(1).strip()
except (OSError, AttributeError):
    pass
# only "sleep" ends the conversation; "stop", "cancel", "ruko" and "bas" (whole sentence) only drop what she is doing
STOP = re.compile(r"^\W*((okay|ok|hey)\W+)?(friday\W+)?((please\W+)?(you can |you should |can you |time to |just )?(go )?(back )?(to )?sleep( mode)?(\W+(now|please|bro))*|(go )?(to )?sleep mode|good ?night)(\W+friday)?\W*$", re.I)
# a short order that ends in "sleep", also the way the small offline model mishears it; not "how much sleep" or "I want to sleep"
SLEEP = re.compile(r"^\W*(?!.*\b(how|what|why|when|should|i|my|me|music|sounds?|deep|before|after|set|for)\b)(\w+\W+){0,5}(sleep|asleep|sleeping|slip|sleeps)\W*$", re.I)
from stoprules import CANCEL, addressed, is_cancel  # noqa: E402  (a stop word is a whole sentence, never a word inside one)
FILLER = re.compile(r"^\W*(ok\w{0,3}|hmm+|uh+|um+|ah+|oh+|yeah|right|so|and|mm+|huh)\W*$", re.I)
AWAKE_MOST = None  # she never closes the conversation by herself: only "sleep" (or a click on the orb) puts her to sleep
YES = re.compile(r"^\W*(yes|yeah|yep|yup|ya|haan?|sure|go ahead|do it|okay|ok|send it|yes please|yes do it)(\W+(friday|please))?\W*$", re.I)
NO = re.compile(r"^\W*(no|nope|nah|don't|do not|cancel|stop|nahi|wait)\b", re.I)
_YES_START = re.compile(r"^\W*(yes|yeah|yep|yup|ya|haan?|sure|ok(ay)?|go ahead|do it|send it|please do|absolutely|correct|right|confirm|alright|fine|why not)\b", re.I)
_STRONG_YES = re.compile(r"^\W*(yes|yeah|yep|yup|haan?|sure|go ahead|do it|please do|absolutely|confirm)\b", re.I)
_NO_ANY = re.compile(r"\b(no|nope|nah|nahi|don'?t|do not|stop|cancel|wait|never ?mind|leave it|not now)\b", re.I)


def yesno(text):
    """True for a yes, False for a no, None if it was neither. Short natural answers count ("yes do it please", "no leave it"), not only a bare word."""
    words = text.split()
    if _NO_ANY.search(" ".join(words[:8])):
        return False
    if _STRONG_YES.match(text):  # "yes call him and tell him about the meeting": a yes at any length
        return True
    return True if len(words) <= 6 and _YES_START.match(text) else None


NOISE = re.compile(r"^\W*(thank you|thanks for watching|you|bye|\[.*\]|\(.*\))?\W*$", re.I)  # what Whisper invents from silence


def echoing_now(ears):
    m = ears.app.mouth
    return m.speaking or time.time() - m.last < 0.5


def level(c):
    return float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))


def stops(text):
    text = re.sub(r"\bi (said|told you)( to)?\b", "", text, flags=re.I)
    return bool(STOP.match(text) or SLEEP.match(text))


AUDIO = threading.Lock()  # opening and closing sound devices, one at a time


def play(sound, halt, on_start):
    """Play one sentence. Only this thread ever opens or closes its stream: two threads closing the same one is what crashed Friday on 17 Dec."""
    at, over = 0, threading.Event()
    data = np.asarray(sound, np.float32).reshape(-1, 1)

    def more(out, frames, _time, _status):
        nonlocal at
        part = data[at:at + frames]
        out[:len(part)], out[len(part):] = part, 0
        at += frames
        if at >= len(data):
            raise sd.CallbackStop

    with AUDIO:
        stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32", latency="low", callback=more, finished_callback=over.set)
        stream.start()
    try:
        on_start(time.time() + stream.latency)
        end = time.time() + len(data) / RATE + 3  # a device that vanished (headphones unplugged) must not hang her
        while not over.wait(0.02) and not halt() and time.time() < end:
            pass
    finally:
        with AUDIO:
            stream.abort(ignore_errors=True)
            stream.close(ignore_errors=True)


def loudness(frames):
    """How loud the voice itself is: the louder fifth of the pieces, so pauses don't count."""
    x = np.concatenate([np.asarray(f, np.float32) for f in frames])
    n = len(x) // CHUNK
    return float(np.percentile(np.sqrt(np.mean(x[:n * CHUNK].reshape(n, CHUNK) ** 2, axis=1)), 80)) if n else 0.0


class Mouth:
    """Two workers: one prepares the next sentence while the other plays the current one, so there is no gap."""

    def __init__(self, on_words, warm=()):
        self.q, self.ready, self.gen, self.busy, self.last, self.said = queue.Queue(), queue.Queue(maxsize=2), 0, False, 0.0, ""
        self.on_words, self.warm_lines, self.audio, self.began, self.making = on_words, warm, None, 0.0, False
        self.voice = Voice()
        self.played = collections.deque(maxlen=3)  # [sound, when it began, when it was cut off]
        self.line, self.left, self.hold = [], [], lambda: False
        threading.Thread(target=self._make, daemon=True).start()
        threading.Thread(target=self._play, daemon=True).start()

    @property
    def speaking(self):
        return self.busy or self.making or not self.q.empty() or not self.ready.empty()

    def say(self, text):
        self.said = text
        parts = pieces(text, bool(self.voice.quick))
        for i, part in enumerate(parts):
            self.line.append((part, i == 0, i == len(parts) - 1))
            self.q.put((self.gen, *self.line[-1]))

    def hush(self):
        """The user started talking: go quiet at once, but remember the rest in case it was only a cough."""
        left = list(self.line)
        self.stop()
        self.left = left

    def resume(self):
        left, self.left = self.left, []
        if left and not self.line:
            for i, (part, first, last) in enumerate(left):
                self.line.append((part, first or i == 0, last))
                self.q.put((self.gen, *self.line[-1]))

    def mine(self, t):
        """The loudest each band of her voice was just before t: what the mic may be hearing of her."""
        out = np.zeros(4, np.float32)
        for sound, began, end in list(self.played):
            for back in (0.0, 0.08, 0.16, 0.24, 0.32, 0.40):
                at = t - back
                i = int((at - 0.08 - began) * RATE)
                if at < end and i + 1920 > 0 and i < len(sound):
                    out = np.maximum(out, power(sound[max(i, 0):i + 1920], RATE))
        return out

    def stop(self):
        self.gen += 1
        self.line, self.left = [], []
        if self.played:
            self.played[-1][2] = min(self.played[-1][2], time.time() + 0.1)

    def bands(self):
        """What Friday's own voice sounds like right now, for the blob."""
        a, i = self.audio, int((time.time() - self.began) * RATE)
        return bands(a[i:i + 1920], RATE, 300) if a is not None and i >= 0 else np.zeros(BANDS, np.float32)

    def echo(self, heard):
        """Most of what was heard is what Friday just said out loud."""
        words = [w for w in re.findall(r"[a-z0-9']+", heard.lower()) if len(w) > 2]
        mine = set(re.findall(r"[a-z0-9']+", self.said.lower()))
        return (self.speaking or time.time() - self.last < 4) and len(words) >= 2 and sum(w in mine for w in words) >= 0.7 * len(words)

    def _make(self):
        try:
            self.voice.load()
            self.voice.warm(self.warm_lines)
            log.info("voice ready")
            threading.Thread(target=self.voice.load_quick, daemon=True).start()
        except Exception:
            log.exception("local voice didn't load; using the online one")
        while True:
            gen, text, first, last = self.q.get()
            if gen != self.gen:
                continue
            self.making = True
            try:
                sound, words = self.voice.make(text)
            except Exception as e:
                log.warning("voice failed: %s", type(e).__name__)
                sound, words = None, spread(text, len(text) / 15)  # the words still show
            self.ready.put((gen, sound, words, first, last))
            self.making = False

    def _play(self):
        while True:
            gen, sound, words, first, last = self.ready.get()
            end = time.time() + 2.5
            while gen == self.gen and self.hold() and time.time() < end:  # never start over the top of the user
                time.sleep(0.03)
            if gen != self.gen:
                continue
            self.busy = True
            try:
                if sound is None:
                    self.on_words(words, time.time(), first, last)
                    continue
                def started(began):  # when the first sound really leaves the speaker
                    self.began, self.audio = began, sound
                    self.played.append([sound.astype(np.float32) * (32768 if sound.dtype.kind == "f" else 1), began, float("inf")])
                    self.on_words(words, began, first, last)

                play(sound if sound.dtype.kind == "f" else sound / 32768, lambda: gen != self.gen, started)
            except Exception:
                log.exception("speaking failed")
            finally:
                self.busy, self.last, self.audio = False, time.time(), None
                if gen == self.gen:
                    self.line = self.line[1:]


class Guess(threading.Thread):
    """Reads what was said so far in the background; thrown away if she keeps talking."""

    def __init__(self, how, frames, over=None):
        super().__init__(daemon=True)
        self.how, self.audio, self.out, self.over, self.done = how, frames.astype(np.float32) / 32768.0, None, over, None
        self.start()

    def run(self):
        ear = threading.Thread(target=self._over, daemon=True) if self.over else None
        try:
            if ear:
                ear.start()
                self._words()
                ear.join(0.3)
            else:
                self._words()
        except Exception:
            log.exception("reading speech failed")

    def _over(self):
        """Did it sound finished? None if that can't be told."""
        try:
            self.done = self.over(self.audio)
        except Exception:
            log.exception("turn check failed")

    def patience(self):
        """How long a silence means "your turn", from the words and the tone together."""
        text, done = self.out or "", self.done
        words = listen.finished(text)
        if len(text.split()) < 4 and (stops(text) or CANCEL.match(text) or YES.match(text) or NO.match(text)):
            return 0.35  # "stop", "yes", "no": never a wait
        if listen.HANGING.search(text):
            return 2.8  # "and then, um...": leave time to think
        if done is None:
            return 0.6 if words else 1.6
        if words and done > 0.5:
            return 0.35  # a whole sentence, said like one: answer straight away
        if words:
            return 0.85
        return 0.9 if done > 0.85 else 1.6

    def _words(self):
        try:
            self.out = self.how(self.audio)
        except Exception:
            log.exception("reading speech failed")

    def ready(self):
        return not self.is_alive()

    def text(self):
        self.join()
        return self.out


class Ears(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True)
        self.app, self.open, self.heard_at, self.listen_now, self.record, self.model = app, False, 0.0, False, None, None
        self.http, self.rest = httpx.Client(timeout=4), {}
        self.barge, self.talking, self.slept, self.strict, self.near = Barge(), False, 0.0, False, 0.0
        self.over = None
        self.beat, self.gen, self.runner, self.started = time.time(), 0, self, False  # beat: the last time the listening loop was seen alive
        self.strict_echo, self.live_at = False, 0.0
        self.who, self.crowd = None, 0.0  # the voice that woke her; how much other talk there is around it
        self.voice, self.voice_at, self.floor = np.zeros(BANDS, np.float32), 0.0, 200.0

    def load(self):
        self.vad = listen.Vad()
        self.model = listen.Listener()
        try:
            self.over = turn.Turn()
            self.over(np.zeros(SR, np.float32))
        except Exception:  # without it she goes by the words alone, as before
            log.exception("turn model didn't load")
            self.over = None

    def hear(self, audio):
        """What was said, read on this PC."""
        return self.model(listen.closest(audio) if self.crowd > 0.25 else audio)

    def hear_wake(self, audio):
        """Asleep, she only looks for "Hey Friday", at the start and the end of what was said; the rest of the talk in the room isn't read at all."""
        piece, self.crowd = int(2.6 * SR), 1.0
        if len(audio) <= 2 * piece:
            return self.hear(audio)
        for part in (audio[-piece:], audio[:piece]):
            if (STRICT if self.strict else WAKE).search(self.hear(part)):
                return self.hear(audio[-12 * SR:])
        return ""

    def read(self, audio):
        """What Pookie asked. Read on this PC; only if that finds no words at all (pure Hindi, say) does the clip go to the free online listener.
        Never used for room talk, only after the wake phrase, a click, or in a conversation."""
        text = self.hear(audio)
        if text or len(audio) < 1.5 * SR:
            return text
        loud = audio / max(float(np.abs(audio).max()), 0.02) * 0.9  # laptop mics are quiet
        f = io.BytesIO()
        with wave.open(f, "wb") as w:
            w.setparams((1, 2, SR, 0, "NONE", ""))
            w.writeframes((loud * 32767).astype(np.int16).tobytes())
        models = ("whisper-large-v3-turbo", "whisper-large-v3")
        for model in [m for m in models if self.rest.get(m, 0) < time.time()] or models[1:]:  # one that just failed gets a minute off
            try:
                r = self.http.post(ENV.get("FREELLM_URL", "http://localhost:31415").replace("localhost", "127.0.0.1") + "/v1/audio/transcriptions",
                                   headers={"Authorization": f"Bearer {ENV.get('FREELLM_KEY', '')}"}, data={"model": model, "prompt": NAMES},
                                   files={"file": ("voice.wav", f.getvalue(), "audio/wav")})
                if r.status_code == 200:
                    text = re.sub(r"\s+", " ", r.json()["text"]).strip()
                    return re.sub(r"\b(open|play|search|close)([A-Z])", r"\1 \2", text, flags=0) if text[:1].islower() else re.sub(r"\b(Open|Play|Search|Close)([A-Z])", r"\1 \2", text)
                self.rest[model] = time.time() + 60
                log.warning("%s: %s", model, r.status_code)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                log.warning("%s: %s", model, type(e).__name__)
        return ""

    def restart(self):
        """The watchdog found the loop dead or stuck: a fresh loop takes over; the old one retires if it ever wakes up."""
        self.gen += 1
        self.beat = time.time()
        self.runner = threading.Thread(target=self.run, daemon=True)
        self.runner.start()

    def run(self):
        gen = self.gen
        if not self.started:
            try:
                self.load()
            except Exception:
                log.exception("speech model failed to load")
                self.app.show("My ears didn't start.", "you can still click me and type", 15)
                return
            voice_id.ensure_model()
            log.info("ears ready")
            self.app.ready()
            self.started = True
        while gen == self.gen:
            self.beat = time.time()
            try:
                # A queue, so words spoken while Whisper is busy with the last sentence aren't lost.
                q = queue.Queue(maxsize=375)  # 30 s

                def got(data, *_):
                    if self.mic_fails:
                        log.info("the microphone is back")
                        self.mic_fails = 0
                    m = self.app.mouth
                    self.voice, self.voice_at = bands(data[:, 0], SR, max(self.floor, 120)), time.time()
                    if not q.full():
                        now = time.time()
                        echoing = m.speaking or now - m.last < 0.5
                        q.put((data[:, 0].copy(), echoing, m.mine(now) if echoing else None))

                with AUDIO:
                    mic = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=CHUNK, callback=got)
                    mic.start()
                try:
                    self._loop(lambda: q.get(timeout=2))
                finally:
                    with AUDIO:
                        mic.close(ignore_errors=True)
            except Exception:
                self.mic_fails += 1
                log.info("the microphone went away (the laptop slept, or it was unplugged); trying again (%d)", self.mic_fails)
                self.app.set_state("off")
                self.beat = time.time()
                if self.mic_fails == 2:  # one drop is mended quietly; twice in a row is worth saying
                    self.app.show("I can't reach the microphone.", "I keep trying; check it is plugged in", 10)
                    self.app.mouth.say("I can't reach the microphone, Pookie. I'll keep trying.")
                time.sleep(0.7 if self.mic_fails < 5 else 5)

    def _loop(self, read):
        pre, noise, gen = collections.deque(maxlen=18), 200.0, self.gen
        while gen == self.gen:
            c, echoing, mine = read()
            self.beat = time.time()
            if self.record is not None:  # learning the owner's voice
                self.record.append(c)
                continue
            if not SETTINGS["listening"] and not self.listen_now or getattr(self.app, "in_call", False):  # on a call the microphone is WhatsApp's, and nothing the other person says is a command
                pre.clear()
                self.app.idle("off")
                continue
            lv, speech = level(c), self.vad(c)
            if self.listen_now and not echoing:
                self.listen_now = False
                self.wake()
                self.app.set_state("listening")
                self.take(read, [*pre, c][-7:], noise, direct=True, wait=6)
                pre.clear()
            elif (self.barge.over(c, mine) and speech > 0.5 and lv > 0.45 * self.near) if echoing else speech > 0.5 and lv > max(60, 0.3 * self.near if self.open else 0):
                awake = self.app.pending is not None or self.app.agent.busy and not self.app.agent.stop_flag or self.open
                if echoing and self.who is not None:  # somebody talks over her: only Pookie may stop her, not a friend or a video
                    frames = [*pre, c]
                    if not self._mine(read, frames):
                        pre.clear()
                        continue
                    pre.clear()
                    pre.extend(frames)
                if echoing:  # talking over her: she stops first and works out what was said after
                    self.app.mouth.hush()
                    log.info("went quiet: someone is talking")
                if awake and not self.app.agent.busy:
                    self.app.set_state("listening")
                self.strict_echo = echoing  # while she was speaking: only "Friday ..." or a bare stop word counts (see judge)
                took = self.take(read, ([*pre] if self.who is not None else [*pre, c]) if echoing else [*pre, c][-7:], noise, direct=awake, wait=0)
                self.strict_echo = False
                if took:
                    self.app.mouth.left, self.barge.false = [], 0
                elif echoing:
                    self.barge.mistaken()
                    self.app.mouth.resume()
                pre.clear()
            else:
                pre.append(c)
                if not echoing:
                    self.barge.quiet(c)
                    self.barge.false = 0
                    noise = self.floor = min(noise * 0.97 + lv * 0.03, 1500)
                if AWAKE_MOST and self.open and time.time() - self.heard_at > AWAKE_MOST:
                    self.sleep()
                self.app.idle("awake" if self.open else "idle")

    def wake(self, frames=()):
        """Open a conversation: everything said is for Friday, with no wake phrase, until "stop"."""
        if len(frames):
            self.near = loudness(frames)
            self._follow(np.concatenate([np.asarray(f, np.float32) for f in frames]) / 32768.0)
        elif self.who is None:  # woken by a click
            self.who = voice_id.usual()
        self.open, self.heard_at = True, time.time()

    def _follow(self, audio):
        """Follow the voice that said "Hey Friday": only those two words count, not the friends talking before and after."""
        try:
            cut = self.model.where(audio[-8 * SR:], WAKE)
            v = voice_id.embed(cut) if cut is not None else None
        except Exception:
            log.exception("voice check failed")
            return
        usual = voice_id.usual()
        if v is None:
            self.who = usual if usual is not None else self.who
            return
        voice_id.woke_by(v)
        if usual is not None and float(usual @ v) > 0.35:  # it's Pookie: what she knows of the voice from before makes it surer
            v = usual * 0.6 + v * 0.4
            v /= np.linalg.norm(v)
        self.who = v

    def _voice(self, audio):
        """A fingerprint of the voice in this clip: only its loud parts, so people further away don't blur it."""
        n = len(audio) // CHUNK
        x = audio[:n * CHUNK].reshape(n, CHUNK)
        loud = np.sqrt(np.mean(x ** 2, axis=1))
        x = x[loud > 0.3 * np.percentile(loud, 90)].reshape(-1)
        return voice_id.embed(x[-6 * SR:]) if len(x) > 0.6 * SR else None

    def _same(self, audio):
        """How much this sounds like the one who said "Hey Friday" (1 = the same voice); None when it can't be told."""
        if self.who is None:
            return None
        try:
            v = self._voice(audio)
        except Exception:
            log.exception("voice check failed")
            return None
        if v is None:
            return None
        score = float(self.who @ v)
        if score > 0.55:  # surely them: learn a little more of this voice
            self.who = self.who * 0.8 + v * 0.2
            self.who /= np.linalg.norm(self.who)
        return score

    def sleep(self):
        self.who = None
        self.open, self.listen_now, self.slept = False, False, time.time()

    def _mine(self, read, frames):
        """Listen a moment longer while she keeps talking: is it the voice she follows?"""
        for n in range(14):  # at most 1.1 s; usually decided after 0.6 s
            if n >= 4 and n % 2 == 0:
                loud = [f for f in frames[-12:] if level(f) > 0.3 * self.near]
                if len(loud) >= 8:
                    score = float(self.who @ voice_id.embed(np.concatenate(loud).astype(np.float32) / 32768.0))
                    if score > 0.26:
                        return True
                    if n >= 8:
                        return False
            c = read()[0]
            self.vad(c)
            frames.append(c)
        return False

    def take(self, *a, **k):
        self.talking = k["direct"] and not k["wait"]  # an answer that is ready waits until the user has finished
        try:
            return self._take(*a, **k)
        finally:
            self.talking = False

    def _take(self, read, frames, noise, direct, wait):
        """Record until the sentence is really over, then decide whether it was meant for Friday."""
        heard = last = checked = 0.0  # seconds of audio, not the clock: the queue may be catching up
        voiced, guess, spot, start, turn, others, mine_until, far, early = wait == 0, None, None, 0, 0.0, 0, 0.0, 0, False
        live, self.live_at, echo_now = None, 0.0, False
        while heard < (25 if direct else 60):
            got = read()
            c, echo_now = got[0], got[1]
            self.beat = time.time()
            heard += CHUNK / SR
            frames.append(c)
            if self.vad(c) > 0.4 and (not direct or level(c) > 0.3 * self.near):  # talk further away (a video, other people) doesn't count as Pookie
                last, voiced, guess, early = heard, True, None, False
            elif direct and self.vad.last > 0.4:
                far += 1
            pause = heard - last
            if direct and self.who is not None and heard - turn > 0.8 and heard > 2.4 and pause < 0.5:
                turn = heard  # every now and then: is this still the same person?
                score = self._same(np.concatenate(frames[-19:]).astype(np.float32) / 32768.0)
                others = others + 1 if score is not None and score < 0.16 else 0
                if not others:
                    mine_until = heard
                elif others >= 2:  # a friend has been talking for a while: what Pookie said is finished
                    frames = frames[:max(len(frames) - int((heard - mine_until) * SR / CHUNK) + 4, 8)]
                    log.info("somebody else is talking now")
                    guess = None
                    break
            if not direct:  # a video that never stops talking: look for "Hey Friday" while it goes on
                if spot and spot.ready():
                    if (STRICT if self.strict else WAKE).search(spot.out or ""):
                        self.wake(frames[start:])
                        self.app.mouth.stop()
                        self.app.set_state("listening")
                        log.info("woke in the middle of other talk")
                        frames, direct, heard, last, guess, spot, turn, mine_until = frames[start:], True, 0.0, 0.0, None, None, 0.0, 0.0
                        continue
                    spot = None
                if not spot and heard - checked > 1.0 and heard > 1.6 and pause < 0.6:
                    checked, start = heard, max(len(frames) - 33, 0)
                    self.crowd = 1.0
                    spot = Guess(self.hear, np.concatenate(frames[start:]))
            if direct and voiced and heard - self.live_at >= 1.0 and not echo_now and pause < 0.5 and not (live and live.is_alive()):
                self.live_at = heard
                live = threading.Thread(target=self._live, args=(np.concatenate(frames[-110:]),), daemon=True)  # the last ~9 s
                live.start()
            if voiced and guess is None and pause > (0.3 if direct else 0.6):  # start reading the words during the pause, not after it
                guess = Guess(self.read if direct else self.hear_wake, np.concatenate(frames), self.over if direct else None)
            if voiced and guess and direct and not early and guess.ready() and guess.out and (self.who is None or mine_until > 0) and not echoing_now(self):
                early = True  # the words are known before the silence has proved the sentence is over: the model starts on them now
                said = guess.out
                call = WAKE.search(said)
                self.app.prefetch((said[call.end():] if call else said).strip(" ,.!?-"))
            if voiced and guess and direct and pause > 0.85:
                guess.join()  # the laptop is busy: wait for the words here, or the next sentence would run into this one
            if voiced and guess and guess.ready() and pause > (guess.patience() if direct else 0.6):
                break
            if voiced and not direct and pause > 1.0:
                break
            if not voiced and heard > wait:
                return
        self.crowd = max(self.crowd * 0.7, min(far / max(len(frames), 1) * 2, 1.0))
        return self.judge(np.concatenate(frames).astype(np.float32) / 32768.0, direct, guess and guess.text())

    def _live(self, audio):
        """What was said so far, for the words bar. Only for the conversation, read on this PC."""
        try:
            text = self.hear(audio.astype(np.float32) / 32768.0)
            if text:
                self.app.live(text)
        except Exception:
            log.exception("live words failed")

    asking = False
    mic_fails = 0

    def _is_that_you(self, audio, direct, text):
        """A close voice match: ask once, and treat what was said as Pookie's only after a yes."""
        try:
            log.info("voice is close: asking if it is Pookie")
            if self.app.confirm("Pookie, is that you?"):
                self.judge(audio, direct, text, vouched=True)
            else:
                log.info("not Pookie: ignored")
        finally:
            self.asking = False

    def judge(self, audio, direct, text=None, vouched=False):
        began = time.time()
        if len(audio) < 0.35 * SR:
            return
        text = (self.read(audio) if direct else self.hear_wake(audio)) if text is None else text
        if not direct and not (STRICT if self.strict else WAKE).search(text):
            return
        if not vouched and not stops(WAKE.sub("", text, count=1)):  # anyone may make her stop
            who = voice_id.verdict(audio)
            if who == "no":
                log.info("ignored: not the owner's voice")
                return
            if who == "maybe":  # close but not sure: ask, and carry on only if Pookie says yes
                if not self.asking:
                    self.asking = True
                    threading.Thread(target=self._is_that_you, args=(audio, direct, text), daemon=True).start()
                return
        call, sure = WAKE.search(text), False
        woke = not direct or call is not None
        if not woke and self.slept > began - len(audio) / SR - 1:  # put to sleep while this was being said
            return
        rest = (text[call.end():] if call else text).strip(" ,.!?-") if woke else text  # whatever was said before "Hey Friday" wasn't for her
        if not stops(rest) and self.app.mouth.echo(text):
            return
        if self.strict_echo and not (vouched or call or addressed(text) or stops(rest) or voice_id.is_owner(audio)):  # she was speaking: she stops for Pookie's own voice, or for her name; other voices and her own echo don't stop her, and she carries on
            log.info("ignored while speaking: not Pookie's voice and not addressed to Friday")
            return
        if not direct and rest:  # she woke up and there is more: read it properly
            better = text
            rest = WAKE.sub("", better, count=1).strip(" ,.!?-") or rest
        if not woke and not stops(rest):  # in a conversation she follows the voice that woke her
            score = self._same(audio)
            if score is not None:
                log.info("voice match %.2f", score)
                if score < 0.28:
                    return
                sure = True
            elif self.who is None:  # nobody to follow yet (woken by a click): whoever speaks first
                self.who = self._voice(audio)
        loud = audio * 32768
        if woke:
            sure = True
            self.wake([loud])
        if not rest or NOISE.match(rest):
            if woke:
                self.app.mouth.stop()
                self.app.greet()
            return woke
        if FILLER.match(rest) and not self.app.pending:
            return
        self.heard_at = time.time()
        self.near = 0.7 * self.near + 0.3 * loudness([loud])  # how loud Pookie is from where they are now
        log.info("heard %d words (%s), %.1f s after the pause", len(rest.split()), "wake phrase" if woke else "conversation", time.time() - began)
        self.app.live(rest)
        self.app.heard(rest, woke, sure)
        return True


def learn(ears, on_line):
    """Record the four lines (normal, quiet, far, noisy), one by one, and save the voiceprint. Returns True if it worked."""
    clips = []
    for i, (how, line) in enumerate(voice_id.CONDITIONS):
        on_line(i, line, how)
        time.sleep(0.4)
        ears.record = []
        end, spoke, last = time.time() + 14, False, time.time()
        while time.time() < end:
            time.sleep(0.1)
            tail = ears.record[-2:]
            if tail and level(np.concatenate(tail)) > 450:
                spoke, last = True, time.time()
            if spoke and time.time() - last > 1.4:
                break
        audio = np.concatenate(ears.record or [np.zeros(1, np.int16)]).astype(np.float32) / 32768.0
        ears.record = None
        if not spoke or len(audio) < 1.5 * SR:
            return False
        clips.append(audio)
    voice_id.enroll(clips)
    return True
