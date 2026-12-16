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

import voice_id
from barge import Barge, power
from blob import BANDS, bands
from common import ENV, ROOT, SETTINGS, SR, log
from tts import RATE, Voice, pieces, spread

CHUNK = 1280  # 80 ms
_F = r"(friday|fridays|fri day|fryday|freeday|frida|friede?y|friday's)"
WAKE = re.compile(rf"\b((wake|woke|make|walk|week|wait|we'?ll|break) ?(up|of|a|cup)|wake|hey|hay|hi|hello|ok|okay)\W+{_F}\b\W*|\b{_F}\W+wake ?up\b\W*"
                  rf"|^\W*{_F}\W+(?=(open|play|pause|search|find|show|tell|what|who|when|where|how|can|could|check|read|send|remind|close|call|stop|turn)\b)"
                  rf"|^\W*(a|eh|ay|they|high|hate|say|and)\W+{_F}\b\W*|^\W*friday\W*$", re.I)
NAMES = "Friday, Pookie, Zenith Club, dashcam, Alibaba, NFC wristband, Tetr, Eve, Nifty, WhatsApp, YouTube, Instagram, Vercel, Canva."
try:  # people and projects she talks about, from the private second brain
    NAMES += " " + re.search(r"^Names:(.+)$", (ROOT / "memory" / "pookie-second-brain.md").read_text("utf-8"), re.M).group(1).strip()
except (OSError, AttributeError):
    pass
# "stop" ends the conversation; "cancel" only drops what she is doing
STOP = re.compile(r"^\W*((okay|ok|hey)\W+)?(friday\W+)?(stop(\W+(it|that|now|stop|listening))*|go to sleep|that's all|that is all|goodbye|bye bye)(\W+friday)?\W*$", re.I)
CANCEL = re.compile(r"^\W*(friday\W+)?(cancel( that| it)?|quiet|be quiet|shut up|enough|never ?mind|leave it)(\W+friday)?\W*$", re.I)
FILLER = re.compile(r"^\W*(ok\w{0,3}|hmm+|uh+|um+|ah+|oh+|yeah|right|so|and|mm+|huh)\W*$", re.I)
AWAKE_MOST = 30 * 60  # seconds without a word before an open conversation closes itself, so the mic is never left open overnight
YES = re.compile(r"^\W*(yes|yeah|yep|yup|ya|haan?|sure|go ahead|do it|okay|ok|send it|yes please|yes do it)(\W+(friday|please))?\W*$", re.I)
NO = re.compile(r"^\W*(no|nope|nah|don't|do not|cancel|stop|nahi|wait)\b", re.I)
NOISE = re.compile(r"^\W*(thank you|thanks for watching|you|bye|\[.*\]|\(.*\))?\W*$", re.I)  # what Whisper invents from silence


def level(c):
    return float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))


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
        parts = pieces(text)
        for i, part in enumerate(parts):
            self.line.append((part, i == 0, i == len(parts) - 1))
            self.q.put((self.gen, *self.line[-1]))

    def hush(self):
        """The user started talking: go quiet at once, but remember the rest in case it was only a cough."""
        self.left = list(self.line)
        self.stop()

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
        self.line = []
        if self.played:
            self.played[-1][2] = min(self.played[-1][2], time.time() + 0.1)
        if self.busy:
            sd.stop()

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
            end = time.time() + 8
            while gen == self.gen and self.hold() and time.time() < end:  # never start over the top of the user
                time.sleep(0.03)
            if gen != self.gen:
                continue
            self.busy = True
            try:
                if sound is None:
                    self.on_words(words, time.time(), first, last)
                    continue
                sd.play(sound, RATE, latency="low")
                self.began = time.time() + sd.get_stream().latency  # when the first sound really leaves the speaker
                self.audio = sound
                self.played.append([sound.astype(np.float32) * (32768 if sound.dtype.kind == "f" else 1), self.began, float("inf")])
                self.on_words(words, self.began, first, last)
                sd.wait()
            except Exception:
                log.exception("speaking failed")
            finally:
                self.busy, self.last, self.audio = False, time.time(), None
                if gen == self.gen:
                    self.line = self.line[1:]


