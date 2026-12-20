"""Only explicitly approved public material may survive a teaching session."""
import base64
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from plugins.operations import article_sources, evidence_storage, portable
from tests.plugins import test_operations_article_lessons as articles
from tests.plugins.test_operations_search_lessons import RULE

lesson = articles.lesson


@pytest.mark.parametrize("marker", [
    "認証コード：４２７８５１", "비밀번호: LessonFixture", "私訊內容", "Direct message: lesson fixture",
    "Security code: 479", "ＯＴＰ ６５４３２１", "passcode: sample", "卡号 ４１１１　１１１１　１１１１",
])
def test_sensitive_preview_cannot_be_approved_by_supplying_its_digest(marker):
    with pytest.raises(ValueError, match="敏感"):
        article_sources.fingerprint({"title": articles.TITLE, "path": articles.PATH, "text": articles.TEXT + marker})


def test_sensitive_probe_and_trial_are_refused_before_a_lease_or_trial_digest(lesson):
    call, directory, *_ = lesson
    entry = {"path": "/search", "parameter": "q"}
    for action in ("probe", "begin"):
        if action == "begin":
            call("save", revision=0, rule=RULE)
        revision = int(action == "begin")
        fields = {"entry": entry} if action == "probe" else {"mode": "trial"}
        for keyword in ("427851", "42 78 51", "验证码 5120", "認証コード 5109", "비밀번호 Test", "PIN 9071",
                        "4111 1111 1111 1111", "Private message sample"):
            call(action, revision=revision, keyword=keyword, code=400, advance=False, **fields)
        status = call("status")
        assert status["revision"] == revision and status["passes"] == 0
        with directory.connection() as db:
            assert not db.execute("SELECT 1 FROM account_leases").fetchone()
            assert "427851" not in "\n".join(db.iterdump())
    for version, keyword in ((1, "2026"), (2, "café 42")):
        check = call("begin", revision=version, keyword=keyword, mode="trial")
        call("finish", revision=version, attempt=check["attempt"], ids=["post_" + str(version)])
    assert call("status")["passes"] == 2


def test_rejected_content_never_reaches_topic_directory_logs_or_backup(lesson, tmp_path, caplog, monkeypatch):
    from plugins.operations import model

    def unexpected(*args, **kwargs):
        pytest.fail("公开正文教学不应调用模型")

    monkeypatch.setattr(model, "generate", unexpected)
    call, store, link = articles.verified(lesson)
    canary = "LessonPrivacyCanary"
    secret = articles.TEXT + " パスワード：" + canary
    preview = articles.inspect_page(call, link, mode="read", checksum=articles.digest(articles.PATH, text=secret))
    refusal = call("article_save", **link, preview=preview["preview"], title=articles.TITLE,
                   text=secret, path=articles.PATH, code=400)
    assert canary not in json.dumps(refusal)
    assert not store.objects("source")
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM directory.charges").fetchone()
        assert not db.execute("SELECT 1 FROM commands").fetchone()
        assert not db.execute("SELECT 1 FROM objects WHERE kind='browser_evidence'").fetchone()
        assert not db.execute("SELECT 1 FROM events WHERE kind='browser_step'").fetchone()
    safe = articles.inspect_page(call, link, mode="read")
    call("article_save", **link, preview=safe["preview"], title=articles.TITLE, text=articles.TEXT, path=articles.PATH)
    version, policy = store.policy()
    policy["modules"]["comments"] = True
    policy["allowed"]["comment"] = True
    version = store.configure(policy, version)
    identity = store.reserve_action({"kind": "comment", "account_id": "fixture", "target": "note:fixture",
                                     "text": "隔离诊断样本"}, version)
    bundle = evidence_storage.diagnostic(store, identity)
    with ZipFile(BytesIO(base64.b64decode(bundle["data"]))) as diagnostics:
        data = diagnostics.read("diagnostic.json").decode()
        assert identity in data and canary not in data
    path = tmp_path / "business.zip"
    portable.export_business(store.workspace, store.scope["business_id"], path)
    with ZipFile(path) as archive:
        data = archive.read("manifest.json").decode()
        assert articles.TITLE in data and canary not in data
    for parent in (store, store.workspace):
        with parent.connection() as db:
            assert canary not in "\n".join(db.iterdump())
    assert canary not in caplog.text
