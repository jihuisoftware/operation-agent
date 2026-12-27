"""Reopen a private topic across the first cross-day checklist and reminder migration."""

from datetime import UTC, datetime
from unittest.mock import patch

from package_upgrade import enforce
from version_steps import replay

BASE = "8568cb0c3e402f747c54cdcd7041352396838763"
START = datetime(2026, 11, 5, 1, 30, tzinfo=UTC).timestamp()


def initial(store, data):
    version, policy = store.policy()
    policy.update(
        enabled=True,
        topic="离线演练",
        goal="跨日核对",
        timezone="Asia/Shanghai",
        work_start="08:00",
        work_end="20:00",
    )
    policy["modules"]["research"] = True
    store.configure(policy, version)
    with store.connection() as db:
        enforce(
            not db.execute("SELECT 1 FROM directory.sqlite_master WHERE name='carryover_notices'").fetchone(),
            "旧版误用了跨日回执表",
        )
        for key in ("first", "second"):
            db.execute(
                """INSERT INTO actions VALUES (?, '2026-11-04', ?, 'comment', ?,
                          'unknown', '{}', '{}', '2026-11-04T02:00:00Z')""",
                (key, version + 1, key),
            )


def poll(store, seconds, *, legacy=False, acknowledge=None):
    from plugins.operations.workspace_broker import poll as refresh

    args = {} if legacy else {"carryover": True, "notice_ack": [acknowledge] if acknowledge else []}
    with patch("time.time", return_value=START + seconds):
        result = refresh(store.workspace, store.scope["account"], str(seconds), False, notify=True, **args)
    enforce(not result["command"], "跨日核对产生了命令")
    return result["operator_notices"]


def upgrade(store, data):
    (item,) = poll(store, 0)
    enforce("2 条" in item["message"], "未识别旧版未决记录")
    data["id"] = item["id"]


def rollback(store, data):
    from plugins.operations import service

    enforce(not poll(store, 60, legacy=True), "旧版收到不支持的提醒")
    service.resolve_action(store, "first", "confirmed", "回退期间人工核对")


def reconnect(store, data):
    (item,) = poll(store, 120)
    enforce(item["id"] == data["id"] and "1 条" in item["message"], "重连后未重新统计剩余条数")
    enforce(not poll(store, 120, acknowledge=item["id"]), "签收后重复提醒")


def restart(store, data):
    enforce(not poll(store, 180), "重启后回执丢失")


def tomorrow(store, data):
    (item,) = poll(store, 86400)
    enforce(item["id"] != data["id"] and "1 条" in item["message"], "新运营日漏报或重复计数")


def finish(store, data):
    from plugins.operations import service

    service.resolve_action(store, "second", "confirmed", "旧版核对剩余记录")


def audit(store, data):
    enforce(not poll(store, 86500), "全部核对后仍投递旧提醒")
    with store.connection() as db:
        enforce(
            db.execute("SELECT count(*) FROM actions WHERE state='confirmed'").fetchone()[0] == 2,
            "人工结论丢失",
        )
        enforce(
            not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone(),
            "出现了外发命令或许可",
        )


STEPS = {
    step.__name__: step for step in (initial, upgrade, rollback, reconnect, restart, tomorrow, finish, audit)
}


def stage(store, step, data):
    STEPS[step](store, data)
    return data


if __name__ == "__main__":
    replay(
        __file__,
        "operations-carryover-rollback-",
        BASE,
        "workspace_broker",
        {
            "initial": "legacy",
            "upgrade": "active",
            "rollback": "legacy",
            "reconnect": "active",
            "restart": "active",
            "tomorrow": "active",
            "finish": "legacy",
            "audit": "active",
        },
        stage,
    )
