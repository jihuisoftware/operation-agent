"""Compare a visible self-reply only after the original comment was independently verified."""

from datetime import UTC, datetime, timedelta

from . import web_lessons, web_page_permits
from .policy import now_iso
from .site_comment_origin import STALE, compact
from .trial_byline import INSTANT
from .web_automation import digest

FIELDS = {"author", "identity", "posted", "words"}


def _stamp(stamp, proof):
    return digest(["reply-observation", stamp, proof])


def grant(db, slot, stamp, proof, now, expires):
    ticket = web_page_permits.issue(db, slot, _stamp(stamp, proof), "ticket", now, expires)
    return dict(ticket, matched=True, challenge=digest(["site-reply", ticket["ticket"]]))


def _time(value):
    if not isinstance(value, str) or not INSTANT.fullmatch(value) or value.endswith("-00:00"):
        return None
    try:
        posted = datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError):
        return None
    return posted if posted <= datetime.now(UTC) else None


def _precision(value):
    # A time rounded down to the minute cannot prove that the reply
    # preceded a review made later within that same minute.
    local = value[11:-1] if value.endswith("Z") else value[11:-6]
    if len(local) == 5:
        return timedelta(minutes=1)
    digits = len(local.partition(".")[2])
    return timedelta(microseconds=10 ** (6 - digits))


def _compare(current, ident, evidence, challenge):
    if not isinstance(evidence, dict) or set(evidence) != FIELDS:
        return None
    if evidence["author"] != compact([challenge, "author", current.book[-1]]):
        return None
    if not all(web_lessons.fingerprint(evidence[k]) for k in ("identity", "words")):
        return None
    posted = _time(evidence["posted"])
    if not posted:
        return None
    draft = current.draft
    expected = compact([challenge, "reply", ident, evidence["identity"], evidence["posted"], draft["text"]])
    state = "matched" if evidence["words"] == expected else "different"
    difference = datetime.fromisoformat(draft["reviewed_at"]) - posted
    if difference > timedelta(0):
        state = "earlier" if difference >= _precision(evidence["posted"]) else "overlap"
    identity = digest([current.owner, evidence["identity"], posted.isoformat()])
    prior = draft.get("observation")
    if prior and (identity != draft["observed_identity"] or prior["state"] != state):
        state = "conflict"
    return identity, {"state": state, "at": now_iso()}


def finish(store, db, body, current, ident, slot, stamp, now):
    from . import site_reply

    web_page_permits.consume(db, slot, _stamp(stamp, body["proof"]), "ticket", body, now, STALE)
    challenge = digest(["site-reply", body["ticket"]])
    match = _compare(current, ident, body["evidence"], challenge)
    if not match:
        return {"state": "unverified"}
    identity, observation = match
    draft = current.draft
    # Older clients must never be able to reopen a positively observed reply
    # as an unsent draft. Their existing unknown-state check rejects this state.
    state = "checking" if observation["state"] == "earlier" else "observed"
    site_reply.save(
        store,
        db,
        current,
        state,
        observation=observation,
        observed_identity=identity,
        **{k: draft[k] for k in ("reported_at", "attempt", "text", "reviewed_at")},
    )
    return observation
