"""An Android sighting can identify an approved source, never grant reuse on its own."""
from datetime import date, timedelta
import json

import pytest

from plugins.operations import source_library
from tests.plugins import test_operations_phone_articles as phone

lesson = phone.lesson
api = phone.api


def matched(lesson):
    call, store, link = phone.articles.verified(lesson)
    share = phone.record(lesson)
    api(lesson, "receive", **share)
    key = phone.save(call, link)
    row, = api(lesson)["items"]
    return store, share, dict(id=row["id"], source=key)


def test_reuse_only_the_explicitly_reviewed_web_document_across_days_and_phones(lesson):
    store, share, target = matched(lesson)
    assert source_library.catalog(store)["phone_articles"]["supports_reuse"] is True
    api(lesson, "receive", **phone.record(lesson, device="c" * 64))
    second, first = api(lesson)["items"]
    assert second["source_id"] == first["source_id"] == target["source"]
    material = api(lesson, "review_material", **target)
    assert material["title"] == phone.articles.TITLE and material["excerpt"] == phone.articles.TEXT
    assert not material["selected"] and not store.objects("source_pin")
    assert not any(share[k] in json.dumps(material) for k in ("event", "address", "device", "binding"))
    decision = dict(target, review=material["review"])
    api(lesson, "pin_material", code=400, **dict(decision, id=second["id"]))
    api(lesson, "unpin_material", code=400, **decision)
    api(lesson, "pin_material", code=400, text="额外正文", **decision)
    tomorrow = (date.fromisoformat(material["day"]) + timedelta(days=1)).isoformat()
    assert not source_library.available_sources(store, store.policy()[1], tomorrow)
    saved = api(lesson, "pin_material", **decision)
    assert saved["selected"] and saved["review"] != material["review"]
    api(lesson, "pin_material", code=400, **decision)
    api(lesson, "withdraw", id=target["id"])
    api(lesson, "review_material", code=400, **target)
    source, = source_library.available_sources(store, store.policy()[1], tomorrow)
    assert source["id"] == target["source"]
    sibling = dict(target, id=second["id"])
    reviewed = api(lesson, "review_material", **sibling)
    assert reviewed["selected"]
    cleared = api(lesson, "unpin_material", **sibling, review=reviewed["review"])
    assert not cleared["selected"] and not source_library.available_sources(store, store.policy()[1], tomorrow)
    assert len(store.objects("source")) == 1
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
        assert db.execute("SELECT count(*) FROM directory.charges WHERE kind='source'").fetchone()[0] == 1


@pytest.mark.parametrize("change", ["topic", "pin"])
def test_returning_to_original_selection_requires_a_fresh_review(lesson, change):
    store, _, target = matched(lesson)
    material = api(lesson, "review_material", **target)
    if change == "topic":
        _, _, _, client, base, scope = lesson
        other = store.workspace.create("其他主题", business=scope["business_id"])
        for selected in (other, scope):
            assert client.put(base + "/selection", json=selected).status_code == 200
    else:
        for value in (True, False):
            source_library.reuse(store, target["source"], {"version": store.policy()[0], "enabled": value})
    api(lesson, "pin_material", code=400, **target, review=material["review"])
    fresh = api(lesson, "review_material", **target)
    assert not fresh["selected"] and fresh["review"] != material["review"]


@pytest.mark.parametrize("change", ["withdraw", "recycle", "binding"])
def test_a_lost_share_or_recycled_source_invalidates_the_confirmation(lesson, change):
    store, _, target = matched(lesson)
    material = api(lesson, "review_material", **target)
    if change == "withdraw":
        api(lesson, "withdraw", id=target["id"])
    elif change == "recycle":
        phone.remove(store, "source", [target["source"]])
    else:
        from tests.plugins.test_operations_principal_ledger import login
        login(store, "different")
    api(lesson, "pin_material", code=400, **target, review=material["review"])
    assert not source_library.pins(store, store.policy()[1]["topic"])
    api(lesson, "review_material", code=400, **target)


@pytest.mark.parametrize("change", ["rewrite", "revoke", "replaced"])
def test_only_the_intact_approved_edition_can_be_selected(lesson, change):
    store, _, target = matched(lesson)
    material = api(lesson, "review_material", **target)
    key = target["source"]
    if change == "replaced":
        with store.workspace.connection() as db:
            db.execute("UPDATE approved_web_articles SET source_id='newer'")
    else:
        with store.connection() as db:
            if change == "rewrite":
                db.execute("UPDATE objects SET data=json_set(data,'$.text','被修改过的正文，即使仍然足够长也没有经过原先的保存确认。') WHERE id=?", (key,))
            else:
                db.execute("UPDATE objects SET data=json_set(data,'$.revoked',1) WHERE id=?", (key,))
    api(lesson, "pin_material", code=400, **target, review=material["review"])
    assert not source_library.pins(store, store.policy()[1]["topic"])
    api(lesson, "review_material", code=400, **target)


def test_waiting_sighting_cannot_select_an_unrelated_saved_source(lesson):
    _, _, target = matched(lesson)
    api(lesson, "receive", **phone.record(lesson, address=phone.digest(phone.ORIGIN + "/post/another")))
    waiting, _ = api(lesson)["items"]
    api(lesson, "review_material", id=waiting["id"], source=target["source"], code=400)
    api(lesson, "review_material", id=target["id"], source="e" * 64, code=400)
