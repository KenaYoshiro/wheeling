import struct
from pathlib import Path

from checklib import app, app_json, read_qr


def check_qr_codes():
    Path("p.csv").write_text('name,sku,url\n"Lamp, ""small""",A-1,https://x.example/?a=1&b=2\nStuhl,B-2,https://x.example/st%C3%BChle\n',
                             encoding="utf-8")
    files = app_json("labels", "p.csv", "out")
    assert [Path(f).name for f in files] == ["A-1.png", "B-2.png"], files
    assert read_qr("out/A-1.png") == "https://x.example/?a=1&b=2" and read_qr("out/B-2.png") == "https://x.example/st%C3%BChle"


def check_image_has_room_for_the_name():
    Path("p.csv").write_text("sku,name,url\nA,Lamp,https://x.example/a\n")
    app("labels", "p.csv", "out")
    data = Path("out/A.png").read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and width >= 300 and height > 100, (width, height)


def check_incomplete_rows():
    Path("p.csv").write_text("sku,name,url\nA,Lamp,\nB,Desk,https://x.example/b\n")
    p = app("labels", "p.csv", "out", ok=False)
    assert p.returncode == 3 and read_qr("out/B.png") == "https://x.example/b" and p.stderr.strip(), p
    assert not Path("out/A.png").exists()
