"""Permanently purge one disposable topic in the original v0.3.0 runtime."""
from pathlib import Path

from upgrade_articles import create, digest
from upgrade_lesson import call, sample, teach


def seed(directory, enforce):
    from plugins.operations.recycle import change

    store = directory.store()
    share = create(store, "")
    base = teach(store, share["site"], "c" * 64, enforce)
    call(store, base, "boardPhone", 4, sample(2, "ready"))
    body = dict(kind="topic", business_id=store.scope["business_id"], topic_id=store.scope["id"])
    preview = change(directory, dict(body, action="preview"))
    receipt = change(directory, dict(body, action="delete", ticket=preview["ticket"]))
    return receipt["id"], digest(share["event"])


def inspect(directory, enforce, event):
    with directory.connection() as db:
        enforce(db.execute("SELECT archived FROM topics").fetchone()[0] == 3, "主题未彻底删除")
        for table in ("search_lessons", "search_lesson_versions", "phone_lessons", "approved_web_articles",
                      "phone_article_refs", "phone_article_labels"):
            enforce(not db.execute(f"SELECT 1 FROM {table}").fetchone(), f"彻底删除后仍有记录 {table}")
        enforce(db.execute("SELECT 1 FROM retired_article_events WHERE event=?", (event,)).fetchone(),
                "原手机分享可以再次登记")
        card, = db.execute("SELECT login,card,device,account,topic,site FROM lesson_board")
        enforce(tuple(card[:2]) == ("alpha", "q2") and not any(card[2:]), "练习卡防重丢失或仍有关联信息")
        enforce(not db.execute("PRAGMA foreign_key_check").fetchall(), "教学目录引用损坏")


def exercise(stage, workspace, enforce):
    from plugins.operations.recycle import change

    if stage == "seed":
        return
    directory = workspace(Path.cwd() / "teaching-retention")
    fixture = Path("teaching-purge.txt")
    if stage == "upgrade":
        key, event = seed(directory, enforce)
        fixture.write_text(key + "\n" + event)
        with directory.connection() as db:
            enforce(db.execute("SELECT 1 FROM phone_lessons").fetchone(), "仍可恢复时提前删除了教学记录")
        return
    key, event = fixture.read_text().splitlines()
    if stage == "rollback":
        change(directory, {"action": "purge", "id": key, "confirmed": True})
    inspect(directory, enforce, event)
    if stage == "return":
        print("old runtime purged synthetic topic, no lesson or phone links, duplicate fences retained")
