import math
import random
import struct
from pathlib import Path

from checklib import app, app_json


def _wav(path, bpm, seconds, rate, kind, channels=1):
    rng = random.Random(7)
    beat, samples = 60 / bpm, []
    for i in range(int(seconds * rate)):
        t = i / rate % beat
        x = 0.7 * math.exp(-t * 40) * math.sin(2 * math.pi * 180 * t) + 0.02 * (rng.random() - 0.5)
        samples += [x] * channels
    if kind == "i16":
        tag, bits, data = 1, 16, struct.pack(f"<{len(samples)}h", *(int(x * 32000) for x in samples))
    elif kind == "i24":
        tag, bits, data = 1, 24, b"".join(int(x * 8_000_000).to_bytes(3, "little", signed=True) for x in samples)
    else:
        tag, bits, data = 3, 32, struct.pack(f"<{len(samples)}f", *samples)
    width = channels * bits // 8
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * width, width, bits)
    Path(path).write_bytes(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt
                           + b"data" + struct.pack("<I", len(data)) + data)


def _near(bpm, *args):
    _wav("x.wav", bpm, *args)
    out = app_json("tempo", "x.wav")
    assert abs(out["bpm"] - bpm) <= 2, (bpm, out)
    return out


def check_16_bit():
    assert _near(120, 15, 44100, "i16")["seconds"] == 15.0


def check_float_stereo():
    _near(93, 20, 22050, "f32", 2)


def check_24_bit_fast():
    _near(171, 15, 48000, "i24")


def check_not_a_wav():
    _wav("ok.wav", 100, 10, 22050, "i16")
    app("tempo", "ok.wav")
    Path("x.wav").write_text("hello")
    assert app("tempo", "x.wav", ok=False).returncode != 0
