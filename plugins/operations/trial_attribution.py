"""Keep original measurements but isolate contradicted attribution from automatic decisions."""
import json

from .session_authority import revision

FIELDS = ("text", "author", "day")

def _disputed(prefix=""):
    return f"""{prefix}kind='platform_receipt' AND (
        json_array_length({prefix}data,'$.web_check.disputes')>0
        OR json_extract({prefix}data,'$.web_check.state')='different'
        OR json_extract({prefix}data,'$.web_check.byline.author')='different'
        OR json_extract({prefix}data,'$.web_check.byline.day')='different')"""


SCHEMA = f"""CREATE INDEX IF NOT EXISTS trial_disputes ON objects(
    json_extract(data,'$.platform')) WHERE {_disputed()};
CREATE INDEX IF NOT EXISTS metric_day_scope ON objects(
    json_extract(data,'$.day'),json_extract(data,'$.platform'),json_extract(data,'$.account_id'),
    json_extract(data,'$.name'),created DESC) WHERE kind='metric';
CREATE INDEX IF NOT EXISTS metric_manuscript_days ON objects(
    json_extract(data,'$.content_id'),json_extract(data,'$.account_id'),json_extract(data,'$.day'))
    WHERE kind='metric' AND json_extract(data,'$.platform')='xiaohongshu';"""
LEGACY = f"""FROM objects INDEXED BY trial_disputes
             WHERE {_disputed()} AND json_extract(data,'$.web_check.isolated') IS NOT 1"""

# The outer row is objects. A second device may report the same post using a
# different local content ID. Apply the exclusion before any input limit.
def eligible(row):
    return f"""NOT EXISTS (
        SELECT 1 FROM objects r WHERE {_disputed("r.")}
        AND json_extract(r.data,'$.platform')=json_extract({row}.data,'$.platform')
        AND (json_extract(r.data,'$.content_id')=json_extract({row}.data,'$.content_id')
          OR json_extract(r.data,'$.publication_key')=json_extract({row}.data,'$.publication_key')))"""


ELIGIBLE = eligible("objects")



def issues(check, previous=()):
    # An unknown or unrequested field cannot clear an earlier discrepancy.
    verdicts = {"text": check.get("state"), **check.get("byline", {})}
    prior = set(previous) | set(check.get("disputes", []))
    return [field for field in FIELDS if verdicts.get(field) == "different"
            or (field in prior and verdicts.get(field) != "same")]


def count(db):
    return db.execute(f"SELECT count(*) FROM objects INDEXED BY trial_disputes WHERE {_disputed()}").fetchone()[0]


def excluded_ids(db):
    if not count(db):
        return set()
    return {row[0] for row in db.execute("SELECT id FROM objects WHERE kind='metric' AND NOT " + ELIGIBLE)}


def generation(db, business, prefix="directory."):
    return revision(db, "trial_metrics", business, prefix)


def advance_generation(db, business):
    db.execute("""INSERT INTO directory.agent_revisions VALUES ('trial_metrics',?,1)
                  ON CONFLICT(kind,owner) DO UPDATE SET version=version+1""", (business,))


def findings(db, scope, *, platform_only=False):
    rows = db.execute("""SELECT kind,data FROM directory.resources
                       WHERE business_id=? AND json_extract(data,'$.topic_id')=?
                       AND ((kind='candidate' AND json_array_length(data,'$.metric_ids')>0)
                         OR (kind='experience' AND NOT coalesce(json_extract(data,'$.unverified_metric'),0)
                           AND json_extract(data,'$.category') IN (?, '平台特点')))""",
                      (scope["business_id"], scope["id"], None if platform_only else "内容实验"))
    for kind, raw in rows:
        item = json.loads(raw)
        refs = set(item["metric_ids"]) if kind == "candidate" else {
            r["id"] for r in item.get("evidence", []) if isinstance(r, dict) and r.get("content_id") and r.get("id")
        }
        if refs:
            yield kind, item, refs


def retire_findings(store, db, ids, reason, *, platform_only=False):
    from .operator_memory import save

    scope = store.scope
    for kind, item, refs in list(findings(db, scope, platform_only=platform_only)):
        if ids.isdisjoint(refs):
            continue
        if kind == "candidate":
            # save() keeps the cited conclusion in version history.
            item.update(metric_ids=[], conclusion=reason)
        else:
            item.update(unverified_metric=True, guidance="observe", metric_change=reason)
        item["revision"] += 1
        save(db, scope["business_id"], kind, item)


def reconcile(store, db, receipt, check):
    from .metric_corrections import retire_citations

    prior = issues(receipt.get("web_check", {}))
    current = issues(check, prior)
    if current:
        check["disputes"] = current
    if prior == current and (not current or receipt.get("web_check", {}).get("isolated")):
        return
    advance_generation(db, store.scope["business_id"])
    if not current:
        return
    ids = {r[0] for r in db.execute("""SELECT id FROM objects WHERE kind='metric'
                      AND json_extract(data,'$.platform')=?
                      AND (json_extract(data,'$.content_id')=? OR json_extract(data,'$.publication_key')=?)""",
                      (receipt["platform"], receipt["content_id"], receipt["publication_key"]))}
    if ids:
        retire_citations(store, db, ids)
        retire_findings(store, db, ids, "试运营作品登记有差异，原判断已停用")
    from .trial_rollback import retire_cache
    retire_cache(store, db)


def adopt_legacy(store, db):
    """Older builds recorded verdicts without invalidating the advice already made."""
    if not store.workspace or not db.execute("SELECT 1 " + LEGACY + " LIMIT 1").fetchone():
        return
    from .metric_basis import publication_key
    from .store import encoded

    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    for key, raw in db.execute("SELECT id,data " + LEGACY).fetchall():
        receipt = json.loads(raw)
        receipt.setdefault("publication_key", publication_key(receipt["url"]))
        check = dict(receipt["web_check"])
        reconcile(store, db, receipt, check)
        check["isolated"] = True
        receipt.update(web_check=check, revision=receipt["revision"] + 1)
        db.execute("UPDATE objects SET data=? WHERE kind='platform_receipt' AND id=?", (encoded(receipt), key))
    from .trial_rollback import sync
    sync(db)
