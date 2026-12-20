/** Disposable AVD only. Real package metadata, activity, provider and plugin DB. No physical device route. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { dualSession, emulator } from './emulator.mjs'
import { exercisePair } from './dual-board.mjs'

const root = fileURLToPath(new URL('../../../', import.meta.url))
const [sdk, localApk, mode = 'title', board] = process.argv.slice(2)
const interruptions = ['switch', 'trial-stop', 'trial-late', 'claim-stop', 'guard-stop', 'guard-switch', 'guard-late', 'before']
if (board) assert.ok(['phone', 'web', 'duo-web', 'duo-phone', 'cancel', ...interruptions].includes(board) && mode !== 'search')
if (board === 'cancel') assert.equal(mode, 'title')
const dual = board?.startsWith('duo-')
if (dual) assert.equal(mode, 'title')
const plan = {
  title: { fill: ['填标题'], allow: '搜索并填标题', expected: '书店一日' },
  summary: { fill: ['填摘要'], allow: '搜索并填摘要', expected: '在窗边读一本书' },
  search: { fill: [], allow: '只搜索', expected: '空' }
}[mode]
assert.ok(plan)
const active = 'org.operations.lessonlab'
const temp = await mkdtemp(path.join(tmpdir(), 'lesson-lab-'))
const loss = board === 'duo-phone' ? 'saveCard' : mode === 'summary'
const first = await emulator(sdk, localApk, active, temp, loss)
const peer = dual ? await emulator(sdk, localApk, active, temp, loss, true) : null
const session = peer ? await dualSession(first, peer, temp) : first.session
const { usbRequest, sha, adb, controls, tap, serial, trialCount } = first
const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', `
import json, sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard.workspace_api import router, scope_dependency
from plugins.operations.workspaces import Workspaces
from plugins.operations.manual_platforms import change
app = FastAPI()
app.include_router(router, prefix='/api/plugins/operations', dependencies=[Depends(scope_dependency)])
directory = Workspaces()
scope = directory.store().scope
page = change(directory, dict(action="add_platform", business_id=scope["business_id"], account_id=scope["account"],
                              name="教学场",url="https://lesson.example.org/"))["manual_platforms"][0]
print(json.dumps(dict(site=page["id"],scope=dict(business=scope["business_id"],topic=scope["id"],
                                                account=scope["account"],epoch=scope["run_epoch"]))))
with TestClient(app) as client:
    def submit(req):
        response=client.post(req["path"],json=req["body"])
        return [response.status_code,response.json()]
    for line in sys.stdin:
        req=json.loads(line)
        if "race" in req:
            barrier=Barrier(2)
            def contender(request):
                barrier.wait(timeout=10)
                return submit(request)
            web={**req["race"][0],"body":{**req["race"][0]["body"],"action":"boardWeb"}}
            if req["webFirst"]:
                web_response=submit(web)
            with ThreadPoolExecutor(2) as pool:
                phones=list(pool.map(contender,req["race"]))
            if not req["webFirst"]:
                web_response=submit(web)
            print(json.dumps([*phones, web_response]))
        elif "reselect" in req:
            other = directory.create("演练切换", business=scope["business_id"])
            for selected in (other,dict(business_id=scope["business_id"],topic_id=scope["id"])):
                client.put("/api/plugins/operations/workspaces/selection",json=selected).raise_for_status()
            print(json.dumps(True))
        elif "inspect" in req:
            with directory.store(scope["business_id"],scope["id"]).connection() as db:
                def count(table):
                    return db.execute("SELECT count(*) FROM "+table).fetchone()[0]
                print(json.dumps([count(table) for table in ("directory.lesson_board","write_permits",
                                 "write_receipts","commands","actions","directory.principal_leases","operator.submissions")]))
        else:
            print(json.dumps(submit(req)))
`], { cwd: root, env: { PATH: process.env.PATH, HOME: temp, HERMES_HOME: temp, HERMES_RUNTIME_DIR: temp, PYTHONDONTWRITEBYTECODE: '1' },
  stdio: ['pipe', 'pipe', 'inherit'] })
const lines = createInterface({ input: python.stdout })[Symbol.asyncIterator]()
const receive = async () => JSON.parse((await lines.next()).value)
try {
  const { scope, site } = await receive()
  if (peer) {
    await exercisePair({ first, peer, session, scope, site, webFirst: board === 'duo-web', card: process.argv[6],
      send: data => { python.stdin.write(JSON.stringify(data) + '\n'); return receive() } })
  } else {
    await exerciseOne(scope, site)
  }
} finally {
  python.stdin.end()
  const code = await new Promise(resolve => python.exitCode === null ? python.once('exit', resolve) : resolve(python.exitCode))
  await adb('shell', 'wm', 'density', 'reset')
  if (peer) await peer.adb('shell', 'wm', 'density', 'reset')
  await rm(temp, { recursive: true, force: true })
  assert.equal(code, 0)
}

async function exerciseOne(scope, site) {
  let permits = 0
  let lostReservation = false
  let stopped = false
  let switched = false
  const caller = {
    id: 42, current: () => true, confirm: async () => true,
    confirmLesson: async review => review.app.digest === sha && review.origin === 'https://lesson.example.org',
    dispatch: async (req, connection) => {
      assert.equal(connection, 'local')
      assert.ok(!JSON.stringify(req).includes(serial))
      python.stdin.write(JSON.stringify(req) + '\n')
      const [status, data] = await receive()
      assert.equal(status, 200, JSON.stringify(data))
      // Return the in-flight reply unchanged, after another local window has
      // invalidated it. The second check must still use the original review.
      const lateTrial = board === 'trial-late' && data.stage === 'pending'
      const latePermit = board === 'guard-late' && permits === 1
      if (!switched && ((req.body.action === 'begin' && board === 'switch') ||
          (req.body.action === 'boardGuard' && board === 'guard-switch') ||
          (req.body.action === 'status' && (lateTrial || latePermit)))) {
        python.stdin.write(JSON.stringify({ reselect: true }) + '\n')
        assert.equal(await receive(), true)
        switched = true
      }
      if (!stopped && ((board === 'trial-stop' && req.body.action === 'status' && data.stage === 'pending') ||
          (board === 'claim-stop' && req.body.action === 'boardPhone') ||
          (board === 'guard-stop' && req.body.action === 'boardGuard'))) {
        await tap('停止并清空')
        stopped = true
      }
      if (req.body.action === 'boardGuard') {
        assert.equal(data.permit.attempt_id, req.body.sample.claim)
        permits++
        if (board === 'before') throw new Error('Injected disconnect before the Android call')
      }
      if (req.body.action === 'boardPhone') {
        if (board === 'cancel' && !lostReservation) {
          lostReservation = true
          throw new Error('Injected loss of the unissued reservation')
        }
        // Another local board client acts on its stale preview after the phone claim, before the device write.
        python.stdin.write(JSON.stringify({ ...req, body: { ...req.body, action: 'boardWeb' } }) + '\n')
        const [conflict, reason] = await receive()
        assert.equal(conflict, 400)
        assert.match(reason.detail, /已领取/)
      }
      return data
    }
  }
  const invoke = async (action, fields = {}) => {
    const request = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
    assert.ok(request)
    let result = await session.invoke(caller, request)
    if (board === 'cancel' && result.kind === 'error' && result.retryAfterMs) {
      assert.match(result.message, /本次未执行/)
      await new Promise(resolve => setTimeout(resolve, result.retryAfterMs + 100))
      result = await session.invoke(caller, request)
    }
    assert.notEqual(result.kind, 'error', JSON.stringify(result))
    return result
  }
  await adb('shell', 'wm', 'density', '160')
  await adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.LessonActivity')
  await controls()
  let ticket = (await invoke('list')).devices[0].ticket
  assert.equal((await invoke('open', { ticket })).kind, 'connected')
  const lesson = async (operation, revision, stage) => {
    const result = await invoke('lesson', { ticket, scope, lesson: { site, revision, operation } })
    assert.equal(result.state?.stage, stage, JSON.stringify(result))
    console.log(operation, stage, result.state.mode || '')
    assert.doesNotMatch(JSON.stringify(result), /"permit"|"nonce"|"digest"|"attempt_id"|"claim"|"review"/)
    return result.state.board
  }
  const pending = async kind => {
    const result = await invoke('recoveries', { ticket, scope, sites: [site] })
    assert.deepEqual(result.pending, kind ? [{ site, kind, card: 'q2', login: 'alpha' }] : [])
  }
  await lesson('status', 0, 'none')
  await tap('山野', '搜索', ...plan.fill, '向电脑展示这次示范')
  await lesson('bind', 0, 'one')
  await tap('海岸', '搜索', ...plan.fill, '向电脑展示这次示范')
  await lesson('sample', 1, 'candidate')
  await tap('书店', plan.allow)
  if (board === 'switch' || board === 'trial-stop' || board === 'trial-late') {
    await lesson('begin', 2, 'pending')
    await pending('trial')
    assert.equal(trialCount(), 0)
    python.stdin.write(JSON.stringify({ inspect: true }) + '\n')
    assert.deepEqual(await receive(), [0, 0, 0, 0, 0, 0, 0])
    assert.equal((await invoke('close', { ticket })).kind, 'closed')
    assert.equal(stopped, board === 'trial-stop')
    assert.equal(switched, board !== 'trial-stop')
    console.log(board, 'after reservation: no Android trial, permit or delivery')
    return
  }
  if (mode === 'summary') {
    await lesson('begin', 2, 'pending')
    await pending('trial')
    await lesson('finish', 3, 'verified')
  } else {
    await lesson('begin', 2, 'verified')
  }
  assert.equal(trialCount(), 1)
  const visible = await controls()
  assert.match(visible, /搜索结果\s+书店一日/)
  assert.match(visible, new RegExp('本地草稿\\s+' + plan.expected))
  if (board === 'cancel') {
    await tap('允许存卡一次或展示原回执')
    const claim = await lesson('boardPhone', 4, 'verified')
    assert.ok(lostReservation && claim.can_cancel && claim.owner)
    assert.equal(trialCount(), 1)
    assert.equal(permits, 0)
    await invoke('close', { ticket })
    ticket = (await invoke('list')).devices[0].ticket
    assert.equal((await invoke('open', { ticket })).kind, 'connected')
    await pending('reservation')
    assert.equal((await lesson('status', 4, 'verified')).can_cancel, true)
    assert.equal((await lesson('boardCancel', 4, 'verified')).state, 'ready')
    python.stdin.write(JSON.stringify({ inspect: true }) + '\n')
    assert.deepEqual(await receive(), [0, 0, 0, 0, 0, 0, 0])
    assert.match(await controls(), /手机已存 0 张/)
    assert.equal(trialCount(), 1)
    await tap('书店', '搜索', '填标题', '允许存卡一次或展示原回执')
    assert.equal((await lesson('boardPhone', 5, 'verified')).state, 'saved')
    assert.equal(permits, 1)
    assert.equal(trialCount(), 2)
    assert.match(await controls(), /手机已存 1 张/)
    python.stdin.write(JSON.stringify({ inspect: true }) + '\n')
    assert.deepEqual(await receive(), [1, 1, 1, 0, 0, 0, 0])
    await invoke('close', { ticket })
    console.log('Lost reservation cancelled after reconnect with no permit. Fresh review: one permit, one save and one receipt')
    return
  }
  if (board) {
    await tap('允许存卡一次或展示原回执')
    const claimed = await lesson(board === 'web' ? 'boardWeb' : 'boardPhone', 4, 'verified')
    assert.equal(claimed.surface, board === 'web' ? 'web' : 'phone')
    if (interruptions.includes(board)) {
      const granted = board !== 'claim-stop'
      assert.equal(stopped, board.endsWith('-stop'))
      assert.equal(switched, board === 'guard-switch' || board === 'guard-late')
      assert.equal(claimed.state, 'pending')
      const current = await lesson('status', 4, 'verified')
      assert.equal(current.state, 'pending')
      assert.equal(Boolean(current.can_cancel), !granted)
      await pending(granted ? 'card' : 'reservation')
      assert.equal(permits, Number(granted))
      const saved = (await controls()).match(/手机已存 (\d+) 张/)
      assert.ok(saved)
      console.log(board, 'Android save calls:', trialCount() - 1, 'saved:', saved[1])
      assert.equal(trialCount(), 1)
      assert.equal(saved[1], '0')
      python.stdin.write(JSON.stringify({ inspect: true }) + '\n')
      assert.deepEqual((await receive()).slice(0, 5), [1, Number(granted), 0, 0, 0])
      console.log('Permits:', permits, 'no save or receipt, cancellation available:', !granted)
    } else {
      if (board === 'phone' && mode === 'summary') {
        assert.equal(claimed.state, 'pending')
        assert.match(await controls(), /已存入手机练习板/)
        assert.equal((await invoke('close', { ticket })).kind, 'closed')
        await adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.LessonActivity')
        assert.match(await controls(), /手机已存 1 张/)
        ticket = (await invoke('list')).devices[0].ticket
        assert.equal((await invoke('open', { ticket })).kind, 'connected')
        await pending('card')
        assert.equal((await lesson('status', 4, 'verified')).state, 'pending')
        await tap('书店', '允许存卡一次或展示原回执')
        assert.equal((await lesson('boardReceipt', 4, 'verified')).state, 'saved')
      } else {
        assert.equal(claimed.state, 'saved')
      }
      assert.equal((await lesson('status', 4, 'verified')).state, 'saved')
      await pending()
      assert.equal(trialCount(), board === 'web' ? 1 : 2)
      assert.equal(permits, board === 'web' ? 0 : 1)
      assert.match(await controls(), board === 'web' ? /手机已存 0 张/ : /手机已存 1 张/)
      console.log('One offline card saved on', board, 'with', trialCount() - 1, 'Android save calls')
    }
  }
  assert.equal((await invoke('close', { ticket })).kind, 'closed')
  console.log('Offline Android exercise passed with one trial and no publish action:', mode)
}
