"""Backup keeps disputed attribution reversible, without copying enrollment or device capabilities."""
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from plugins.operations import platform_trials, portable, trial_attribution
from plugins.operations.planning.readings import readings
from plugins.operations.workspaces import Workspaces
from tests.plugins import test_operations_trial_attribution as support
from tests.plugins import test_operations_trial_web_check as web

lesson = web.lesson


def challenged(lesson, path, *, phone_handoff=True):
    call, store, link, ctx, key, receipt = web.setup(lesson, phone_handoff=phone_handoff)
    support.measure(store, ctx, key, receipt["day"])
    support.compare(call, link, True)
    portable.export_business(store.workspace, store.scope["business_id"], path)
    return store, key, receipt


@pytest.mark.parametrize("phone_handoff,schema", [(False, 4), (True, 5)])
def test_twice_restored_trial_is_reviewable_but_not_a_new_trial_or_authority(lesson, tmp_path, phone_handoff, schema):
    path = tmp_path / "held.zip"
    store, key, receipt = challenged(lesson, path, phone_handoff=phone_handoff)
    with ZipFile(path) as archive:
        raw = archive.read("manifest.json")
        assert b"generation" not in raw and b"session" not in raw
        if not phone_handoff:
            assert b"trial_handoff" not in raw
        else:
            topic, = json.loads(raw)["topics"]
            assert all(item["kind"] != "trial_handoff" for item in topic["objects"])
            effect, = topic["effects"]
            assert effect["operation"] == "trial_handoff" and effect["state"] == "applied"
    for copy in ("first", "second"):
        assert portable.verify(path)["schema"] == schema
        directory = Workspaces(tmp_path / copy)
        assert portable.restore(directory, path)["paused"]
        new = directory.store(store.scope["business_id"], store.scope["id"])
        assert not new.policy()[1]["enabled"] and not any(new.policy()[1]["allowed"].values())
        draft, = platform_trials.drafts(new)
        assert draft["id"] == key and draft["restored_trial"] and draft["web_check"]["disputes"] == ["text"]
        assert draft["publication_url"] == receipt["url"] and len(draft["measurements"]) == 1
        assert not new.objects("trial_handoff")
        with new.connection() as db:
            assert db.execute("SELECT count(*) FROM directory.transfer_effects WHERE operation='trial_handoff' "
                              "AND state='applied'").fetchone()[0] == int(phone_handoff)
            assert trial_attribution.count(db) == 1
            assert not readings(db, receipt["day"])
            assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
            assert not db.execute("SELECT 1 FROM directory.resources WHERE business_id=? AND kind='candidate'",
                                  (store.scope["business_id"],)).fetchone()
        path = tmp_path / (copy + ".zip")
        portable.export_business(directory, store.scope["business_id"], path)


@pytest.mark.parametrize("change", ["remove", "permission", "wrong_post", "downgrade", "expose"])
def test_broken_hold_manifest_never_installs_partial_business(lesson, tmp_path, change):
    path = tmp_path / "held.zip"
    source, _, _ = challenged(lesson, path)
    with ZipFile(path) as archive:
        data = json.loads(archive.read("manifest.json"))
    topic, = data["topics"]
    assert topic.get("trial_checks")
    entry, = topic["trial_checks"]
    if change == "remove":
        topic["trial_checks"] = []
    if change == "permission":
        entry["draft"]["authorized"] = True
    if change == "wrong_post":
        entry["receipt"]["url"] = "https://other.example.org/post/contradiction"
    if change == "downgrade":
        data["schema"] = 2
    if change == "expose":
        metric, = (row for row in topic["objects"] if row["kind"] == "metric")
        metric["data"]["visibility"] = "public"
    raw = json.dumps(data).encode()
    with ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sha256", sha256(raw).hexdigest())
    directory = Workspaces(tmp_path / "destination")
    with pytest.raises(ValueError):
        portable.restore(directory, path)
    with directory.connection() as db:
        assert not db.execute("SELECT 1 FROM businesses WHERE id=?", (source.scope["business_id"],)).fetchone()
