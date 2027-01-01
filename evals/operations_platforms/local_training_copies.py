"""Read historical pasted copies using both package runtimes. No model or login."""
from local_training_upgrade import PLATFORM, SCENE, action, inputs
from package_upgrade import enforce

BODY = "街角 Café 的招牌亮了半边。"
OTHER = "路过时看见店主正搭梯子。"


def review(store, key):
    from plugins.operations.training import book, coach

    version, policy = store.policy()
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        data, current, _, _ = book.load(store, db, PLATFORM, version, policy)
        item, row = book.locate(data, key)
        coach.correction(row, item, dict(score=4, note="先精简开头", range="当前场景"))
        coach.learn(data, row, dict(summary="合成回读样本", signals=["精简"]))
        book.save(db, data, current)


def add(store, title, text):
    return action(store, "paste", title=title, body=text, scene=SCENE)["selected"]


def seed(store, state):
    distinct = add(store, "另一篇", OTHER)
    action(store, "reference", version_id=distinct)
    keys = []
    for index, text in enumerate([BODY, BODY.replace("é", "e\u0301"), BODY.replace(" ", "\n")]):
        key = add(store, f"第{index + 1}次", text)
        action(store, "reference", version_id=key)
        review(store, key)
        keys.append(key)
    state.update(keys=keys, version=store.policy()[0])


def verify(store, keys):
    from plugins.operations import writing_preferences as prefs
    from plugins.operations.training import book

    page = book.catalog(store, PLATFORM)
    rule, = page["rules"]
    enforce(rule["state"] == "候选" and rule["total"] == rule["count"] == 1, "换标题的同一正文被当成多篇")
    enforce(rule["sources"] == keys[-1:] and set(rule["earlier"]) == set(keys[:-1]), "计票依据有误")
    enforce(inputs(store)[1] == [], "重复训练形成稳定写法")
    skill = prefs.snapshot(store, store.policy()[1], PLATFORM, text="如何采访")
    examples = skill["examples"]
    enforce(len(examples) == 2 and OTHER in [row["body"] for row in examples], "重复范文挤掉了其他作品")
    enforce(all(set(row) == {"title", "scene", "body"} for row in examples), "泄露内部标识")


def check(stage, store, state):
    from plugins.operations.training import book, memory

    if stage == "seed":
        seed(store, state)
    elif stage == "rollback":
        page = action(store, "retain", days=90)
        enforce(len(page["sessions"]) == 4 and page["stats"]["count"] == 3, "回退丢失历史批改")
    else:
        keys = state["keys"]
        verify(store, keys)
        if stage == "return":
            enforce(book.catalog(store, PLATFORM)["days"] == 90, "回退修改未保留")
            action(store, "withdraw", version_id=keys[-1])
            verify(store, keys[:-1])
            for title in ("早上", "晚上"):
                key = add(store, title, title + BODY)
                review(store, key)
            enforce(inputs(store)[1] == [memory.RULES["精简"]], "三篇独立练习未形成稳定写法")
            action(store, "withdraw", version_id=key)
            enforce(not inputs(store)[1], "撤销后仍按三篇计票")
    enforce(store.policy()[0] == state["version"], "计划被更改")
    with store.connection() as db:
        enforce(not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands").fetchone(), "产生外部动作")
        enforce(not db.execute("SELECT 1 FROM objects WHERE kind IN ('content','content_release')").fetchone(),
                "训练创建了正式稿或排期")
    return state
