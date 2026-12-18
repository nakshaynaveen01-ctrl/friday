"""Voice lock: Friday only obeys the voice that taught it.

Adapted from Open Ultron's voice_id.py (Apache License 2.0,
https://github.com/codeWithNitish01/OpenUltron), changed for Friday.
Model: WeSpeaker ResNet34 trained on VoxCeleb (CC BY 4.0). Runs on this PC; the voiceprint never leaves it.
"""
import hashlib
from functools import lru_cache

import httpx
import numpy as np

from common import DATA, SR, log

MODEL = DATA / "voxceleb_resnet34_LM.onnx"
PRINT = DATA / "owner.npy"
URL = "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/voxceleb_resnet34_LM.onnx"
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
THRESHOLD, SHORT, LONG = 0.5, 0.35, 2.6  # a full sentence must match well; a word or two (with the pause after it) gives less to go on
MIN_SECONDS = 0.8  # "yes" and "stop" are too short to judge
LINES = [
    "Hey Friday, what's the weather like today?",
    "Hey Friday, open my email and read the latest message.",
    "Hey Friday, remind me to call the supplier in ten minutes.",
]


USUAL = DATA / "usual_voice.npy"  # the voice that keeps saying "Hey Friday": numbers only, never audio, only on this PC


def usual():
    """The voice Friday mostly belongs to: the one Pookie taught her, or the one that woke her most."""
    try:
        if PRINT.exists():
            return np.load(PRINT)
        x = np.load(USUAL)
    except (OSError, ValueError):
        return None
    alike = x @ x.T
    best = int(np.argmax((alike > 0.4).sum(axis=1)))
    group = x[alike[best] > 0.4]
    if len(group) < 3:  # not sure yet who that is
        return None
    mean = group.mean(axis=0)
    return mean / np.linalg.norm(mean)


def woke_by(v):
    try:
        x = np.load(USUAL)[-19:]
    except (OSError, ValueError):
        x = np.zeros((0, len(v)), np.float32)
    np.save(USUAL, np.vstack([x, v[None]]).astype(np.float32))


def ensure_model():
    if MODEL.exists():
        return True
    try:
        r = httpx.get(URL, follow_redirects=True, timeout=120)
        r.raise_for_status()
        if hashlib.sha256(r.content).hexdigest() != SHA256:
            log.warning("voice model checksum mismatch")
            return False
        MODEL.write_bytes(r.content)
        return True
    except Exception as e:
        log.warning("voice model download failed: %s", e)
        return False


@lru_cache(maxsize=1)
def _mel_bank():
    def mel(f):
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    edges = np.linspace(mel(20.0), mel(SR / 2), 82)
    bins = mel(np.arange(256) * SR / 512)
    lo, mid, hi = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    return np.maximum(0.0, np.minimum((bins - lo) / (mid - lo), (hi - bins) / (hi - mid)))


def _fbank(audio):
    x = audio.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 0.03
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    power = np.abs(np.fft.rfft(frames * window, 512)) ** 2
    feats = np.log(np.maximum(power[:, :256] @ _mel_bank().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    return ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def embed(audio):
    out = _session().run(None, {"feats": _fbank(audio)[None]})[0][0]
    return out / np.linalg.norm(out)


def enroll(clips):
    mean = np.mean([embed(c) for c in clips], axis=0)
    np.save(PRINT, mean / np.linalg.norm(mean))


def forget():
    PRINT.unlink(missing_ok=True)
    USUAL.unlink(missing_ok=True)


def active():
    return MODEL.exists() and PRINT.exists()


def is_owner(audio):
    """True when the lock is off, the clip is too short to judge, or it sounds like the owner."""
    if not active() or len(audio) < MIN_SECONDS * SR:
        return True
    s = float(embed(audio) @ np.load(PRINT))
    log.info("voice score %.2f", s)
    return s >= (THRESHOLD if len(audio) > LONG * SR else SHORT)
