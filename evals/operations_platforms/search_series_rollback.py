"""The preceding single-slot implementation must not consume any part of a series."""
import argparse
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from zoneinfo import ZoneInfo

from article_rollback import client
from package_upgrade import archived_plugin, enforce, interpreter, isolated_profile

BASE = "4bd8b008d872cf706fcab3bc76aa698f63a214bf"
WITHOUT_LIST = "be72b1d280c265323d462700d3b8bae3a310992d"


def exercise(current, old, reading):
    seed = current("seed")
    scope = seed["context"]
    for key in ("search", "session", "revision"):
        del scope[key]
    zone = ZoneInfo(current("shift"))
    current("heartbeat")
    status = current("status", **scope)
    ctx = dict(scope, session=status["session"], revision=status["revision"])
    target = (int(time.time() + 8) // 60 + 1) * 60
    times = [datetime.fromtimestamp(target + i * 60, zone).strftime("%H:%M") for i in range(2)]
    request = dict(ctx, review=status["timing"]["review"], times=times, keyword="茶")
    action = "schedule_reading" if reading else "schedule_series"
    enforce("rejected" in old(action, **request), "旧版接受了分时预约")
    slot = current(action, **request)
    for index in range(2):
        while time.time() < target + index * 60:
            current("heartbeat")
            time.sleep(max(0, min(4, target + index * 60 - time.time())))
        enforce("ticket" not in old("status", **scope), "旧版查询返回了执行凭据")
        fields = dict(ctx, keyword="茶", mode="search", ticket=slot["ticket"], guard_version=1)
        prior = "schedule_next" if reading else "schedule_begin"
        enforce("rejected" in old(prior, **fields), "旧版领取了新版预约任务")
        permit = current("schedule_next", **fields)
        step = dict(scope, revision=ctx["revision"], attempt=permit["attempt"])
        for phase in ("navigate", "ready", "observe"):
            enforce("rejected" in old("gate", **step, phase=phase), "旧版放行了分时步骤")
            enforce(current("gate", **step, phase=phase)["phase"] == phase, "新版无法继续分时预约")
        hits = ["post_first", "post_middle"][:index + 1]
        if reading:
            hits = hits[-1:]
        enforce("rejected" in old("finish", **step, ids=hits), "旧版确认了分时结果")
        slot = current("finish", **step, ids=hits, links=["plain"] * len(hits))
        enforce("ticket" not in current("status", **scope), "刷新状态泄露下一次执行凭据")
        enforce("rejected" in current("schedule_next", **fields), "上一时段凭据重放成功")
    receipts = slot["timing"]["booking"]["completed"]
    enforce(len(receipts) == 2 and receipts[-1]["added"] == 1 and "ticket" not in slot, "回执或结束条件不符")
    enforce(current("audit") == dict(sources=0, charges=0, checked=False), "搜索读取了文章或自动执行了其他动作")
    print("旧版拒绝两次领取、六个执行步骤和两份回执，新版完成两次，新增一条，无外部动作")
    if reading:
        verify_read(current, old, ctx, slot["timing"]["booking"]["list_group"], seed)


def verify_read(current, old, ctx, group, seed):
    sample = seed["sample"]
    target = dict(ctx, batch=group, path=sample["path"])
    enforce("rejected" in old("article_list_open", **target), "旧版领取了待读权限")
    link = current("article_list_open", **target)["attempt"]
    enforce("rejected" in old("article_list_go", **target, attempt=link), "旧版接受待读派发")
    current("article_list_go", **target, attempt=link)
    landed = current("article_list_landed", **target, attempt=link)
    reading = dict(ctx, search=landed["reading"])
    start = dict(reading, path=sample["path"], mode="read", guard_version=1)
    enforce("rejected" in old("article_begin", **start), "旧版把待读当作新搜索")
    attempt = current("article_begin", **start)["attempt"]
    grant = current("article_observe", **reading, attempt=attempt, path=sample["path"])
    enforce(grant.get("phase") == "observe", f"未核对待读文章 {grant.get('rejected')}")
    payload = dict(reading, attempt=attempt, layout="article", digest=seed["digest"])
    enforce("rejected" in old("article_finish", **payload), "旧版误接收待读正文")
    receipt = current("article_finish", **payload)
    enforce("preview" in receipt and not receipt.get("trial_available"), "未取得独立预览或授予了额外权限")
    preview = receipt["preview"]
    save = dict(reading, **sample, preview=preview)
    enforce("rejected" in old("article_save", **save), "旧版误接受待读入库")
    current("article_save", **save)
    enforce(current("audit") == dict(sources=1, charges=1, checked=False), "待读入库或计费错误")
    print("旧版不能打开、读取或保存早期结果，新版独立确认入库一次")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reading", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="operations-article-rollback-") as folder:
        root = Path(folder).resolve()
        runtime = interpreter(None, None, isolated_profile(root))
        previous = archived_plugin(root, runtime, WITHOUT_LIST if args.reading else BASE)
        with client(root, runtime) as current, client(root, previous) as legacy:
            exercise(current, legacy, args.reading)
