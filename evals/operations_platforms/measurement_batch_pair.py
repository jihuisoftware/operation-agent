"""Measure real topic ledger work for the same 20 operator observations in two plugin versions."""
from contextlib import contextmanager
from unittest.mock import patch

from measurement_batch_rollback import BASE
from measurement_history_rollback import PRIOR, prepare
from package_upgrade import enforce
from version_steps import paired


def seed(store, data):
    from tests.plugins.test_operations_topic_feedback import publish

    prepare(store, data)
    keys = [data["action"]]
    for index in range(1, 20):
        key = f"weekly-{index}"
        publish(store, key)
        keys.append(key)
    with store.connection() as db:
        db.execute("UPDATE actions SET day=? WHERE kind='publish'", (data["sunday"],))
    data["items"] = [dict(action_id=key, day=data["day"], time="", value=i) for i, key in enumerate(keys)]
    return data


def capture(store, data):
    from plugins.operations.dashboard import content_api, operator_api
    from plugins.operations.store import Store

    counts = {"ledger_steps": 0, "requests": 0}
    connection = Store.connection

    def count():
        counts["ledger_steps"] += 1

    @contextmanager
    def measured(source):
        with connection(source) as db:
            db.set_progress_handler(count, 1)
            try:
                yield db
            finally:
                db.set_progress_handler(None, 0)

    def request(endpoint, *args):
        counts["requests"] += 1
        return endpoint(*args)

    with patch.object(Store, "connection", measured):
        week, = request(operator_api.overview)["measurement_history"]
        enforce(week["pending"] == len(data["items"]), "起始待填作品不一致")
        if "batch" in week:
            body = dict(target_topic=week["topic_id"], week_start=week["week_start"], key=week["batch"]["key"],
                        items=data["items"])
            result = request(operator_api.weekly_measurements, "preview", body)
            request(operator_api.weekly_measurements, "save", dict(body, review=result["review"]))
        else:
            metric = {name: PRIOR[name] for name in ("name", "definition", "unit", "window_hours")}
            for item in data["items"]:
                action = item["action_id"]
                view = request(content_api.measurements, action)
                entry = dict(metric, key=view["key"], day=item["day"], time=item["time"], value=item["value"])
                request(content_api.record_measurement, action, entry)
        after, = request(operator_api.overview)["measurement_history"]
    expected = {item["action_id"]: item["value"] for item in data["items"]}
    actual = {item["action_id"]: item["value"] for item in after["items"]}
    enforce(actual == expected and after["pending"] == 0, "复盘作品或零值不符")
    with store.connection() as db:
        metrics = [list(row) for row in db.execute("SELECT id,data FROM objects WHERE kind='metric' ORDER BY id")]
        enforce(not db.execute("SELECT 1 FROM metric_review_due").fetchone(), "有未处理的指标更正")
    return dict(counts=counts, metrics=metrics, summary=after["items"])


def stage(store, operation, data):
    return seed(store, data) if operation == "seed" else capture(store, data)


def compare(before, after):
    enforce(before["metrics"] == after["metrics"] and before["summary"] == after["summary"], "新旧读数或复盘不同")
    enforce(before["counts"]["requests"] == 42 and after["counts"]["requests"] == 4, "新旧流程请求数量不符")
    print(len(after["summary"]), "posts, same readings and review", before["counts"], after["counts"])


if __name__ == "__main__":
    paired(__file__, "operations-weekly-measurements-", BASE, "weekly_measurements", stage, compare)
