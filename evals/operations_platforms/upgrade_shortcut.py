"""Repair a legacy shortcut using either the packaged UI or the current plugin."""
import json
from pathlib import Path

HOME = "https://reader.invalid/"
OLD = HOME + "return#access_token=FixtureOnlyValue"
OTHER = "https://other.invalid/forum?lang=zh#notes"


def exercise(stage, directory, scope, enforce, *, window):
    from plugins.operations import manual_platforms

    account = scope["account"]
    owner = {"account_id": account, "business_id": scope["business_id"]}
    ids = Path("shortcut-ids.json")
    if stage == "seed":
        for name, url in (("旧入口演练", OLD), ("普通入口演练", OTHER)):
            manual_platforms.change(directory, dict(owner, action="add_platform", name=name, url=url))
        with directory.connection() as db:
            original = manual_platforms.pages(db, account)
        ids.write_text(json.dumps([page["id"] for page in original]))
    site, other = json.loads(ids.read_text())
    safe = {"name": "旧入口演练", "url": HOME, "id": site}
    sibling = {"name": "普通入口演练", "url": OTHER, "id": other}
    if stage == "upgrade" and not window:
        with directory.connection() as db:
            masked = manual_platforms.pages(db, account)
        enforce(masked == [dict(safe, needs_home_confirmation=True), sibling], "未隔离旧链接")
        manual_platforms.change(directory, dict(owner, action="use_platform_home", id=site, url=HOME))
    # Never repair from this probe during a window run. Read the actual persisted
    # values independently so masking alone cannot pass a rollback rehearsal.
    with directory.connection() as db:
        pages = manual_platforms.pages(db, account)
        raw, = db.execute("SELECT data FROM preferences WHERE id=?", ("manual-platforms:" + account,)).fetchone()
    expected = [dict(safe, url=OLD) if stage == "seed" else safe, sibling]
    enforce(json.loads(raw) == pages == expected, "旧入口、站点身份或其他网址与预期不符")
    if stage == "return":
        print("shortcut repair retained with original IDs and ordinary URL intact")


def region_catalog(stage, store, enforce, *, window, feedback):
    from plugins.operations import search_lessons
    from upgrade_articles import demonstrate

    site, _ = json.loads(Path("shortcut-ids.json").read_text())
    if stage == "upgrade":
        demonstrate(store, site, "/ja", region=True, feedback=feedback)
    item, = search_lessons.catalog(store)["items"]
    enforce(item["site"] == site and item["template"]["rule"] ==
            {"layout": "region-list", "path": "/ja/find", "parameter": "q"}, "修复入口的搜索结果区丢失")
    enforce(item["passes"] == item["article"]["passes"] == 2 and item["version"] == 1,
            "回退后搜索或正文验证状态发生变化")
    enforce(bool(item.get("paused")) == (window and stage == "return"), "窗口停用状态与数据库不一致")
    if feedback:
        trial = item["quality"]["trial"]
        enforce([trial[name] for name in ("started", "success", "failed", "no_results", "same_results")] ==
                [4, 2, 2, 1, 1], "试跑反馈有遗漏或重复计数")
        enforce(not item["quality"]["search"]["empty"], "把失败的空试跑计入了单次搜索")
        print(stage, "trial feedback 2/4, 1 empty, 1 repeated")
    if stage == "return":
        print("repaired shortcut retained scoped search and article trials, paused:", bool(item.get("paused")))
