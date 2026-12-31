# requires: cronsim, tzdata
import argparse
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from cronsim import CronSim

p = argparse.ArgumentParser()
p.add_argument("cmd")
p.add_argument("expr")
p.add_argument("--from", dest="f")
p.add_argument("--count", type=int)
p.add_argument("--tz", default="UTC")
a = p.parse_args()
e = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
    "@yearly": "0 0 1 1 *",
}.get(a.expr, a.expr)
it = CronSim(e, datetime.fromisoformat(a.f).astimezone(ZoneInfo(a.tz)))
print(json.dumps([next(it).isoformat().replace("+00:00", "Z") for _ in range(a.count)]))
