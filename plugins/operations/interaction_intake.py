"""Read candidate posts for authorized outreach comments."""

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
        store.event("inventory", {"day": day, "kind": kind, "evidence": result["evidence"]})
    return result
