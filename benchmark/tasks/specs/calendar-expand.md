`list FILE.ics --from YYYY-MM-DD --to YYYY-MM-DD` prints a JSON array of the events that start in that period (UTC, both
days included), sorted by start: `{"summary", "start", "end"}` with times in UTC like `2025-03-31T07:00:00Z`.

Recurring events are expanded (RRULE, with EXDATE exceptions and changed occurrences given by RECURRENCE-ID) and keep their
local time when daylight saving changes. Times can have a TZID with an IANA name (`Europe/Berlin`), with no VTIMEZONE in the file.
