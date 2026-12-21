/** Offline Chrome, temporary business, real registration and an explicit synthetic phone share. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { report } from './android-lab/trial-report.mjs'

const root = fileURLToPath(new URL('../../', import.meta.url))
const fixture = `
import json,sys
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard import workspace_api, operator_api
from plugins.operations.workspaces import Workspaces
from plugins.operations.platform_trials import drafts
from plugins.operations import operator_memory
from evals.operations_platforms import trial_web, upgrade_articles as article

app = FastAPI()
for router in (workspace_api.router, operator_api.router):
    app.include_router(router, dependencies=[Depends(workspace_api.scope_dependency)])
store = Workspaces().store()
scope = store.scope
params = dict(business_id=scope["business_id"], topic_id=scope["id"])
version, policy = store.policy()
policy.update(enabled=True, topic="公开演练", goal="核对交接")
policy["modules"]["content"] = True
store.configure(policy, version)
key, _, ctx, _ = trial_web.handoff(store, article.ORIGIN, article.PATH, manuscript=(article.TITLE, article.TEXT))
article.create(store, "", region=True)
stopped = sys.argv[1] == "stopped"
if stopped:
    with store.workspace.connection() as db:
        candidate, = operator_memory.records(db, scope["business_id"], "candidate")
    operator_memory.decide(store, "candidate", candidate["id"],
                           dict(epoch=ctx["epoch"], revision=candidate["revision"], action="stop"))
plan, = drafts(store)
assert plan["handoff"] and "sightings" not in plan and not store.objects("platform_receipt")
assert bool(plan["handoff"].get("reconcile_only")) == stopped
print(json.dumps([dict(ctx, topic=scope["id"]), plan, article.ORIGIN + article.PATH]))
with TestClient(app) as client:
    for line in sys.stdin:
        route, body = json.loads(line)
        assert route in ("/workspaces/phone-draft", "/operator/trials/" + key)
        if body["action"] == "release":
            assert body["sighting_revision"] and "handoff_version" not in body
        result = client.post(route, params=params, json=body)
        assert result.status_code == 200, result.text
        print(json.dumps(result.json()))
receipt, = store.objects("platform_receipt")
assert receipt["origin"] == "operator" and receipt["after_handoff"] and not receipt.get("web_check")
with store.workspace.connection() as db:
    candidate, = operator_memory.records(db, scope["business_id"], "candidate")
assert candidate["status"] == ("ended" if stopped else "trial")
with store.connection() as db:
    assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
`

for (const [state, lost] of [['active', false], ['active', true], ['stopped', false], ['stopped', true]]) {
  const home = await mkdtemp(path.join(tmpdir(), 'ops-trial-lead-'))
  const child = spawn(process.env.HERMES_PYTHON, ['-B', '-u', '-c', fixture, state], {
    cwd: root, env: { PATH: process.env.PATH, HOME: home, HERMES_HOME: home, HERMES_RUNTIME_DIR: home },
    stdio: ['pipe', 'pipe', 'inherit'], timeout: 60000
  })
  const closed = new Promise(resolve => child.once('close', resolve))
  const lines = createInterface({input: child.stdout})[Symbol.asyncIterator]()
  async function read() {
    const line = await lines.next()
    assert.ok(!line.done, 'local trial fixture stopped')
    return JSON.parse(line.value)
  }
  try {
    const [scope, plan, url] = await read()
    await report(root, scope, plan, url, async (route, body) => {
      child.stdin.write(JSON.stringify([route, body]) + '\n')
      return read()
    }, lost, { sighting: true })
  } finally {
    child.stdin.end()
    await closed
    await rm(home, {recursive: true, force: true})
  }
  assert.equal(await closed, 0)
}
