"""One original manuscript and synthetic website for the isolated distribution rehearsals."""

import base64


def seed(store):
    from plugins.operations import manual_platforms

    s = store.scope
    site = manual_platforms.change(
        store.workspace,
        dict(
            action="add_platform",
            business_id=s["business_id"],
            account_id=s["account"],
            name="读者社区",
            url="https://reader.example/",
        ),
    )["manual_platforms"][0]["id"]
    version, policy = store.policy()
    policy.update(enabled=True, topic="茶", goal="分发速记")
    policy["modules"].update(content=True)
    policy["web_distribution"] = True
    policy["limits"]["publish"] = 6
    store.configure(policy, version)
    with store.workspace.connection() as db:
        db.execute(
            "UPDATE preferences SET data=json_set(data,'$.publish',6) WHERE id='limits'"
        )
    image = store.add_asset(
        "tea.png",
        base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        ),
        True,
    )
    store.put(
        "content",
        dict(
            title="春茶",
            body="先温杯。\n再泡茶。",
            source_ids=[],
            asset_ids=[image],
            authorship=dict(kind="human_original", declared=True),
        ),
        "sample",
    )
    return site, image
