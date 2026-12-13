"""Read candidate posts for authorized outreach comments."""


def ranked_keywords(store, policy, day):
    """Prioritize configured search terms mentioned in recent public reading."""
    words = policy["keywords"]
    if not store.workspace or len(words) < 2:
        return []
    from datetime import date, timedelta

    start = (date.fromisoformat(day) - timedelta(days=3)).isoformat()
    material = [
        str(r.get("title", "")) + " " + str(r.get("text", ""))[:600]
        for r in store.objects("source", limit=40)
        if start <= (r.get("day") or "") <= day
        and not r.get("debug_id")
        and not r.get("revoked")
        and r.get("visibility", "public") == "public"
    ]
    scores = {
        word: sum(word.casefold() in article.casefold() for article in material)
        for word in words
        if word.strip()
    }
    if not any(scores.values()):
        return []
    chosen = sorted(scores, key=scores.get, reverse=True)[:2]
    store.event(
        "outreach_focus",
        {"day": day, "keywords": chosen, "public_sources": len(material)},
    )
    return chosen


def inventory(store, policy, day, kind, account):
    from .workflow import browser

    payload = {"kind": kind, "account_id": account, "keywords": policy["keywords"]}
    result = browser(store, "inbox", payload)
    if not isinstance(result.get("items"), list):
        raise ValueError("读取平台列表未返回明确结果")
    missing = result.get("unidentified", 0) + result.get("unknownDirection", 0)
    if missing:
        store.event(
            "inventory_warning",
            {
                "day": day,
                "kind": kind,
                "count": missing,
                "reason": "部分网页条目缺少稳定标识或收发方向，已跳过",
            },
        )
    if result.get("evidence"):
        store.event(
            "inventory", {"day": day, "kind": kind, "evidence": result["evidence"]}
        )
    if kind == "comment":
        focus = ranked_keywords(store, policy, day)
        if focus:
            result["items"].sort(
                key=lambda row: sum(
                    word.casefold() in str(row.get("text", "")).casefold()
                    for word in focus
                ),
                reverse=True,
            )
    return result
