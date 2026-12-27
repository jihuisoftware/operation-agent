"""One historical publication, one explicit preference and a withdrawal across plugin versions."""
from copy import deepcopy
import json

from package_upgrade import enforce
from version_steps import replay

BASE = "a8bc12123beebf462c8ba4c95749111875f9a20c"


def seed(store, data):
    from pytest import MonkeyPatch

    from plugins.operations import login_status, service
    from plugins.operations.policy import DEFAULT, local_day
    from tests.plugins import test_operations_write_attempts as publications
    from tests.plugins.operations_support import prepare_materials
    from tests.plugins.test_operations_topics import source

    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="小户型厨房", goal="厨房改造", account_id="me")
    policy["modules"].update(publish=True, research=True, organize=True, topics=True)
    store.configure(policy, 0)
    day = local_day(policy)
    data["day"] = day
    source(store, day)
    with MonkeyPatch.context() as patch:
        prepare_materials(store, policy, day, patch)
    store.claim("web", busy=True)
    login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="me"))
    enforce(publications.queue(store), "历史样稿没有入队")
    command = publications.poll(store)["command"]
    publications.grant(store, command)
    proof = {**publications.REFERENCE, "state": "published", "evidence": "offline matched receipt",
             "publication": {"execution": "verified", "platform": "published", "content": "matched"}}
    store.acknowledge(command["id"], "web", proof, write_attempt=command["write_attempt"])
    service.add_record(store, "metric", dict(
        id="historical", account_id="me", platform="xiaohongshu", content_id="approved", day=day,
        publication_id=publications.NOTE, name="咨询", definition="仅本机核对的读数", value=0,
        unit="次", source="离线登记", window_hours=24,
    ))


def review(store, data):
    from pytest import MonkeyPatch

    from plugins.operations import topics
    from plugins.operations.dashboard import topics_api as api
    from tests.plugins.operations_support import record_agent_requests
    from tests.plugins.test_operations_topic_agent import TOOLS

    row, = api.feedback_catalog()["items"]
    metric, = row["metrics"]
    enforce(metric["value"] == 0 and not metric["conflict"], "缺少有效零值")
    saved = api.feedback_change(dict(key=row["key"], revision=0, direction="extend"))["items"][0]
    data["withdraw"] = dict(key=row["key"], revision=saved["revision"], direction="")
    version, policy = store.policy()
    with MonkeyPatch.context() as patch:
        calls = record_agent_requests(patch, lambda _: {"topics": [
            {"title": "新证据下的厨房改造", "source_ids": ["source"]},
            {"title": "旧稿不算资料", "source_ids": ["approved"]},
        ]}, expected_tools=TOOLS)
        topics.generate_topics(store, policy, data["day"], version)
        topics.generate_topics(store, policy, data["day"], version)
        enforce(len(calls) == 1, "输入未变却重复请求模型")
        model = json.loads(calls[0][-1]["content"])
        post, = model["recent_content"]
        enforce(post["next_topic"] == "继续深挖" and "body" not in post, "反馈缺失或附带旧稿")
        enforce("仅本机核对的读数" not in str(calls), "选题反馈带出本地指标")
    batch = api.topics_catalog()
    enforce(len(batch["candidates"]) == 1, "把旧稿当作引用资料")
    selected = api.select_topic(dict(version=version, brief_id=batch["brief_id"], candidate_index=0))
    data["selected"] = selected["id"]


def revoke(store, data):
    from plugins.operations.dashboard import topics_api as api

    api.feedback_change(data["withdraw"])
    enforce(api.topics_catalog()["feedback_stale"], "撤回没有停用旧推荐")


def audit(store, data):
    from plugins.operations import topics

    batch = topics.catalog(store, day=data["day"])
    enforce(not batch["candidates"], "旧推荐仍可自动选用")
    enforce(batch["selected"]["id"] == data["selected"], "已指定选题发生变化")
    with store.connection() as db:
        enforce(db.execute("SELECT count(*) FROM actions").fetchone()[0] == 1, "反馈新增了外部动作")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "反馈新增了提交许可")
        enforce(db.execute("SELECT count(*) FROM objects WHERE kind='topic_feedback'").fetchone()[0] == 1,
                "同篇反馈被重复学习")


def stage(store, operation, data):
    steps = {"seed": seed, "review": review, "revoke": revoke, "legacy": audit, "reopen": audit}
    steps[operation](store, data)
    return data


if __name__ == "__main__":
    replay(__file__, "operations-topic-feedback-", BASE, "topics",
           dict(seed="legacy", review="active", revoke="active", legacy="legacy", reopen="active"), stage)
