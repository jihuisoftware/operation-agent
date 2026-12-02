from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, UTC, timedelta
from io import BytesIO
import uuid

from PIL import Image
import pytest

from plugins.operations import (
    business_folders,
    content_library,
    folder_files,
    source_media,
    topic_summary,
)
from plugins.operations.workspaces import Workspaces


def setup_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    directory = Workspaces()
    scope = business_folders.create(
        directory,
        {
            "name": "门店",
            "folder": str(tmp_path / "files"),
            "request_id": str(uuid.uuid4()),
        },
    )
    return directory, directory.store(scope["business_id"], scope["topic_id"])


@pytest.mark.parametrize(
    "missing", [("payload", "original"), ("original",), ("payload",), ()]
)
def test_existing_directory_upgrades_and_ref_image_write(
    tmp_path, monkeypatch, missing
):
    directory, store = setup_directory(tmp_path, monkeypatch)
    root = tmp_path / "files"
    offline = tmp_path / "off"
    root.rename(offline)
    store.put("content", {"title": "旧稿", "body": "保留正文"}, "old")
    with directory.connection() as db:
        for column in missing:
            db.execute("ALTER TABLE business_files DROP COLUMN " + column)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: Workspaces(), range(2)))
    offline.rename(root)
    folder_files.retry_pending(store)
    assert "保留正文" in next(root.rglob("*.md")).read_text()
    pic = BytesIO()
    Image.new("RGB", (5, 5)).save(pic, "PNG")
    source_media.save_payload(store, pic.getvalue(), "image/png")
    assert next(root.rglob("*.png")).read_bytes() == pic.getvalue()


def test_unrecoverable_row_does_not_block_other_pending_files(tmp_path, monkeypatch):
    directory, store = setup_directory(tmp_path, monkeypatch)
    root = tmp_path / "files"
    root.rename(tmp_path / "off")
    for identity in ("lost", "intact"):
        store.put("content", {"title": identity, "body": identity}, identity)
    with directory.connection() as db:
        db.execute("UPDATE business_files SET payload=NULL,original=NULL")
    with store.connection() as db:
        db.execute("DELETE FROM objects WHERE id='lost'")
    (tmp_path / "off").rename(root)
    with pytest.raises(ValueError, match="无法恢复"):
        folder_files.retry_pending(store)
    assert next(root.rglob("*.md")).read_text().startswith("# intact")


def test_current_blocker_and_scoped_publish_filter(tmp_path, monkeypatch):
    directory, store = setup_directory(tmp_path, monkeypatch)
    v, policy = store.policy()
    now = datetime(2026, 12, 2, 3, tzinfo=UTC)
    policy.update(enabled=True, goal="介绍新品", topic="新品")
    policy["modules"]["topics"] = True
    store.configure(policy, v)

    def row(at=now):
        return topic_summary.topic_row(directory, topic, at)

    topic = next(
        t for t in directory.catalog()["topics"] if t["id"] == store.scope["id"]
    )
    run = store.start_run("2026-12-02", "topics", "daily:topics", 1)
    store.finish_run(run, "failed", "Error code: 401 - private details")
    assert row()["blocker"]["kind"] == "providers"
    assert row(now + timedelta(days=1))["blocker"] is None
    assert row(now + timedelta(hours=13))["blocker"] is None
    store.finish_run(
        store.start_run("2026-12-02", "topics", "daily:topics:retry:one", 1),
        "completed",
        "成功",
    )
    assert row()["blocker"] is None
    (tmp_path / "files").rename(tmp_path / "offline")
    assert row()["blocker"]["kind"] == "folder"
    with store.connection() as db:
        for i, (kind, state) in enumerate(
            [
                ("publish", "submitted"),
                ("publish", "unknown"),
                ("comment", "unknown"),
                ("publish", "blocked"),
            ]
        ):
            db.execute(
                "INSERT INTO actions VALUES (?,?,?,?,?,?,?, ?,?)",
                (
                    str(i),
                    "2026-11-03",
                    1,
                    kind,
                    str(i),
                    state,
                    "{}",
                    "{}",
                    "2026-11-03",
                ),
            )
    assert row()["unverified"] == {"count": 2, "oldest_day": "2026-11-03"}
    assert (
        len(
            content_library.listing(
                store, filter="published", status="unverified", compact=True
            )["actions"]
        )
        == 2
    )
    directory.update_state("businesses", topic["business_id"], "pause")
    assert row()["blocker"] is None


def test_summary_isolates_a_broken_topic(tmp_path, monkeypatch):
    directory, store = setup_directory(tmp_path, monkeypatch)
    broken = directory.create("损坏示例")
    path = directory.store(broken["business_id"], broken["topic_id"]).path
    path.write_bytes(b"damaged fixture")
    items = {r["id"]: r for r in topic_summary.summary(directory)["items"]}
    assert items[broken["topic_id"]]["unavailable"]
    assert "unverified" in items[store.scope["id"]]
