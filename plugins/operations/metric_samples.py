"""Compare observations by operating day and explicit capture time, independent of import order."""
from dataclasses import dataclass
from datetime import UTC, date, datetime
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def calendar_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("请填写有效观察日期")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("请填写有效观察日期") from exc


def local_minute(day, clock, zone):
    if not isinstance(clock, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
        raise ValueError("请填写有效采样时刻")
    if not isinstance(zone, str) or len(zone) > 128 or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", zone):
        raise ValueError("请核对采样时区")
    try:
        local = datetime.fromisoformat(day + "T" + clock).replace(tzinfo=ZoneInfo(zone))
    except ZoneInfoNotFoundError as exc:
        raise ValueError("无法识别采样时区，请核对后再试") from exc
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("该时刻在所选时区不存在或有歧义，请核对实际采样时间")
    return local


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
