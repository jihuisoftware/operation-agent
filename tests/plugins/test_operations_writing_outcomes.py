"""Only net, in-scope editorial decisions may inform optional writing advice."""
import pytest

from plugins.operations import content_release, content_versions, creative_decisions, login_status, model
from plugins.operations import topic_feedback, writing_learning, writing_preferences as prefs
from plugins.operations.writing_drafts import DraftConflict
from tests.plugins import test_operations_creative_release as support
from tests.plugins.test_operations_creative_decisions import confirm
from tests.plugins.test_operations_creative_preview import image, patch
from tests.plugins.test_operations_topic_feedback import choice, publish

manuscript = support.manuscript
SITE = "xiaohongshu"


def page(store):
    return prefs.catalog(store, SITE)


def edit(store, key, part, value=None):
    current = content_release.manuscript(store, key)
    version = store.policy()[0]
    with store.connection() as db:
        release = content_release.load(db, key) or {}
    content_versions.create(store, key, patch(current, version, part, value, release=release.get("revision", 0)))
    return content_release.manuscript(store, key)


def recommend(store, catalog):
    return writing_learning.generate(store, dict(platform=SITE, mode="suggest", values=catalog["values"],
                                     stamp=catalog["stamp"], outcome_stamp=catalog["outcomes"]["stamp"]))


def include(store, catalog, item, enabled):
    return prefs.update(store, dict(platform=SITE, action="outcome", stamp=catalog["stamp"],
                        outcome_stamp=catalog["outcomes"]["stamp"], sample=item["key"], included=enabled))


def copies(store, post):
    keys = [post["id"]]
    for i in range(2):
        key = f"creative-{i}"
        store.put("content", dict(post, id=key, title=f"初稿{i}", body=f"第{i+1}张，前爪整齐。"), key)
        keys.append(key)
    return keys


def test_three_distinct_title_edits_create_one_reversible_suggestion(manuscript):
    store, _, _, post = manuscript
    keys = copies(store, post)
    for index, key in enumerate(keys):
        edit(store, key, "title", f"这只小手排第{index + 1}吗？")
    edit(store, keys[0], "title", "你也这样喝水吗？")
    current = page(store)
    assert current["values"]["headline"] != "直接提问"
    idea, = current["suggestions"]
    assert idea["changes"] == {"headline": "直接提问"} and len(idea["sources"]) == 3
    sample, *rest = current["outcomes"]["items"]
    assert len(rest) == 2 and sample["parts"] == ["标题"]
    removed = include(store, current, sample, False)
    assert not removed["suggestions"] and removed["revision"] == current["revision"]
    assert removed["outcomes"]["items"][0]["included"] is False
    with pytest.raises(DraftConflict):
        include(store, current, sample, True)
    restored = include(store, removed, sample, True)
    assert restored["suggestions"] == current["suggestions"]
    accepted = prefs.update(store, dict(platform=SITE, stamp=restored["stamp"], action="accept", suggestion=idea["id"]))
    assert accepted["values"]["headline"] == "直接提问"
    assert len(accepted["history"]) == 1 and not store.objects("content_release")
    assert not prefs.catalog(store, "zhihu").get("outcomes")


def test_undo_and_picture_only_changes_do_not_train_a_writing_habit(manuscript, monkeypatch):
    store, _, _, post = manuscript
    key = post["id"]
    initial = page(store)
    edit(store, key, "body", "前爪并拢。")
    assert page(store)["outcomes"]["items"][0]["parts"] == ["配文"]
    edit(store, key, "undo")
    assert not page(store)["outcomes"]["items"]
    extra = image(store, "blue")
    edit(store, key, "asset_ids", [extra, *post["asset_ids"]])
    current = page(store)
    sample, = current["outcomes"]["items"]
    assert sample["parts"] == ["配图"]
    seen = []
    monkeypatch.setattr(model, "generate", lambda *args, **kw: seen.append(args[4]) or dict(values=initial["values"]))
    recommend(store, current)
    assert not seen[0]["改稿统计"]
    assert "图片" not in str(seen[0].get("创作采用", []))
    assert not current["suggestions"]


def test_verified_direction_and_approval_share_one_edition_but_are_not_a_style_vote(manuscript, monkeypatch):
    store, _, version, post = manuscript
    approved = support.review(store, post, version)
    current = page(store)
    sample, = current["outcomes"]["items"]
    assert sample["adopted"] and not sample["verified"] and sample["parts"] == []
    publish(store, key=post["id"], **{k: v for k, v in post.items() if k != "state"})
    work, = topic_feedback.catalog(store)["items"]
    topic_feedback.change(store, choice(work, "avoid"))
    latest = page(store)
    sample, = latest["outcomes"]["items"]
    assert sample["verified"] and sample["adopted"] and sample["direction"] == "减少同类"
    assert not latest["scores"] and not latest["suggestions"]
    seen = []

    def generate(*args, **kwargs):
        seen.append(args[4])
        return dict(values=current["values"])

    monkeypatch.setattr(model, "generate", generate)
    recommend(store, latest)
    record, = seen[-1]["创作采用"]
    assert record["选题反馈"] == "减少同类" and record["改动"] == []
    assert post["title"] not in str(record) and post["body"] not in str(record)
    assert post["id"] not in str(seen[-1]) and post["asset_ids"][0] not in str(seen[-1])
    muted = include(store, latest, sample, False)
    recommend(store, muted)
    assert not seen[-1]["创作采用"]
    assert topic_feedback.catalog(store)["items"][0]["direction"] == "avoid"
    with store.connection() as db:
        assert content_release.load(db, post["id"])["revision"] == approved["revision"]


