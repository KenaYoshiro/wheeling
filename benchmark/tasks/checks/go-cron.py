from checklib import app, app_json


def _next(expr, start, n, *more):
    return app_json("next", expr, "--from", start, "--count", n, *more)


def check_steps_and_names():
    assert _next("*/20 9-10 * * MON-FRI", "2025-03-28T10:15:00Z", 4) == [
        "2025-03-28T10:20:00Z", "2025-03-28T10:40:00Z", "2025-03-31T09:00:00Z", "2025-03-31T09:20:00Z"]


def check_either_day_field():
    assert _next("0 0 13 * FRI", "2025-06-01T00:00:00Z", 4) == [
        "2025-06-06T00:00:00Z", "2025-06-13T00:00:00Z", "2025-06-20T00:00:00Z", "2025-06-27T00:00:00Z"]
    assert _next("0 0 29 2 *", "2025-01-01T00:00:00Z", 1) == ["2028-02-29T00:00:00Z"]


def check_time_zone_and_shortcut():
    assert _next("0 9 * * *", "2025-03-29T08:00:00Z", 2, "--tz", "Europe/Berlin") == [
        "2025-03-30T09:00:00+02:00", "2025-03-31T09:00:00+02:00"]
    assert _next("@monthly", "2025-01-01T00:00:00Z", 1) == ["2025-02-01T00:00:00Z"]


def check_invalid():
    app("next", "* * * * *", "--from", "2025-01-01T00:00:00Z", "--count", "1")
    for expr in ("61 * * * *", "* * *", "hello"):
        assert app("next", expr, "--from", "2025-01-01T00:00:00Z", "--count", "1", ok=False).returncode != 0, expr
