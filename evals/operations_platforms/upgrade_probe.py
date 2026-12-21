"""One fresh interpreter for each step of package_upgrade.py."""
import hashlib
import json
import os
from pathlib import Path
import sys


def enforce(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen", "os.system"}:
        raise PermissionError("升级演练不允许联网或启动外部进程")


def comment():
    return {"kind": "comment", "target": "note:offline", "account_id": "synthetic", "text": "演练评论"}


def seed(store):
    from plugins.operations.policy import local_day

    version, policy = store.policy()
    policy.update(enabled=True, topic="升级前的演练主题", goal="核对原始记录", account_id="synthetic")
    policy["modules"]["comments"] = True
    version = store.configure(policy, version)
    day = local_day(policy)
    store.put("source", {"day": day, "title": "保留资料", "text": "未公开内容", "url": "https://example.org"}, "original")
    action = store.reserve_action(comment(), version, day)
    enforce(action, "旧版未建立动作")
    command = store.claim("synthetic-window")
    enforce(command and command["kind"] == "interact", "旧版未领取评论")
    store.acknowledge(command["id"], "synthetic-window", {"state": "unknown", "submitted": True})
    expected = {"business": store.scope["business_id"], "topic": store.scope["id"], "slot": store.scope["account"],
                "action": action, "day": day, "version": version, "command": command["id"]}
    Path("expected.json").write_text(json.dumps(expected))


def unchanged(store, expected):
    version, policy = store.policy()
    enforce(store.scope["business_id"] == expected["business"] and store.scope["id"] == expected["topic"]
            and store.scope["account"] == expected["slot"], "主题或账号归属改变")
    enforce(version == expected["version"] and policy["goal"] == "核对原始记录"
            and policy["topic"] == "升级前的演练主题" and not policy["modules"]["publish"], "规则或授权变化")
    source, = store.objects("source")
    enforce(source["id"] == "original" and source["text"] == "未公开内容", "原资料丢失")
    enforce(not store.reserve_action(comment(), version, expected["day"]), "旧评论可重复领取")
    with store.connection() as db:
        enforce(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "主题库损坏")
        enforce(list(map(tuple, db.execute("SELECT id,state FROM actions"))) == [(expected["action"], "unknown")],
                "未决动作被覆盖")
        enforce(list(map(tuple, db.execute("SELECT id,state FROM commands WHERE kind='interact'"))) ==
                [(expected["command"], "done")], "增加了第二次提交")
        enforce(db.execute("SELECT count(*) FROM directory.charges WHERE kind='comment'").fetchone()[0] == 1,
                "扣费次数不符")


def current_checks(store, expected, stage):
    from plugins.operations import service
    from plugins.operations.execution.quality import report
    from plugins.operations.planning.limits import capture
    from plugins.operations.session_authority import capture as authority

    enforce(capture(store, store.policy()[1]).version == expected["version"], "主题执行范围错误")
    enforce(authority(store, None).topic == expected["topic"], "会话归属变化")
    stats = report(store, expected["day"])
    enforce(stats["pending"] == {"total": 1, "untimed": 1, "oldest": None}, "旧版核对时间被编造")
    group, = stats["groups"]
    enforce(group["confirmed"] == 0 and group["unknown"] == group["claimed"] == 1, "未知结果被计入成功")
    if stage == "upgrade":
        service.add_record(store, "metric", {"id": "sample", "name": "收藏", "source": "演练", "value": 1,
            "definition": "当日新增", "day": expected["day"], "content_id": "demo", "publication_id": "external",
            "platform": "forum", "account_id": "synthetic", "surface": "app", "window_hours": 24,
            "observed_at": expected["day"] + "T09:00:00+08:00"})


def seed_conflict(store):
    from plugins.operations import login_status, workspace_broker
    from plugins.operations.business_run import permit_submit
    version, policy = store.policy()
    policy.update(enabled=True, topic="回执冲突", goal="禁止重复发送", account_id="synthetic")
    policy["modules"]["comments"] = True
    version = store.configure(policy, version)
    worker = "isolated-comment"
    store.claim(worker, busy=True)
    login_status.observe(store, dict(platform="xiaohongshu", state="logged_in", account_id="synthetic", worker=worker))
    enforce(store.reserve_action(comment(), version), "未建立测试评论")
    command = workspace_broker.poll(store.workspace, store.scope["account"], worker, False,
                                    read_protocol=2, write_protocol=1)["command"]
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        permit_submit(store, db, command["id"], worker, store.scope["run_epoch"], write_attempt=command["write_attempt"],
                      comment_baseline={"target": comment()["target"], "ids": ["old"]})
    for identifier in ("first", "second"):
        proof = dict(state="confirmed", note_id="offline", account_id="synthetic", comment_id=identifier,
                     url="https://www.xiaohongshu.com/explore/offline")
        store.acknowledge(command["id"], worker, proof, write_attempt=command["write_attempt"])


def conflict_checks(stage, workspace):
    store = workspace(Path.cwd() / "conflicting-comments").store()
    if stage == "upgrade":
        seed_conflict(store)
    enforce(not store.reserve_action(comment(), store.policy()[0]), "恢复后允许重复登记冲突评论")
    with store.connection() as db:
        row, = db.execute("SELECT id,state,result FROM actions")
        enforce(row["state"] == "unknown" and json.loads(row["result"])["evidence_conflict"] == ["first", "second"],
                "评论冲突或防重状态丢失")
        enforce(list(map(tuple, db.execute("SELECT kind,state FROM commands"))) == [("interact", "done")],
                "评论冲突被重新派发")
        enforce(db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1, "评论许可变化")
        enforce(db.execute("SELECT count(*) FROM directory.charges WHERE kind='comment'").fetchone()[0] == 1,
                "冲突评论重复扣费")
    if stage == "return":
        from plugins.operations.action_details import detail
        info = detail(store, row["id"])
        enforce(not info["can_check_comment"] and info["tracking"]["reason"] == "evidence_conflict", "冲突隔离未恢复")
        print("comment conflict retained, one permit, one charge, no redispatch")


def due_checks(stage, workspace):
    from plugins.operations import content_release
    store = workspace(Path.cwd() / "publication-schedules").store()
    if stage == "seed":
        version, policy = store.policy()
        policy.update(enabled=True, topic="离线排期", goal="核对到期记录", account_id="fixture")
        policy["modules"]["publish"] = True
        version = store.configure(policy, version)
        for key, year in (("late", 2020), ("future", 2099)):
            content = dict(id=key, title="隔离稿件", body="仅供本机迁移验证", asset_ids=[])
            store.put("content", content, key)
            store.put("content_release", dict(content_id=key, revision=1, reviewer="human", version=version,
                      account_id="fixture", account_scope=store.scope["account"], state="scheduled",
                      content_revision=content_release.fingerprint(content), publish_at=f"{year}-01-01T16:05:00Z"),
                      "content-release:" + key)
    elif stage == "rollback":
        for key in ("late", "future"):
            content_release.cancel(store, key, 1)
    else:
        from plugins.operations.execution.quality import report
        stats = report(store, "2020-01-02")["scheduled_publications"]
        reason = "offline" if stage == "upgrade" else "cancelled"
        enforce(stats["total"] == stats["not_admitted"] == stats[reason] == 1, "到期未入队排期统计错误")
        enforce(stats["admitted_ratio"] is None and stats["all_ratio"] == 0, "未入队稿件计入了执行成功")
        enforce(not report(store, "2099-01-02")["scheduled_publications"]["total"], "提前取消的排期被计入")
        if stage == "return":
            print("overdue cancellation retained, no future miss, no publication enqueued")
    with store.connection() as db:
        enforce(db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "升级回退后的排期库损坏")
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(),
                "查询排期意外触发发布")


