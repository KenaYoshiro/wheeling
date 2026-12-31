# requires: segno, pillow
import csv
import io
import json
import sys
from pathlib import Path

import segno
from PIL import Image, ImageDraw

out = Path(sys.argv[3])
out.mkdir(exist_ok=True)
files = []
bad = 0
for r in csv.DictReader(open(sys.argv[2], newline="", encoding="utf-8")):
    if not r["sku"] or not r["url"]:
        bad = 3
        print("skipped", r, file=sys.stderr)
        continue
    b = io.BytesIO()
    segno.make(r["url"], micro=False, encoding="utf-8").save(b, kind="png", scale=10, border=4)
    q = Image.open(b).convert("RGB")
    im = Image.new("RGB", (max(300, q.width), q.height + 40), "white")
    im.paste(q, (0, 0))
    ImageDraw.Draw(im).text((20, q.height + 10), r["name"], fill="black")
    im.save(out / f"{r['sku']}.png")
    files.append(str(out / f"{r['sku']}.png"))
print(json.dumps(files))
sys.exit(bad)
