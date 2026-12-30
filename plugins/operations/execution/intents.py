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
    "site_editor": CommandIntent("site.editor.inspect"),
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
    if kind == "site_publish":
        return _site_intent(payload)
    if "site_release" in payload:
        return None
    if kind == "account":
        return _ACCOUNT.get(inventory)
    if kind == "inbox":
        return _INBOX.get(subtype)
    if kind == "verify":
        return CommandIntent("action.verify")
    if kind == "message_review":
        return _review_intent(payload)
    if "verify_only" in payload:
        return None
    if kind == "publish" and subtype in (None, "publish"):
        return CommandIntent("publish.post", True)
    if kind == "interact":
        return _INTERACT.get(subtype)
    return None


def _site_intent(payload):
    from ..site_notifications import site_id
    site = payload.get("platform")
    if (payload.get("kind") != "publish" or type(payload.get("verify_only")) is not bool
            or not isinstance(payload.get("site_release"), str) or not payload["site_release"].startswith("site-release:")
            or site not in ("weibo", "zhihu") and not site_id(site)):
        return None
    return CommandIntent("site.publication.verify") if payload["verify_only"] else CommandIntent("site.publish", True)


def _review_intent(payload):
    verify = payload.get("verify_only")
    if type(verify) is not bool:
        return None
    platform = payload.get("platform", "xiaohongshu")
    if payload.get("source") == "site_reply":
        from ..site_notifications import site_id
        if (payload.get("kind") != "reply" or not isinstance(payload.get("site_delivery"), dict)
                or (platform != "weibo" and not site_id(platform))):
            return None
        return CommandIntent("site.verify") if verify else CommandIntent("site.reply", True)
    if ("site_delivery" in payload or platform not in ("xiaohongshu", "zhihu")
            or payload.get("source") not in ("reply", "follow")):
        return None
    return CommandIntent("message.verify") if verify else CommandIntent("message.apply", True)
