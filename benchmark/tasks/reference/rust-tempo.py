# requires: soundfile, numpy
import json
import sys

import numpy as np
import soundfile as sf

x, sr = sf.read(sys.argv[2], always_2d=True)
x = x.mean(axis=1)
h = sr // 200
fps = sr / h
e = np.sqrt((x[: len(x) // h * h].reshape(-1, h) ** 2).mean(axis=1))
on = np.maximum(np.diff(e), 0)
on -= on.mean()
n = len(on)
ac = np.fft.irfft(np.abs(np.fft.rfft(on, 2 * n)) ** 2)[:n] / np.arange(n, 0, -1)


def s(bpm):
    return sum(np.interp(k * 60 / bpm * fps, np.arange(n), ac) for k in range(1, 9))


c = np.arange(70, 180.05, 0.1)
best = max(c, key=s)
print(json.dumps({"bpm": round(float(best), 1), "seconds": round(len(x) / sr, 1)}))
