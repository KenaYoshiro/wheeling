from pathlib import Path

from checklib import app_json

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//check//EN
BEGIN:VEVENT
UID:one@x
DTSTAMP:20250101T000000Z
SUMMARY:Stand-up\\, team A
DTSTART;TZID=Europe/Berlin:20250324T090000
DTEND;TZID=Europe/Berlin:20250324T093000
RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=5
EXDATE;TZID=Europe/Berlin:20250407T090000
END:VEVENT
BEGIN:VEVENT
UID:one@x
DTSTAMP:20250101T000000Z
RECURRENCE-ID;TZID=Europe/Berlin:20250414T090000
SUMMARY:Stand-up (moved)
DTSTART;TZID=Europe/Berlin:20250415T110000
DTEND;TZID=Europe/Berlin:20250415T113000
END:VEVENT
BEGIN:VEVENT
UID:two@x
DTSTAMP:20250101T000000Z
SUMMARY:Launch
DTSTART:20250402T150000Z
DTEND:20250402T160000Z
END:VEVENT
END:VCALENDAR
"""


def _list(a, b):
    Path("c.ics").write_text(ICS.replace("\n", "\r\n"), newline="")
    return app_json("list", "c.ics", "--from", a, "--to", b)


def check_daylight_saving():
    rows = _list("2025-03-24", "2025-03-31")
    assert [(r["start"], r["end"]) for r in rows] == [("2025-03-24T08:00:00Z", "2025-03-24T08:30:00Z"),
                                                     ("2025-03-31T07:00:00Z", "2025-03-31T07:30:00Z")], rows


def check_exceptions():
    rows = _list("2025-04-01", "2025-04-30")
    assert [r["start"] for r in rows] == ["2025-04-02T15:00:00Z", "2025-04-15T09:00:00Z", "2025-04-21T07:00:00Z"], rows


def check_summaries():
    assert [r["summary"] for r in _list("2025-04-01", "2025-04-30")] == ["Launch", "Stand-up (moved)", "Stand-up, team A"]
