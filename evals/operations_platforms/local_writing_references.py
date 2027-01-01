"""Carry a selected work across builds, including source removal and explicit withdrawal."""
from local_training_upgrade import PLATFORM
from package_upgrade import enforce


def mark(store, key, **fields):
    from plugins.operations import writing_preferences as prefs

    page = prefs.catalog(store, PLATFORM)
    row, = page["articles"]
    enforce(row["id"] == key, "作品不属于当前平台")
    return prefs.update(store, dict(stamp=page["stamp"], platform=PLATFORM, article=key,
                                    content_revision=row["revision"], text_key=row["text_key"], **fields))


def remove_source(store, source):
    from plugins.operations import recycle

    request = dict(kind="materials", material="source", ids=[source], block=False,
                   business_id=store.scope["business_id"], topic_id=store.scope["id"])
    preview = recycle.change(store.workspace, dict(request, action="preview"))
    deleted = recycle.change(store.workspace, dict(request, action="delete", ticket=preview["ticket"]))
    return deleted["id"]


def verify(store, *, usable, saved):
    from plugins.operations import writing_preferences as prefs
    from plugins.operations.training import book

    page = prefs.catalog(store, PLATFORM)
    enforce(bool(page["feedback"]) == saved and bool(page["scores"]) == saved, "反馈或评分记录不一致")
    skill, _, scores = prefs.writing_inputs(store, store.policy()[1], PLATFORM, "走访")
    enforce(bool(skill.get("examples")) == usable and bool(scores) == usable, "失效范文或评分仍参与写稿，或恢复后遗漏")
    enforce(bool(book.catalog(store, PLATFORM)["library"]) == usable, "范文库与写稿不一致")
    enforce(page["score_summary"]["count"] == int(usable), "评分汇总未同步")
    if saved and not usable:
        enforce(page["articles"][0].get("unavailable"), "未说明暂停原因")


def check(stage, store, state):
    from plugins.operations import recycle, writing_preferences as prefs

    if stage == "seed":
        source = store.put("source", dict(title="合成采访", text="街角有两张木椅。"))
        key = store.put("content", dict(platform=PLATFORM, title="现场笔记", body="小店刚刚开门。", source_ids=[source]))
        mark(store, key, action="feedback", rating="reference")
        mark(store, key, action="score", score=4, tags=["natural"], note="开头简洁")
        verify(store, usable=True, saved=True)
        state.update(key=key, source=source, version=store.policy()[0], record=remove_source(store, source))
    elif stage == "upgrade":
        verify(store, usable=False, saved=True)
        enforce(not prefs.catalog(store, "weibo")["articles"], "原稿混入其他平台")
        recycle.change(store.workspace, dict(action="restore", id=state["record"]))
        verify(store, usable=True, saved=True)
    elif stage == "rollback":
        verify(store, usable=True, saved=True)
        page = prefs.catalog(store, PLATFORM)
        prefs.update(store, dict(page, action="save", values=dict(page["values"], notes="记录时间")))
    else:
        enforce(prefs.catalog(store, PLATFORM)["values"]["notes"] == "记录时间", "回退保存的偏好丢失")
        record = remove_source(store, state["source"])
        verify(store, usable=False, saved=True)
        mark(store, state["key"], action="feedback", rating="remove")
        mark(store, state["key"], action="score", score=None)
        recycle.change(store.workspace, dict(action="restore", id=record))
        verify(store, usable=False, saved=False)
    enforce(store.policy()[0] == state["version"], "运营计划已变化")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "产生外部动作")
        enforce(not db.execute("SELECT 1 FROM objects WHERE kind='content_release'").fetchone(), "产生审核或排期")
    return state