class Guess(threading.Thread):
    """Reads what was said so far in the background; thrown away if she keeps talking."""

    def __init__(self, how, frames):
        super().__init__(daemon=True)
        self.how, self.audio, self.out = how, frames.astype(np.float32) / 32768.0, None
        self.start()

    def run(self):
        try:
            self.out = self.how(self.audio)
        except Exception:
            log.exception("reading speech failed")

    def text(self):
        self.join()
        return self.out


class Ears(threading.Thread):
    def __init__(self, app):
        super().__init__(daemon=True)
        self.app, self.open, self.heard_at, self.listen_now, self.record, self.model = app, False, 0.0, False, None, None
        self.http = httpx.Client(timeout=4)
        self.barge, self.talking = Barge(), False
        self.voice, self.voice_at, self.floor = np.zeros(BANDS, np.float32), 0.0, 200.0

    def load(self):
        import onnx_asr
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 8
        opts.enable_cpu_mem_arena = False  # 300 MB instead of 750
        self.model = onnx_asr.load_model("whisper-base", quantization="int8", providers=["CPUExecutionProvider"], sess_options=opts)

    def hear(self, audio):
        audio = np.concatenate([audio, np.zeros(SR // 3, np.float32)])
        return re.sub(r"\s+", " ", self.model.recognize(audio, sample_rate=SR, language="en")).strip()

    def read(self, audio):
        """What she asked, by Whisper large through FreeLLMAPI (free, under a second, good with accents and Hinglish). Offline: the small model.
        Only used after the wake phrase, a click, or in a conversation, so room talk never leaves this PC."""
        loud = audio / max(float(np.abs(audio).max()), 0.02) * 0.9  # laptop mics are quiet
        f = io.BytesIO()
        with wave.open(f, "wb") as w:
            w.setparams((1, 2, SR, 0, "NONE", ""))
            w.writeframes((loud * 32767).astype(np.int16).tobytes())
        for model in ("whisper-large-v3-turbo", "whisper-large-v3"):
            try:
                r = self.http.post(ENV.get("FREELLM_URL", "http://localhost:31415").replace("localhost", "127.0.0.1") + "/v1/audio/transcriptions",
                                   headers={"Authorization": f"Bearer {ENV.get('FREELLM_KEY', '')}"}, data={"model": model, "prompt": NAMES},
                                   files={"file": ("voice.wav", f.getvalue(), "audio/wav")})
                if r.status_code == 200:
                    text = re.sub(r"\s+", " ", r.json()["text"]).strip()
                    return re.sub(r"\b(open|play|search|close)([A-Z])", r"\1 \2", text, flags=0) if text[:1].islower() else re.sub(r"\b(Open|Play|Search|Close)([A-Z])", r"\1 \2", text)
                log.warning("%s: %s", model, r.status_code)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                log.warning("%s: %s", model, type(e).__name__)
        return self.hear(audio)

    def run(self):
        try:
            self.load()
        except Exception:
            log.exception("speech model failed to load")
            self.app.show("My ears didn't start.", "you can still click me and type", 15)
            return
        voice_id.ensure_model()
        log.info("ears ready")
        self.app.ready()
        while True:
            try:
                # A queue, so words spoken while Whisper is busy with the last sentence aren't lost.
                q = queue.Queue(maxsize=375)  # 30 s

                def got(data, *_):
                    m = self.app.mouth
                    self.voice, self.voice_at = bands(data[:, 0], SR, max(self.floor, 120)), time.time()
                    if not q.full():
                        now = time.time()
                        echoing = m.speaking or now - m.last < 0.5
                        q.put((data[:, 0].copy(), echoing, m.mine(now) if echoing else None))

                with sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=CHUNK, callback=got):
                    self._loop(lambda: q.get(timeout=5))
            except Exception:
                log.exception("microphone error")
                self.app.set_state("off")
                time.sleep(5)

    def _loop(self, read):
        pre, noise = collections.deque(maxlen=18), 200.0
        while True:
            c, echoing, mine = read()
            if self.record is not None:  # learning the owner's voice
                self.record.append(c)
                continue
            if not SETTINGS["listening"] and not self.listen_now:
                pre.clear()
                self.app.idle("off")
                continue
            lv = level(c)
            if self.listen_now and not echoing:
                self.listen_now = False
                self.wake()
                self.app.set_state("listening")
                self.take(read, [*pre, c][-7:], noise, direct=True, wait=6)
                pre.clear()
            elif self.barge.over(c, mine) if echoing else lv > max(noise * 3, 260):
                awake = self.app.pending is not None or self.app.agent.busy or self.open
                if echoing:  # talking over her: she stops first and works out what was said after
                    self.app.mouth.hush()
                    log.info("went quiet: someone is talking")
                if awake and not self.app.agent.busy:
                    self.app.set_state("listening")
                if self.take(read, [*pre, c] if echoing else [*pre, c][-7:], noise, direct=awake, wait=0):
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
                if self.open and time.time() - self.heard_at > AWAKE_MOST:
                    self.sleep()
                self.app.idle("awake" if self.open else "idle")

    def wake(self):
        """Open a conversation: everything said is for Friday, with no wake phrase, until "stop"."""
        self.open, self.heard_at = True, time.time()

    def sleep(self):
        self.open = False

    def take(self, *a, **k):
        self.talking = k["direct"] and not k["wait"]  # an answer that is ready waits until the user has finished
        try:
            return self._take(*a, **k)
        finally:
            self.talking = False

    def _take(self, read, frames, noise, direct, wait):
        """Record until a pause, then decide whether it was meant for Friday."""
        heard = last = 0.0  # seconds of audio, not the clock: the queue may be catching up
        voiced, bar, guess = wait == 0, max(noise * 1.6, 200), None
        while heard < 40:
            c = read()[0]
            heard += CHUNK / SR
            frames.append(c)
            if level(c) > bar:
                last, voiced, guess = heard, True, None
            if voiced and guess is None and heard - last > 0.22:  # start reading her words during the pause, not after it
                guess = Guess(self.read if direct else self.hear, np.concatenate(frames))
            if voiced and heard - last > (1.0 if direct else 0.6):
                break
            if not voiced and heard > wait:
                return
        return self.judge(np.concatenate(frames).astype(np.float32) / 32768.0, direct, guess and guess.text())

    def judge(self, audio, direct, text=None):
        began = time.time()
        if len(audio) < 0.35 * SR:
            return
        text = (self.read(audio) if direct else self.hear(audio)) if text is None else text
        if not direct and not WAKE.search(text):
            return
        if not voice_id.is_owner(audio):
            log.info("ignored: not the owner's voice")
            return
        woke = not direct or WAKE.search(text) is not None
        rest = WAKE.sub("", text, count=1).strip(" ,.!?-") if woke else text
        if self.app.mouth.echo(text):
            return
        if not direct and rest:  # she woke up and there is more: read it properly
            better = self.read(audio)
            rest = WAKE.sub("", better, count=1).strip(" ,.!?-") or rest
        if woke:
            self.wake()
        if not rest or NOISE.match(rest):
            if woke:
                self.app.mouth.stop()
                self.app.greet()
            return woke
        if FILLER.match(rest) and not self.app.pending:
            return
        self.heard_at = time.time()
        log.info("heard %d words (%s), %.1f s after the pause", len(rest.split()), "wake phrase" if woke else "conversation", time.time() - began)
        self.app.heard(rest, woke)
        return True


def learn(ears, on_line):
    """Record the three lines, one by one, and save the voiceprint. Returns True if it worked."""
    clips = []
    for i, line in enumerate(voice_id.LINES):
        on_line(i, line)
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
