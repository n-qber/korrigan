"""YAMNet (Google's AudioSet sound classifier) running on plain numpy.

A faithful port of tensorflow/models research/audioset/yamnet: the same log-mel
features (tf.signal.stft + linear_to_mel_weight_matrix) and the same MobileNet-v1
body (14 conv / depthwise-separable layers, 'same' padding, batch norm folded into
the convolutions), loaded from the official Keras weights file `yamnet.h5`.

One call classifies 0.975 s of 16 kHz mono audio into 521 AudioSet classes.

Port of https://github.com/tensorflow/models/tree/master/research/audioset/yamnet
(Copyright 2019 The TensorFlow Authors, Apache License 2.0).
"""
import csv

import numpy as np

SAMPLE_RATE = 16000
WINDOW = 400  # 25 ms
HOP = 160  # 10 ms
FFT = 512
MEL_BANDS = 64
MEL_MIN, MEL_MAX = 125.0, 7500.0
LOG_OFFSET = 0.001
PATCH_FRAMES = 96  # 0.96 s
PATCH_SAMPLES = (PATCH_FRAMES - 1) * HOP + WINDOW  # 15600
BN_EPS = 1e-4

LAYERS = [  # (kind, stride, filters)
    ("conv", 2, 32), ("sep", 1, 64), ("sep", 2, 128), ("sep", 1, 128), ("sep", 2, 256),
    ("sep", 1, 256), ("sep", 2, 512), ("sep", 1, 512), ("sep", 1, 512), ("sep", 1, 512),
    ("sep", 1, 512), ("sep", 1, 512), ("sep", 2, 1024), ("sep", 1, 1024),
]

MUSIC_CLASSES = slice(132, 277)  # "Music" and its AudioSet subtree (instruments, genres…)
SPEECH_CLASSES = slice(0, 6)  # Speech, child speech, conversation, narration, babbling, synth speech


def _hz_to_mel(f):
    return 1127.0 * np.log1p(np.asarray(f, dtype=np.float64) / 700.0)


def _mel_matrix():
    """tf.signal.linear_to_mel_weight_matrix (HTK mel, DC bin zeroed)."""
    bins = FFT // 2 + 1
    freqs = np.linspace(0.0, SAMPLE_RATE / 2.0, bins)[1:]
    spec_mel = _hz_to_mel(freqs)[:, None]
    edges = np.linspace(_hz_to_mel(MEL_MIN), _hz_to_mel(MEL_MAX), MEL_BANDS + 2)
    lower, center, upper = edges[:-2], edges[1:-1], edges[2:]
    lo = (spec_mel - lower) / (center - lower)
    hi = (upper - spec_mel) / (upper - center)
    w = np.maximum(0.0, np.minimum(lo, hi))
    return np.pad(w, ((1, 0), (0, 0))).astype(np.float32)


_HANN = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(WINDOW) / WINDOW)).astype(np.float32)
_MEL = _mel_matrix()


def log_mel_patch(wave):
    """(15600,) float32 in [-1, 1] at 16 kHz -> (96, 64) log-mel patch."""
    wave = np.asarray(wave, dtype=np.float32)[:PATCH_SAMPLES]
    if wave.shape[0] < PATCH_SAMPLES:
        wave = np.pad(wave, (0, PATCH_SAMPLES - wave.shape[0]))
    idx = np.arange(WINDOW)[None, :] + HOP * np.arange(PATCH_FRAMES)[:, None]
    frames = wave[idx] * _HANN
    mag = np.abs(np.fft.rfft(frames, n=FFT)).astype(np.float32)
    return np.log(mag @ _MEL + LOG_OFFSET)


def _same(x, k, s):
    """Pad like TensorFlow 'same' and return (padded, out_h, out_w)."""
    def one(n):
        out = -(-n // s)
        tot = max((out - 1) * s + k - n, 0)
        return (tot // 2, tot - tot // 2), out
    (ph, oh), (pw, ow) = one(x.shape[0]), one(x.shape[1])
    return np.pad(x, (ph, pw, (0, 0))), oh, ow


def _taps(xp, s, oh, ow):
    for i in range(3):
        for j in range(3):
            yield i, j, xp[i:i + s * (oh - 1) + 1:s, j:j + s * (ow - 1) + 1:s, :]


class YAMNet:
    def __init__(self, weights_path, class_map_path=None):
        import h5py

        with h5py.File(weights_path, "r") as f:
            def get(prefix, name):
                return np.array(f[f"{prefix}/{prefix}/{name}:0"], dtype=np.float32)

            def bn(prefix):
                inv = 1.0 / np.sqrt(get(prefix, "moving_variance") + BN_EPS)
                return inv, get(prefix, "beta") - get(prefix, "moving_mean") * inv

            self.layers = []
            for n, (kind, stride, _filters) in enumerate(LAYERS, start=1):
                name = f"layer{n}"
                if kind == "conv":
                    inv, b = bn(f"{name}/conv/bn")
                    k = get(f"{name}/conv", "kernel") * inv  # (3,3,1,32)
                    self.layers.append(("conv", stride, k[:, :, 0, :], b))
                else:
                    inv, b = bn(f"{name}/depthwise_conv/bn")
                    dk = get(f"{name}/depthwise_conv", "depthwise_kernel")[:, :, :, 0] * inv
                    inv2, b2 = bn(f"{name}/pointwise_conv/bn")
                    pk = get(f"{name}/pointwise_conv", "kernel")[0, 0] * inv2
                    self.layers.append(("sep", stride, (dk, b), (pk, b2)))
            self.logits_w = get("logits", "kernel")
            self.logits_b = get("logits", "bias")

        self.class_names = None
        if class_map_path:
            with open(class_map_path, newline="") as f:
                rows = list(csv.reader(f))[1:]
            self.class_names = [r[2] for r in rows]

    def scores(self, wave):
        """0.975 s of 16 kHz audio -> (521,) sigmoid class scores."""
        x = log_mel_patch(wave)[:, :, None]
        for layer in self.layers:
            if layer[0] == "conv":
                _, s, k, b = layer
                xp, oh, ow = _same(x, 3, s)
                out = np.zeros((oh, ow, k.shape[-1]), np.float32)
                for i, j, v in _taps(xp, s, oh, ow):
                    out += v * k[i, j]  # (oh,ow,1) * (32,)
                x = np.maximum(out + b, 0.0)
            else:
                _, s, (dk, db), (pk, pb) = layer
                xp, oh, ow = _same(x, 3, s)
                out = np.zeros((oh, ow, x.shape[-1]), np.float32)
                for i, j, v in _taps(xp, s, oh, ow):
                    out += v * dk[i, j]
                x = np.maximum(out + db, 0.0)
                x = np.maximum((x.reshape(-1, x.shape[-1]) @ pk + pb).reshape(oh, ow, -1), 0.0)
        emb = x.mean(axis=(0, 1))
        logits = emb @ self.logits_w + self.logits_b
        return 0.5 * (1.0 + np.tanh(0.5 * logits))  # sigmoid without overflow warnings

    def top(self, scores, n=5):
        idx = np.argsort(scores)[::-1][:n]
        names = self.class_names or [str(i) for i in range(len(scores))]
        return [(names[i], float(scores[i])) for i in idx]

    @staticmethod
    def music_speech(scores):
        return float(scores[MUSIC_CLASSES].max()), float(scores[SPEECH_CLASSES].max())
