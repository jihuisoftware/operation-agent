"""Topic-local fairness for newly imported comments. The order never grants access."""
from itertools import islice, zip_longest
import json

from . import scheduled_inboxes, site_reply
from .collection_ledger import write
from .policy import local_day
from .web_automation import digest


def _key(store):
    scope = store.scope
    return "inbox-rotation:" + digest([scope["business_id"], scope["id"], scope["account"]])


def _order(store, db):
    row = db.execute("SELECT data FROM objects WHERE kind='inbox_rotation' AND id=?", (_key(store),)).fetchone()
    return json.loads(row[0])["order"] if row else []


def _tokens(policy):
    # Scope follows the authorized destination, not its display name or login session.
    return {site: digest(["draft-turn", binding]) for site, binding in policy["scheduled_inboxes"].items()
            if site in policy["inbox_drafts"]}


def advance(store, db, review):
    """Move a site to the back only in the transaction reserving a scheduled draft."""
    tokens = _tokens(review.policy)
    selected = tokens[review.request["platform"]]
    keep = set(tokens.values()) - {selected}
    order = [token for token in _order(store, db) if token in keep]
    write(store, db, "inbox_rotation", _key(store), {"order": [*order, selected]})


def priorities(store, db, policy, authorized):
    if (not policy["enabled"] or policy["paused"] or not policy["inbox_drafts"]
            or (policy["deadline"] and local_day(policy) > policy["deadline"][:10])):
        return {}
    rank = {token: i for i, token in enumerate(_order(store, db))}
    tokens = _tokens(policy)
    sites = [site for site in tokens if policy["scheduled_inboxes"][site] == authorized.get(site)
             and "reply" in scheduled_inboxes.sources_for(policy, site)]
    # Stable sort preserves the configured order among sites with no prior turn.
    sites.sort(key=lambda site: rank.get(tokens[site], -1))
    return {site: i for i, site in enumerate(sites, 1)}


def _ready(store, db, batch):
    # Never scan the old inbox to backfill slots. The caller supplies only
    # identifiers that were actually inserted in this intake.
    ids = json.dumps([ident for ident, _ in batch])
    request = batch[0][1]
    actor = request.get("expected_identity", request.get("expected_uid"))
    rows = db.execute("""SELECT id,json_extract(item,'$.text') FROM directory.inbound_messages
                         WHERE id IN (SELECT value FROM json_each(?)) AND topic=?
                           AND slot=? AND account=? AND kind=? AND status='manual' AND action_id=''""",
                      (ids, store.scope["id"], store.scope["account"], actor, request["platform"] + ":reply"))
    texts = dict(rows)
    return (entry for entry in batch if site_reply.public_comment(texts.get(entry[0])))


def select(store, policy, batches, limit):
    with store.connection() as db:
        db.execute("BEGIN")
        authorized = {item["site"]: item["binding"] for item in scheduled_inboxes.options(store, db)}
        rank = priorities(store, db, policy, authorized)
        by_site = {batch[0][1]["platform"]: batch for batch in batches if batch}
        queues = [_ready(store, db, by_site[site]) for site in rank if site in by_site]
    ordered = (entry for group in zip_longest(*queues) for entry in group if entry is not None)
    return list(islice(ordered, limit))
