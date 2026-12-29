"""Classify the legacy Desktop wire format without granting execution rights."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CommandIntent:
    name: str
    may_submit: bool = False

    @property
    def bound_read(self):
        return self.name in {"content.collect", "publication.metrics"}

    @property
    def account_probe(self):
        return self.name in {"account.check", "account.revalidate"}


_ACCOUNT = {
    None: CommandIntent("account.check"),
    "notifications": CommandIntent("notifications.read"),
    "weibo_notifications": CommandIntent("notifications.read"),
    "zhihu_notifications": CommandIntent("notifications.read"),
    "site_notifications": CommandIntent("notifications.read"),
    "xiaohongshu_peers": CommandIntent("content.collect"),
    "xiaohongshu_collection": CommandIntent("content.collect"),
    "xiaohongshu_metrics": CommandIntent("publication.metrics"),
    "comment": CommandIntent("comment.candidates"),
}
_INBOX = {
    "comment": CommandIntent("comment.candidates"),
    "reply": CommandIntent("notifications.read"),
    "reaction": CommandIntent("notifications.read"),
    "follow": CommandIntent("notifications.read"),
    "dm": CommandIntent("direct_messages.read"),
}
_INTERACT = {
    "comment": CommandIntent("comment.create", True),
    "reply": CommandIntent("reply.create", True),
    "follow": CommandIntent("account.follow", True),
    "dm": CommandIntent("direct_messages.send", True),
}


def intent_of(kind: str, payload: dict) -> CommandIntent | None:
    """Unknown or contradictory modes are never eligible for dispatch."""
    if not isinstance(payload, dict):
        return None
    subtype = payload.get("kind")
    if subtype is not None and not isinstance(subtype, str):
        return None
    inventory = payload.get("readonly_inventory")
    if inventory is not None and (kind != "account" or not isinstance(inventory, str)):
        return None
    if payload.get("wake_probe"):
        if kind != "account" or inventory is not None:
            return None
        return CommandIntent("account.revalidate")
    if kind == "account":
        return _ACCOUNT.get(inventory)
    if kind == "inbox":
        return _INBOX.get(subtype)
    if kind == "verify":
        return CommandIntent("action.verify")
    if kind == "message_review":
        verify = payload.get("verify_only")
        if type(verify) is not bool or payload.get("source") not in ("reply", "follow"):
            return None
        return CommandIntent("message.verify") if verify else CommandIntent("message.apply", True)
    if "verify_only" in payload:
        return None
    if kind == "publish" and subtype in (None, "publish"):
        return CommandIntent("publish.post", True)
    if kind == "interact":
        return _INTERACT.get(subtype)
    return None
