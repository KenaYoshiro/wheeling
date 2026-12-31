# requires: icalendar, recurring-ical-events, tzdata
import json
import sys
from datetime import UTC, date, timedelta

import icalendar
import recurring_ical_events

c = icalendar.Calendar.from_ical(open(sys.argv[2], "rb").read())
a, b = date.fromisoformat(sys.argv[4]), date.fromisoformat(sys.argv[6])


def z(d):
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


rows = [
    {"summary": str(e["SUMMARY"]), "start": z(e["DTSTART"].dt), "end": z(e["DTEND"].dt)}
    for e in recurring_ical_events.of(c).between(a - timedelta(1), b + timedelta(2))
]
print(json.dumps(sorted((r for r in rows if str(a) <= r["start"][:10] <= str(b)), key=lambda r: r["start"])))
