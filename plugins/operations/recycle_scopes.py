"""Directory fence first, then stop topic ledgers. Never traverse user work folders."""

from contextlib import closing
import json
import sqlite3
import re

from . import business_run
from .recycle_works import guard
from .revision_lineage import CURRENT
from .publication_status import PLATFORM_PUBLISHED_SQL


def ledger(directory, topic):
    path = directory.root / topic["file"]
    if (
        not re.fullmatch(r"topics/[a-f0-9]{32}\.db", topic["file"])
        or path.resolve() != path
    ):
        raise ValueError("主题数据路径异常，已停止操作")
    return path


def summary(directory, topic, counts):
    path = ledger(directory, topic)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        guard(db)
        if db.execute("SELECT 1 FROM runs WHERE state='running'").fetchone():
            raise ValueError("有任务正在运行，请先暂停并等待结束")
        counts["works"] += db.execute(
            "SELECT count(*) FROM objects c WHERE c.kind='content' AND " + CURRENT
        ).fetchone()[0]
        counts["drafts"] += db.execute(
            "SELECT count(*) FROM objects WHERE kind='writing_draft' AND json_extract(data,'$.archived')=0"
        ).fetchone()[0]
        counts["scheduled"] += db.execute(
            "SELECT count(*) FROM actions WHERE kind='publish' AND state='queued'"
        ).fetchone()[0]
        counts["scheduled"] += db.execute(
            "SELECT count(*) FROM objects WHERE kind='content_release' AND json_extract(data,'$.state') IN ('scheduled','waiting_slot')"
        ).fetchone()[0]
        counts["tasks"] += db.execute(
            "SELECT count(*) FROM operator_tasks WHERE state IN ('ready','review','manual')"
        ).fetchone()[0]
        receipts = db.execute(f"""SELECT id,json_extract(data,'$.content.title'),created,state FROM actions
            WHERE kind='publish' AND {PLATFORM_PUBLISHED_SQL}""").fetchall()
        counts["published"] += len(receipts)
        return [tuple(r) for r in receipts]


def inspect(directory, db, kind, business, topic):
    if db.execute("""SELECT 1 FROM transfer_effects WHERE business=? AND state='pending'
                     AND (? IS NULL OR topic=?) LIMIT 1""", (business, topic, topic)).fetchone():
        raise ValueError("存在未核对的迁移动作，请先在「业务与主题」核对原结果")
    parent = db.execute(
        "SELECT name,archived FROM businesses WHERE id=? AND archived<2", (business,)
    ).fetchone()
    if not parent:
        raise ValueError("业务不存在或已移除")
    rows = [
        dict(r)
        for r in db.execute(
            """SELECT * FROM topics WHERE business_id=? AND archived<2
        AND (? IS NULL OR id=?) ORDER BY id""",
            (business, topic, topic),
        )
    ]
    if kind == "topic" and not rows:
        raise ValueError("主题不属于当前业务")
    counts = dict(
        topics=len(rows), works=0, drafts=0, tasks=0, published=0, scheduled=0
    )
    for row in rows:
        row["receipts"] = summary(directory, row, counts)
    counts["experience"] = db.execute(
        """SELECT count(*) FROM resources WHERE business_id=? AND kind='experience'
        AND (? IS NULL OR (json_extract(data,'$.topic_only')=1 AND json_extract(data,'$.topic_id')=?))""",
        (business, topic, topic),
    ).fetchone()[0]
    return dict(
        name=parent["name"] if kind == "business" else rows[0]["name"],
        counts=counts,
        topics=rows,
        archived=parent["archived"],
        parent=parent["name"],
    )


def remove(directory, db, kind, business, info):
    if kind == "business":
        if db.execute(
            "SELECT 1 FROM operator.owner WHERE directory=? AND business=?",
            (str(directory.root), business),
        ).fetchone():
            business_run.select(directory, db, None)
        db.execute("UPDATE businesses SET archived=2,paused=1 WHERE id=?", (business,))
    for topic in info["topics"]:
        key = topic["id"]
        db.execute("UPDATE topics SET archived=2 WHERE id=?", (key,))
        db.execute(
            "DELETE FROM preferences WHERE id='selection' AND json_extract(data,'$.topic_id')=?",
            (key,),
        )
        db.execute(
            "DELETE FROM operator_notices WHERE topic=? AND delivered IS NULL", (key,)
        )
        db.execute("DELETE FROM scheduled_queue WHERE topic_id=?", (key,))
        db.execute(
            "UPDATE requests SET state='cancelled',detail='已移入回收站' WHERE topic_id=? AND state IN ('pending','running')",
            (key,),
        )
        db.execute(
            """UPDATE resources SET kind='recycled_experience' WHERE business_id=? AND kind='experience'
            AND json_extract(data,'$.topic_only')=1 AND json_extract(data,'$.topic_id')=?""",
            (business, key),
        )
        for action, title, created, state in topic.pop("receipts"):
            db.execute(
                "INSERT OR REPLACE INTO removed_publications VALUES (?,?,?,?,?,?,?)",
                (key, action, title, created, state, info["parent"], topic["name"]),
            )