def publication_checks(stage, workspace, options):
    from upgrade_articles import exercise as articles

    articles(stage, workspace, capacity="--article-capacity" in options)
    if "--localized-articles" in options:
        articles(stage, workspace, "/zh-Hant")
    if "--region-articles" in options:
        articles(stage, workspace, "/ja", region=True)
    if stage != "seed" and "--comment-conflict" in options:
        conflict_checks(stage, workspace)
    if "--due-publications" in options:
        due_checks(stage, workspace)
    if "--trial-attribution" in options:
        from upgrade_attribution import exercise as trial_attribution
        trial_attribution(stage, workspace, enforce)
    if "--pending-handoff" in options:
        from upgrade_handoffs import exercise as phone_handoff
        phone_handoff(stage, workspace, enforce)
    if "--layout-holds" in options:
        from upgrade_layout import exercise as layout_holds
        layout_holds(stage, workspace, enforce)


def exercise(stage, base):
    import plugins

    legacy = stage in ("seed", "rollback")
    if base == Path.cwd() / "legacy":
        enforce(legacy, "新版不得使用旧插件归档")
        plugins.__path__.insert(0, str(base / "plugins"))
    else:
        import hermes_constants
        enforce(Path(hermes_constants.__file__).resolve().is_relative_to(base.resolve()), "共享运行时来源错误")
    from plugins.operations import workspaces

    enforce(Path(workspaces.__file__).resolve().is_relative_to(base.resolve()), "代码来源错误")
    directory = workspaces.Workspaces()
    enforce(directory.root.is_relative_to(Path.cwd().resolve()), "数据目录不在临时业务空间中")
    if stage == "seed":
        if "--desktop-window" in sys.argv[3:]:
            Path("lesson-directory").write_text(str(directory.path.relative_to(Path.cwd())))
        seed(directory.store())
    expected = json.loads(Path("expected.json").read_text())
    store = directory.store(expected["business"], expected["topic"])
    unchanged(store, expected)
    if "--shortcut-privacy" in sys.argv[3:]:
        from upgrade_shortcut import exercise as shortcut, region_catalog
        shortcut(stage, directory, store.scope, enforce, window="--desktop-window" in sys.argv[3:])
        if not legacy and "--region-articles" in sys.argv[3:]:
            region_catalog(stage, store, enforce, window="--desktop-window" in sys.argv[3:],
                           feedback="--trial-feedback" in sys.argv[3:])
    if "--draft-sources" in sys.argv[3:]:
        from upgrade_draft import exercise as draft
        draft(stage, store, enforce, window="--desktop-window" in sys.argv[3:])
    if not legacy:
        current_checks(store, expected, stage)
    if stage != "seed":
        sample, = store.objects("metric")
        enforce(sample["publication_key"] == hashlib.sha256(b"external").hexdigest()
                and sample["observed_at"] == expected["day"] + "T01:00:00Z", "跨端指标未保留")
    publication_checks(stage, workspaces.Workspaces, sys.argv[3:])
    receipts = "--share-receipts" in sys.argv[3:]
    if receipts:
        from upgrade_inbox import exercise as inbox
        inbox(stage, workspaces.Workspaces, enforce, store)
    if receipts or "--publication-samples" in sys.argv[3:]:
        from upgrade_samples import exercise as samples
        samples(stage, workspaces.Workspaces, enforce, receipts=receipts)
    if "--cancel-reservation" in sys.argv[3:]:
        from upgrade_lesson import cancellation
        cancellation(stage, workspaces.Workspaces, enforce)
    if "--teaching-retention" in sys.argv[3:]:
        from upgrade_teaching import exercise as retention
        from upgrade_pending_topic import exercise as pending_topic
        pending_topic(stage, store, enforce, window="--desktop-window" in sys.argv[3:])
        retention(stage, workspaces.Workspaces, enforce)
    if "--lesson-board" in sys.argv[3:]:
        from upgrade_lesson import exercise as lesson
        lesson(stage, workspaces.Workspaces, enforce)
    if "--notification-handover" in sys.argv[3:]:
        from upgrade_handover import exercise as handover
        handover(stage, workspaces.Workspaces, enforce)
    if "--web-handover" in sys.argv[3:]:
        from upgrade_handover import exercise as web_handover
        web_handover(stage, workspaces.Workspaces, enforce, web=True)
    print(stage, "ok", flush=True)


if __name__ == "__main__":
    enforce(Path.cwd().name.startswith("operations-upgrade-") and Path(os.environ["HOME"]) == Path.cwd() / "home",
            "仅接受隔离演练目录")
    sys.addaudithook(offline)
    exercise(sys.argv[1], Path(sys.argv[2]))
