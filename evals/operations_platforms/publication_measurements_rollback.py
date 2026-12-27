"""Read a publication measurement after downgrade and reconcile its lost response on upgrade."""
from package_upgrade import enforce
from topic_feedback_rollback import seed
from version_steps import replay

BASE = "95c2afd1c4d9ccbb930a871cb09920022b434691"


def register(store, data):
    from plugins.operations.dashboard import content_api as api

    with store.connection() as db:
        action, = db.execute("SELECT id FROM actions WHERE kind='publish'").fetchone()
    data["action"] = action
    view = api.measurements(action)
    enforce(view["key"] == api.publication(action)["measurement_key"], "发布记录归属不一致")
    data["sample"] = dict(
        key=view["key"], day=data["day"], time="", window_hours=48, name="咨询",
        definition="去重访客", unit="次", value=7,
    )
    # The original response does not reach the operator.
    api.record_measurement(action, data["sample"])


def verify(store, data):
    from plugins.operations import topic_feedback

    article, = topic_feedback.catalog(store)["items"]
    enforce(article["origin"]["action_id"] == data["action"], "原发布动作发生变化")
    readings = {r["window_hours"]: r["value"] for r in article["metrics"]}
    enforce(readings == {24: 0, 48: 7}, "不同观察时长被合并或零值丢失")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM objects WHERE kind='metric'").fetchone()[0] == 2,
                "读数丢失或重复")
        enforce(db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1, "新增了外部动作")
        enforce(db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1, "新增了网页命令")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "新增了写许可")
        enforce(not db.execute("SELECT 1 FROM publication_samples").fetchone(), "人工值冒充了原帖网页采样")


def recover(store, data):
    from plugins.operations.dashboard import content_api as api

    action, sample = data["action"], data["sample"]
    restored = api.check_measurement(action, sample)
    enforce(restored["state"] == "recorded", "没有查到已落库的读数")
    enforce(api.record_measurement(action, sample) == restored, "同一采样没有防重")
    verify(store, data)


def stage(store, operation, data):
    steps = dict(seed=seed, register=register, legacy=verify, recover=recover, reopen=verify)
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-publication-measurements-", BASE, "topic_feedback",
           dict(seed="legacy", register="active", legacy="legacy", recover="active", reopen="active"), stage)
