"""Resolve selected articles within the writing scope before projecting their text."""
import json
import re
import unicodedata

from . import asset_consent, publication_sources
from .operator_memory import identity
from .revision_lineage import CURRENT

UNAVAILABLE = "资料或配图授权已变化，暂不参与写作"


def body_key(text):
    """Match the library's existing NFC and whitespace convention across import routes."""
    return identity(re.sub(r"\s+", "", unicodedata.normalize("NFC", text)))


def records(db, current, platform, ids, limit):
    if not ids and not limit:
        return
    # Limit after scoping. New activity on a different platform must not push
    # every selectable work out of this platform's picker.
    scoped = f"""
        SELECT c.rowid AS position FROM objects c
        WHERE c.kind='content' AND {CURRENT}
          AND coalesce(nullif(json_extract(c.data,'$.writing_skill.platform'),''),
                       nullif(json_extract(c.data,'$.platform'),''),'xiaohongshu')=:platform
          AND coalesce(json_extract(c.data,'$.writing_skill.scope'),'') IN (SELECT value FROM json_each(:scopes))
          AND coalesce(json_extract(c.data,'$.visibility'),'public')='public'
          AND coalesce(json_extract(c.data,'$.revoked'),0) IN (0,'')
          AND coalesce(json_extract(c.data,'$.editorial_hold'),0) IN (0,'')
          AND coalesce(json_extract(c.data,'$.debug_id'),'')=''
          AND coalesce(json_extract(c.data,'$.kanban_target'),'')=''
    """
    selected = scoped + " AND c.id IN (SELECT value FROM json_each(:ids))"
    if limit:
        selected += f" UNION SELECT position FROM ({scoped} ORDER BY position DESC LIMIT :limit)"
    query = f"SELECT id,data FROM objects WHERE rowid IN ({selected}) ORDER BY rowid DESC"
    scopes = ["", current["key"], *current.get("prior_keys", [])]
    params = dict(platform=platform, scopes=json.dumps(scopes), ids=json.dumps(ids), limit=limit)
    for key, raw in db.execute(query, params):
        item = json.loads(raw)
        if all(isinstance(item.get(k), str) and item[k].strip() for k in ("title", "body")):
            yield key, item


def support(db, current, policy, work, cache):
    from .training import creative

    try:
        sources = publication_sources.snapshot(db, policy, work, cache=cache)
        creative.check_reference(db, current, creative.snapshot(work.get("selected_topic") or {}))
    except ValueError:
        return None
    consent = asset_consent.topic_revisions(db, work)
    if consent is None:
        return None
    return identity(sources, consent)


def usable(rows):
    return {key: row for key, row in rows.items() if not row.get("unavailable")}
