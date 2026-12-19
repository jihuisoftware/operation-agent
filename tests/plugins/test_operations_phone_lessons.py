"""Scoped Android demonstration, bounded trial, and read-only recovery via private HTTP."""
import uuid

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
            reply = client.post(base + "/phone-lesson", params=scope,
                                json={**context, "site": page["id"], "action": action, **data})
            assert reply.status_code == code, reply.text
            return reply.json()

        def remove():
            return client.post(base, params=scope, json=dict(action="remove_platform", **platform, id=page["id"]))

        yield call, remove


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
