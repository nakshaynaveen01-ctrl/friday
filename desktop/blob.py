"""The bubble's look: a glass orb with drifting light and sparkles. A calm circle at rest; it ripples with whoever is speaking."""
import math

import numpy as np

SIZE = 92
BANDS = 5  # each slice of the voice ripples the glass at its own scale
COLORS = {"idle": (40, 225, 205), "awake": (60, 235, 255), "listening": (70, 255, 190), "thinking": (150, 120, 255),
          "working": (255, 150, 90), "speaking": (225, 95, 255), "off": (120, 128, 140)}
PACE = {"idle": 1.1, "awake": 1.4, "listening": 1.6, "thinking": 3.0, "working": 3.0, "speaking": 1.8, "off": 0.6}  # always swirling
VIOLET, BLUE, WHITE = (np.array(c, np.float32) for c in ((185, 60, 255), (45, 75, 255), (225, 255, 255)))
RADIUS = 0.335
_EDGES = (90, 260, 500, 1000, 2000, 4500)  # Hz
_Y, _X = (np.mgrid[0:SIZE, 0:SIZE].astype(np.float32) + 0.5) / SIZE - 0.5
_R, _A = np.hypot(_X, _Y), np.arctan2(_Y, _X)
_FADE = np.clip((0.5 - np.maximum(np.abs(_X), np.abs(_Y))) / 0.05, 0, 1)
_WAVES = [np.stack([np.cos(k * _A), np.sin(k * _A)]) for k in range(2, 2 + BANDS)]


def bands(chunk, rate, floor=150.0):
    """How loud each slice of the voice is, 0 to 1."""
    x = np.asarray(chunk, np.float32)
    if len(x) < 64:
        return np.zeros(BANDS, np.float32)
    loud = float(np.sqrt(np.mean(x * x)))
    v = min(max(math.log10(max(loud, 1.0) / (floor * 1.8)) / 1.1, 0.0), 1.0)
    if not v:
        return np.zeros(BANDS, np.float32)
    power = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    hz = np.fft.rfftfreq(len(x), 1 / rate)
    e = np.array([np.sqrt(np.mean(power[(hz >= a) & (hz < b)] ** 2)) * (i + 1) for i, (a, b) in enumerate(zip(_EDGES, _EDGES[1:]))], np.float32)
    return v * (0.25 + 0.75 * e / (e.max() + 1e-6))


def _line(x, width):
    return np.exp(-(x / max(width, 1.1 / SIZE)) ** 2)  # never thinner than the pixels can show


