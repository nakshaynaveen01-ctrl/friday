"""Friday's voice. Kokoro (82M, Apache 2.0) runs on this PC, so there is no internet wait, and it says exactly when each word is spoken.
Languages it can't speak fall back to the online Edge voice."""
import asyncio
import re
import threading
import time

import numpy as np

from common import DATA, SETTINGS, log, plugged_in

REPO = "onnx-community/Kokoro-82M-v1.0-ONNX-timestamped"
RATE = 24000


class Voice:
    def __init__(self):
        self.session, self.cache, self.lock, self.quick, self.slow = None, {}, threading.Lock(), None, 0

    def load(self):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from kokoro_onnx.tokenizer import Tokenizer

        def get(name):
            try:
                return hf_hub_download(REPO, name, local_files_only=True)  # no internet check once it is here
            except Exception:
                return hf_hub_download(REPO, name)

        o = ort.SessionOptions()
        o.intra_op_num_threads = 8
        s = ort.InferenceSession(get("onnx/model_fp16.onnx"), o, providers=["CPUExecutionProvider"])
        self.styles = {k: np.fromfile(get(f"voices/{v}.bin"), np.float32).reshape(-1, 1, 256) for k, v in (("en-us", "af_heart"), ("hi", "hf_alpha"))}
        self.words = Tokenizer()
        self.session = s

    def load_quick(self):
        """The same voice on the graphics chip, half the wait (see gpu_voice.py). Without it, or on the battery, nothing changes."""
        import onnxruntime as ort

        file = DATA / "voice-gpu.onnx"
        if not file.exists() or "WebGpuExecutionProvider" not in ort.get_available_providers() or not plugged_in():
            return
        try:
            o = ort.SessionOptions()
            o.log_severity_level = 3
            s = ort.InferenceSession(str(file), o, providers=["WebGpuExecutionProvider", "CPUExecutionProvider"])
            for text in ("Sure.", "No way, finally!", "Okay, that one is on your calendar.", "Honestly, I'd test it with five people first, and then decide."):
                self._local(text, "en-us", s)  # the first run of each size is slow: get it over with now
            self.quick = s
            log.info("voice runs on the graphics chip")
        except Exception as e:
            log.warning("graphics chip not used for the voice: %s", type(e).__name__)

    def warm(self, lines):
        for t in lines:
            self.cache[t] = self.make(t)

    def make(self, text):
        """(sound, [(second, word), ...])"""
        if text in self.cache:
            return self.cache[text]
        hindi = bool(re.search(r"[ऀ-ॿ]", text))
        if self.session and not re.search(r"[^\x00-ɏऀ-ॿ -⁯₠-₿]", re.sub(r"[\U0001f000-\U0001ffff☀-➿️]", "", text)):
            try:
                lang = "hi" if hindi else "en-us"
                if self.quick and plugged_in():
                    began = time.time()
                    try:
                        out = self._local(text, lang, self.quick)
                        self.slow = self.slow + 1 if time.time() - began > 1.5 + len(text) / 60 else 0
                        if self.slow >= 3:  # a game or a video editor needs the chip
                            log.info("the graphics chip is busy; the voice moves back to the processor")
                            self.quick = None
                        return out
                    except Exception as e:
                        log.warning("graphics voice failed: %s", type(e).__name__)
                        self.quick = None
                return self._local(text, lang)
            except Exception as e:
                log.warning("local voice failed: %s", type(e).__name__)
        sound = asyncio.run(asyncio.wait_for(self._online(text), 12))
        return sound, spread(text, len(sound) / RATE)

    def _local(self, text, lang, session=None):
        clean = re.sub(r"[\U0001f000-\U0001ffff☀-➿️*_#`]", "", text).strip()
        with self.lock:
            known = self.words.known(self.words.phonemize(clean, lang))[:500]
            ids = self.words.tokenize(known)
            if not ids:
                return np.zeros(1, np.int16), [(0.0, w) for w in clean.split()]
            for nudge in (0, 2, 5, 9):  # the small (fp16) model overflows on a rare phrase; a neighbouring style doesn't
                wave, dur = (session or self.session).run(None, {"input_ids": np.array([[0, *ids, 0]], np.int64), "style": self.styles[lang][min(len(ids) + nudge, 509)],
                                                    "speed": np.array([1.12], np.float32)})
                if np.isfinite(wave).all() and np.isfinite(dur).all():
                    break
            else:
                raise ValueError("no sound")
        wave, dur = wave.ravel(), dur.ravel()
        at = np.concatenate([[0], np.cumsum(dur)]) * (len(wave) / RATE / dur.sum())  # when each sound begins
        starts = [at[i + 1] for i, p in enumerate(known) if p != " " and (i == 0 or known[i - 1] == " ")]
        cut = max(starts[0] - 0.03, 0)  # the model opens with almost half a second of silence
        wave = wave[int(cut * RATE):]
        shown = clean.split()
        if len(starts) == len(shown):
            words = [(s - cut, w) for s, w in zip(starts, shown)]
        else:  # "1,200" is spoken as several words
            with self.lock:
                sizes = np.array([len(self.words.phonemize(w, lang).strip()) or 1 for w in shown], float)
            spots = np.concatenate([[0], np.cumsum(sizes)[:-1]]) / sizes.sum() * len(known)
            heads = np.array([i for i, p in enumerate(known) if p != " " and (i == 0 or known[i - 1] == " ")])
            words = []
            for s, w in zip(spots, shown):
                near = heads[np.argmin(np.abs(heads - s))]
                words.append((at[int(near if abs(near - s) <= 2 else min(s, len(known) - 1)) + 1] - cut, w))
        return (np.clip(wave, -1, 1) * 32767).astype(np.int16), words

    @staticmethod
    async def _online(text):
        import edge_tts
        import miniaudio

        out = b""
        async for c in edge_tts.Communicate(text, SETTINGS["voice"], rate="+8%").stream():
            if c["type"] == "audio":
                out += c["data"]
        return np.asarray(miniaudio.decode(out, nchannels=1, sample_rate=RATE).samples, np.int16)


def spread(text, seconds):
    """Without word timings: share the time out by word length."""
    words, total, t = text.split(), max(len(text), 1), 0.0
    out = []
    for w in words:
        out.append((t, w))
        t += seconds * (len(w) + 1) / total
    return out


def pieces(text, quick=False):
    """Sentences, with the first one cut at a natural breath so she starts talking sooner; the rest is prepared while she speaks."""
    text = re.sub(r"\s*[—–]\s*", ", ", text.strip())
    out = []
    for p in (p for p in re.split(r"(?<=[.!?।])\s+", text) if p):
        most = 34 if not out else 90
        if not out and not quick and 30 < len(p):  # a short opening ("Honestly,") is ready sooner; what follows is made while it plays, so it may be at most about twice as long
            m = re.search(r"[,;:]\s", p[7:34])
            if m and len(p) - (7 + m.end()) <= 2.6 * (7 + m.end()) + 12:
                out.append(p[:7 + m.end()].strip())
                p = p[7 + m.end():].strip()
                most = 90
        while len(p) > most + 12:
            m = re.search(r"[,;:]\s", p[12:most + 12])
            start = 12
            if not m:
                m, start = re.search(r"\s(?=(?:and|but|so|because|which|while|with|from|for|that|to|in|at|on|by) )", p[16:most + 12]), 16
            if not m:
                break
            cut = start + m.end()
            out.append(p[:cut].strip())
            p, most = p[cut:].strip(), 90
        out.append(p)
    return out
