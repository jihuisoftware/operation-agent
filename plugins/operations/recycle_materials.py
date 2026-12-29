"""Topic material removal and business-wide image consent."""

from contextlib import closing
import hashlib
import json
import sqlite3
import time
import uuid

from . import recycle_data
from .collection_validation import canonical_url
from .policy import now_iso
from .store import encoded

OBJECT_KINDS = {"source": "source", "organized": "organized_source", "asset": "asset"}
DATA_KINDS = ("dataset", "batch")


def marker(kind, value):
    return kind + ":" + hashlib.sha256(value.encode()).hexdigest()


def file_marker(root, relative):
    # A different work folder may contain an unrelated file with the same name.
    return marker("hidden-file", encoded([str(root), relative]))


def url_key(value):
    try:
        return canonical_url(value)
    except (ValueError, TypeError):
        return ""


def blocked(db, url):
    return bool(
        db.execute(
            "SELECT 1 FROM objects WHERE kind='source_block' AND id=?",
            (marker("source-block", url_key(url)),),
        ).fetchone()
    )


def unblock(store, url):
    with store.connection() as db:
        if not db.execute(
            "DELETE FROM objects WHERE kind='source_block' AND id=?",
            (marker("source-block", url_key(url)),),
        ).rowcount:
            raise ValueError("此链接未被屏蔽")
    return {"ok": True}


def keys_of(body):
    keys = body.get("ids")
    if (
        not isinstance(keys, list)
        or not 1 <= len(keys) <= 100
        or not all(isinstance(k, str) and 0 < len(k) <= 1024 for k in keys)
    ):
        raise ValueError("请一次选择 1 至 100 条资料")
    return list(dict.fromkeys(keys))


def files(store, db, keys):
    from .folder_library import location, rooted

    root = location(store)
    revisions = []
    for key in keys:
        path = rooted(root, key)
        if (
            not path.is_file()
            or path.relative_to(root).as_posix() != key
            or any(p.startswith(".") for p in path.relative_to(root).parts)
        ):
            raise ValueError("请选择工作文件夹中的普通文件")
        if db.execute(
            "SELECT 1 FROM objects WHERE id=?", (file_marker(root, key),)
        ).fetchone():
            raise ValueError("文件已从资料列表移除")
        stat = path.stat()
        revisions.append([stat.st_size, stat.st_mtime_ns])
    return dict(name=keys[0], revisions=revisions, root=str(root))


def objects(db, kind, keys):
    result = {}
    urls = {}
    name = ""
    for key in keys:
        row = db.execute(
            "SELECT data FROM objects WHERE id=? AND kind=?", (key, OBJECT_KINDS[kind])
        ).fetchone()
        if not row:
            raise ValueError("资料不存在或已移除，请刷新")
        data = json.loads(row[0])
        if kind == "asset" and data.get("revoked"):
            raise ValueError("图片已撤回授权")
        if not name:
            name = (
                data.get("title")
                or data.get("name")
                or data.get("summary", "")[:48]
                or "未命名资料"
            )
        if kind == "source":
            url = url_key(data.get("url") or "")
            if url:
                urls[key] = url
                if db.execute(
                    "SELECT 1 FROM collection_read_claims WHERE url=? AND expires>?",
                    (url, time.time()),
                ).fetchone():
                    raise ValueError("正在读取所选链接，请等待采集完成")
        result[key] = hashlib.sha256(row[0].encode()).hexdigest()
    return dict(name=name, urls=urls, digests=result)


def references(db, kind, keys):
    field = {
        "source": "source_ids",
        "asset": "asset_ids",
        "organized": "organization_ids",
    }.get(kind, "analysis_context.datasets")
    expr = "json_extract(ref.value,'$.id')" if kind in DATA_KINDS else "ref.value"

    def matches(path):
        return f"EXISTS(SELECT 1 FROM json_each({path},'$.{field}') ref WHERE {expr} IN (SELECT value FROM json_each(?)))"

    param = (encoded(keys),)
    if db.execute(
        "SELECT 1 FROM actions a WHERE a.kind='publish' AND a.state IN ('queued','executing','unknown','submitted') AND "
        + matches("json_extract(a.data,'$.content')"),
        param,
    ).fetchone():
        raise ValueError("关联作品正在发布或结果待核对，请先处理发布记录")
    rows = db.execute(
        """SELECT c.id,json_extract(r.data,'$.state') FROM objects c LEFT JOIN objects r
        ON r.id='content-release:'||c.id AND r.kind='content_release' WHERE c.kind='content' AND """
        + matches("c.data"),
        param,
    ).fetchall()
    if any(r[1] in ("scheduled", "waiting_slot") for r in rows):
        raise ValueError("关联稿件已有排期，请先取消排期或更换资料")
    draft_matches = 0
    if kind in ("source", "asset"):
        # Working drafts keep images inside the editor document, plus a separate cover.
        if kind == "source":
            # A working copy can uncheck an inherited source, but submission
            # still depends on it. Count the draft just once if both match.
            inherited = matches("json_extract(c.data,'$.source_evidence')")
            condition = f"""({matches('c.data')} OR
                (json_extract(c.data,'$.origin.kind')='derived' AND {inherited}))"""
            param = param * 2
        else:
            condition = """EXISTS(
            SELECT 1 FROM json_tree(c.data) x WHERE x.key IN ('assetId','cover_asset_id')
            AND x.value IN (SELECT value FROM json_each(?)))"""
        draft_matches = db.execute(
            """SELECT count(*) FROM objects c WHERE c.kind='writing_draft'
             AND coalesce(json_extract(c.data,'$.archived'),0)=0 AND """
            + condition,
            param,
        ).fetchone()[0]
    return len(rows) + draft_matches


