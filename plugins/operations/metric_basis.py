"""Comparable public readings and their external publication identities."""

from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from sys import float_info
import re
from typing import NamedTuple
from urllib.parse import urlsplit

from .collection_validation import canonical_url
from .metric_samples import Sample, fields, instant
from .trial_periods import Period, period


class Basis(NamedTuple):
    platform: str
    account_id: str
    name: str
    definition: str
    unit: str
    window_hours: int


def duration(value):
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,8}", value):
        value = int(value)
    if type(value) is not int or not 1 <= value <= date.max.toordinal() * 24:
        raise ValueError("观察时长须为正整数小时，未知时请填 null")
    return value


def publication_key(value):
    """Only an explicit external identity or a registered publication URL can merge posts."""
    if not isinstance(value, str) or not value.strip() or len(value) > 2048 or not value.isprintable():
        raise ValueError("请提供有效的公开作品编号或作品链接")
    key = value.strip()
    if "://" in key:
        parts = urlsplit(key)
        if parts.hostname == "www.xiaohongshu.com" and re.fullmatch(
                r"/(?:explore|search_result|discovery/item)/[a-fA-F0-9]{24}/?", parts.path):
            from .execution.xhs_read import note_link
            key = note_link(key)[0].rsplit("/", 1)[-1]
        else:
            key = canonical_url(key)
            if parts.fragment.startswith(("/", "!/")):
                key += "#" + parts.fragment
    return sha256(key.encode()).hexdigest()


def normalized(body):
    row = {**body, **fields(body)}
    for key in ("id", "platform", "account_id", "content_id", "unit", "name", "definition", "source"):
        if row.get(key) is not None:
            if not isinstance(row[key], str):
                raise ValueError("指标编号、平台、账号、稿件编号、单位、名称、口径和来源须为文本")
            row[key] = row[key].strip()
    if "window_hours" in row:
        row["window_hours"] = duration(row["window_hours"])
    if row.get("value") is not None and not numeric(row["value"]):
        raise ValueError("指标值必须是有限数值或 null，缺失不能填零")
    row.pop("publication_key", None)
    if row.get("publication_id") is not None:
        row["publication_key"] = publication_key(row.pop("publication_id"))
    return row


def numeric(value):
    return type(value) in (int, float) and abs(value) <= float_info.max


def basis(row):
    if row.get("visibility", "public") != "public" or row.get("debug_id"):
        return None
    if any(not isinstance(row.get(key), str) or not row[key].strip()
           for key in ("platform", "account_id", "name", "definition", "content_id")):
        return None
    if row["account_id"].strip() == "人工发布" or not isinstance(row.get("unit") or "", str):
        return None
    hours = row.get("window_hours")
    if type(hours) is not int or not 1 <= hours <= date.max.toordinal() * 24:
        return None
    return Basis(row["platform"], row["account_id"], row["name"], row["definition"], row.get("unit") or "", hours)


@dataclass
class Readings:
    """Each manuscript and each known external publication contributes at most once."""
    _contents: dict = field(default_factory=dict)

    def add(self, row):
        content = row["content_id"]
        sample = Sample(row, instant(row.get("observed_at")))
        previous = self._contents.get(content)
        self._contents[content] = previous.combine(sample) if previous else sample

    def subjects(self):
        grouped = {}
        for content, sample in self._contents.items():
            public = sample.row.get("publication_key")
            key = ("post", public) if public else ("draft", content)
            previous = grouped.get(key)
            grouped[key] = previous.combine(sample) if previous else sample
        return grouped.values()

    @property
    def valid(self):
        return {s.row["content_id"]: s.row for s in self.subjects()
                if not s.conflict and numeric(s.row.get("value"))}

    @property
    def missing(self):
        return sum(s.conflict or not numeric(s.row.get("value")) for s in self.subjects())

    @property
    def conflicts(self):
        return sum(s.conflict for s in self.subjects())

    def latest(self):
        latest = max((s for s in self.subjects() if s.stamp), key=lambda s: s.stamp, default=None)
        return latest.label() if latest else None


def daily(rows):
    """Exclude contradictory observations from evidence without losing missing values."""
    groups = {}
    for row in rows:
        if key := basis(row):
            groups.setdefault((row.get("day"), key), Readings()).add(row)
    return [s.row for group in groups.values() for s in group.subjects() if not s.conflict]


def comparable_sample(group, measures, trial, previous, day) -> Period | None:
    ids = group["observed"] + group["controls"]
    if not group["observed"] or not group["controls"] or any(k not in measures for k in ids):
        return None
    current = [measures[k] for k in ids]
    key = basis(current[0])
    if not key or key.name != trial["metric"] or any(group.get(k) != value for k, value in key._asdict().items()
                                                     if k != "name"):
        return None
    readings = Readings()
    for row in current:
        if basis(row) != key or not trial["start"] <= (row.get("day") or "") <= day:
            return None
        readings.add(row)
    if len(readings.valid) != len(ids):
        return None
    return period(current, previous, key.window_hours, trial["start"])
