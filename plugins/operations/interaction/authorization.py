"""Apply the same platform and source selection to intake, decisions and submission."""

from ..policy import notification_sources, stored_policy, local_day


def route(kind):
    platform, _, source = kind.partition(":")
    return (platform, source) if source else ("xiaohongshu", platform)


def selected(policy, platform, sources=None):
    if (
        platform not in policy["notification_platforms"]
        or not policy["enabled"]
        or policy["paused"]
    ):
        return []
    return [
        source
        for source in notification_sources(policy)
        if (sources is None or source in sources)
        and policy["modules"]["follow" if source == "follow" else "dm"]
    ]


def automated_platforms(policy):
    return [p for p in policy["notification_platforms"] if p in ("xiaohongshu", "zhihu")]


def eligible(policy, sources=None, *, writing=False):
    return [
        ("zhihu:" if platform == "zhihu" else "") + source
        for platform in automated_platforms(policy)
        for source in selected(policy, platform, sources)
        if source in ("reply", "follow") and (not writing or policy["allowed"][source])
    ]


def require(policy, kind, *, writing=False, manual=False, approval=False):
    from ..messages import Conflict

    platform, source = route(kind)
    if platform == "weibo":
        raise Conflict("微博仅支持手动接收通知")
    # An explicit operator approval can authorize a single follow on a legacy plan
    # without an independent receive field. It cannot override an explicit opt-out.
    single_follow = (
        manual
        and source == "follow"
        and "follow" not in (policy.get("receive") or {})
        and platform in policy["notification_platforms"]
        and (approval or policy["modules"]["follow"])
        and policy["enabled"]
        and not policy["paused"]
    )
    if not single_follow and source not in selected(policy, platform):
        raise Conflict("该平台、模块或通知来源已关闭，请核对运营计划")
    if (
        writing
        and not policy["allowed"][source]
        and not (manual and source == "follow")
    ):
        raise Conflict("当前计划未授权该互动动作")
    if (
        writing
        and policy.get("deadline")
        and local_day(policy) > policy["deadline"][:10]
    ):
        raise Conflict("运营目标已过期")


def live(db, kind, **kwargs):
    raw = db.execute("SELECT data FROM settings WHERE id=1").fetchone()[0]
    import json

    require(stored_policy(json.loads(raw)), kind, **kwargs)
