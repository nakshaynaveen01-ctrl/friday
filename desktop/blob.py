"""The bubble's look: a sphere of light-points inside concentric rings. The sphere ripples with the voice; the rings fold into a new figure each time (the pitch of the voice picks it, like sand on a vibrating plate)."""
import math

import numpy as np

SIZE = 120  # was 92: a sphere of points needs room to be seen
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



SPHERE_N, RINGS, RING_R, ARC_R = 520, 6, (0.265, 0.305, 0.345, 0.385, 0.425, 0.455), 0.486
_k = np.arange(SPHERE_N, dtype=np.float32) + 0.5
_LAT = np.arccos(1 - 2 * _k / SPHERE_N)  # evenly spread over a sphere
_LON = (np.pi * (1 + 5 ** 0.5) * _k).astype(np.float32)
_UNIT = np.stack([np.sin(_LAT) * np.cos(_LON), np.cos(_LAT), np.sin(_LAT) * np.sin(_LON)], 1).astype(np.float32)
_COUNTS = [44 + 12 * i for i in range(RINGS)]
_RING_I = np.concatenate([np.full(n, i) for i, n in enumerate(_COUNTS)])
_RING_A = np.concatenate([np.arange(n) * math.tau / n for n in _COUNTS]).astype(np.float32)
_ARC_N = 26
RAYS, RAY_STEPS, FRINGE = 130, 12, 150
PINK, HOT = np.array((255, 70, 150), np.float32), np.array((200, 235, 255), np.float32)
_rng0 = np.random.default_rng(11)
_RAY_A = _rng0.uniform(0, math.tau, RAYS).astype(np.float32)
_RAY_L = _rng0.uniform(0.35, 1.0, RAYS).astype(np.float32)  # each ray's own length
_RAY_P = _rng0.uniform(0, math.tau, RAYS).astype(np.float32)
_FR_A = _rng0.uniform(0, math.tau, FRINGE).astype(np.float32)
_FR_P = _rng0.uniform(0, math.tau, FRINGE).astype(np.float32)
_STEP = np.linspace(0.0, 1.0, RAY_STEPS, dtype=np.float32)
NODES, NEAR = 78, 6
_nk = np.arange(NODES, dtype=np.float32) + 0.5
_nlat = np.arccos(1 - 2 * _nk / NODES)
_nlon = (np.pi * (1 + 5 ** 0.5) * _nk).astype(np.float32)
_NU = np.stack([np.sin(_nlat) * np.cos(_nlon), np.cos(_nlat), np.sin(_nlat) * np.sin(_nlon)], 1).astype(np.float32)
_ND = np.linalg.norm(_NU[:, None] - _NU[None], axis=2)
_PAIRS = sorted({tuple(sorted((i, int(j)))) for i in range(NODES) for j in np.argsort(_ND[i])[1:NEAR + 1]})  # each node's nearest neighbours: the candidate links
_PA, _PB = np.array([a for a, b in _PAIRS]), np.array([b for a, b in _PAIRS])
_NPH = _rng0.uniform(0, math.tau, (NODES, 3)).astype(np.float32)
_EPH = _rng0.uniform(0, math.tau, len(_PAIRS)).astype(np.float32)
_ESTEP = np.linspace(0.0, 1.0, 9, dtype=np.float32)
RIM_N, DUST_N, ORBIT_N = 150, 70, 110
AMBER, ICE = np.array((255, 150, 55), np.float32), np.array((200, 235, 245), np.float32)
_DUST_P = _rng0.uniform(0.04, 0.96, (DUST_N, 2)).astype(np.float32)
_DUST_T = _rng0.uniform(0, math.tau, DUST_N).astype(np.float32)
_ORB_A = np.linspace(0, math.tau, ORBIT_N, endpoint=False, dtype=np.float32)
_HALO = np.exp(-(np.hypot(_X, _Y) - 0.2).clip(0) / 0.09).astype(np.float32) * 0.07


