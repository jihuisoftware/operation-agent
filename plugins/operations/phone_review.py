"""Detect workspace changes while a native confirmation is open. Never an execution grant."""
import hashlib
import json


def stamp(store, db, kind, *target):
    from . import phone_control
    from .session_authority import revision

    scope = store.scope
    selection = db.execute("SELECT data FROM directory.preferences WHERE id='lesson-selection'").fetchone()
    fields = [kind, str(store.workspace.root), scope["business_id"], scope["id"], scope["run_epoch"], scope["account"],
              revision(db, "binding", scope["business_id"]), revision(db, "login", scope["account"]),
              revision(db, "topic_review", scope["id"]), phone_control.revision(store, db),
              selection[0] if selection else None, *target]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def require(body, current):
    if body.get("review") != current:
        raise ValueError("主题、账号或接管状态已变化，请重新核对手机操作")
