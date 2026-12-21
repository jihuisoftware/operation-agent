/** Isolated ledger, real app and provider, simulated native confirmation. No platform or model. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'
import { desktopBridge, emulator } from './emulator.mjs'

const [sdk, apk] = process.argv.slice(2)
const root = fileURLToPath(new URL('../../../', import.meta.url))
const temp = await mkdtemp(path.join(tmpdir(), 'operations-preview-'))
const pkg = 'org.operations.inbox'
const { adb, controls, tap, sha, runner, usbRequest } = await emulator(sdk, apk, pkg, temp)
const { createUsbSession, androidBindings, usbAdb } = await desktopBridge()
let writes = 0
const query = () => adb('exec-out', 'content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/draft')
const session = createUsbSession(usbAdb(async (args, signal, max, input) => {
  assert.doesNotMatch(args.join(' '), /书店|见面/)
  if (input) writes++
  const reply = await runner(args, signal, max, input)
  if (input && process.argv.includes('--lose-response')) throw new Error('simulated response loss')
  return reply
}), Date.now, androidBindings(() => path.join(temp, 'phones.json')))

const server = spawn(process.env.HERMES_PYTHON, ['-u', '-c', `
import json, sys
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard.workspace_api import scope_dependency, router
from plugins.operations.dashboard import asset_api, content_api, operator_api, writing_api
from plugins.operations.workspaces import Workspaces
from plugins.operations import content_library, content_release
from io import BytesIO
from PIL import Image
app = FastAPI()
for endpoint in (router, content_api.router, writing_api.router, asset_api.router, operator_api.router):
    app.include_router(endpoint, prefix="/api/plugins/operations", dependencies=[Depends(scope_dependency)])
store = Workspaces().store()
version, policy = store.policy()
policy.update(enabled=True, paused=False, topic="本地预览", goal="手机核对")
policy["modules"]["content"] = True
store.configure(policy, version)
scope = store.scope
cover = BytesIO()
Image.new("RGB", (640, 800), "blue").save(cover, "PNG")
asset = store.add_asset("demo.png", cover.getvalue(), True)
images = [asset] if ${process.argv.includes('--body-mark') ? 'True' : 'False'} else []
key = store.put("content", dict(title="街角书店", body="周日见面。\\n带上一本书。", source_ids=[], asset_ids=images,
    authorship={"kind":"human_original","declared":True}, internal_note="不可发送"))
owner = dict(business_id=scope["business_id"], topic_id=scope["id"])
base = "/api/plugins/operations/content/writing-drafts"
with TestClient(app) as client:
    for line in sys.stdin:
        request = json.loads(line)
        if "select" in request:
            card, = content_library.listing(store, filter="drafts", compact=True)["content"]
            print(json.dumps(dict(scope=dict(business=scope["business_id"],topic=scope["id"],account=scope["account"],
                epoch=scope["run_epoch"]), draft=dict(id=key,revision=card["content_revision"]))))
        elif "trial" in request:
            from plugins.operations import platform_discovery, operator_memory
            from plugins.operations.policy import local_day
            day = local_day(policy)
            if request["trial"] == "seed":
                url = "https://reading.example.org/"
                platform_discovery.discover(store, day, [{"source_id":"book","url":url,"reason":"试运营"}],
                                             [{"id":"book","url":url}])
                with store.workspace.connection() as db:
                    candidate, = operator_memory.records(db,scope["business_id"],"candidate")
                for action in ("enroll","manual"):
                    candidate = operator_memory.decide(store, "candidate", candidate["id"],
                        dict(epoch=scope["run_epoch"],action=action,revision=candidate["revision"]))
                data = dict(platform=candidate["platform"],account=candidate["account"],candidate_id=candidate["id"],
                    trial_started=candidate["started"],title="街角书店",body="周日见面。",day=day,metric="不可发送")
                trial_key = "trial:" + candidate["id"] + ":" + day
                store.put("platform_draft",data,trial_key)
            if request["trial"] == "plan":
                result = client.get("/api/plugins/operations/operator",params=owner)
                assert result.status_code == 200
                draft, = result.json()["drafts"]
                assert draft["id"] == trial_key
                print(json.dumps(draft))
                continue
            response = client.post("/api/plugins/operations/workspaces/phone-draft",params=owner,
                json=dict(action="trial_list",epoch=scope["run_epoch"],account=scope["account"]))
            assert response.status_code == 200, response.text
            if request["trial"] == "reported":
                assert len(store.objects("platform_receipt")) == 1
                assert not store.objects("metric")
                assert not response.json()["items"]
                print(json.dumps(response.json()["reported"]))
            else:
                print(json.dumps(response.json()["items"]))
        elif "editor" in request or "change" in request:
            start = client.get(base + "/from-content/" + key, params=owner)
            assert start.status_code == 200
            draft = start.json()
            choice = dict(owner, from_content=key, from_revision=draft["origin"]["content_revision"])
            saved = client.post(base, params=owner, json=dict(request_id="demo-save", from_content=key,
                from_revision=choice["from_revision"], first_save=dict(draft, title="刚修订的标题", cover_asset_id=asset)))
            assert saved.status_code == 200, saved.status_code
            url = base + "/" + saved.json()["id"]
            detail = client.get(url, params=dict(owner, review_changes=True)).json()
            target = detail["submission_target"]
            if "editor" in request:
                options = client.get("/api/plugins/operations/content/editor-options", params=choice)
                assert options.status_code == 200
                assets = {}
                if images:
                    response = client.get("/api/plugins/operations/assets/" + asset, params=owner)
                    assert response.status_code == 200
                    assets["/assets/" + asset] = response.json()
                print(json.dumps(dict(draft=draft, options=options.json(), id=key, target=target, assets=assets)))
                continue
            update = dict(request_id="demo-update", expected_revision=1, version=detail["policy_version"],
                          mode="update", target_revision=target["revision"])
            if "feedback" in target:
                blocked = client.post(url + "/submit", params=owner, json=update)
                assert blocked.status_code == 409 and "手机" in blocked.json()["detail"]
                assert not store.objects("content_edit_history")
                assert content_release.manuscript(store, key)["title"] == draft["title"]
                update["feedback_version"] = request.get("confirmed", target["feedback"]["version"])
            accepted = client.post(url + "/submit", params=owner, json=update)
            assert accepted.status_code == 200, accepted.text
            assert accepted.json()["content_id"] == key and len(store.objects("content_edit_history")) == 1
            assert content_release.manuscript(store, key)["title"] == "刚修订的标题"
            print("true")
        elif "marks" in request:
            card, = content_library.listing(store, filter="drafts", compact=True)["content"]
            print(json.dumps(card.get("phone_feedback",{}).get("items",[])))
        elif "verify" in request:
            with store.connection() as db:
                assert not db.execute("SELECT 1 FROM actions UNION ALL SELECT 1 FROM commands UNION ALL SELECT 1 FROM write_permits").fetchone()
            assert not store.objects("content_release")
            print("true")
        else:
            response = client.post(request["path"], json=request["body"])
            print(json.dumps([response.status_code,response.json()]))
`], { cwd: root, env: { PATH: process.env.PATH, HOME: temp, HERMES_HOME: temp, HERMES_RUNTIME_DIR: temp,
  PYTHONDONTWRITEBYTECODE: '1' }, stdio: ['pipe', 'pipe', 'inherit'] })
const lines = createInterface({ input: server.stdout })[Symbol.asyncIterator]()
async function request(data) {
  server.stdin.write(JSON.stringify(data) + '\n')
  return JSON.parse((await lines.next()).value)
}

let mode = 'cancel'
let rejectedEdit = false
let confirmed
const feedbackCalls = []
const line = process.argv.includes('--body-mark') ? 2 : 0
const caller = {
  id: 105, current: () => true, confirm: async () => true,
  confirmDraft: async review => {
    assert.equal(review.digest, sha)
    assert.equal(review.title, '街角书店')
    if (mode.startsWith('trial')) assert.equal(review.platform, 'reading.example.org')
    else assert.equal(review.platform, undefined)
    assert.doesNotMatch(JSON.stringify(review), /见面|不可发送/)
    if (mode === 'edit') assert.equal(await request({ change: true, confirmed }), true)
    return mode !== 'cancel' && mode !== 'trial-cancel'
  },
  confirmMark: async review => {
    assert.equal(review.where, line ? '正文第 2 行' : '标题')
    assert.equal(review.reason, '核对事实')
    return mode === 'accept-mark'
  },
  dispatch: async (data, connection) => {
    assert.equal(connection, 'local')
    assert.doesNotMatch(JSON.stringify(data), /街角书店|见面|不可发送/)
    const [code, result] = await request(data)
    if (mode === 'edit' && data.body.action === 'read') {
      assert.equal(code, 400)
      rejectedEdit = true
      throw new Error('stale draft')
    }
    assert.equal(code, 200)
    if (data.body.action.startsWith('feedback')) feedbackCalls.push(data.body.action)
    if (data.body.action === 'feedback' && process.argv.includes('--lose-response')) {
      throw new Error('lost mark acknowledgement')
    }
    assert.doesNotMatch(JSON.stringify(result), /不可发送/)
    return result
  }
}
const invoke = async (action, fields = {}) => {
  const parsed = usbRequest({ action, connectionId: 'local', profile: 'lab', ...fields })
  assert.ok(parsed)
  return session.invoke(caller, parsed)
}

async function arm(trial = false) {
  await adb('shell', 'am', 'start', '-W', '-S', '-n', pkg + '/.ShareActivity')
  await controls()
  await tap('在手机预览电脑稿件')
  await delay(500)
  await controls()
  await tap(trial ? '接收人工试运营样稿 · 90 秒' : '允许接收一次 · 90 秒')
  await delay(300)
}

async function trialHandoff(scope) {
  const fixture = 'org.operations.composer'
  const arg = process.argv.indexOf('--trial') + 1
  assert.equal(path.basename(process.argv[arg]), 'composer.apk')
  const expected = createHash('sha256').update(await readFile(process.argv[arg])).digest('hex')
  const installed = (await adb('exec-out', 'pm', 'path', fixture)).match(/^package:(\/data\/app\/[\w~=./-]+\/base\.apk)$/)
  assert.ok(installed)
  const checkFixture = async () => assert.equal((await adb('exec-out', 'sha256sum', installed[1])).split(/\s+/)[0], expected)
  await checkFixture()
  const [row] = await request({ trial: 'seed' })
  assert.equal(row.held, false)
  assert.doesNotMatch(JSON.stringify(row), /见面|不可发送/)
  await arm(true)
  const slot = await query()
  assert.match(slot, /reference=trial1\..*\.ready$/)
  await rejectInvalid(slot.split('.')[1])
  assert.equal(await query(), slot, 'a preview writer must not consume a share ticket')
  const ticket = await connect()
  const send = () => invoke('draft', { ticket, scope, draft: { id: row.id, revision: row.revision, trial: true } })
  const before = writes
  mode = 'trial-cancel'
  assert.match((await send()).message, /取消/)
  assert.equal(writes, before)
  assert.equal((await request({ trial: 'check' }))[0].held, false)
  mode = 'trial'
  assert.match((await send()).message, /试运营样稿已显示/)
  assert.equal(writes, before + 1)
  assert.equal((await request({ trial: 'check' }))[0].held, true)
  const shown = await controls()
  assert.match(shown, /街角书店/)
  assert.doesNotMatch(shown, /不可发送/)
  assert.equal(await markQuery(), 'Row: 0 reference=closed')
  await tap('已核对全文，选择应用')
  for (const cancel of [true, false]) {
    await controls()
    await tap('离线试稿箱 · ' + fixture)
    assert.match(await controls(), /org\.operations\.composer\/\.Composer/)
    assert.match(await query(), /trial1\..*\.[0-9a-f]{64}$/)
    if (cancel) await tap('重新选择')
  }
  await checkFixture()
  await tap('确认将全文交给该应用')
  await delay(700)
  const windows = await adb('exec-out', 'dumpsys', 'window', 'displays')
  assert.match(windows.split('\n').find(s => s.includes('mCurrentFocus=')) || '',
    /org\.operations\.composer\/(?:org\.operations\.composer)?\.Composer\}/)
  await checkFixture()
  await adb('exec-out', 'uiautomator', 'dump', '/data/local/tmp/lesson.xml')
  const receipt = await adb('exec-out', 'cat', '/data/local/tmp/lesson.xml')
  assert.ok(receipt.includes('package="org.operations.composer"') && receipt.includes('text="离线样稿标题正文完全匹配"'))
  assert.equal(await query(), 'Row: 0 reference=closed')
  await adb('shell', 'input', 'keyevent', 'BACK')
  await delay(500)
  assert.doesNotMatch(await controls(), /街角书店|周日见面|确认将全文交给该应用/)
  const [pending] = await request({ trial: 'check' })
  assert.equal(pending.held, true)
  const plan = await request({ trial: 'plan' })
  assert.deepEqual(plan.handoff, pending.handoff)
  const url = 'https://reading.example.org/book'
  const params = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const post = async (path, body) => {
    const [code, result] = await request({ path: '/api/plugins/operations' + path + '?' + params, body })
    assert.equal(code, 200)
    return result
  }
  if (process.argv.includes('--editor')) {
    const { report } = await import('./trial-report.mjs')
    await report(root, scope, plan, url, post, process.argv.includes('--lose-response'))
  } else {
    await post('/operator/trials/' + row.id, { action: 'release', account_id: 'demo', target_topic: scope.topic,
      revision: 0, epoch: scope.epoch, url, published_day: pending.day, handoff_version: pending.handoff.version })
  }
  const [saved] = await request({ trial: 'reported' })
  assert.equal(saved.url, url)
  assert.equal(saved.account, 'demo')
  const recorded = await request({ trial: 'plan' })
  assert.equal(recorded.after_handoff, true)
  assert.equal(recorded.publication_day, pending.day)
  assert.equal(recorded.revision, 1)
  assert.equal(await request({ verify: true }), true)
  await invoke('close', { ticket })
  console.log('Manual pilot: one transfer, explicit offline recipient, exact text, hold retained until synthetic report')
}

async function rejectInvalid(ticket) {
  const payload = Buffer.from('0'.repeat(64) + '\n无效标题\n错误摘要不得显示')
  const args = ['-t', '7', 'shell', '-T', 'content', 'write', '--user', '0', '--uri',
    'content://org.operations.inbox.reference/draft/' + ticket]
  try {
    await runner(args, new AbortController().signal, 4096, payload)
  } catch (error) {
    // A rejected openFile may close the pipe before ADB has finished writing.
    if (error.killed || error.signal || error.code === 'ENOENT') throw error
  } finally {
    payload.fill(0)
  }
}

async function connect() {
  const list = await invoke('list')
  const ticket = list.devices[0].ticket
  assert.equal((await invoke('open', { ticket })).kind, 'connected')
  return ticket
}

const markQuery = () => adb('exec-out', 'content', 'query', '--user', '0', '--uri',
  'content://org.operations.inbox.reference/draft-feedback')

async function feedback(ticket, scope, shown) {
  assert.equal(await markQuery(), 'Row: 0 reference=closed')
  if (line) {
    const node = shown.match(/<node [^>]*周日见面[^>]*>/)?.[0]
    const [x1, y1, x2, y2] = node.match(/bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/).slice(1).map(Number)
    await adb('shell', 'input', 'tap', String((x1+x2)>>1), String(Math.floor(y1 + 0.67*(y2-y1))))
  } else {
    await tap('街角书店')
  }
  assert.match(await controls(), line ? /正文第 2 行/ : /标题 · 选择/)
  await tap('核对事实')
  assert.equal(await markQuery(), 'Row: 0 reference=closed')
  await controls()
  await tap('允许电脑接收这条建议')
  await delay(300)
  const marker = await markQuery()
  assert.match(marker, /mark1\.[a-f0-9-]{36}\.[a-f0-9]{64}\.[02]\.verify$/)
  assert.doesNotMatch(marker, /街角书店|见面/)
  mode = 'cancel-mark'
  assert.match((await invoke('draftFeedback', { ticket, scope })).message, /取消/)
  assert.deepEqual(await request({ marks: true }), [])
  mode = 'accept-mark'
  assert.equal((await invoke('draftFeedback', { ticket, scope })).feedback, 'saved')
  assert.deepEqual(await request({ marks: true }), [{ line, reason: '核对事实' }])
  assert.deepEqual(feedbackCalls, process.argv.includes('--lose-response') ? ['feedback', 'feedback_receipt'] : ['feedback'])
  console.log('Phone mark: field', line, 'cancelled once, then saved once, host calls', feedbackCalls)
  if (process.argv.includes('--editor')) {
    const { checkEditor } = await import('./marked-editor.mjs')
    const data = await request({ editor: true })
    assert.doesNotMatch(JSON.stringify(data), /不可发送/)
    confirmed = await checkEditor(root, data, line)
    assert.equal(confirmed, data.target.feedback.version)
  }
}

try {
  await adb('shell', 'wm', 'density', '160')
  await arm()
  const oldTicket = (await query()).split('.')[1]
  let ticket = await connect()
  const selected = await request({ select: true })
  const preview = () => invoke('draft', { ticket, ...selected })
  assert.match((await preview()).message, /取消/)
  assert.equal(writes, 0)
  mode = 'preview'
  const answer = await preview()
  assert.match(answer.message, /已在手机显示/)
  assert.doesNotMatch(JSON.stringify(answer), /见面|街角书店/)
  const shown = await controls()
  assert.match(shown, /街角书店/)
  assert.match(shown, /周日见面/)
  assert.doesNotMatch(shown, /已核对全文，选择应用|确认将全文交给该应用/)
  assert.doesNotMatch(shown, /不可发送/)
  if (process.argv.includes('--feedback')) {
    assert.equal(answer.feedback, 'ready')
    await feedback(ticket, selected.scope, shown)
  }
  assert.equal((await preview()).kind, 'error')
  assert.equal(writes, 1)
  if (process.argv.includes('--expire')) {
    await delay(91000)
    assert.equal(await query(), 'Row: 0 reference=closed')
    const cleared = await controls()
    assert.match(cleared, /时间已到/)
    assert.doesNotMatch(cleared, /街角书店|周日见面/)
    console.log('Android timer: 90s display cleared in foreground')
  }
  await adb('shell', 'input', 'keyevent', 'HOME')
  await delay(400)
  assert.equal(await query(), 'Row: 0 reference=closed')
  if (process.argv.includes('--feedback')) assert.equal(await markQuery(), 'Row: 0 reference=closed')
  await arm()
  ticket = await connect()
  const current = await query()
  assert.match(current, /\.ready$/)
  assert.notEqual(current.split('.')[1], oldTicket)
  await rejectInvalid(oldTicket)
  assert.equal(await query(), current)
  mode = 'edit'
  assert.equal((await preview()).kind, 'error')
  assert.equal(rejectedEdit, true)
  if (confirmed) console.log('Writer: unconfirmed update rejected (409), reviewed once, old preview blocked')
  assert.deepEqual(await request({ marks: true }), [])
  assert.equal(writes, 1)
  assert.doesNotMatch(await controls(), /刚修订|街角书店/)
  await rejectInvalid(current.split('.')[1])
  await delay(400)
  const rejected = await controls()
  assert.match(rejected, /未能核对完整稿件/)
  assert.doesNotMatch(rejected, /无效标题|错误摘要不得显示/)
  assert.equal(await query(), 'Row: 0 reference=closed')
  console.log('Android provider: an expired ticket could not use the next slot, corrupt data was discarded')
  await tap('停止并清空')
  assert.equal(await query(), 'Row: 0 reference=closed')
  await invoke('close', { ticket })
  assert.equal(await request({ verify: true }), true)
  console.log('Android preview: one matching display, cancel/replay/stale edit blocked, closed after HOME, zero commands or grants')
  if (process.argv.includes('--trial')) await trialHandoff(selected.scope)
} finally {
  server.stdin.end()
  await adb('shell', 'am', 'force-stop', pkg)
  await adb('shell', 'wm', 'density', 'reset')
  await rm(temp, { recursive: true, force: true })
}
