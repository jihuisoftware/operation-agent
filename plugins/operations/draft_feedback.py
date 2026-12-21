"""Return structured phone marks to one exact draft. No editor or publication authority."""

from hashlib import sha256
import json
import re

from .policy import now_iso
from .store import encoded

REASONS = {"verify": "核对事实", "shorten": "精简文字", "tone": "调整语气"}
ACTIONS = {"feedback", "feedback_receipt"}
FIELDS = {"line", "reason", "digest", "review"}
INVALID = "手机标记与本次预览不符，请重新核对"


def _mark(body, title, text):
    if (not re.fullmatch(r"0|[1-9][0-9]{0,4}", body["line"]) or body["reason"] not in REASONS
            or sha256((title + "\n" + text).encode()).hexdigest() != body["digest"]):
        raise ValueError(INVALID)
    lines = [title, *text.split("\n")]
    index = int(body["line"])
    if index >= len(lines) or not lines[index].strip():
        raise ValueError(INVALID)
    return {"content_id": body["id"], "revision": body["revision"], "line": index, "reason": body["reason"],
            "binding": sha256(body["review"].encode()).hexdigest()}


def receive(db, body, title, text):
    mark = _mark(body, title, text)
    key = "phone-feedback:" + sha256(body["event"].encode()).hexdigest()
    old = db.execute("SELECT data FROM objects WHERE kind='phone_feedback' AND id=?", (key,)).fetchone()
    if old:
        saved = json.loads(old[0])
        if any(saved.get(k) != v for k, v in mark.items()):
            raise ValueError(INVALID)
        return {"state": "saved"}
    if body["action"] == "feedback_receipt":
        return {"state": "unknown"}

    marks = _groups(db, [body["id"]]).get((body["id"], body["revision"]), [])
    if len(marks) >= 24:
        raise ValueError("本版已保留 24 条建议，请先修改稿件再预览")
    db.execute("INSERT INTO objects VALUES (?,'phone_feedback',?,?)", (key, encoded(mark), now_iso()))
    # Older schedulers already honor this flag. The text fingerprint stays unchanged.
    db.execute("""UPDATE objects SET data=json_set(data,'$.require_operator_release',json('true'))
                  WHERE kind='content' AND id=?""", (body["id"],))
    return {"state": "saved"}


def _groups(db, ids):
    grouped = {}
    for key, raw in db.execute(
        """SELECT id,data FROM objects WHERE kind='phone_feedback'
           AND json_extract(data,'$.content_id') IN (SELECT value FROM json_each(?))
           ORDER BY rowid""", (encoded(ids),)
    ):
        row = json.loads(raw)
        grouped.setdefault((row["content_id"], row.get("applies_to", row["revision"])), []).append(
            (key, row["line"], REASONS[row["reason"]]))
    return grouped


def _version(marks, revision):
    return sha256(encoded([revision, marks]).encode()).hexdigest()


def _view(marks, revision):
    return {"version": _version(marks, revision),
            "items": [{"line": line, "reason": reason} for _, line, reason in marks]}


def for_editor(db, draft):
    """Keep the source comparison in the editor response, out of drafts and autosave journals."""
    from .content_library import FILTERS, JOIN
    from .content_release import fingerprint

    if draft.get("archived") or (not draft.get("last_submission") and
                                 (draft.get("copied_from") or draft.get("folder_revision"))):
        return None
    origin = draft.get("last_submission") or draft["origin"]
    identity, revision = origin.get("content_id"), origin.get("content_revision")
    if not identity or not revision:
        return None
    marks = _groups(db, [identity]).get((identity, revision))
    if not marks:
        return None
    source = db.execute("SELECT c.data " + JOIN + " AND c.id=? AND " + FILTERS["drafts"], (identity,)).fetchone()
    if not source:
        return None
    content = json.loads(source[0])
    if content.get("debug_id") or content.get("visibility", "public") != "public" or fingerprint(content) != revision:
        return None
    return {**_view(marks, revision), "id": identity, "revision": revision, "title": content["title"], "body": content["body"]}


def annotate(db, rows):
    if not rows:
        return
    groups = _groups(db, [row["id"] for row in rows])
    for row in rows:
        row.pop("phone_feedback", None)
        marks = groups.get((row["id"], row["content_revision"]))
        if marks:
            row["phone_feedback"] = _view(marks, row["content_revision"])


def require_review(db, identity, body, automatic):
    marks = _groups(db, [identity]).get((identity, body["content_revision"]))
    if marks and (automatic is not None or body.get("feedback_version") != _version(marks, body["content_revision"])):
        raise ValueError("本版有手机修改建议，请到「待审核」刷新并核对后再人工审核")


def _same_text(before, after):
    return all(before.get(field) == after.get(field) for field in ("title", "body"))


def submission_choices(db, target, proposed):
    """Only requested at submission. Never return excerpts to the autosave journal."""
    identity, revision = target.get("id"), target.get("revision")
    if not identity or not revision:
        return
    marks = _groups(db, [identity]).get((identity, revision))
    if not marks:
        return
    source = json.loads(db.execute("SELECT data FROM objects WHERE kind='content' AND id=?", (identity,)).fetchone()[0])
    if _same_text(source, proposed):
        return
    feedback = _view(marks, revision)
    lines = [source["title"], *source["body"].split("\n")]
    for mark in feedback["items"]:
        text = lines[mark["line"]]
        mark["original"] = text[:160] + ("…" if len(text) > 160 else "")
    target["feedback"] = feedback


def check_text_edit(db, identity, before, changes, confirmed):
    """Avoid starting cover work when a direct text edit already needs review."""
    from .content_release import fingerprint

    if _same_text(before, {**before, **changes}):
        return
    revision = fingerprint(before)
    marks = _groups(db, [identity]).get((identity, revision))
    if marks:
        _require_confirmation(marks, revision, confirmed)


def _require_confirmation(marks, revision, confirmed):
    if confirmed != _version(marks, revision):
        raise ValueError("原稿有新的手机修改建议，尚未覆盖。请在写稿页重新提交并核对建议。")


def check_replacement(db, identity, before, after, confirmed=None):
    """Run under the manuscript write lock, including edits made outside the writer."""
    from .content_release import fingerprint

    revision = fingerprint(before)
    marks = _groups(db, [identity]).get((identity, revision))
    if not marks:
        return
    after["require_operator_release"] = True
    if not _same_text(before, after):
        _require_confirmation(marks, revision, confirmed)
        return
    # A cover or formatting change must not discard the marks or reuse old
    # acknowledgements. Keep the original revision and bind only the current view.
    db.execute("""UPDATE objects SET data=json_set(data,'$.applies_to',?)
                  WHERE kind='phone_feedback' AND id IN (SELECT value FROM json_each(?))""",
               (fingerprint(after), encoded([key for key, _, _ in marks])))


def guard_automatic(db, draft):
    from .content_release import fingerprint
    from .outcomes import StageSkipped

    if _groups(db, [draft["id"]]).get((draft["id"], fingerprint(draft))):
        raise StageSkipped("有手机修改建议，保留原稿并等待人工核对")
