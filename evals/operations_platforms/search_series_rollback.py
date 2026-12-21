"""The preceding single-slot implementation must not consume any part of a series."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from zoneinfo import ZoneInfo

from article_rollback import client
from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile

BASE = "4bd8b008d872cf706fcab3bc76aa698f63a214bf"


def exercise(current, old):
    scope = current("seed")["context"]
    for key in ("search", "session", "revision"):
        del scope[key]
    zone = ZoneInfo(current("shift"))
    current("heartbeat")
    status = current("status", **scope)
    ctx = dict(scope, session=status["session"], revision=status["revision"])
    target = (int(time.time() + 8) // 60 + 1) * 60
    times = [datetime.fromtimestamp(target + i * 60, zone).strftime("%H:%M") for i in range(2)]
    request = dict(ctx, review=status["timing"]["review"], times=times, keyword="茶")
    enforce("rejected" in old("schedule_series", **request), "旧版接受了分时预约")
    slot = current("schedule_series", **request)
    for index in range(2):
        while time.time() < target + index * 60:
            current("heartbeat")
            time.sleep(max(0, min(4, target + index * 60 - time.time())))
        enforce("ticket" not in old("status", **scope), "旧版查询返回了执行凭据")
        fields = dict(ctx, keyword="茶", mode="search", ticket=slot["ticket"], guard_version=1)
        enforce("rejected" in old("schedule_begin", **fields), "旧版用单次预约领取了分时任务")
        permit = current("schedule_next", **fields)
        step = dict(scope, revision=ctx["revision"], attempt=permit["attempt"])
        for phase in ("navigate", "ready", "observe"):
            enforce("rejected" in old("gate", **step, phase=phase), "旧版放行了分时步骤")
            enforce(current("gate", **step, phase=phase)["phase"] == phase, "新版无法继续分时预约")
        hits = ["post_first", "post_middle"][:index + 1]
        enforce("rejected" in old("finish", **step, ids=hits), "旧版确认了分时结果")
        slot = current("finish", **step, ids=hits)
        enforce("ticket" not in current("status", **scope), "刷新状态泄露下一次执行凭据")
        enforce("rejected" in current("schedule_next", **fields), "上一时段凭据重放成功")
    receipts = slot["timing"]["booking"]["completed"]
    enforce(len(receipts) == 2 and receipts[-1]["added"] == 1 and "ticket" not in slot, "回执或结束条件不符")
    enforce(current("audit") == dict(sources=0, charges=0, checked=False), "搜索读取了文章或自动执行了其他动作")
    print("旧版拒绝两次领取、六个执行步骤和两份回执，新版完成两次，新增一条，无外部动作")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="operations-article-rollback-") as folder:
        root = Path(folder).resolve()
        runtime = interpreter(None, None, isolated_profile(root))
        previous = archived_plugin(root, runtime, BASE)
        with client(root, runtime) as current, client(root, previous) as legacy:
            exercise(current, legacy)
