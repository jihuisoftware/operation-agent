"""The legacy queue and submission boundary must agree on observable effects."""
from copy import deepcopy
import json
import time

import pytest

from plugins.operations.business_run import permit_submit
from plugins.operations.policy import DEFAULT
from plugins.operations.workspaces import Workspaces


@pytest.fixture
def store(tmp_path):
    topic = Workspaces(tmp_path).store()
    policy = deepcopy(DEFAULT)
    policy.update(enabled=True, topic="验收主题", goal="核对安全边界")
    policy["modules"]["research"] = True
    topic.configure(policy, topic.policy()[0])
    return topic


@pytest.mark.parametrize("kind,payload", [
    ("future_kind", {}),
    ("account", {"readonly_inventory": "unknown_page"}),
    ("inbox", {"kind": "publish"}),
    ("interact", {"kind": "comment"}),
    ("publish", {"kind": "publish"}),
    ("message_review", {"source": "reply", "verify_only": False}),
])
def test_generic_enqueue_cannot_create_unknown_or_unreserved_writes(store, kind, payload):
    with pytest.raises(ValueError):
        store.enqueue(kind, payload)
    cmd = store.enqueue("account", {})
    assert store.claim("web")["id"] == cmd
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1


@pytest.mark.parametrize("verify", [True, "false", 0, None])
def test_public_submit_permit_rejects_readback_and_ambiguous_message_modes(store, verify):
    payload = {"verify_only": verify, "source": "reply", "run_epoch": store.scope["run_epoch"]}
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('check', NULL, 'message_review', ?, 'running', 'web', ?, '{}')",
                   (json.dumps(payload), time.time() + 60))
        with pytest.raises(ValueError):
            permit_submit(store, db, "check", "web", store.scope["run_epoch"])
        assert db.execute("SELECT count(*) FROM operator.submissions").fetchone()[0] == 0


def test_incompatible_queue_head_never_reaches_a_worker_or_starves_supported_reads(store):
    with store.connection() as db:
        db.execute("INSERT INTO commands VALUES ('unsupported', NULL, 'future_kind', '{}', 'queued', NULL, ?, '{}')",
                   (time.time() + 60,))
    good = store.enqueue("account", {})
    for _ in range(2):
        claimed = store.claim("web")
        if claimed:
            break
    assert claimed["id"] == good and claimed["intent"] == "account.check"
    refused = store.command("unsupported")
    assert refused["state"] == "done"
    assert refused["result"]["submitted"] is False
    assert refused["result"]["dispatch_state"] == "not_started"


def test_legacy_wire_intents_and_expiry_agree_with_desktop_samples():
    from pathlib import Path
    from plugins.operations.command_interruptions import dispatch_state
    from plugins.operations.execution.intents import intent_of

    samples = Path(__file__).parents[2] / "apps/desktop/src/plugins/operations/fixtures/command-intents.json"
    for sample in json.loads(samples.read_bytes()):
        kind, data = sample["kind"], sample["payload"]
        intent = intent_of(kind, data)
        row = {"kind": kind, "payload": json.dumps(data), "worker": "web"}
        assert (intent.name if intent else None) == sample["intent"], sample
        if intent:
            assert intent.may_submit is sample["submit"], sample
        expected = "submission_started" if sample.get("submit", True) else "read_only"
        assert dispatch_state(None, row) == expected, sample
        assert dispatch_state(None, {**row, "worker": None}) == "not_started", sample