class Blob:
    def __init__(self):
        self.life = 0.0  # 0 = resting circle, 1 = awake
        self.t, self.voice, self.color, self.glow = 0.0, np.zeros(BANDS, np.float32), np.array(COLORS["off"], np.float32), 0.3
        rng = np.random.default_rng(7)
        n = 22
        self.far, self.turn = np.abs(rng.normal(0, 0.34, n)).clip(0.02, 0.86), rng.uniform(0, math.tau, n)
        self.drift, self.blink, self.size = rng.uniform(-0.5, 0.5, n), rng.uniform(0, math.tau, n), rng.uniform(0.45, 1.25, n)

    def step(self, dt, state, voice):
        """Move on by dt seconds and return the picture as premultiplied BGRA bytes."""
        self.t += dt * (PACE[state] + 1.6 * float(np.max(voice)))
        self.voice += (voice - self.voice) * np.where(voice > self.voice, 1 - math.exp(-dt / 0.05), 1 - math.exp(-dt / 0.2))  # quick to jump, slow to settle
        self.color += (np.array(COLORS[state], np.float32) - self.color) * min(dt * 5, 1)
        loud, t = float(self.voice.max()), self.t
        self.life += ((0.0 if state in ("idle", "off") else 1.0) - self.life) * min(dt * 5, 1)
        self.glow += ((0.3 if state == "off" else 0.8 + 0.2 * self.life + 0.5 * loud) - self.glow) * min(dt * 8, 1)

        edge = np.float32(RADIUS + 0.006 * math.sin(1.5 * t) + 0.018 * loud)  # the outline: a circle plus ripples
        for i, (c, s) in enumerate(_WAVES):
            size = self.life * (0.0035 + (0.052 - 0.006 * i) * float(self.voice[i]))
            turn = t * (0.9 + 0.35 * i) * (1 if i % 2 else -1) + i
            edge = edge + size * (c * math.cos(turn) + s * math.sin(turn))
        q = _R / edge  # 0 at the centre, 1 on the glass
        x, y = _X / edge, _Y / edge
        inside = np.clip((1 - q) * RADIUS * SIZE + 0.5, 0, 1)

        layers, tints = [], []

        def add(strength, colour):
            layers.append(strength.ravel())
            tints.append(colour)

        shine = 0.5 + 0.5 * np.cos(_A - 0.5 * t - 0.4) ** 2  # the rim is brightest on two sides
        add(_line(q - 0.955, 0.03) * (0.35 + 0.75 * shine), 0.75 * self.color + 0.1 * WHITE)
        add(_line(q - 0.965, 0.012) * shine ** 3, WHITE)
        add(_line(q - 1.035, 0.011) * 0.6, self.color)
        add(inside * q ** 4 * (0.3 + 0.55 * shine), 0.65 * self.color + 0.3 * BLUE)

        # sheets of light inside: big circles whose edge crosses the orb, bright on the line and fading to one side
        for k, (colour, ring, width, speed, away) in enumerate(((VIOLET, 0.92, 0.17, 0.42, 0.36), (BLUE, 0.98, 0.2, -0.33, 0.42), (self.color, 1.25, 0.12, 0.27, 0.95))):
            a = speed * t + 2.3 * k + 0.5
            off = np.hypot(x - away * math.cos(a), y - away * math.sin(a)) - ring
            sheet = np.where(off < 0, np.exp(-(off / width) ** 2), np.exp(-(off / 0.018) ** 2)) * inside
            add(sheet * (0.55 + 0.5 * loud) * np.clip(q * 1.5 - 0.2, 0, 1), colour)
            add(_line(off, 0.011) * inside * 0.55, 0.5 * colour + 0.5 * WHITE)

        light = (np.array(tints, np.float32).T @ np.array(layers, np.float32)).T.reshape(SIZE, SIZE, 3)

        # sparkles: gathered in the middle, thrown outward by the voice
        far = np.minimum(self.far * (1 + 0.55 * loud) + 0.02 * np.sin(2 * t + self.blink), 0.88) * RADIUS
        a = self.turn + self.drift * t
        bright = (0.45 + 0.55 * np.sin(2.6 * t + self.blink) ** 2) * self.size
        for px, py, b in zip((0.5 + far * np.cos(a)) * SIZE - 0.5, (0.5 + far * np.sin(a)) * SIZE - 0.5, bright):
            ix, iy = int(px), int(py)
            gx, gy = np.arange(ix - 1, ix + 3) - px, np.arange(iy - 1, iy + 3) - py
            spot = np.exp(-(gx[None] ** 2 + gy[:, None] ** 2) / 0.85) * b
            light[iy - 1:iy + 3, ix - 1:ix + 3] += spot[..., None] * (255, 190, 250)

        light *= self.glow if state != "off" else 0.45
        halo = np.exp(-np.maximum(q - 1, 0) / 0.11) * (1 - inside) * 0.5 * self.glow * _FADE
        light += halo[..., None] * (0.7 * self.color + 0.3 * BLUE)
        light = np.minimum(light, 255)
        alpha = np.maximum(inside * 0.95, light.max(axis=2) / 255)
        out = np.empty((SIZE, SIZE, 4), np.uint8)
        out[..., :3], out[..., 3] = light[..., ::-1], alpha * 255
        return out.tobytes()
