"""Local receipts for a human's distribution decision, separate from website acknowledgments."""
import json
import re

from . import site_manuscript
from .policy import now_iso
from .store import encoded
from .web_automation import DIGEST, digest

FIELDS = {"approval_id", "review", "targets", "at", "track", "auto_check", "video_sha256"}
INVALID = "请核对本次分发批准记录，不要重复提交"


def _key(fields):
    if (fields.keys() != FIELDS or not isinstance(fields["approval_id"], str)
            or not re.fullmatch(r"[a-f0-9]{32}", fields["approval_id"])
            or not isinstance(fields["at"], str) or type(fields["track"]) is not bool
            or type(fields["auto_check"]) is not bool or not isinstance(fields["targets"], dict)
            or not fields["targets"]):
        raise ValueError(INVALID)
    hashes = [fields["review"], *fields["targets"].values()]
    if fields["video_sha256"] != "":
        hashes.append(fields["video_sha256"])
    if not all(isinstance(value, str) and DIGEST.fullmatch(value) for value in hashes):
        raise ValueError(INVALID)
    return "site-approval:" + fields["approval_id"]


def _proof(store, db, identity, fields, releases):
    # State, counters and follow-up permissions may legitimately change.
    # Bind only immutable facts, never copy the manuscript or video into a receipt.
    records = db.execute("""SELECT id,json_extract(data,'$.content_id'),json_extract(data,'$.site'),
                       json_extract(data,'$.account_id'),json_extract(data,'$.slot'),json_extract(data,'$.at'),
                       json_extract(data,'$.review'),json_extract(data,'$.target')
                FROM objects WHERE kind='site_release' AND id IN (SELECT value FROM json_each(?))
                ORDER BY id""", (encoded(releases),))
    scope = store.scope
    return digest(["site-approval-v1", scope["business_id"], scope["id"], scope["account"], scope["run_epoch"],
                   identity, fields, releases, [tuple(record) for record in records]])


def prepare(db, body, video):
    # Pre-receipt clients still use the original approval and offer checks.
    if "approval_id" not in body:
        return None
    fields = dict(approval_id=body["approval_id"], review=body.get("review"), targets=body.get("targets"),
                  at=body.get("at", ""), track=body.get("track", False), auto_check=body.get("auto_check", False),
                  video_sha256=video[0] if video else "")
    key = _key(fields)
    if db.execute("SELECT 1 FROM objects WHERE id=?", (key,)).fetchone():
        raise ValueError(INVALID)
    return fields


def record(store, db, identity, fields, releases):
    if fields is None:
        return
    ids = sorted(releases)
    receipt = dict(releases=ids, proof=_proof(store, db, identity, fields, ids))
    db.execute("INSERT INTO objects VALUES (?,'site_approval_receipt',?,?)",
               (_key(fields), encoded(receipt), now_iso()))


def status(store, identity, fields):
    key = _key(fields)
    with store.connection() as db:
        db.execute("BEGIN")
        site_manuscript.policy_for(store, db)
        row = db.execute("SELECT data FROM objects WHERE id=? AND kind='site_approval_receipt'", (key,)).fetchone()
        if not row:
            return {"state": "unconfirmed"}
        receipt = json.loads(row[0])
        if receipt["proof"] != _proof(store, db, identity, fields, receipt["releases"]):
            return {"state": "conflict"}
        return {"state": "recorded", "releases": receipt["releases"]}
