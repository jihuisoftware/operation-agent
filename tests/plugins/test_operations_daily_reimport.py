"""A client using the earlier observation ID scheme must not relearn decisions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from plugins.operations import feedback, operator_memory
from plugins.operations.store import encoded
from tests.plugins import test_operations_daily_experience as daily

plan = daily.plan


def remember_legacy(store, item):
    fields = ("id", "content_id", "value", "source", "title")
    old = [{key: r.get(key) for key in fields} for r in item["evidence"]]
    identity = operator_memory.identity("内容实验", item["text"], old)
    operator_memory.remember(
        store, "内容实验", item["text"], item["evidence"], platform=item["platform"], key=identity
    )


@pytest.mark.parametrize("action", ["adopt", "expire", "remove"])
def test_reranking_and_repeated_imports_cannot_duplicate_or_resurrect_a_decision(plan, action):
    store, day, report, row = daily.initial(plan)
    chosen = daily.choose(store, row, action)
    (original,) = report["effect_review"]["suggestions"]
    remember_legacy(store, original)
    assert daily.entries(store) == [chosen]
    daily.point(store, day, "late", 13, "post-b", time="12:00:00Z")
    (changed,) = feedback.review(store, day)["suggestions"]
    assert changed["text"] != original["text"]
    (prior,) = daily.entries(store)
    remember_legacy(store, changed)
    assert daily.entries(store) == [prior] and prior["status"] == chosen["status"]
    if action == "remove":
        assert set(prior) == {"id", "topic_id", "revision", "status", "last_action"}


@pytest.mark.parametrize(
    "change", ["unit", "account_id", "platform", "name", "definition", "window_hours", "day", "topic"]
)
def test_an_independent_day_topic_or_basis_can_still_learn(plan, change):
    store, day, report, row = daily.initial(plan)
    daily.choose(store, row, "remove")
    (original,) = report["effect_review"]["suggestions"]
    item = {**original, "text": "另一个统计范围", "evidence": [dict(r) for r in original["evidence"]]}
    if change == "topic":
        business = store.scope["business_id"]
        store = store.workspace.store(
            business, store.workspace.create("第二主题", business=business)["topic_id"]
        )
    else:
        for sample in item["evidence"]:
            sample[change] = {
                "window_hours": 48,
                "day": (date.fromisoformat(day) + timedelta(days=1)).isoformat(),
            }.get(change, "其他")
        item["platform"] = item["evidence"][0]["platform"]
    remember_legacy(store, item)
    active = [r for r in daily.entries(store) if r["status"] != "removed"]
    assert len(active) == 1 and active[0]["statement"] == item["text"]


def test_competing_imports_keep_one_observation_and_do_not_block_its_future_edit(plan):
    store, today, _ = plan
    daily.point(store, today, "a", 8, "post-a")
    daily.point(store, today, "b", 2, "post-b")
    with store.connection() as db:
        (item,) = feedback.comparisons(db, feedback.readings(db, today))
    variant = {**item, "text": "换了导入标题"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda suggestion: remember_legacy(store, suggestion), [item, variant]))
    (row,) = daily.entries(store)
    edited = operator_memory.decide(
        store,
        "experience",
        row["id"],
        dict(
            action="edit",
            revision=row["revision"],
            epoch=store.scope["run_epoch"],
            statement="手动修订后的经验",
        ),
    )
    assert edited["statement"] == "手动修订后的经验"
    feedback.review(store, today)
    assert daily.entries(store) == [edited]


def test_removal_before_transfer_survives_an_older_client_on_the_destination(plan, tmp_path):
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces

    store, _, report, row = daily.initial(plan)
    removed = daily.choose(store, row, "remove")
    business, topic = store.scope["business_id"], store.scope["id"]
    archive = tmp_path / "removed.zip"
    portable.export_business(store.workspace, business, archive)
    directory = Workspaces(tmp_path / "other")
    assert portable.restore(directory, archive)["paused"]
    restored = directory.store(business, topic)
    assert restored.scope["paused"] and daily.entries(restored) == [removed]
    directory.update_state("businesses", business, "resume")
    resumed = directory.store(business, topic)
    (original,) = report["effect_review"]["suggestions"]
    remember_legacy(resumed, original)
    assert daily.entries(resumed) == [removed]
    assert not resumed.policy()[1]["enabled"] and not resumed.objects("content_release")


def test_restore_preserves_distinct_records_which_already_existed_in_the_archive(plan, tmp_path):
    from hashlib import sha256
    import json
    from zipfile import ZipFile
    from plugins.operations import portable
    from plugins.operations.workspaces import Workspaces

    store, _, report, row = daily.initial(plan)
    business, topic = store.scope["business_id"], store.scope["id"]
    archive = tmp_path / "old-comparisons.zip"
    portable.export_business(store.workspace, business, archive)
    with ZipFile(archive) as source:
        data = json.loads(source.read("manifest.json"))
    (first,) = [item for item in data["resources"] if item["kind"] == "experience"]
    earlier = dict(row, id="historical", statement="早期版本另行保留的观察")
    earlier.pop("daily_comparison")
    data["resources"].append(dict(first, id=earlier["id"], data=encoded(earlier)))
    payload = encoded(data).encode()
    with ZipFile(archive, "w") as target:
        target.writestr("manifest.json", payload)
        target.writestr("manifest.sha256", sha256(payload).hexdigest())
    directory = Workspaces(tmp_path / "restored")
    assert portable.restore(directory, archive)["paused"]
    restored = directory.store(business, topic)
    assert {r["id"]: r for r in daily.entries(restored)} == {row["id"]: row, earlier["id"]: earlier}
    directory.update_state("businesses", business, "resume")
    active = directory.store(business, topic)
    (original,) = report["effect_review"]["suggestions"]
    remember_legacy(active, original)
    assert len(daily.entries(active)) == 2