def reference_problem(db, content):
    from .retained_citations import covered

    cited = [*content.get("source_ids", []), *content.get("organization_ids", [])]
    if cited:
        missing = {r[0] for r in db.execute(
            "SELECT id FROM objects WHERE id IN (SELECT value FROM json_each(?)) AND kind IN "
            "('recycled_source','recycled_organized_source','attached_organized_source','removed_material')",
            (encoded(cited),),
        )}
        if missing and not missing.issubset(covered(db, content)):
            return "引用的资料已删除或撤回，请更换后再审核"
    if content.get("asset_ids") and db.execute(
        "SELECT 1 FROM objects WHERE id IN (SELECT value FROM json_each(?)) AND "
        "(kind='removed_material' OR (kind='asset' AND json_extract(data,'$.revoked')=1)) LIMIT 1",
        (encoded(content["asset_ids"]),),
    ).fetchone():
        return "引用的图片已撤回，请更换后再审核"
    if content.get("asset_ids") and any(
        r[1] == "directory" for r in db.execute("PRAGMA database_list")
    ):
        if db.execute(
            """SELECT 1 FROM directory.resources r JOIN objects o ON r.id=o.id
            WHERE r.business_id=json_extract(o.data,'$.business_id') AND r.kind='asset'
            AND r.id IN (SELECT value FROM json_each(?)) AND json_extract(r.data,'$.revoked')=1""",
            (encoded(content["asset_ids"]),),
        ).fetchone():
            return "共享图片已撤回，请更换后再审核"
    return None


def check_references(db, content):
    problem = reference_problem(db, content)
    if problem:
        raise ValueError(problem)


def annotate_missing(db, rows, items):
    for raw, summary in zip(rows, items):
        if summary.get("publication_state"):
            continue
        content = json.loads(raw["manuscript_json"])
        issue = reference_problem(db, content)
        if not issue:
            for dataset in (content.get("analysis_context") or {}).get("datasets", []):
                if not db.execute(
                    "SELECT 1 FROM business_datasets WHERE id=? AND version=?",
                    (dataset.get("id"), dataset.get("version")),
                ).fetchone():
                    issue = "业务数据已变化，请重新核对分析依据"
                    break
        if issue:
            summary["material_problem"] = issue


def count_references(store, db, kind, keys):
    from .recycle_scopes import ledger

    count = references(db, kind, keys)
    if kind == "asset":
        for topic in db.execute(
            "SELECT id,file FROM directory.topics WHERE business_id=? AND id!=? AND archived=0",
            (store.scope["business_id"], store.scope["id"]),
        ):
            path = ledger(store.workspace, topic)
            if path.is_file():
                with closing(
                    sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
                ) as other:
                    count += references(other, kind, keys)
    return count


def inspect(store, db, body):
    kind = body.get("material")
    keys = keys_of(body)
    if kind in DATA_KINDS:
        data = recycle_data.inspect(db, kind, keys)
    elif kind == "file":
        data = files(store, db, keys)
    elif isinstance(kind, str) and kind in OBJECT_KINDS:
        data = objects(db, kind, keys)
    else:
        raise ValueError("未知资料类型")
    block = body.get("block") is True
    if block and not data.get("urls"):
        raise ValueError("仅可屏蔽带网页链接的采集来源")
    references_count = (
        0
        if kind == "file"
        else count_references(store, db, kind, list(data.get("datasets", keys)))
    )
    if len(keys) > 1:
        data["name"] += f" 等 {len(keys)} 份资料"
    return dict(
        **data,
        material=kind,
        keys=keys,
        block=block,
        counts=dict(
            materials=len(keys),
            references=references_count,
            urls=len(set(data.get("urls", {}).values())),
        ),
    )


def hide_source(db, key, info, receipt):
    db.execute(
        """UPDATE objects SET kind='attached_'||kind WHERE kind IN ('source_pin','organized_source')
        AND json_extract(data,'$.source_id')=?""",
        (key,),
    )
    url = info["urls"].get(key)
    if info["block"] and url:
        db.execute(
            "INSERT OR IGNORE INTO objects VALUES (?,'source_block',?,?)",
            (
                marker("source-block", url),
                encoded(dict(url=url, receipt=receipt)),
                now_iso(),
            ),
        )


