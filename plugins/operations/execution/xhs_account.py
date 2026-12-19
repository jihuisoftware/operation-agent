"""Revalidate the actual Xiaohongshu account against its workspace slot."""
import json


def account_target(db, business):
    row = db.execute("SELECT b.account,a.identity FROM directory.businesses b JOIN directory.accounts a "
                     "ON a.id=b.account WHERE b.id=?", (business,)).fetchone()
    return {"scope": row["account"], "identity": row["identity"]}


def account_problem(db, business, target, expected):
    row = db.execute("SELECT b.account,a.identity,a.conflict,l.record,l.evidence FROM directory.businesses b "
                     "JOIN directory.accounts a ON a.id=b.account LEFT JOIN directory.account_logins l "
                     "ON l.account_id=a.id AND l.platform='xiaohongshu' WHERE b.id=?", (business,)).fetchone()
    if row["account"] != target["scope"]:
        return "业务绑定的发布账号已更改，请核对原任务"
    latest = json.loads(row["record"] or "{}")
    evidence = json.loads(row["evidence"] or "{}")
    if latest.get("state") == "verification":
        return "请在运营端内嵌窗口完成小红书安全验证"
    if evidence.get("state") != "logged_in" or not evidence.get("account_id"):
        return "请在运营端内嵌窗口登录并确认小红书账号"
    if row["conflict"] or any(identity and identity != evidence["account_id"]
                              for identity in (row["identity"], target["identity"], expected)):
        return "运营端内嵌窗口的账号与绑定账号不一致，请切回原账号"
    return ""
