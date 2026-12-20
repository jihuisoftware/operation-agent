"""Scoped Android demonstration, bounded trial, and read-only recovery via private HTTP."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.testclient import TestClient

LAB = "org.operations.lessonlab"
DEVICE = "a" * 64
APP = dict(package=LAB, version="1", installer="null", digest="f" * 64)


def sample(i=0, mode="title", *, phase="sample", nonce=None, account="alpha"):
    return dict(phase=phase, nonce=nonce or str(uuid.uuid4()), account=account, query=f"q{i}",
                result="none" if phase == "armed" else f"item{i}",
                draft="none" if mode == "search" or phase == "armed" else f"{mode}{i}")


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text("{}")
    from hermes_cli import web_server

    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN
        base = "/api/plugins/operations/workspaces"
        catalog = client.get(base).json()
        business = catalog["businesses"][0]
        scope = dict(business_id=business["id"], topic_id=catalog["topics"][0]["id"])
        context = {"account": business["account"], "epoch": catalog["run_epoch"], "device": DEVICE}
        platform = dict(business_id=scope["business_id"], account_id=context["account"])
        page = client.post(base, params=scope, json=dict(action="add_platform", **platform, name="海边",
                           url="https://coast.example.org/home?untrusted=secret")).json()["manual_platforms"][0]

        def call(action, code=200, **data):
            fields = {**context, "site": page["id"], "action": action}
            if action == "recoveries":
                fields["devices"] = {fields.pop("site"): fields.pop("device")}
            elif action != "status" and "review" not in data:
                fields["review"] = call("status", device=data.get("device", DEVICE), site=data.get("site", page["id"]))["review"]
            reply = client.post(base + "/phone-lesson", params=scope, json={**fields, **data})
            if code is None:
                return reply.status_code, reply.json()
            assert reply.status_code == code, reply.text
            return reply.json()

        def remove():
            return client.post(base, params=scope, json=dict(action="remove_platform", **platform, id=page["id"]))

        yield call, remove


def _practice(call, device=DEVICE, card=2, login="alpha"):
    app = {**APP, "version": "2"}
    args = dict(app=app, device=device)
    a, b = sorted({0, 1, 2} - {card})
    call("bind", revision=0, sample=sample(a, account=login), **args)
    call("sample", revision=1, sample=sample(b, account=login), **args)
    trial = sample(card, phase="armed", account=login)
    call("begin", revision=2, sample=trial, **args)
    verified = call("finish", revision=3, sample=sample(card, phase="receipt", nonce=trial["nonce"], account=login), **args)
    assert verified["permission"] == "none"
    return dict(**args, revision=4, sample=sample(card, phase="ready", account=login))


def test_board_one_local_delivery_three_contenders(lesson):
    call, _ = lesson
    requests = [_practice(call, char * 64) for char in "abc"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(call, surface, None, **params)
                   for surface, params in zip(("boardWeb", "boardPhone", "boardPhone"), requests)]
        results = [job.result() for job in futures]
    assert sorted(code for code, _ in results) == [200, 400, 400]
    winner = next(data for code, data in results if code == 200)
    assert winner["board"]["state"] == ("pending" if "claim" in winner else "saved")
    for params in requests:
        state = call("status", device=params["device"])
        assert state["board"]["surface"] == winner["board"]["surface"] and "permit" not in state and "claim" not in state
        call("boardPhone", 400, **params)


def test_unissued_claim_can_only_be_cancelled_by_its_owner_and_cannot_be_replayed(lesson):
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    own = _practice(call)
    peer = _practice(call, "b" * 64)
    peer_review = call("status", device=peer["device"])["review"]
    claim = call("boardPhone", **own)["claim"]
    status = call("status")
    assert status["board"]["can_cancel"] is True
    assert claim not in str(status) and own["sample"]["nonce"] not in str(status)
    assert not call("status", device=peer["device"])["board"].get("can_cancel")
    cancel = dict(revision=4, app=own["app"])
    call("boardCancel", 400, device=peer["device"], **cancel)
    call("boardCancel", 400, **dict(cancel, app=APP))
    result = call("boardCancel", **cancel)
    assert result["board"] == {"state": "ready", "card": "q2"}
    assert result["revision"] == 5 and result["permission"] == "none"
    assert call("recoveries")["pending"] == []
    with Workspaces().store().connection() as db:
        for table in ("directory.principal_leases", "directory.account_leases", "operator.submissions",
                      "write_permits", "write_receipts", "commands", "actions"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
    call("boardWeb", 400, review=peer_review, **peer)
    call("boardPhone", 400, **dict(own, revision=5))
    renewed = dict(own, revision=5, sample=sample(2, phase="ready"))
    next_claim = call("boardPhone", **renewed)["claim"]
    call("boardCancel", 400, **cancel)
    guard = dict(renewed, sample={**renewed["sample"], "claim": claim})
    call("boardGuard", 400, **guard)
    guard["sample"]["claim"] = next_claim
    assert call("boardGuard", **guard)["permit"]["attempt_id"] == next_claim


@pytest.mark.parametrize("lost", ["marker", "attempt"])
def test_incomplete_claim_evidence_is_never_a_cancellation_permission(lesson, lost):
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    params = _practice(call)
    claimed = call("boardPhone", **params)
    with Workspaces().store().connection() as db:
        if lost == "marker":
            # Old reservations did not persist affirmative evidence of non-issuance.
            db.execute("UPDATE directory.phone_lessons SET data=json_remove(data,'$.unissued')")
        else:
            db.execute("DELETE FROM write_attempts WHERE id=?", (claimed["claim"],))
    assert not call("status")["board"].get("can_cancel")
    assert call("recoveries")["pending"][0]["kind"] == "card"
    call("boardCancel", 400, app=params["app"], revision=4)
    assert call("status")["board"]["state"] == "pending"


def test_grant_and_cancel_are_exclusive_and_expiry_never_reopens_a_permitted_card(lesson):
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    params = _practice(call)
    claim = call("boardPhone", **params)["claim"]
    cancel = dict(revision=4, app=params["app"])
    guard = dict(params, sample={**params["sample"], "claim": claim})
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(call, action, None, **body) for action, body in
                [("boardGuard", guard), ("boardCancel", cancel)]]
        granted, cancelled = [job.result()[0] for job in jobs]
    assert sorted([granted, cancelled]) == [200, 400]
    with Workspaces().store().connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == int(granted == 200)
        db.execute("UPDATE write_permits SET expires=0")
        db.execute("DELETE FROM operator.submissions")
    call("boardCancel", 400, **cancel)
    board = call("status")["board"]
    assert board["state"] == ("pending" if granted == 200 else "ready")
    assert not board.get("can_cancel")


def test_board_lost_reply_reconciles_only_with_original_device_and_grant(lesson):
    call, _ = lesson
    params = _practice(call)
    other = _practice(call, "b" * 64)
    for mismatch in ({"sample": sample(1, phase="ready")}, {"sample": sample(2, phase="receipt")},
                     {"app": APP}, {"revision": 3}, {"epoch": -1}, {"sample": sample(2, phase="ready", account="beta")}):
        call("boardPhone", 400, **{**params, **mismatch})
    claim = call("boardPhone", **params)
    recovery = call("recoveries")["pending"]
    assert len(recovery) == 1 and recovery[0] == dict(site=recovery[0]["site"], kind="reservation", card="q2", login="alpha")
    assert call("recoveries", devices={recovery[0]["site"]: other["device"]})["pending"] == []
    guard = {**params, "sample": {**params["sample"], "claim": claim["claim"]}}
    pending = call("boardGuard", **guard)
    assert call("recoveries")["pending"][0]["kind"] == "card"
    assert not call("status")["board"].get("can_cancel")
    call("boardCancel", 400, app=params["app"], revision=4)
    call("boardGuard", 400, **guard)
    assert pending["board"]["state"] == "pending" and pending["permit"]["operation"] == "lesson_card"
    call("boardWeb", 400, **other)
    receipt = {**params["sample"], "phase": "saved", "permit": pending["permit"]["id"]}
    args = {**params, "sample": receipt}
    for change in ({"permit": "f" * 32}, {"nonce": str(uuid.uuid4())}):
        call("boardReceipt", 400, **{**args, "sample": {**receipt, **change}})
    call("boardReceipt", 400, **{**args, "device": other["device"]})
    for _ in range(2):
        assert call("boardReceipt", **args)["board"]["state"] == "saved"
    assert call("recoveries")["pending"] == []
    call("discard", revision=4)
    call("boardWeb", 400, **other)
    assert call("status", device=other["device"])["board"]["state"] == "saved"


def test_reconnected_phone_can_find_only_its_own_unfinished_trials(lesson):
    call, remove = lesson
    assert call("recoveries") == {"pending": []}
    call("bind", revision=0, app=APP, sample=sample())
    call("sample", revision=1, app=APP, sample=sample(1))
    assert call("recoveries") == {"pending": []}
    trial = sample(2, phase="armed")
    call("begin", revision=2, app=APP, sample=trial)
    pending = call("recoveries")["pending"]
    site = pending[0]["site"]
    assert pending == [dict(site=site, card="q2", login="alpha", kind="trial")]
    assert call("recoveries", devices={site: "b" * 64}) == {"pending": []}
    assert call("recoveries", devices={}) == {"pending": []}
    for change in ({"epoch": False}, {"account": "other"}, {"devices": {site: "serial"}}, {"devices": []},
                   {"devices": {"other": DEVICE}}, {"permit": "x"}):
        call("recoveries", 400, **change)
    assert call("status")["revision"] == 3
    assert remove().status_code == 200
    assert call("recoveries") == {"pending": []}


def test_recoveries_match_each_site_with_its_own_device_alias(lesson):
    from plugins.operations.manual_platforms import change
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    directory = Workspaces()
    scope = directory.store().scope
    pages = change(directory, dict(action="add_platform", business_id=scope["business_id"], account_id=scope["account"],
                                   name="第二个教学网站", url="https://garden.example.org/"))["manual_platforms"]
    first, second = [page["id"] for page in pages]
    aliases = {first: DEVICE, second: "b" * 64}
    for site, device in aliases.items():
        args = dict(site=site, device=device, app=APP)
        call("bind", revision=0, sample=sample(), **args)
        call("sample", revision=1, sample=sample(1), **args)
        call("begin", revision=2, sample=sample(2, phase="armed"), **args)
    assert {item["site"] for item in call("recoveries", devices=aliases)["pending"]} == set(aliases)
    assert not call("recoveries", devices={first: aliases[second], second: aliases[first]})["pending"]
    call("discard", revision=3)
    assert [item["site"] for item in call("recoveries", devices=aliases)["pending"]] == [second]


def test_web_board_card_is_atomic_and_independent_of_other_login(lesson):
    call, _ = lesson
    params = _practice(call)
    saved = call("boardWeb", **params)
    assert saved["board"]["surface"] == "web" and "permit" not in saved
    call("boardPhone", 400, **params)
    beta = _practice(call, "d" * 64, login="beta")
    assert call("boardWeb", **beta)["board"]["state"] == "saved"


def test_old_practice_confirmation_and_claim_fail_after_another_window_changes_topic(lesson):
    from plugins.operations.dashboard.workspace_api import selection
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    params = _practice(call)
    directory = Workspaces()
    store = directory.store()
    business = store.scope["business_id"]
    peer = directory.create("另一主题", business=business)

    def switch_back():
        selection(peer)
        selection({"business_id": business, "topic_id": store.scope["id"]})

    initial = call("status")
    switch_back()
    call("boardWeb", 400, **params, review=initial["review"])
    claim = call("boardPhone", **params)
    switch_back()
    guard = {**params, "sample": {**params["sample"], "claim": claim["claim"]}}
    call("boardGuard", 400, **guard)
    with store.connection() as db:
        assert not db.execute("SELECT 1 FROM write_permits").fetchone()


def test_after_grant_switching_requires_fresh_review_of_the_original_receipt(lesson):
    from plugins.operations.dashboard.workspace_api import selection
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    params = _practice(call)
    review = call("status")["review"]
    claim = call("boardPhone", **params)["claim"]
    guard = {**params, "sample": {**params["sample"], "claim": claim}}
    permit = call("boardGuard", **guard)["permit"]["id"]
    receipt = {**params, "sample": {**params["sample"], "phase": "saved", "permit": permit}}
    directory = Workspaces()
    store = directory.store()
    business = store.scope["business_id"]
    selection(directory.create("另一主题", business=business))
    selection({"business_id": business, "topic_id": store.scope["id"]})
    call("boardReceipt", 400, review=review, **receipt)
    assert call("status")["board"]["state"] == "pending"
    call("boardGuard", 400, **guard)
    assert call("boardReceipt", **receipt)["board"]["state"] == "saved"
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_receipts").fetchone()[0] == 1


def test_phone_takeover_between_board_claim_and_guard_stops_delivery(lesson):
    from plugins.operations.phone_control import control
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    params = _practice(call)
    claim = call("boardPhone", **params)
    directory = Workspaces()
    scope = directory.store().scope
    body = dict(action="pause", id=str(uuid.uuid4()), business=scope["business_id"],
                topic=scope["id"], account=scope["account"], epoch=scope["run_epoch"])
    assert control(directory, body)["state"] == "waiting"
    call("boardGuard", 400, **{**params, "sample": {**params["sample"], "claim": claim["claim"]}})
    with directory.store().connection() as db:
        assert db.execute("SELECT count(*) FROM write_permits").fetchone()[0] == 0


def test_late_board_receipt_cannot_release_a_newer_fence(lesson):
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    first = _practice(call)
    second = _practice(call, "b" * 64, card=1)

    def grant(params):
        claim = call("boardPhone", **params)
        body = {**params, "sample": {**params["sample"], "claim": claim["claim"]}}
        return call("boardGuard", **body)["permit"]

    old = grant(first)
    store = Workspaces().store()
    with store.connection() as db:
        db.execute("UPDATE directory.principal_leases SET expires=0")
        db.execute("UPDATE directory.account_leases SET expires=0")
        db.execute("UPDATE operator.submissions SET expires=0")
        db.execute("UPDATE write_permits SET expires=0")
    new = grant(second)
    assert new["fence"] > old["fence"]
    receipt = {**first, "sample": {**first["sample"], "phase": "saved", "permit": old["id"]}}
    for _ in range(2):
        call("boardReceipt", **receipt)
    with store.connection() as db:
        assert db.execute("SELECT fence FROM directory.principal_leases").fetchone()[0] == new["fence"]
        assert db.execute("SELECT count(*) FROM directory.account_leases").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM write_receipts").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM commands WHERE kind='lesson_card'").fetchone()[0] == 0
    assert call("status", device="b" * 64)["board"]["state"] == "pending"


@pytest.mark.parametrize("mode", ["search", "title", "summary"])
def test_derive_on_two_samples_and_verify_held_out_trial_once(lesson, mode):
    call, _ = lesson
    entry = call("status")
    assert entry["origin"] == "https://coast.example.org" and "secret" not in str(entry)
    first = sample(0, mode)
    one = call("bind", revision=0, app=APP, sample=first)
    assert one["stage"] == "one" and first["nonce"] not in str(one)
    call("sample", code=400, revision=1, app=APP, sample=first)
    call("sample", code=400, revision=1, app=APP, sample=sample(1, mode, account="beta"))
    two = call("sample", revision=1, app=APP, sample=sample(1, mode))
    assert two["stage"] == "candidate" and two["mode"] == mode
    call("begin", code=400, revision=2, app=APP, sample=sample(0, phase="armed"))
    attempt = sample(2, phase="armed")
    pending = call("begin", revision=2, app=APP, sample=attempt)
    assert pending["stage"] == "pending" and pending["mode"] == mode
    call("begin", code=400, revision=2, app=APP, sample=attempt)
    call("begin", code=400, revision=3, app=APP, sample=sample(2, phase="armed"))
    call("finish", code=400, revision=3, app=APP, sample=sample(2, mode, phase="receipt"))
    assert call("status")["stage"] == "pending"
    receipt = sample(2, mode, phase="receipt", nonce=attempt["nonce"])
    final = call("finish", revision=3, app=APP, sample=receipt)
    assert final["stage"] == "verified"
    assert final["permission"] == "none"
    assert call("status", device="b" * 64)["stage"] == "none"
    assert call("discard", revision=4)["stage"] == "none"
    call("bind", code=400, revision=0, app=APP, sample=first)


def test_manual_association_does_not_enable_sampling_or_accept_raw_fields(lesson):
    call, remove = lesson
    app = {**APP, "package": "org.community.latest", "installer": "org.store.install"}
    call("bind", code=400, revision=0, app=app, sample=sample())
    call("bind", code=400, revision=0, app={**app, "cookie": "secret"})
    result = call("bind", revision=0, app=app)
    assert result["permission"] == "none" and result["stage"] == "linked"
    call("sample", code=400, revision=1, app=app, sample=sample())
    call("begin", code=400, revision=1, app=app, sample=sample(phase="armed"))
    assert remove().status_code == 200
    call("status", code=400)


def test_drift_scope_and_ambiguous_output_never_replace_a_lesson(lesson):
    call, _ = lesson
    call("bind", revision=0, app=APP, sample=sample())
    for override in ({"app": {**APP, "version": "2"}}, {"app": {**APP, "digest": "b" * 64}},
                     {"sample": sample(1, "summary")}, {"sample": {**sample(1), "draft": "title2"}},
                     {"sample": {**sample(1), "text": "secret"}}, {"epoch": -1}, {"account": "other"}):
        call("sample", code=400, **{"revision": 1, "app": APP, "sample": sample(1), **override})
    assert call("status")["revision"] == 1
    call("sample", revision=1, app=APP, sample=sample(1))
    attempt = sample(2, phase="armed")
    call("begin", revision=2, app=APP, sample=attempt)
    bad = sample(2, "summary", phase="receipt", nonce=attempt["nonce"])
    assert call("finish", revision=3, app=APP, sample=bad)["stage"] == "drift"
    call("begin", code=400, revision=4, app=APP, sample=attempt)


def test_web_hold_blocks_sampling_but_not_removing_a_binding(lesson):
    from plugins.operations import readiness
    from plugins.operations.workspaces import Workspaces

    call, _ = lesson
    call("bind", revision=0, app=APP, sample=sample())
    readiness.takeover(Workspaces().store(), "web", True)
    assert call("status")["blocked"] is True
    call("sample", code=400, revision=1, app=APP, sample=sample(1))
    assert call("discard", revision=1)["stage"] == "none"
