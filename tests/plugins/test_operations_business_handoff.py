import pytest

from plugins.operations.workspace_execution import check_running
from plugins.operations.workspaces import Workspaces


def test_create_switches_business_and_old_run_cannot_resume(tmp_path):
    directory = Workspaces(tmp_path)
    first = directory.create("甲")
    a = directory.store(first["business_id"], first["topic_id"])
    check_running(a)
    other = directory.create("乙")
    with pytest.raises(ValueError):
        check_running(a)
    b = directory.store(other["business_id"], other["topic_id"])
    assert b.scope["account"] == a.scope["account"]
    check_running(b)
    directory.update_state("businesses", first["business_id"], "resume")
    with pytest.raises(ValueError):
        check_running(a)
    with pytest.raises(ValueError):
        check_running(b)
    reopened = Workspaces(tmp_path).store(first["business_id"], first["topic_id"])
    check_running(reopened)


def test_profiles_wait_for_old_submission_before_new_business_can_work(
    tmp_path, monkeypatch
):
    import time
    from plugins.operations.business_run import permit_submit

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    primary = Workspaces()
    source = primary.store()
    from plugins.operations.workspace_execution import observe_account
    observe_account(source, dict(worker="worker", platform="xiaohongshu", state="logged_in", account_id="me"))
    with source.connection() as db:
        db.execute(
            "INSERT INTO commands VALUES ('sent',NULL,'publish',json_object('run_epoch',?,'account_id','me'),'running','worker',?,'{}')",
            (source.scope["run_epoch"], time.time() + 60),
        )
        permit_submit(source, db, "sent", "worker", source.scope["run_epoch"])
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profiles" / "two"))
    other = Workspaces()
    other.update_state("businesses", other.store().scope["business_id"], "resume")
    with pytest.raises(ValueError):
        check_running(other.store())
    with pytest.raises(ValueError):
        check_running(source)
    source.acknowledge("sent", "worker", {"state": "published", "evidence": "已发送"})
    check_running(other.store())
    with pytest.raises(ValueError):
        check_running(source)


def test_handoff_withdraws_releases_and_failed_folder_does_not_switch(
    tmp_path, monkeypatch
):
    from plugins.operations import business_folders
    from plugins.operations.business_run import stop_receipt
    from uuid import uuid4

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "profile"))
    directory = Workspaces()
    first = directory.store()
    first.put(
        "content_release",
        {"state": "scheduled", "content_id": "a", "revision": 1},
        "content-release:a",
    )
    body = {"name": "B", "folder": str(tmp_path / "new"), "request_id": str(uuid4())}
    with pytest.raises(ValueError):
        business_folders.create(directory, {**body, "selected_existing": True})
    check_running(first)
    second = business_folders.create(directory, body)
    assert business_folders.create(directory, body) == second
    receipt = stop_receipt(directory)
    assert receipt["unscheduled"] == 1
    assert stop_receipt(directory) == receipt
    old = directory.store(first.scope["business_id"], first.scope["id"])
    assert old.objects("content_release")[0]["state"] == "cancelled"