def test_decline_removes_active_sample_and_discards_an_inflight_recommendation(manuscript, monkeypatch):
    from plugins.operations import content_library

    store, _, _, post = manuscript
    key = post["id"]
    edit(store, key, "title", "谁教的站姿？")
    current = page(store)
    assert len(current["outcomes"]["items"]) == 1

    def decline(*args, **kwargs):
        offer = content_library.detail(store, key)["decision_offer"]
        creative_decisions.change(store, key, confirm(offer))
        return dict(values=current["values"])

    monkeypatch.setattr(model, "generate", decline)
    with pytest.raises(DraftConflict, match="依据|样本"):
        recommend(store, current)
    declined = page(store)
    assert declined["outcomes"]["declined"] == 1 and not declined["outcomes"]["items"]
    assert declined["values"] == current["values"] and not declined["suggestions"]
    assert declined["revision"] == current["revision"]
    assert not store.objects("content_release")


def test_changed_account_or_approval_does_not_supply_old_evidence(manuscript):
    store, _, version, post = manuscript
    release = support.review(store, post, version)
    original = page(store)
    item, = original["outcomes"]["items"]
    content_release.cancel(store, post["id"], release["revision"])
    assert not page(store)["outcomes"]["items"]
    with pytest.raises(DraftConflict):
        include(store, original, item, False)
    edit(store, post["id"], "title", "喝口水？")
    login_status.observe(store, dict(worker="web", platform=SITE, state="logged_in", account_id="other"))
    assert not (page(store).get("outcomes") or {}).get("items")

def test_same_work_edited_then_approved_supplies_one_structural_record_and_no_source_text(manuscript, monkeypatch):
    store, _, version, post = manuscript
    revised = edit(store, post["id"], "title", "这是在排队吗？")
    support.review(store, revised, version)
    current = page(store)
    calls = []
    monkeypatch.setattr(model, "generate", lambda *args, **opts: calls.append(args[4]) or dict(values=current["values"]))
    recommend(store, current)
    assert not calls[0]["改稿统计"]
    sample, = calls[0]["创作采用"]
    assert sample["本人审核采用"] and sample["改稿统计"]["question_title_added"]
    assert all(text not in str(sample) for text in (post["title"], revised["title"], post["body"], post["id"]))
    assert current["outcomes"]["items"][0]["parts"] == ["标题"]


def test_withdrawn_direction_or_new_edition_cannot_reuse_old_recommendation(manuscript):
    store, _, _, post = manuscript
    publish(store, key=post["id"], **{k: v for k, v in post.items() if k != "state"})
    work, = topic_feedback.catalog(store)["items"]
    saved = topic_feedback.change(store, choice(work))["items"][0]
    original = page(store)
    assert original["outcomes"]["items"][0]["direction"] == "继续深挖"
    topic_feedback.change(store, choice(saved, ""))
    clean = page(store)
    assert clean["outcomes"]["items"][0]["direction"] == ""
    with pytest.raises(DraftConflict, match="依据|样本"):
        prefs.update(store, dict(action="save", platform=SITE, stamp=original["stamp"], recommended=True,
                     values=original["values"], outcome_stamp=original["outcomes"]["stamp"]))
    content_versions.create(store, post["id"], dict(version=store.policy()[0], title="后来改过的标题",
                            request_id="rework", content_revision=content_release.fingerprint(post)))
    changed, = page(store)["outcomes"]["items"]
    assert changed["parts"] == ["标题"] and not changed["verified"] and not changed["direction"]

def test_private_api_cannot_reuse_a_sample_after_photo_or_scope_change(manuscript):
    from fastapi.testclient import TestClient
    from hermes_cli import web_server
    from plugins.operations import service

    store, _, _, post = manuscript
    revised = edit(store, post["id"], "body", "自家小爪子，排排站。")
    url = "/api/plugins/operations/writing-preferences"
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"], platform=SITE)
    with TestClient(web_server.app) as http:
        assert http.get(url, params=scope).status_code in (401, 403)
        http.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        current = http.get(url, params=scope).json()
        row, = current["outcomes"]["items"]
        assert "signal" not in row and revised["body"] not in str(current["outcomes"])
        command = dict(platform=SITE, action="outcome", outcome_stamp=current["outcomes"]["stamp"],
                       stamp=current["stamp"], sample=row["key"], included=False)
        result = http.put(url, params=scope, json=command)
        assert result.status_code == 200 and not result.json()["outcomes"]["items"][0]["included"]
        assert http.put(url, params=scope, json=command).status_code == 409
        service.revoke_asset(store, post["asset_ids"][0])
        clean = http.get(url, params=scope).json()
        assert not clean["outcomes"]["items"]
        assert http.put(url, params=scope, json=dict(command, stamp=clean["stamp"], included=True,
                        outcome_stamp=clean["outcomes"]["stamp"])).status_code == 409
        assert content_release.manuscript(store, post["id"])["body"] == revised["body"]
