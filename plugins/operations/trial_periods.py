"""Validate rolling trial windows at the precision actually supplied by both groups."""

from datetime import date, timedelta
from typing import NamedTuple

from .metric_samples import instant


class Period(NamedTuple):
    times: dict[str, str] | None = None
    note: str = ""


def _separate_days(day, prior, hours):
    gap = date.fromisoformat(day) - date.fromisoformat(prior)
    return gap.days * 24 >= hours


def _bounds(times):
    if not isinstance(times, dict):
        return None
    first, last = instant(times.get("first")), instant(times.get("last"))
    if first and last and first <= last:
        return first, last
    return None


def _separate_times(before, after, hours):
    return after[0] - before[1] >= timedelta(hours=hours)


def period(rows, previous, hours, start):
    """The earliest new rolling window must start after all prior samples have ended."""
    day = min(row["day"] for row in rows)
    available = (date.fromisoformat(day) - date.fromisoformat(start)).days + 1
    if available * 24 < hours:
        return Period(note="试验尚未满一个观察期，继续观察")
    stamps = [instant(row.get("observed_at")) for row in rows]
    times = None
    if any(row.get("observed_at") is not None for row in rows):
        if None in stamps:
            return Period(note="采样时刻不完整，请为试验组和对照组补齐带时区的采样时刻")
        times = {
            "first": min(stamps).isoformat().replace("+00:00", "Z"),
            "last": max(stamps).isoformat().replace("+00:00", "Z"),
        }
    if previous:
        prior = previous[-1]
        before = _bounds(prior.get("sample_times"))
        if not _separate_days(day, prior["day"], hours) or (
            before and times and not _separate_times(before, _bounds(times), hours)
        ):
            return Period(note="观察期与上一期重叠，请补充不重叠的新一期数据")
    return Period(times)


def _consistent(observations):
    if len(observations) < 2:
        return False
    first, second = observations[-2:]
    if first.get("superseded") or second.get("superseded"):
        return False
    hours = first.get("window_hours")
    if type(hours) is not int or not 1 <= hours <= date.max.toordinal() * 24:
        return False
    if not first.get("account_id") or not first.get("platform"):
        return False
    dimensions = ("result", "unit", "definition", "platform", "account_id", "window_hours")
    if any(first.get(k) != second.get(k) for k in dimensions):
        return False
    if not _separate_days(second["day"], first["day"], hours):
        return False
    # A missing key predates time tracking. Only explicit null means date-only evidence.
    if "sample_times" not in first or "sample_times" not in second:
        return False
    if first["sample_times"] is None and second["sample_times"] is None:
        return True
    before, after = _bounds(first["sample_times"]), _bounds(second["sample_times"])
    return bool(before and after and _separate_times(before, after, hours))


def advice(observations, trial):
    if not trial or not _consistent(observations):
        return "observe"
    result = observations[-1]["result"]
    if result not in ("higher", "lower"):
        return "observe"
    return "prefer" if result == trial.get("direction", "higher") else "avoid"


def verified(row):
    saved = row.get("guidance")
    return saved in ("avoid", "prefer") and saved == advice(row.get("observations", []), row.get("experiment"))
