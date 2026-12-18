"""One-time: makes memory/desktop/voice-gpu.onnx, the same Kokoro voice in a form the graphics chip can run quickly.

Two small parts are written differently, with the same maths: the sound-to-frequency step (STFT, very slow in onnxruntime) becomes a plain
convolution, and "output_padding" in three upsampling steps is folded into the normal padding. Needs: pip install onnx
Also needs the engine: pip install --target .venv/gpu --no-deps onnxruntime-webgpu==1.27.0"""
import sys

import numpy as np
import onnx
from huggingface_hub import hf_hub_download
from onnx import helper as h
from onnx import numpy_helper as nh

from common import DATA


LOW, HIGH = 1e-6, -1e-6  # the signs the original has


def change(src, dst):
    m = onnx.load(src)
    g = m.graph
    known = {i.name: nh.to_array(i) for i in g.initializer} | {n.output[0]: nh.to_array(n.attribute[0].t) for n in g.node if n.op_type == "Constant"}
    for n in list(g.node):
        a = {x.name: x for x in n.attribute}
        if n.op_type == "ConvTranspose" and "output_padding" in a:
            pads = list(a["pads"].ints)
            pads[1] -= a["output_padding"].ints[0]
            n.attribute.remove(a["output_padding"])
            a["pads"].ints[:] = pads
        if n.op_type == "STFT":
            hop, w = int(known[n.input[1]]), known[n.input[2]]
            size, t = len(w), np.arange(len(w))
            bands = size // 2 + 1
            k = np.concatenate([np.stack([np.cos(2 * np.pi * f * t / size) * w for f in range(bands)]), np.stack([-np.sin(2 * np.pi * f * t / size) * w for f in range(bands)])])
            k[[bands, 2 * bands - 1]] = 0  # the lowest and highest band have no imaginary part...
            nudge = np.zeros(2 * bands)  # ...but the next step asks "is it above zero?": exactly zero turned the phase round and made a low hum
            nudge[bands], nudge[2 * bands - 1] = LOW, HIGH
            g.initializer.extend([nh.from_array(k[:, None, :].astype(w.dtype), "stft_k"), nh.from_array(nudge.astype(w.dtype), "stft_n"), nh.from_array(np.array([0, 1, -1], np.int64), "stft_in"),
                                  nh.from_array(np.array([0, 2, bands, -1], np.int64), "stft_out")])
            new = [h.make_node("Reshape", [n.input[0], "stft_in"], ["stft_a"], "stft_a"), h.make_node("Conv", ["stft_a", "stft_k", "stft_n"], ["stft_b"], "stft_b", strides=[hop]),
                   h.make_node("Reshape", ["stft_b", "stft_out"], ["stft_c"], "stft_c"), h.make_node("Transpose", ["stft_c"], list(n.output), "stft_d", perm=[0, 3, 2, 1])]
            at = list(g.node).index(n)
            g.node.remove(n)
            for j, x in enumerate(new):
                g.node.insert(at + j, x)
    onnx.save(m, dst)


if __name__ == "__main__":
    change(sys.argv[1] if len(sys.argv) > 1 else hf_hub_download("onnx-community/Kokoro-82M-v1.0-ONNX-timestamped", "onnx/model.onnx"), str(DATA / "voice-gpu.onnx"))
    print("made", DATA / "voice-gpu.onnx")
