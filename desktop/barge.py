"""Hears the user start talking while Friday is speaking, without mistaking her own voice in the microphone for them.

She knows exactly what she is playing, so she learns how loud that comes back through the mic in four bands (low to high).
Anything clearly louder than that, for about a quarter of a second, is someone talking over her."""
import collections
import time

import numpy as np

from common import SETTINGS, SR

EDGES = ((200, 500), (500, 1000), (1000, 2000), (2000, 4000))


def power(x, rate):
    x = np.asarray(x, np.float32)
    if len(x) < 256:
        return np.zeros(4, np.float32)
    p, hz = np.abs(np.fft.rfft(x * np.hanning(len(x)))) / len(x), np.fft.rfftfreq(len(x), 1 / rate)
    return np.array([np.sqrt(np.sum(p[(hz >= a) & (hz < b)] ** 2)) for a, b in EDGES], np.float32)


class Barge:
    def __init__(self):
        g = SETTINGS.get("echo")
        self.gain = np.array(g, np.float32) if g and len(g) == 4 else None
        self.first, self.noise = [], np.full(4, 6.0, np.float32)
        self.hot, self.seen, self.false = collections.deque(maxlen=6), collections.deque(maxlen=6), 0

    def quiet(self, chunk):
        """A chunk with nobody talking: what the room sounds like."""
        self.noise = np.minimum(self.noise * 0.97 + power(chunk, SR) * 0.03, 150)
        self.hot.clear()

    def over(self, chunk, mine):
        """mine: the loudest each band of her own voice was in the last moments. True when the user is talking over her."""
        mic, on = power(chunk, SR), mine > 40
        ratio = np.where(on, np.maximum(mic - 2 * self.noise, 0) / np.maximum(mine, 1), 0)  # the room's own noise isn't her echo
        if self.gain is None:  # the first second she ever speaks on this PC: only listen and learn
            if on.sum() >= 3:
                self.first.append(ratio)
            if len(self.first) >= 12:
                self.gain = np.percentile(self.first, 85, axis=0).astype(np.float32)
            return False
        hot = int((mic > 2.2 * (1 + self.false) * self.gain * mine + 3 * self.noise).sum()) >= 2
        self.hot.append(hot)
        self.seen.append(ratio)
        if not hot:
            self.gain = np.where(on, self.gain + np.where(ratio > self.gain, 0.15, 0.015) * (ratio - self.gain), self.gain)
        if sum(self.hot) >= 3:
            self.hot.clear()
            return True
        return False

    def mistaken(self):
        """It was her own voice after all (the volume went up, say): expect it that loud from now on."""
        self.false += 1
        if self.gain is not None and self.seen:
            self.gain = np.maximum(self.gain, np.median(self.seen, axis=0)).astype(np.float32)

    def keep(self):
        if self.gain is not None:
            SETTINGS["echo"] = [round(float(g), 4) for g in self.gain]
