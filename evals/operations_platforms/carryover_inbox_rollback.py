"""Cross an operating-day boundary with a manual site reply while alternating clients."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from notification_rollback import WORKER
from package_upgrade import enforce
from site_reply_checks_rollback import setup, hold
from site_reply_rollback import request
from version_steps import replay

BEFORE = "a4588100a4859422b37790c28e447c3c41cdf8b2"
MORNING = datetime(2026, 11, 5, 1, 30, tzinfo=UTC)


def poll(store, seconds, *, modern, worker="desk", ack=None):
    from plugins.operations import workspace_broker

    extra = {"carryover_inbox": True} if modern else {}
    stamp = (MORNING + timedelta(seconds=seconds)).timestamp()
    with patch("time.time", return_value=stamp):
        result = workspace_broker.poll(
            store.workspace,
            store.scope["account"],
            worker,
            False,
            notify=True,
            carryover=True,
            notice_ack=[ack] if ack else [],
            **extra,
        )
    enforce(not result["command"], "提醒产生了网页命令")
    return [n for n in result["operator_notices"] if n.get("carryover_day")]


def seed(store, data):
    from plugins.operations import readiness

    setup(store, data)
    with patch("plugins.operations.site_reply_checks.now_iso", return_value="2026-11-04T15:50:00+00:00"):
        hold(store, data)
    readiness.takeover(store, WORKER, False)
    enforce(not poll(store, 0, modern=False), "旧版把手动回复当作普通动作")


def current(store, data):
    from plugins.operations import attention

    page = attention.listing(store, "carryover", day="2026-11-05")
    (notice,) = poll(store, 60, modern=True)
    enforce(
        page["total"] == 0 and page["inbox"]["total"] == 1 and page["inbox"]["items"][0]["id"] == data["id"],
        "跨日清单未分开通知和普通动作",
    )
    enforce("2026-11-04" in notice["message"] and data["id"] not in str(notice), "提醒不准确或出现收件标识")
    data["lease"] = notice["id"]


def legacy(store, data):
    from plugins.operations.dashboard import message_api

    enforce(not poll(store, 120, modern=False, worker="old"), "旧版收到无法展示的消息提醒")
    row = message_api.detail(data["id"])
    enforce(row["state"] == "site_checking", "回退改变待核对状态")


def reconnect(store, data):
    (notice,) = poll(store, 180, modern=True, worker="new")
    enforce(notice["id"] == data["lease"], "断线重领改变了提醒身份")
    enforce(not poll(store, 181, modern=True, worker="new", ack=notice["id"]), "签收后重复提醒")


def tomorrow(store, data):
    enforce(not poll(store, 240, modern=True), "重启重复提醒")
    (notice,) = poll(store, 86400, modern=True)
    enforce(notice["id"] != data["lease"] and notice["carryover_day"] == "2026-11-06", "新运营日漏报")


def resolve(store, data):
    from plugins.operations.dashboard import message_api

    row = message_api.detail(data["id"])
    message_api.update(
        data["id"], request(row, "site_conclude", result="stop", confirmed=True, note="无法核实，停止处理")
    )


def audit(store, data):
    from plugins.operations import attention

    enforce(not poll(store, 86520, modern=True), "旧版办结后重领了过期提醒")
    enforce(not attention.listing(store, "carryover", day="2026-11-06").get("inbox"), "办结后仍显示旧通知")
    with store.connection() as db:
        enforce(
            not db.execute(
                "SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits"
            ).fetchone(),
            "出现了外发或写许可",
        )
        enforce(
            not db.execute("SELECT 1 FROM events WHERE kind IN ('model_call','image_call')").fetchone(),
            "跨日提醒调用了模型",
        )


STEPS = {fn.__name__: fn for fn in (seed, current, legacy, reconnect, tomorrow, resolve, audit)}


def stage(store, operation, data):
    STEPS[operation](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-carryover-inbox-",
        BEFORE,
        "execution.carryover",
        {
            "seed": "legacy",
            "current": "active",
            "legacy": "legacy",
            "reconnect": "active",
            "tomorrow": "active",
            "resolve": "legacy",
            "audit": "active",
        },
        stage,
    )
