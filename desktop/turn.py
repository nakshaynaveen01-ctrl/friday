"""Has Pookie finished, or only stopped to think? Listens to how it was said (falling or hanging voice), not only to the words or to how long the silence is.

Model: Smart Turn v3.2 by Pipecat (BSD-2, 8 MB, from huggingface.co/pipecat-ai/smart-turn-v3). It looks at the last 8 seconds; the sound picture it
wants is the one Whisper uses, made here with plain numpy."""
import numpy as np

from common import SR

LONG = 8 * SR


def _filters(n=80, size=201):
    """Slaney mel bands, as Whisper has them."""
    def mel(f):
        return np.where(f < 1000, f * 3 / 200, 15 + np.log(np.maximum(f, 1e-9) / 1000) * 27 / np.log(6.4))

    def hz(m):
        return np.where(m < 15, m * 200 / 3, 1000 * np.exp((m - 15) * np.log(6.4) / 27))

    f, e = np.linspace(0, SR / 2, size), hz(np.linspace(0, float(mel(np.array(SR / 2))), n + 2))
    up, down = (f[None] - e[:-2, None]) / (e[1:-1] - e[:-2])[:, None], (e[2:, None] - f[None]) / (e[2:] - e[1:-1])[:, None]
    return np.maximum(0, np.minimum(up, down)) * (2 / (e[2:] - e[:-2]))[:, None]


class Turn:
    def __init__(self):
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download

        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = 2, 1
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")
        o.add_session_config_entry("session.x64quantprecision", "1")
        try:
            path = hf_hub_download("pipecat-ai/smart-turn-v3", "smart-turn-v3.2-cpu.onnx", local_files_only=True)
        except Exception:
            path = hf_hub_download("pipecat-ai/smart-turn-v3", "smart-turn-v3.2-cpu.onnx")
        self.net = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
        self.mel, self.window = _filters().astype(np.float32), np.hanning(401)[:-1].astype(np.float32)

    def picture(self, audio):
        x = audio[-LONG:].astype(np.float32)
        x = np.concatenate([np.zeros(LONG - len(x), np.float32), x])
        x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
        x = np.pad(x, 200, mode="reflect")
        frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::160][:800] * self.window
        p = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32) ** 2
        m = np.log10(np.maximum(self.mel @ p.T, 1e-10))
        return ((np.maximum(m, m.max() - 8) + 4) / 4).astype(np.float32)[None]

    def __call__(self, audio):
        """0 to 1: how sure it is that the turn is over."""
        return float(self.net.run(None, {"input_features": self.picture(audio)})[0].ravel()[0])
