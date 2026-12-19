"""Compare observations by operating day and explicit capture time, independent of import order."""
from dataclasses import dataclass
from datetime import UTC, datetime
import re


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-5][0-9])",
        value,
    ):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def fields(body):
    surface, raw = body.get("surface"), body.get("observed_at")
    if surface is None and raw is None:
        return {}
    if surface not in (None, "web", "app"):
        raise ValueError("采样端仅支持 web 或 app")
    stamp = instant(raw)
    if not stamp:
        raise ValueError("请提供带时区的采样时间，如 2026-12-13T10:00:00+08:00")
    result = {"observed_at": stamp.isoformat().replace("+00:00", "Z")}
    if surface:
        result["surface"] = surface
    return result


def projected(row):
    """Pre-existing imports may contain arbitrary labels in otherwise unused fields."""
    sample = Sample(row, instant(row.get("observed_at")))
    return sample.label() or {}


@dataclass(frozen=True)
class Sample:
    row: dict
    stamp: datetime | None
    conflict: bool = False

    def combine(self, other):
        # Undated legacy readings arrive newest import first. Within one operating
        # day an explicit time outranks an unknown one, even for a missing reading.
        day, next_day = self.row.get("day") or "", other.row.get("day") or ""
        if next_day != day:
            return other if next_day > day else self
        if not other.stamp:
            return self
        if not self.stamp or other.stamp > self.stamp:
            return other
        if other.stamp == self.stamp and (other.conflict or self.row.get("value") != other.row.get("value")):
            return Sample(self.row, self.stamp, True)
        return self

    def label(self):
        if not self.stamp:
            return None
        surface = None if self.conflict else self.row.get("surface")
        return {"surface": surface if surface in ("web", "app") else None,
                "observed_at": self.stamp.isoformat().replace("+00:00", "Z")}
