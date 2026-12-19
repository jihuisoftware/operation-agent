/** Real private routes and journal. Two simulated clients race an offline publisher, not a real account. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const root = fileURLToPath(new URL('../../', import.meta.url))
const desktop = path.join(root, 'apps/desktop')
const bundle = await build({
  stdin: { contents: [
    "export * from './src/plugins/operations/write-session'",
    "export * from './src/plugins/operations/browser-execution'",
    "export * from './src/plugins/operations/browser-document'",
    "export * from './src/plugins/operations/page'",
    "export * from './electron/browser-power-journal'"
  ].join('\n'), resolveDir: desktop },
  alias: { '@hermes/plugin-sdk': path.join(desktop, 'electron/login-diagnostic-data.ts') },
  bundle: true, format: 'esm', platform: 'node', target: 'node22', write: false
})
const { BrowserExecution, pageScript, createBrowserPowerJournal, currentWrite, consumeWrite, xhsPage, withAttempt } =
  await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))

const setup = `
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json,sys
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard import workspace_api, worker_api
from plugins.operations.content_release import fingerprint
from plugins.operations.workspaces import Workspaces
from plugins.operations import login_status
app=FastAPI()
for router in (workspace_api.router,worker_api.router):
    app.include_router(router,dependencies=[Depends(workspace_api.scope_dependency)])
store=Workspaces().store()
scope=store.scope
version,policy=store.policy()
policy.update(enabled=True,paused=False,topic='练习',goal='控制并发',account_id='fixture')
policy['modules']['publish']=True
store.configure(policy,version)
store.claim('web',busy=True)
login_status.observe(store,dict(platform='xiaohongshu',state='logged_in',worker='web',account_id='fixture'))
content=dict(id='post',title='离线数据',body='练习正文',asset_ids=[])
store.put('content',content,'post')
store.put('content_release',dict(content_id='post',content_revision=fingerprint(content),version=1,revision=1,
          state='scheduled',reviewer='human',account_id='fixture',account_scope=scope['account'],
          publish_at='2020-01-01T00:00:00Z'),'content-release:post')
action=store.reserve_action(dict(kind='publish',account_id='fixture',target='post',content=content,release_revision=1),1)
assert action
with TestClient(app) as api:
    gate=Barrier(2)
    def poll(worker):
        gate.wait(timeout=10)
        reply=api.post('/workspaces/worker/poll',json=dict(worker=worker,account_id=scope['account'],read_protocol=2,write_protocol=1))
        assert reply.status_code==200,reply.text
        return worker,reply.json()
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(poll,['web','simulated-terminal']))
    print(json.dumps(dict(results=results,account=scope['account'])))
    for line in sys.stdin:
        request=json.loads(line)
        if 'inspect' in request:
            with store.connection() as db:
                state=db.execute('SELECT state FROM actions WHERE id=?',(action,)).fetchone()[0]
                count=lambda table:db.execute('SELECT count(*) FROM '+table).fetchone()[0]
                print(json.dumps(dict(state=state,permits=count('write_permits'),receipts=count('write_receipts'),
                      charges=count('directory.charges'),active=count('directory.principal_leases'),
                      writes=db.execute("SELECT count(*) FROM commands WHERE kind='publish'").fetchone()[0])))
        else:
            reply=api.post(request['path'],params=dict(business_id=scope['business_id'],topic_id=scope['id']),json=request['body'])
            print(json.dumps([reply.status_code,reply.json()]))
`

function platform(content) {
  const page = new JSDOM('<input placeholder="标题"><textarea placeholder="正文"></textarea>', {
    url: 'https://creator.xiaohongshu.com/publish/publish'
  })
  const { window } = page
  for (const name of ['document', 'location', 'HTMLInputElement', 'HTMLTextAreaElement', 'HTMLElement', 'Event', 'CustomEvent', 'getComputedStyle']) {
    globalThis[name] = window[name]
  }
  Object.defineProperty(window.HTMLElement.prototype, 'offsetWidth', { get: () => 100 })
  Object.defineProperty(window.HTMLElement.prototype, 'innerText', { get() { return this.textContent } })
  xhsPage({ operation: 'fill-post', payload: content })
  const button = document.createElement('xhs-publish-btn')
  button.attachShadow({ mode: 'closed' }).innerHTML = '<button>发布</button>'
  for (const [key, value] of Object.entries({ 'is-publish': 'true', 'submit-text': '发布', 'submit-disabled': 'false', 'submit-loading': 'false' })) {
    button.setAttribute(key, value)
  }
  document.body.append(button)
  document.body.insertAdjacentHTML('beforeend', '<div class="image-preview"><div class="scroll-container"><div class="title">离线数据</div></div></div>')
  const events = []
  button.addEventListener('publish', () => events.push('original'))
  return { events, close: () => window.close() }
}

async function race(loss) {
  const home = await mkdtemp(path.join(tmpdir(), 'operations-permit-'))
  const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', setup], {
    cwd: root, env: { PATH: process.env.PATH, HOME: home, HERMES_HOME: home, HERMES_RUNTIME_DIR: home, PYTHONDONTWRITEBYTECODE: '1' },
    stdio: ['pipe', 'pipe', 'inherit']
  })
  const lines = createInterface({ input: python.stdout })[Symbol.asyncIterator]()
  const receive = async () => JSON.parse((await lines.next()).value)
  const send = async data => {
    python.stdin.write(JSON.stringify(data) + '\n')
    return receive()
  }
  let receiver
  try {
    const { results, account } = await receive()
    assert.equal(results.filter(([, reply]) => reply.command).length, 1)
    const [worker, { command, read_endpoint }] = results.find(([, reply]) => reply.command)
    assert.match(results.find(([, reply]) => !reply.command)[1].write_block, /占用/)
    assert.ok(currentWrite(command, read_endpoint))
    const file = path.join(home, 'power.json')
    const journal = createBrowserPowerJournal(file, () => {}, () => {})
    const owner = { connectionId: 'local', profile: 'test', account_id: account, ...command.scope }
    const entry = journal.begin({ ...owner, command_id: command.id, worker, expires: command.expires, guest_id: 1 }, journal.state().epoch)
    receiver = platform(command.payload.content)
    const guest = { getURL: () => location.href, isLoadingMainFrame: () => false }
    const execution = new BrowserExecution(command, guest)
    execution.beforeSubmission = async () => journal.phase(command.id, entry.epoch, 'submission_started')
    let request
    const api = async (path, body) => {
      request = { path, body }
      const [status, reply] = await send(request)
      assert.equal(status, 200, JSON.stringify(reply))
      if (loss === 'before-click') throw new Error('lost permit response')
      return reply
    }
    const commit = () => pageScript(guest, execution, async () => {
      const result = xhsPage({ operation: 'commit-post', payload: command.payload.content })
      if (loss === 'after-click') throw new Error('lost platform response')
      return result
    }, '离线发布', undefined, async () => {}, () => consumeWrite(execution, api, worker))
    await assert.rejects(commit(), /lost/)
    assert.ok(request)
    assert.equal((await send(request))[0], 400)
    await assert.rejects(commit(), /许可/)
    const replay = createBrowserPowerJournal(file, () => {}, () => {}).state(owner)
    assert.equal(replay.entries[0].phase, 'submission_started')
    assert.equal(replay.entries[0].interrupted, true)
    assert.equal(receiver.events.length, loss === 'before-click' ? 0 : 1)
    const ack = async result => {
      const body = withAttempt(command, '/worker/ack', { id: command.id, worker, result })
      const [status, reply] = await send({ path: '/worker/ack', body })
      assert.equal(status, 200, JSON.stringify(reply))
    }
    const lost = execution.failure(new Error('结果未知'))
    await ack(lost)
    await ack(lost)
    const uncertain = await send({ inspect: true })
    assert.deepEqual(uncertain, { state: 'unknown', permits: 1, receipts: 1, charges: 1, active: 0, writes: 1 })
    if (receiver.events.length) {
      const proof = { state: 'published', evidence: receiver.events[0], note_id: 'a'.repeat(24),
        url: 'https://www.xiaohongshu.com/explore/' + 'a'.repeat(24),
        publication: { execution: 'verified', platform: 'published', content: 'matched' } }
      await ack(proof)
      await ack(proof)
      assert.deepEqual(await send({ inspect: true }), { ...uncertain, state: 'published', receipts: 2 })
    }
    execution.finish()
    console.log(loss + ': 1 claim, 1 permit, 1 charge, ' + receiver.events.length + ' publish event(s), no retries')
  } finally {
    receiver?.close()
    python.stdin.end()
    await new Promise(resolve => python.exitCode === null ? python.once('exit', resolve) : resolve())
    await rm(home, { recursive: true, force: true })
  }
}

for (const loss of ['before-click', 'after-click']) await race(loss)
