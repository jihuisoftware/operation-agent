"""A decision on one manuscript is reversible, private and cannot create delivery authority."""
import pytest

from plugins.operations import content_library, content_release, content_versions, login_status, site_manuscript
from plugins.operations.training import book
from tests.plugins import test_operations_creative_release as support
from tests.plugins.test_operations_topic_training import client
from tests.plugins.test_operations_writing import request

manuscript = support.manuscript


def confirm(offer):
    return request(**offer, confirmed=True)


def test_decline_restore_and_lost_response_leave_an_unapproved_original(manuscript):
    store, policy, version, post = manuscript
    key = post["id"]
    path = "/content/" + key
    original = content_release.fingerprint(post)
    training = book.catalog(store, "xiaohongshu")
    with client(store) as call:
        detail = call(path + "/details")
        before = confirm(detail["decision_offer"])
        assert before["action"] == "decline"
        call(path + "/decision", dict(before, confirmed=False), 400)
        call(path + "/decision", dict(before, reason="未经确认的推断"), 400)
        receipt = call(path + "/decision", before)
        assert call(path + "/decision", before) == receipt
        assert receipt["state"] == "declined"
        assert not content_library.listing(store, filter="drafts", compact=True)["content"]
        assert content_library.listing(store, filter="drafts", compact=True)["declined_count"] == 1
        with pytest.raises(ValueError):
            support.review(store, post, version)
        with store.connection() as db, pytest.raises(ValueError):
            site_manuscript.edition(store, db, key, version, policy)
        call(path + "/details", status=404)
        held, = call("/content/declined")["items"]
        assert held["id"] == key and held["title"] == post["title"] and "selected_topic" not in held
        undo = confirm(held["decision_offer"])
        assert undo["action"] == "restore"
        restored = call(path + "/decision", undo)
        assert call(path + "/decision", undo) == restored
        call(path + "/decision", confirm(detail["decision_offer"]), 409)
        assert not call("/content/declined")["items"]
    current = content_release.manuscript(store, key)
    assert current["state"] == "pending_review" and current["require_operator_release"]
    assert not current.get("automatic_review") and current["quality"]["pass"] is None
    assert content_release.fingerprint(current) != original
    for field in ("title", "body", "asset_ids", "source_ids", "selected_topic"):
        assert current[field] == post[field]
    with pytest.raises(ValueError):
        support.review(store, post, version)
    assert not store.objects("content_release") and not store.objects("content_edit_history")
    assert training["rules"] == book.catalog(store, "xiaohongshu")["rules"]
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
    assert support.review(store, current, version)["reviewer"] == "human"


@pytest.mark.parametrize("race", ["edit", "release", "site", "account"])
def test_late_decision_never_changes_a_different_edition_or_confirmed_task(manuscript, race):
    store, _, version, post = manuscript
    path = "/content/" + post["id"]
    with client(store) as call:
        body = confirm(call(path + "/details")["decision_offer"])
        if race == "release":
            support.review(store, post, version)
        elif race == "edit":
            content_versions.create(store, post["id"], request(version=version, title="另一版",
                                    content_revision=content_release.fingerprint(post)))
        elif race == "site":
            store.put("site_release", {"content_id": post["id"], "state": "unknown"})
        else:
            login_status.observe(store, dict(worker="web", platform="xiaohongshu", state="logged_in", account_id="other"))
        before = content_release.manuscript(store, post["id"])
        releases = store.objects("content_release"), store.objects("site_release")
        call(path + "/decision", body, 409)
        assert content_release.manuscript(store, post["id"]) == before
        assert (store.objects("content_release"), store.objects("site_release")) == releases
        assert not store.objects("declined_content")


def test_held_manuscript_is_visible_only_to_its_original_account_and_restore_rechecks_materials(manuscript):
    from plugins.operations import service

    store, _, _, post = manuscript
    path = "/content/" + post["id"]
    with client(store) as call:
        call(path + "/decision", confirm(call(path + "/details")["decision_offer"]))
        item, = call("/content/declined")["items"]
        old = confirm(item["decision_offer"])
        login = dict(worker="web", platform="xiaohongshu", state="logged_in")
        login_status.observe(store, dict(login, account_id="other"))
        assert not call("/content/declined")["items"]
        call(path + "/decision", old, 409)
        login_status.observe(store, dict(login, account_id="me"))
        call(path + "/decision", old, 409)
        service.revoke_asset(store, post["asset_ids"][0])
        item, = call("/content/declined")["items"]
        call(path + "/decision", confirm(item["decision_offer"]))
    current = content_release.manuscript(store, post["id"])
    assert current["state"] == "needs_material" and current["require_operator_release"]
    with pytest.raises(ValueError):
        support.review(store, current, store.policy()[0])
    assert not store.objects("content_release")

def test_backup_is_inert_until_the_original_author_recovers_the_work(manuscript, tmp_path):
    from plugins.operations import creative_decisions, portable
    from plugins.operations.workspaces import Workspaces

    store, _, _, post = manuscript
    key = post["id"]
    offer = content_library.detail(store, key)["decision_offer"]
    creative_decisions.change(store, key, confirm(offer))
    archive = tmp_path / "business.zip"
    business, topic = store.scope["business_id"], store.scope["id"]
    portable.export_business(store.workspace, business, archive)
    target = Workspaces(tmp_path / "clean")
    portable.restore(target, archive)
    imported = target.store(business, topic)
    assert not imported.objects("content") and not imported.objects("content_release")
    assert len(imported.objects("declined_content")) == 1
    with pytest.raises(ValueError):
        creative_decisions.listing(imported)
    target.update_state("businesses", business, "resume")
    current = target.store(business, topic)
    assert not creative_decisions.listing(current)["items"]
    current.claim("web", busy=True)
    login = dict(worker="web", platform="xiaohongshu", state="logged_in")
    login_status.observe(current, dict(login, account_id="other"))
    assert not creative_decisions.listing(current)["items"]
    login_status.observe(current, dict(login, account_id="me"))
    item, = creative_decisions.listing(current)["items"]
    restored = creative_decisions.change(current, key, confirm(item["decision_offer"]))
    assert restored["state"] == "needs_material"
    saved = content_release.manuscript(current, key)
    assert saved["body"] == post["body"] and saved["asset_ids"] == post["asset_ids"]
    assert saved["require_operator_release"] and not saved.get("automatic_review")
    assert not current.objects("asset")[0]["authorized"]
    assert not current.objects("content_release") and not current.policy()[1]["allowed"]["publish"]


def test_old_public_snapshot_cannot_be_reserved_while_the_post_is_held(manuscript):
    from plugins.operations import analysis_publication, creative_decisions

    store, policy, _, post = manuscript
    offer = content_library.detail(store, post["id"])["decision_offer"]
    creative_decisions.change(store, post["id"], confirm(offer))
    with store.connection() as db, pytest.raises(ValueError, match="暂不发"):
        analysis_publication.check(db, dict(kind="publish", content=post), policy)