def _ease(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


class Form:
    """One figure the rings can fold into: two waves around the circle, twisting from ring to ring. A new random one every time, so it is never the same thing twice."""

    def __init__(self, rng, pitch=None):
        self.m1 = int(2 + (pitch if pitch is not None else rng.integers(0, BANDS)) * 1.4 + rng.integers(0, 2))  # the pitch of the voice decides how many lobes
        self.m2 = int(rng.choice([m for m in range(1, 10) if m != self.m1]))
        self.w = float(rng.uniform(0.35, 0.9))
        self.twist, self.twist2 = float(rng.uniform(-0.7, 0.7)), float(rng.uniform(-0.5, 0.5))
        self.phase = float(rng.uniform(0, math.tau))
        self.spin = float(rng.uniform(0.15, 0.5)) * float(rng.choice([-1, 1]))

    def at(self, ang, ring, t):
        a = ang + self.spin * t
        return self.w * np.cos(self.m1 * a + self.twist * ring + self.phase) + (1 - self.w) * np.cos(self.m2 * a - self.twist2 * ring)


class Blob:
    def __init__(self):
        self.life = 0.0  # 0 = resting, 1 = awake
        self.t, self.voice, self.color, self.glow = 0.0, np.zeros(BANDS, np.float32), np.array(COLORS["off"], np.float32), 0.3
        self.rng = np.random.default_rng()
        self.a, self.b, self.morph, self.since, self.quiet = Form(self.rng, 0), Form(self.rng, 1), 1.0, 0.0, 1.0
        self.arcs = self.rng.uniform(0, math.tau, 3)

    def _new_form(self, loud):
        pitch = int(np.argmax(self.voice)) if loud > 0.12 else None
        self.a, self.b, self.morph, self.since = self.b, Form(self.rng, pitch), 0.0, 0.0

    def step(self, dt, state, voice):
        """Move on by dt seconds and return the picture as premultiplied BGRA bytes."""
        self.t += dt * (PACE[state] + 1.2 * float(np.max(voice)))
        self.voice += (voice - self.voice) * np.where(voice > self.voice, 1 - math.exp(-dt / 0.05), 1 - math.exp(-dt / 0.22))
        self.color += (np.array(COLORS[state], np.float32) - self.color) * min(dt * 5, 1)
        loud, t = float(self.voice.max()), self.t
        self.life += ((0.0 if state in ("idle", "off") else 1.0) - self.life) * min(dt * 5, 1)
        self.glow += ((0.35 if state == "off" else 0.85 + 0.15 * self.life + 0.5 * loud) - self.glow) * min(dt * 8, 1)

        # when to fold into something new: a voice starting after quiet, or every few seconds anyway
        self.since += dt
        onset = loud > 0.3 and self.quiet > 0.35 and self.since > 1.0
        self.quiet = 0.0 if loud > 0.12 else self.quiet + dt
        if self.morph >= 1.0 and (onset or self.since > (6.5 if self.life > 0.5 else 5.0 if state != "off" else 11.0)):
            self._new_form(loud)
        self.morph = min(1.0, self.morph + dt / 1.7)
        s = _ease(self.morph)

        rest = 1 - self.life
        S = SIZE
        light = np.zeros((S, S, 3), np.float32)
        tint = 0.55 * self.color + 0.45 * VIOLET

        def splat(x, y, b, colour):
            """Soft dots: each point lands on the four pixels around it."""
            px, py = x * S - 0.5, y * S - 0.5
            ix, iy = np.floor(px).astype(int), np.floor(py).astype(int)
            fx, fy = px - ix, py - iy
            colour = np.broadcast_to(colour, (len(ix), 3))
            ok = (ix >= 0) & (ix < S - 1) & (iy >= 0) & (iy < S - 1) & (b > 0.003)  # off the picture, or too faint to see: not drawn
            if not ok.any():
                return
            ix, iy, fx, fy, b, colour = ix[ok], iy[ok], fx[ok], fy[ok], b[ok], colour[ok]
            flat = np.concatenate([iy * S + ix, iy * S + ix + 1, (iy + 1) * S + ix, (iy + 1) * S + ix + 1])  # the four pixels around each point, added up in one go
            w4 = np.concatenate([(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy]) * np.tile(b, 4)
            col4 = np.tile(colour, (4, 1))
            for c in range(3):
                light[..., c] += np.bincount(flat, weights=w4 * col4[:, c], minlength=S * S).reshape(S, S).astype(np.float32)

        # the sphere: points on a ball, turning, rippling with each slice of the voice
        ya, xa = 0.33 * t, 0.42 + 0.12 * math.sin(0.2 * t)
        rot = np.array([[math.cos(ya), 0, math.sin(ya)], [0, 1, 0], [-math.sin(ya), 0, math.cos(ya)]], np.float32) @ \
            np.array([[1, 0, 0], [0, math.cos(xa), -math.sin(xa)], [0, math.sin(xa), math.cos(xa)]], np.float32)
        ripple = np.zeros(SPHERE_N, np.float32)
        for i in range(BANDS):
            ripple += float(self.voice[i]) * np.sin((i + 2) * _LON + (1.1 + 0.45 * i) * t * (1 if i % 2 else -1)) * np.cos((i + 1) * _LAT * 0.9)
        radius = 0.205 * (1 + 0.012 * math.sin(1.4 * t) + 0.2 * ripple / BANDS * 2.2 + 0.05 * loud)
        pos = (_UNIT * radius[:, None]) @ rot.T
        depth = (pos[:, 2] / 0.26 + 1) / 2  # 0 at the back, 1 at the front
        shade = np.clip(depth, 0, 1) ** 1.3
        colour = (1 - shade)[:, None] * (0.6 * tint + 0.4 * BLUE) + shade[:, None] * (0.7 * self.color + 0.3 * WHITE * 0.8)
        splat(0.5 + pos[:, 0], 0.5 + pos[:, 1], (0.3 + 0.9 * shade) * 0.6 * (self.life + 0.3 * rest) * (1 + 0.5 * loud), colour)  # a little brighter at rest

        if rest > 0.01:
            # at rest: a glass globe with a web of links that keeps rewiring, an amber glow on one edge, dust, and thin orbits
            drift = 0.2 * np.stack([np.sin(0.45 * t + _NPH[:, 0]), np.sin(0.38 * t + _NPH[:, 1]), np.sin(0.52 * t + _NPH[:, 2])], 1)
            nu = _NU + drift
            nu /= np.linalg.norm(nu, axis=1, keepdims=True)
            npos = (nu * (0.2 + 0.006 * math.sin(1.3 * t))) @ rot.T
            near = np.linalg.norm(nu[_PA] - nu[_PB], axis=1)
            link = np.clip((0.62 - near) / 0.18, 0, 1)  # a link fades in as two points drift close and out as they part
            ea, eb = npos[_PA], npos[_PB]
            pts = ea[:, None, :] + (eb - ea)[:, None, :] * _ESTEP[None, :, None]
            dz = (np.clip((pts[..., 2] / 0.2 + 1) / 2, 0, 1)) ** 1.2
            flow = 0.55 + 0.45 * np.sin(1.4 * t + _EPH)[:, None]
            eb_b = (link[:, None] * (0.1 + 0.32 * dz) * flow) * rest
            ecol = (1 - dz)[..., None] * (0.35 * self.color + 0.65 * ICE) + dz[..., None] * (0.15 * AMBER + 0.85 * ICE)
            splat((0.5 + pts[..., 0]).ravel(), (0.5 + pts[..., 1]).ravel(), eb_b.ravel(), ecol.reshape(-1, 3))
            nb = (0.45 + 0.7 * np.clip((npos[:, 2] / 0.2 + 1) / 2, 0, 1)) * (0.6 + 0.4 * np.sin(2 * t + _NPH[:, 0])) * rest
            splat(0.5 + npos[:, 0], 0.5 + npos[:, 1], nb * 1.1, np.broadcast_to(ICE, (NODES, 3)))
            ra = np.linspace(-1.7, 1.7, RIM_N, dtype=np.float32) + 0.28 * t  # the amber crescent drifts slowly round the edge
            rim_i = np.exp(-((np.linspace(-1.7, 1.7, RIM_N, dtype=np.float32)) / 0.95) ** 2)
            rr_ = 0.213 + 0.014 * (np.abs(np.sin(7 * ra + 2 * t)) ** 2) * rim_i  # a ragged flare that fades along the crescent
            splat(0.5 + rr_ * np.cos(ra), 0.5 + rr_ * np.sin(ra), rim_i * (0.5 + 0.35 * np.sin(2.2 * t + 5 * ra) ** 2) * rest * 0.9, np.broadcast_to(AMBER, (RIM_N, 3)))
            dust = 0.5 + 0.5 * np.sin(1.2 * t + _DUST_T)
            dp = _DUST_P + 0.012 * np.stack([np.sin(0.3 * t + _DUST_T), np.cos(0.26 * t + 2 * _DUST_T)], 1)
            dcol = np.where((_DUST_T > 3.2)[:, None], AMBER[None] * 0.8 + ICE[None] * 0.2, 0.4 * self.color[None] + 0.6 * ICE[None])
            splat(dp[:, 0], dp[:, 1], (0.12 + 0.35 * dust ** 2) * rest, dcol)
            for k, (a_, b_, tilt, spd) in enumerate(((0.47, 0.15, 0.5, 0.11), (0.44, 0.2, -0.7, -0.08))):
                ox, oy = a_ * np.cos(_ORB_A + spd * t), b_ * np.sin(_ORB_A + spd * t)
                c_, s_ = math.cos(tilt + 0.05 * math.sin(0.2 * t)), math.sin(tilt + 0.05 * math.sin(0.2 * t))
                splat(0.5 + ox * c_ - oy * s_, 0.5 + ox * s_ + oy * c_, np.full(ORBIT_N, 0.26, np.float32) * rest, np.broadcast_to(0.5 * self.color + 0.5 * ICE, (ORBIT_N, 3)))

        # the burst: a hot core with rays of light thrown outward, longer and wilder with the voice, pink at their tips
        pulse = 0.5 + 0.5 * np.sin(2.1 * t + _RAY_P)
        reach = (0.11 + 0.12 * _RAY_L) * (0.7 + 0.4 * pulse) + 0.26 * loud * _RAY_L * (0.6 + 0.4 * np.sin(5 * t + 3 * _RAY_P))
        reach = reach * (0.7 + 0.3 * self.life) * (1 + 0.45 * (1 - self.life) * (0.5 + 0.5 * np.cos(_RAY_A - 0.45 * t)))  # the beam reaches furthest
        ang = _RAY_A + 0.07 * np.sin(0.8 * t + _RAY_P) + 0.04 * t
        start = 0.02 + 0.045 * (1 - self.life)  # at rest the rays begin outside the glow, so the middle is a soft light and not a white tangle
        rr = start + np.maximum(reach[:, None] - start, 0.0) * _STEP[None, :]  # (rays, steps)
        fade = (1 - _STEP[None, :]) ** 1.4
        hot = HOT * (0.4 + 0.6 * self.life) + self.color * (0.6 * (1 - self.life))  # cyan, not white, at rest
        ray_c = (1 - _STEP[None, :, None] ** 0.8) * hot[None, None, :] * 0.8 + _STEP[None, :, None] ** 0.8 * (0.65 * PINK + 0.35 * self.color)[None, None, :]
        rest = 1 - self.life
        sweep = 0.5 + 0.5 * np.cos(ang - 0.45 * t)  # at rest a slow beam of rays sweeps round, the rest stay faint
        lit = self.life + rest * (0.02 + 0.1 * sweep ** 1.5)
        splat((0.5 + rr * np.cos(ang)[:, None]).ravel(), (0.5 + rr * np.sin(ang)[:, None]).ravel(), np.broadcast_to(fade * (0.45 + 0.35 * self.life + 0.4 * loud) * lit[:, None], rr.shape).ravel(), np.broadcast_to(ray_c, rr.shape + (3,)).reshape(-1, 3))
        fr = 0.205 + 0.012 * np.sin(3 * _FR_A + 1.7 * t + _FR_P) + 0.06 * loud * np.sin(7 * _FR_A - 2.3 * t + 2 * _FR_P) ** 2  # the ragged pink edge
        fa = _FR_A + 0.15 * t
        splat(0.5 + fr * np.cos(fa), 0.5 + fr * np.sin(fa), (0.25 + 0.55 * self.life + 0.5 * loud) * (0.5 + 0.5 * np.sin(2 * t + _FR_P) ** 2),
              np.broadcast_to(0.7 * PINK + 0.3 * self.color, (FRINGE, 3)))
        breath = math.sin(1.1 * t)
        radius_c = (0.03 + 0.016 * loud) * self.life + (0.055 + 0.012 * breath) * rest  # at rest a soft breathing glow instead of a white pinprick
        core = np.exp(-(np.hypot(_X, _Y) / radius_c) ** 2) * ((0.5 + 0.35 * loud + 0.15 * self.life) * self.life + (0.2 + 0.07 * breath) * rest)
        light += core[..., None] * ((0.5 * HOT + 0.5 * self.color) * self.life + (0.18 * HOT + 0.82 * self.color) * rest)

        # the rings: dotted circles that fold into the current figure, a light running round each
        ring = _RING_I.astype(np.float32)
        amp = self.life * (0.02 + 0.05 * loud) + 0.022 * (1 - self.life)
        wave = (1 - s) * self.a.at(_RING_A, ring, t) + s * self.b.at(_RING_A, ring, t)
        base = np.array(RING_R, np.float32)[_RING_I]
        r = np.minimum(base + amp * wave * (0.6 + 0.12 * ring) + 0.005 * np.sin(1.3 * t + ring), 0.478)
        turn = _RING_A + t * (0.18 + 0.07 * ring) * np.where(_RING_I % 2 == 0, 1, -1)
        run = 0.5 + 0.5 * np.sin(3 * turn - 2.2 * t + ring)
        edge = 1 - 0.45 * ring / RINGS
        sonar = 0.5 + 0.5 * np.sin(1.7 * t - ring * 1.1)  # at rest a ripple runs outward through the rings, like a sonar ping
        rb = (0.3 + 1.0 * run ** 3) * edge * (1 + 0.6 * loud) * (self.life + rest * (0.12 + 0.45 * sonar ** 2))
        rc = ((1 - ring / RINGS)[:, None] * tint + (ring / RINGS)[:, None] * BLUE) * 0.8 + 0.2 * WHITE * run[:, None] ** 3
        splat(0.5 + r * np.cos(turn), 0.5 + r * np.sin(turn), rb * 1.5, rc)

        # two rival arcs on the outside, turning against each other
        self.arcs += dt * np.array([0.5, -0.8, 0.35], np.float32) * (0.5 + 0.8 * loud + 0.5 * self.life)
        for k, (span, width) in enumerate(((1.3, 0.016), (0.8, 0.012), (0.45, 0.02))):
            ang = self.arcs[k] + np.linspace(0, span, _ARC_N, dtype=np.float32)
            rr = ARC_R - 0.004 * k
            splat(0.5 + rr * np.cos(ang), 0.5 + rr * np.sin(ang), np.full(_ARC_N, 0.9, np.float32) * (0.6 + 0.4 * np.linspace(0, 1, _ARC_N) ** 2), self.color * 0.7 + 0.3 * VIOLET)

        # a soft glow: the picture, blurred a little, added back
        soft = light.copy()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            soft += 0.35 * np.roll(np.roll(light, dx, 1), dy, 0)
        light = (light + 0.55 * soft / 2.4) * self.glow
        halo = _HALO * self.glow
        light += halo[..., None] * (0.5 * self.color + 0.5 * BLUE)
        light = np.minimum(light, 255)
        core = np.clip((0.235 - np.hypot(_X, _Y)) * S * 0.8, 0, 1) * 0.22  # a faint dark-blue body so the points hold together on any wallpaper
        body = core[..., None] * np.array([6, 10, 28], np.float32) / 255
        alpha = np.clip(np.maximum(light.max(axis=2) / 255 * 1.25, core), 0, 1)
        rgb = np.minimum(light + body * 255, alpha[..., None] * 255)
        out = np.empty((S, S, 4), np.uint8)
        out[..., :3], out[..., 3] = rgb[..., ::-1], alpha * 255
        return out.tobytes()
