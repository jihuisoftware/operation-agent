"""Ordinary edit history for the isolated, offline training upgrade runner."""
import json

from package_upgrade import enforce

PLATFORM = "zhihu"
LONG = "去采访之前，我会提前问清楚店主什么时候有空，再约一个不影响做生意的时间。"
SHORT = "提前约时间。"


def revise(store, key, text):
    from plugins.operations import content_edits

    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(db.execute("SELECT data FROM objects WHERE id=?", (key,)).fetchone()[0])
        fields = dict(title=current["title"], body=text, asset_ids=[], source_ids=[], manual_revision=True,
                      manual=True, writing_draft_id="local-" + key)
        content_edits.write(db, key, current, fields)


def seed(store, state):
    from plugins.operations import writing_preferences as prefs

    skill = prefs.snapshot(store, store.policy()[1], PLATFORM, text="如何做走访记录")
    keys = []
    for index in range(3):
        key = store.put("content", dict(title=f"走访笔记{index}", body=LONG, production_input=f"fixture-{index}",
                                        writing_skill=skill, source_ids=[], asset_ids=[]))
        revise(store, key, SHORT)
        keys.append(key)
    revise(store, keys[0], LONG)
    state.update(keys=keys, settings=store.policy()[0])


def toggle(store, page, key, included):
    from plugins.operations import writing_preferences as prefs

    return prefs.update(store, dict(action="outcome", sample=key, platform=PLATFORM, stamp=page["stamp"],
                                    included=included, outcome_stamp=page["outcomes"]["stamp"]))


def check(stage, store, state):
    from plugins.operations import content_release, writing_preferences as prefs

    if stage == "seed":
        seed(store, state)
    elif stage == "upgrade":
        page = prefs.catalog(store, PLATFORM)
        enforce(not page["suggestions"], "改回原文后仍然触发缩短篇幅建议")
        enforce(len(page["outcomes"]["items"]) == 2, "没有按普通工作稿的最终改动计票")
        revise(store, state["keys"][0], SHORT)
        page = prefs.catalog(store, PLATFORM)
        idea, = page["suggestions"]
        enforce(len(set(idea["sources"])) == 3, "建议没有三篇独立依据")
        state.update(sample=page["outcomes"]["items"][0]["key"], suggestion=idea["id"])
        enforce(not toggle(store, page, state["sample"], False)["suggestions"], "暂停后仍参考本篇")
    elif stage == "rollback":
        # The older release does not understand per-piece exclusions on ordinary edits.
        # Saving an unrelated preference must not remove newer decision fields.
        page = prefs.catalog(store, PLATFORM)
        prefs.update(store, dict(page, action="save", values={**page["values"], "voice": "专业务实"}))
    else:
        page = prefs.catalog(store, PLATFORM)
        enforce(not page["suggestions"] and page["values"]["voice"] == "专业务实", "回退后手动设置或暂停记录丢失")
        restored = toggle(store, page, state["sample"], True)
        idea, = restored["suggestions"]
        enforce(idea["id"] == state["suggestion"], "相同依据生成了新的建议编号")
        accepted = prefs.update(store, dict(restored, action="accept", suggestion=idea["id"]))
        enforce(accepted["values"]["length"] == "简短几句", "未保存用户选中的偏好")
        undone = prefs.update(store, dict(accepted, action="restore", revision=page["revision"]))
        enforce(undone["values"] == page["values"] and not undone["suggestions"], "还原后相同建议重复出现")
    texts = [content_release.manuscript(store, key)["body"] for key in state["keys"]]
    enforce(texts == ([LONG, SHORT, SHORT] if stage == "seed" else [SHORT] * 3), "作品正文被偏好修改")
    enforce(store.policy()[0] == state["settings"] and not store.objects("content_release"), "偏好改动了计划或排期")
    enforce(not prefs.catalog(store, "weibo")["suggestions"], "跨平台混入改稿记录")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "产生了外部动作")
    return state
