`next EXPRESSION --from TIME --count N [--tz ZONE]` prints a JSON array of the next N times a cron schedule fires strictly after
TIME (RFC 3339, like `2025-03-28T10:00:00Z`), as RFC 3339 times with the zone's offset. The zone is an IANA name; the default is UTC,
written as `Z`.

Expressions have the five standard fields: minute, hour, day of month, month, day of week. They support `*`, lists, ranges,
steps (`*/15`, `9-17/2`), names (`MON-FRI`, `JAN`) and the shortcuts `@hourly`, `@daily`, `@weekly`, `@monthly` and `@yearly`. When both
day fields are restricted, either one matching is enough. An invalid expression is an error (non-zero exit code).
