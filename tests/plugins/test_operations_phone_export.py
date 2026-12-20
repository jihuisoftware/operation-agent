"""Phone export eligibility is checked against one active workspace and shared image grant."""
import base64
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from plugins.operations import phone_control, service
from plugins.operations.workspace_execution import link_account
from tests.plugins import test_operations_phone_control as controls
from tests.plugins.test_operations_principal_ledger import login

owner = controls.owner
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


@pytest.fixture
def image(owner):
    from hermes_cli import web_server

    directory, store = owner
    ref = store.add_asset("演练.png", PNG, True)
    scope = dict(business_id=store.scope["business_id"], topic_id=store.scope["id"])
    with TestClient(web_server.app) as client:
        client.headers[web_server._SESSION_HEADER_NAME] = web_server._SESSION_TOKEN

        def read(**options):
            return client.get("/api/plugins/operations/library/assets", params={
                **scope, "record": ref, "phone_export": True, **options})

        def stamp():
            response = read()
            assert response.status_code == 200, response.text
            return response.json()["phone_export"]

        yield directory, store, ref, client, scope, read, stamp


def test_phone_export_rechecks_the_selected_topic_and_persistent_hold_revision(image):
    directory, store, ref, client, scope, read, stamp = image
    assert "phone_export" not in read(phone_export=False).json()
    assert read(record="").status_code == 400
    assert read(filter="covers").status_code == 400
    initial = stamp()
    assert initial == stamp() and len(initial) == 64
    row, = read().json()["asset"]
    assert row["id"] == row["sha256"] == ref and row["authorized"]
    assert not {"path", "data", "account", "device"}.intersection(row)
    other = directory.create("另一主题", business=scope["business_id"])
    route = "/api/plugins/operations/workspaces/selection"
    assert client.put(route, json=other).status_code == 200
    assert read().status_code == 400
    assert client.put(route, json=scope).status_code == 200
    returned = stamp()
    assert returned != initial
    pause = controls.request(store)
    assert phone_control.control(directory, pause)["state"] == "held"
    assert read().status_code == 400
    phone_control.control(directory, {"action": "release", "id": pause["id"]})
    assert stamp() != returned
    peer = directory.store(other["business_id"], other["topic_id"])
    service.revoke_asset(peer, ref)
    assert read().status_code == 400


def test_rebinding_or_replacing_a_login_cannot_restore_an_earlier_transfer(image):
    directory, store, _, _, scope, _, stamp = image
    login(store, "first")
    before = stamp()
    login(store, "second")
    login(store, "first")
    after = stamp()
    assert after != before
    alternate = uuid4().hex
    with directory.connection() as db:
        db.execute("INSERT INTO accounts(id) VALUES (?)", (alternate,))
    link_account(directory, scope["business_id"], alternate)
    link_account(directory, scope["business_id"], store.scope["account"])
    assert stamp() != after