def stop(db, topic):
    db.execute(
        """UPDATE child.settings SET version=version+1,data=json_set(data,'$.paused',json('true')) WHERE id=1"""
    )
    db.execute("""UPDATE child.objects SET data=json_set(data,'$.state','cancelled',
        '$.revision',coalesce(json_extract(data,'$.revision'),0)+1,'$.detail','已移除，恢复后请重新审核')
        WHERE kind='content_release'""")
    db.execute("""UPDATE child.objects SET data=json_set(json_remove(data,'$.automatic_review'),
        '$.require_operator_release',json('true')) WHERE kind='content'""")
    db.execute("UPDATE child.commands SET state='cancelled' WHERE state='queued'")
    db.execute("UPDATE child.actions SET state='cancelled' WHERE state='queued'")
    db.execute(
        "UPDATE account_actions SET state='cancelled' WHERE topic_id=? AND state='queued'",
        (topic,),
    )
    db.execute(
        "UPDATE child.operator_tasks SET state='cancelled',revision=revision+1 WHERE state IN ('ready','review','manual')"
    )
    db.execute(
        "UPDATE child.plan_reruns SET state='expired' WHERE state IN ('pending','running')"
    )
    db.execute("""UPDATE child.objects SET data=json_set(data,'$.state','cancelled')
        WHERE kind='quick_run' AND json_extract(data,'$.state') IN ('pending','running')""")
    db.execute("DELETE FROM child.leases")
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='inbound_messages'"
    ).fetchone():
        db.execute(
            """UPDATE inbound_messages SET status='review_generate',revision=revision+1,
            reason='恢复后需要重新审核' WHERE topic=? AND status IN ('review_approved','review_pending','review_queued')""",
            (topic,),
        )


def finalize_ledgers(directory, receipt):
    # One attached child at a time also works for businesses with more topics than
    # SQLite's ATTACH limit. A crash leaves the fence intact until cleanup finishes.
    with directory.connection() as db:
        record = db.execute(
            "SELECT data FROM recycle_bin WHERE id=?", (receipt,)
        ).fetchone()
    if not record:
        return
    for topic in json.loads(record[0])["topics"]:
        path = ledger(directory, topic)
        if not path.exists():
            from .store import Store

            Store(path)
        with directory.connection() as db:
            db.execute("ATTACH DATABASE ? AS child", (str(path),))
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT data FROM recycle_bin WHERE id=?", (receipt,)
            ).fetchone()
            if not row:
                return
            info = json.loads(row[0])
            done = info.setdefault("stopped", [])
            if topic["id"] in done:
                continue
            stop(db, topic["id"])
            done.append(topic["id"])
            db.execute(
                "UPDATE recycle_bin SET data=? WHERE id=?", (json.dumps(info), receipt)
            )


def restore(db, row, info):
    business = row["business"]
    if row["kind"] == "business":
        db.execute(
            "UPDATE businesses SET archived=?,paused=1 WHERE id=? AND archived=2",
            (info["archived"], business),
        )
    elif not db.execute(
        "SELECT 1 FROM businesses WHERE id=? AND archived<2", (business,)
    ).fetchone():
        raise ValueError("请先恢复所属业务")
    for topic in info["topics"]:
        key = topic["id"]
        db.execute(
            "UPDATE topics SET archived=? WHERE id=? AND archived=2",
            (topic["archived"], key),
        )
        db.execute("DELETE FROM removed_publications WHERE topic=?", (key,))
        db.execute(
            """UPDATE resources SET kind='experience' WHERE business_id=? AND kind='recycled_experience'
            AND json_extract(data,'$.topic_id')=?""",
            (business, key),
        )


def purge_topic(directory, db, topic):
    # Only remove the service-generated ledger after validating the canonical ID.
    # The parent directory transaction already holds the fence on all writers.
    path = ledger(directory, topic)
    if path.exists():
        with closing(sqlite3.connect(path, timeout=2)) as child, child:
            child.execute("BEGIN IMMEDIATE")
            for table in (
                "objects",
                "commands",
                "events",
                "runs",
                "operator_targets",
                "operator_tasks",
                "plan_reruns",
                "collection_fingerprints",
                "collection_read_claims",
                "collection_urls",
            ):
                child.execute(f"DELETE FROM {table}")
            for table in (
                "business_batches",
                "business_datasets",
                "business_rows",
                "business_uploads",
                # Kept publication actions are duplicate guards, not permission to retain samples.
                "publication_samples",
                "retired_publications",
            ):
                if child.execute(
                    "SELECT 1 FROM sqlite_master WHERE name=?", (table,)
                ).fetchone():
                    child.execute(f"DELETE FROM {table}")
            child.execute("DELETE FROM actions WHERE kind!='publish'")
            child.execute("DELETE FROM settings")
    key = topic["id"]
    db.execute("DELETE FROM phone_metric_shares WHERE topic=?", (key,))
    db.execute("DELETE FROM topic_chats WHERE topic_id=?", (key,))
    db.execute("DELETE FROM assistant_aliases WHERE topic_id=?", (key,))
    db.execute("DELETE FROM business_files WHERE topic=?", (key,))
    db.execute(
        """DELETE FROM resources WHERE kind IN ('recycled_experience','experience_version')
        AND json_extract(data,'$.topic_id')=? AND json_extract(data,'$.topic_only')=1""",
        (key,),
    )
    db.execute("UPDATE topics SET archived=3,name='' WHERE id=?", (key,))


def purge(directory, db, row):
    business = row["business"]
    topic = row["topic"]
    for item in db.execute(
        "SELECT * FROM topics WHERE business_id=? AND archived=2 AND (? IS NULL OR id=?)",
        (business, topic, topic),
    ).fetchall():
        purge_topic(directory, db, item)
    db.execute(
        "DELETE FROM recycle_bin WHERE business=? AND (? IS NULL OR topic=?)",
        (business, topic, topic),
    )
    if row["kind"] == "business":
        db.execute("DELETE FROM resources WHERE business_id=?", (business,))
        db.execute("DELETE FROM business_folders WHERE business_id=?", (business,))
        db.execute("DELETE FROM business_files WHERE business_id=?", (business,))
        db.execute(
            "UPDATE businesses SET archived=3,paused=1,name='',category='' WHERE id=?",
            (business,),
        )
