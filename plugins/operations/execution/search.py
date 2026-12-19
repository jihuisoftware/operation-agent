"""Search inputs shared by device adapters. No page code or device credentials."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SearchRequest:
    keyword: str
    limit: int

    def __post_init__(self):
        if not isinstance(self.keyword, str) or not 0 < len(self.keyword.strip()) <= 120:
            raise ValueError("请输入 1 至 120 字的关键词")
        if type(self.limit) is not int or not 1 <= self.limit <= 5:
            raise ValueError("每次可读取 1 至 5 条结果")
        object.__setattr__(self, "keyword", self.keyword.strip())
