"""Choose account-bound writing evidence without changing historical decisions."""


def confirmed(db, business):
    from ..platform_checks import stable_author

    # The evidence column deliberately retains the last known login during
    # verification. It cannot establish the author of a new piece on its own.
    return {platform: (slot, account) for platform, slot, account in db.execute(
        """SELECT platform, b.account, json_extract(l.record,'$.account_id')
           FROM businesses b JOIN account_logins l ON l.account_id=b.account
           WHERE b.id=? AND json_extract(l.record,'$.state')='logged_in'
             AND json_extract(l.evidence,'$.state')='logged_in'
             AND json_extract(l.record,'$.account_id')=json_extract(l.evidence,'$.account_id')""",
        (business,),
    ) if stable_author(account)}


def current(db, scope, platform):
    if not platform:
        return ""
    slot, account = confirmed(db, scope["business_id"]).get(platform, (None, ""))
    return account if slot == scope["account"] else ""


def owner(row):
    """None means shared editorial knowledge. An empty owner cannot be verified."""
    if row.get("category") not in ("平台特点", "内容实验"):
        return None
    evidence = [item for item in row.get("evidence", []) if isinstance(item, dict) and item.get("content_id")]
    if row.get("trial_account"):
        evidence.append({"platform": row.get("platform"), "account_id": row["trial_account"]})
    if row.get("daily_comparison"):
        evidence.append(row["daily_comparison"])
    evidence.extend(row.get("observations", [])[-2:])
    if not evidence:
        return "" if row.get("candidate_id") else None
    platform = row.get("platform")
    account = evidence[0].get("account_id")
    if not platform or not isinstance(account, str) or not account.strip() or account == "人工发布":
        return ""
    return account if all(item.get("platform") == platform and item.get("account_id") == account
                          for item in evidence) else ""


def matches(row, account):
    author = owner(row)
    return author is None or bool(account and account == author)


def annotate(rows, db, business):
    accounts = confirmed(db, business)
    for row in rows:
        author = owner(row)
        if author is not None:
            _, account = accounts.get(row.get("platform"), (None, ""))
            row["writing_account"] = "matched" if author and account == author else "unconfirmed"
