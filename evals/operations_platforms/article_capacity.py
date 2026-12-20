"""Isolated phone share fixtures for a real last-slot race and rollback checks."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from threading import Barrier
from uuid import uuid4


def digest(value):
    return sha256(value.encode()).hexdigest()


def fill(store, scope, count):
    from plugins.operations import phone_articles

    ready = phone_articles.handle(store, {**scope, "action": "prepare"})
    share = {**scope, "binding": ready["binding"], "route": ready["route"],
             "device": digest("capacity-fixture"), "origin": digest(ready["origin"])}
    if "review" in ready:
        share["review"] = ready["review"]
    if not 0 < count < 100:
        raise ValueError("需要为手机留出容量")
    prefix = f"{ready['origin']}/{ready['route']}/waiting-"
    tickets = [{**share, "event": str(uuid4()), "address": digest(prefix + str(i))} for i in range(count)]
    for ticket in tickets:
        result = phone_articles.handle(store, {**ticket, "action": "receive"})
        if result["state"] != "waiting":
            raise RuntimeError("未能准备待核对的手机文章")
    # Age only the first synthetic share. The application still decides what
    # is expired, how much capacity is used and which receipts can be removed.
    with store.workspace.connection() as db:
        updated = db.execute("UPDATE phone_article_refs SET expires=0 WHERE event=?", (digest(tickets[0]["event"]),))
        if updated.rowcount != 1:
            raise RuntimeError("未能设置过期样本")
    return tickets[0]


def compete(client, params, shares):
    if len(shares) != 2 or any(item["action"] != "receive" for item in shares):
        raise ValueError("需要两条手机登记请求")
    for field in ("device", "event"):
        if shares[0][field] == shares[1][field]:
            raise ValueError("两台设备与分享编号必须不同")
    if shares[0]["address"] != shares[1]["address"]:
        raise ValueError("需要核对同一篇文章")
    ready = Barrier(2, timeout=10)

    def send(body):
        ready.wait()
        result = client.post("/workspaces/phone-articles", params=params, json=body)
        result.raise_for_status()
        return result.json()

    with ThreadPoolExecutor(max_workers=2) as workers:
        return list(workers.map(send, shares))


def _prepare_rollback(store, original):
    from plugins.operations.phone_articles import handle

    scope = {key: original[key] for key in ("account", "epoch", "site")}
    header = {key: scope[key] for key in ("account", "epoch")}
    expired = fill(store, scope, 99)
    extra = {**original, "device": digest("second-device"), "event": str(uuid4()),
             "address": digest("https://library.example/post/another")}
    if handle(store, extra) != {"state": "full"}:
        raise RuntimeError("满额后仍能登记")
    review = handle(store, {**header, "action": "list"})
    result = handle(store, {**header, "action": "withdraw_expired", "snapshot": review["expired_snapshot"]})
    if result != {"withdrawn": 1}:
        raise RuntimeError("清理范围不符")
    admitted = handle(store, extra)
    if admitted != {"state": "waiting", "sequence": 101, "phone": 3}:
        raise RuntimeError("释放名额后编号不符")
    return [(original, {"state": "linked", "sequence": 1, "phone": 1}),
            (expired, {"state": "withdrawn"}), (extra, admitted)]


def check_rollback(stage, store, original):
    receipts = Path("capacity-shares.json")
    if stage == "upgrade":
        receipts.write_text(json.dumps(_prepare_rollback(store, original)))
    expected = json.loads(receipts.read_text())
    with store.workspace.connection() as db:
        counts = db.execute("""SELECT count(*),sum(withdrawn),max(sequence) FROM phone_article_refs
                             JOIN phone_article_labels USING(id)""").fetchone()
        if tuple(counts) != (101, 1, 101):
            raise RuntimeError("回退期间容量或编号已变化")
        erased = db.execute("""SELECT device,received,address,source_id,binding,expires,route
                           FROM phone_article_refs JOIN phone_article_labels USING(id)
                           WHERE withdrawn=1 AND event=?""", (digest(expected[1][0]["event"]),)).fetchone()
        if not erased or any(erased):
            raise RuntimeError("过期线索清理不完整")
    if stage != "rollback":
        from plugins.operations.phone_articles import handle

        for body, receipt in expected:
            if handle(store, {**body, "action": "receipt"}) != receipt:
                raise RuntimeError("只读核对未找到原回执")
            if handle(store, {**body, "action": "receive"}) != receipt:
                raise RuntimeError("重复分享改变了原回执")
        if stage == "return":
            print("100 retained shares, one erased, original receipts and sequence #101 verified")
