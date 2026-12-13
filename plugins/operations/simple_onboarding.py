"""Use only the operator's introduction to seed a disabled, draft-only plan."""

from .policy import validate_policy

INTERNAL = frozenset(
    {"research", "organize", "analytics", "industry", "topics", "content", "report"}
)


def introduction(body):
    if "introduction" not in body:
        return None
    raw = body["introduction"]
    audience = body.get("audience", "")
    words = body.get("keywords", [])
    if (
        body.get("copy_topic")
        or not isinstance(raw, str)
        or not 1 <= len(raw.strip()) <= 500
    ):
        raise ValueError("请用 500 字以内的一句话介绍新业务")
    if (
        not isinstance(audience, str)
        or len(audience) > 120
        or not isinstance(words, list)
        or len(words) > 8
    ):
        raise ValueError("请检查读者和关键词")
    if any(not isinstance(w, str) or not 1 <= len(w.strip()) <= 40 for w in words):
        raise ValueError("每个关键词限 40 字")
    return dict(
        goal=raw.strip(),
        audience=audience.strip(),
        keywords=list(dict.fromkeys(w.strip() for w in words)),
    )


def draft_only(policy, brief):
    return validate_policy(
        {
            **policy,
            **brief,
            "enabled": False,
            "modules": {key: key in INTERNAL for key in policy["modules"]},
            "allowed": dict.fromkeys(policy["allowed"], False),
            "receive": {"reply": False, "dm": False, "follow": False},
            "receive_reactions": False,
            "image_mode": "basic",
        }
    )