def revoke(db, key, business, receipt):
    revision = uuid.uuid4().hex
    withdrawn = now_iso()
    db.execute(
        """UPDATE objects SET data=json_set(data,'$.revoked',json('true'),'$.recycle_id',?,'$.consent_revision',?,
                   '$.consent_withdrawn_at',?)
                   WHERE kind='asset' AND id=?""",
        (receipt, revision, withdrawn, key),
    )
    db.execute(
        """UPDATE directory.resources SET data=json_set(data,'$.revoked',json('true'),'$.recycle_id',?,'$.consent_revision',?,
                   '$.consent_withdrawn_at',?)
                   WHERE business_id=? AND kind='asset' AND id=?""",
        (receipt, revision, withdrawn, business, key),
    )
    db.execute(
        "DELETE FROM directory.business_files WHERE business_id=? AND kind='asset' AND record=? AND state='pending'",
        (business, key),
    )


def remove(db, info, business, receipt):
    kind = info["material"]
    if kind in DATA_KINDS:
        recycle_data.remove(db, info)
    for key in info["keys"]:
        if kind in DATA_KINDS:
            db.execute(
                "INSERT INTO objects VALUES (?,'pending_import_removal',?,?)",
                (
                    marker("removed-import", key),
                    encoded({kind: key, "receipt": receipt}),
                    now_iso(),
                ),
            )
        elif kind == "file":
            db.execute(
                "INSERT INTO objects VALUES (?,'hidden_file',?,?)",
                (
                    file_marker(info["root"], key),
                    encoded({"receipt": receipt}),
                    now_iso(),
                ),
            )
        elif kind == "asset":
            revoke(db, key, business, receipt)
        else:
            db.execute(
                "UPDATE objects SET kind='recycled_'||kind WHERE id=? AND kind=?",
                (key, OBJECT_KINDS[kind]),
            )
            if kind == "source":
                hide_source(db, key, info, receipt)


def finish_object(db, key, kind, restore):
    if restore:
        db.execute(
            "UPDATE child.objects SET kind=? WHERE id=? AND kind=?",
            (OBJECT_KINDS[kind], key, "recycled_" + OBJECT_KINDS[kind]),
        )
    else:
        from .retained_citations import purge_proof
        proof = purge_proof(db, key) if kind == 'source' else '{}'
        db.execute(
            "UPDATE child.objects SET kind='removed_material',data=? WHERE id=? AND kind=?",
            (proof, key, "recycled_" + OBJECT_KINDS[kind]),
        )
    if kind != "source":
        return
    condition = " WHERE kind IN ('attached_source_pin','attached_organized_source') AND json_extract(data,'$.source_id')=?"
    if restore:
        db.execute("UPDATE child.objects SET kind=substr(kind,10)" + condition, (key,))
    else:
        db.execute("DELETE FROM child.objects" + condition, (key,))
        db.execute("DELETE FROM child.collection_urls WHERE source_id=?", (key,))
        from .phone_articles import ERASE
        db.execute("UPDATE phone_article_refs" + ERASE +
                   "WHERE topic=(SELECT topic_id FROM child.ownership) AND source_id=?", (key,))
        db.execute("DELETE FROM approved_web_articles WHERE topic=(SELECT topic_id FROM child.ownership) AND source_id=?",
                   (key,))
        db.execute(
            "DELETE FROM child.collection_fingerprints WHERE source_id=?", (key,)
        )


def finish_asset(db, key, row, restore):
    # A later explicit re-upload has its own consent. Never undo it with an older receipt.
    patch = "json_remove(data,'$.recycle_id')"
    if restore:
        patch = f"json_set({patch},'$.revoked',json('false'))"
    db.execute(
        f"""UPDATE resources SET data={patch} WHERE business_id=? AND kind='asset' AND id=?
                   AND json_extract(data,'$.recycle_id')=?""",
        (row["business"], key, row["id"]),
    )
    db.execute(
        f"""UPDATE child.objects SET data={patch} WHERE kind='asset' AND id=?
                   AND json_extract(data,'$.recycle_id')=?""",
        (key, row["id"]),
    )


def finish(db, row, info, restore):
    kind = info["material"]
    if kind in DATA_KINDS:
        recycle_data.finish(db, info, restore)
        db.execute(
            "DELETE FROM child.objects WHERE kind='pending_import_removal' AND json_extract(data,'$.receipt')=?",
            (row["id"],),
        )
    elif kind == "file":
        if restore:
            db.execute(
                "DELETE FROM child.objects WHERE kind='hidden_file' AND json_extract(data,'$.receipt')=?",
                (row["id"],),
            )
    else:
        for key in info["keys"]:
            if kind == "asset":
                finish_asset(db, key, row, restore)
            else:
                finish_object(db, key, kind, restore)
        if restore and info["block"]:
            db.execute(
                "DELETE FROM child.objects WHERE kind='source_block' AND json_extract(data,'$.receipt')=?",
                (row["id"],),
            )
