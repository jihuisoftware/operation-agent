"""Persist incoming messages before planning. Only eligible records reach the model."""

from . import messages
from .policy import receiving

def scan_enabled(store, policy, kind):
    from .debug_authorization import allowed

    if kind == "dm":
        return False
    if kind not in messages.KINDS:
        return allowed(store, policy, kind)
    return receiving(policy, kind) or (
        kind not in (policy.get("receive") or {}) and getattr(store, "debug_id", None) and allowed(store, policy, kind)
    )


def automatic_reply(store, policy, kind):
    from .debug_authorization import allowed
    return allowed(store, policy, kind) if kind not in (policy.get("receive") or {}) else policy["allowed"][kind]


def process(store, policy, day, version, kind, account, visible):
    if kind not in ("reply", "follow") or not automatic_reply(store, policy, kind):
        return []
    from .message_review import generate_visible
    return generate_visible(store, account, kind, visible)
