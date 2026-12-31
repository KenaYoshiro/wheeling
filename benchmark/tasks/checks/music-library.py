import struct
from pathlib import Path

from checklib import app_json


def _mp3(path, **tags):
    frames = b""
    for key, text in tags.items():
        body = b"\x01" + text.encode("utf-16")
        frames += key.encode() + struct.pack(">I", len(body)) + b"\0\0" + body
    size = len(frames)
    head = b"ID3\x03\0\0" + bytes([size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127])
    Path(path).write_bytes(head + frames + (b"\xff\xfb\x90\x00" + b"\0" * 413) * 40)   # 128 kbit/s, 44.1 kHz


def _flac(path, **tags):
    vendor = b"check"
    items = [f"{k}={v}".encode() for k, v in tags.items()]
    vorbis = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(items))
    vorbis += b"".join(struct.pack("<I", len(i)) + i for i in items)
    info = struct.pack(">HH", 4096, 4096) + b"\0" * 6 + ((44100 << 44) | (1 << 41) | (15 << 36) | 44100).to_bytes(8) + b"\0" * 16
    Path(path).write_bytes(b"fLaC\0" + len(info).to_bytes(3) + info + b"\x84" + len(vorbis).to_bytes(3) + vorbis)


def _scan():
    Path("m/sub").mkdir(parents=True)
    _mp3("m/a.mp3", TPE1="Björk", TIT2="Jóga", TALB="Homogenic")
    _flac("m/sub/b.flac", ARTIST="Nina Simone", TITLE="Sinnerman")
    Path("m/broken.mp3").write_bytes(b"not audio")
    Path("m/notes.txt").write_text("hello")
    return app_json("scan", "m", "--db", "i.db")


def check_mp3_tags():
    _scan()
    [t] = app_json("search", "BJÖRK", "--db", "i.db")
    assert (t["artist"], t["title"], t["album"]) == ("Björk", "Jóga", "Homogenic"), t


def check_flac_tags():
    _scan()
    [t] = app_json("search", "sinner", "--db", "i.db")
    assert t["artist"] == "Nina Simone" and t["album"] is None and t["path"].endswith("b.flac"), t


def check_scan_twice():
    assert _scan()["files"] in (2, 3)
    app_json("scan", "m", "--db", "i.db")
    assert len(app_json("search", "nina", "--db", "i.db")) == 1
