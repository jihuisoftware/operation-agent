/** Real private routes and journal, synthetic clients, offline DOM only. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const root = fileURLToPath(new URL('../../', import.meta.url))
const HostEvent = globalThis.Event
const desktop = path.join(root, 'apps/desktop')
const bundle = await build({
  stdin: { contents: [
    "export * from './src/plugins/operations/write-session'",
    "export * from './src/plugins/operations/browser-execution'",
    "export * from './src/plugins/operations/browser-document'",
    "export * from './src/plugins/operations/browser-trace'",
    "export * from './src/plugins/operations/browser-inventory'",
    "export * from './src/plugins/operations/publication-metrics'",
    "export * from './src/plugins/operations/collection-page'",
    "export * from './src/plugins/operations/read-session'",
    "export * from './src/plugins/operations/browser'",
    "export * from './src/plugins/operations/page'",
    "export * from './electron/browser-power-journal'"
  ].join('\n'), resolveDir: desktop },
  alias: { '@hermes/plugin-sdk': path.join(desktop, 'electron/login-diagnostic-data.ts') },
  bundle: true, format: 'esm', platform: 'node', target: 'node22', write: false
})
const { BrowserExecution, pageScript, createBrowserPowerJournal, currentWrite, consumeWrite, xhsPage, withAttempt,
  createBrowserTrace, verifyInteraction, collectionScript, currentRead, readMetrics, executeBrowser } =
  await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))

const setup = `
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import json,sys
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard import workspace_api, worker_api, browser_api, records_api, library_api
from plugins.operations.content_release import fingerprint
from plugins.operations.workspaces import Workspaces
from plugins.operations import login_status
app=FastAPI()
for router in (workspace_api.router,worker_api.router,browser_api.router,records_api.router,library_api.router):
    app.include_router(router,dependencies=[Depends(workspace_api.scope_dependency)])
store=Workspaces().store()
scope=store.scope
version,policy=store.policy()
policy.update(enabled=True,paused=False,topic='练习',goal='控制并发',account_id='fixture')
policy['modules'].update(publish=True,comments=True,analytics=True)
store.configure(policy,version)
store.claim('web',busy=True)
login_status.observe(store,dict(platform='xiaohongshu',state='logged_in',worker='web',account_id='fixture'))
content=dict(id='post',title='离线数据',body='练习正文',asset_ids=[])
if sys.argv[2].startswith('editor-'):
    import base64
    png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
    content['asset_ids']=[store.add_asset('cover.png',base64.b64decode(png),True)]
store.put('content',content,'post')
store.put('content_release',dict(content_id='post',content_revision=fingerprint(content),version=1,revision=1,
          state='scheduled',reviewer='human',account_id='fixture',account_scope=scope['account'],
          publish_at='2020-01-01T00:00:00Z'),'content-release:post')
comment=sys.argv[1]=='comment'
proposal=(dict(kind='comment',account_id='fixture',target='note:'+'a'*24,text='谢谢分享') if comment else
          dict(kind='publish',account_id='fixture',target='post',content=content,release_revision=1))
action=store.reserve_action(proposal,1)
assert action
with TestClient(app) as api:
    workers=['web','simulated-a','simulated-b'] if comment else ['web','simulated-terminal']
    gate=Barrier(len(workers))
    def poll(worker):
        gate.wait(timeout=10)
        reply=api.post('/workspaces/worker/poll',json=dict(worker=worker,account_id=scope['account'],read_protocol=2,write_protocol=1))
        assert reply.status_code==200,reply.text
        return worker,reply.json()
    with ThreadPoolExecutor(len(workers)) as pool:
        results=list(pool.map(poll,workers))
    print(json.dumps(dict(results=results,account=scope['account'],action=action)))
    for line in sys.stdin:
        request=json.loads(line)
        if 'asset' in request:
            assert request['asset']==content['asset_ids'][0]
            print(json.dumps(dict(name='cover.png',data=png)))
        elif 'layout_review' in request:
            params=dict(business_id=scope['business_id'],topic_id=scope['id'],compact=True,
                        filter='comment' if comment else 'published')
            path='/library/interactions' if comment else '/library/content'
            hidden=api.get(path,params=dict(params,before=1))
            assert hidden.status_code==200 and not hidden.json()['actions']
            notice=hidden.json().get('layout_review')
            if not comment:
                pending=api.get(path,params=dict(params,filter='pending'))
                assert pending.status_code==200 and pending.json().get('layout_review')==notice
            if notice:
                original=api.get(path,params=dict(params,record=notice['action_id']))
                assert original.status_code==200 and [r['id'] for r in original.json()['actions']]==[action]
            print(json.dumps(notice))
        elif 'detail' in request:
            params=dict(business_id=scope['business_id'],topic_id=scope['id'])
            reply=api.get('/actions/'+action+'/detail',params=params)
            assert reply.status_code==200,reply.text
            print(json.dumps(reply.json()))
        elif 'sibling' in request:
            selection=store.workspace.create("另一个主题",business=scope["business_id"])
            assert api.put("/workspaces/selection",json=selection).status_code==200
            print(json.dumps(selection))
        elif 'locate' in request:
            owner=request["locate"]
            params=owner["scope"]
            assert api.put("/workspaces/selection",json=params).status_code==200
            path="/library/interactions" if comment else "/library/content"
            reply=api.get(path,params=dict(params,compact=True,record=owner["action_id"],
                          filter="comment" if comment else "published"))
            assert reply.status_code==200,reply.text
            print(json.dumps([row['id'] for row in reply.json()['actions']]))
        elif 'fresh_comment' in request and comment:
            store=Workspaces().store()
            action=store.reserve_action(dict(proposal,target='note:'+'b'*24),1)
            reply=api.post('/workspaces/worker/poll',json=dict(worker=request['fresh_comment'],
                 account_id=scope['account'],read_protocol=2,write_protocol=1))
            assert reply.status_code==200 and action
            print(json.dumps(dict(action=action,**reply.json())))
        elif 'inspect' in request:
            if 'expire' in request:
                with store.connection() as db:
                    db.execute("UPDATE commands SET expires=0 WHERE id=?",(request['expire'],))
                store=Workspaces().store()
                store.command(request['expire'])
            with store.connection() as db:
                state=db.execute('SELECT state FROM actions WHERE id=?',(action,)).fetchone()[0]
                count=lambda table:db.execute('SELECT count(*) FROM '+table).fetchone()[0]
                print(json.dumps(dict(state=state,permits=count('write_permits'),receipts=count('write_receipts'),
                      charges=count('directory.charges'),active=count('directory.principal_leases'),
                      writes=db.execute("SELECT count(*) FROM commands WHERE kind IN ('publish','interact')").fetchone()[0])))
        else:
            reply=api.post(request['path'],params=dict(business_id=scope['business_id'],topic_id=scope['id']),json=request['body'])
            print(json.dumps([reply.status_code,reply.json()]))
`

function platform(content) {
  const page = new JSDOM('<input placeholder="标题"><textarea placeholder="正文"></textarea>', {
    url: 'https://creator.xiaohongshu.com/publish/publish'
  })
  expose(page.window)
  const { window } = page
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

function expose(window) {
  for (const name of ['document', 'location', 'HTMLInputElement', 'HTMLTextAreaElement', 'HTMLElement', 'Event', 'CustomEvent', 'getComputedStyle']) {
    globalThis[name] = window[name]
  }
  Object.defineProperty(window.HTMLElement.prototype, 'offsetWidth', { get: () => 100 })
  Object.defineProperty(window.HTMLElement.prototype, 'innerText', { get() { return this.textContent } })
}

function comments() {
  const row = id => `<div data-comment-id="${id}"><a href="/user/profile/fixture">作者</a><div class="content">谢谢分享</div></div>`
  const { window } = new JSDOM(`<div class="note-detail"><div id="detail-desc">正文</div>
    <div class="interaction-container"><div class="comments-container">${row('old')}</div>
    <div class="undertake-comment"><textarea class="comment-input"></textarea><button>发送</button><button>取消</button></div></div></div>`,
  { url: 'https://www.xiaohongshu.com/explore/' + 'a'.repeat(24) + '?xsec_token=private' })
  expose(window)
  const events = []
  document.querySelector('button').addEventListener('click', () => {
    events.push(document.querySelector('textarea').value)
    document.querySelector('.comments-container').insertAdjacentHTML('beforeend', row('received'))
  })
  return { events, close: () => window.close() }
}

async function race(loss, kind = 'publish') {
  const home = await mkdtemp(path.join(tmpdir(), 'operations-permit-'))
  const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', setup, kind, loss], {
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
    const { results, account, action } = await receive()
    assert.equal(results.filter(([, reply]) => reply.command).length, 1)
    const [worker, { command, read_endpoint }] = results.find(([, reply]) => reply.command)
    for (const [, reply] of results) if (!reply.command) assert.match(reply.write_block, /占用/)
    assert.ok(currentWrite(command, read_endpoint))
    const file = path.join(home, 'power.json')
    const journal = createBrowserPowerJournal(file, () => {}, () => {})
    const owner = { connectionId: 'local', profile: 'test', account_id: account, ...command.scope }
    const entry = journal.begin({ ...owner, command_id: command.id, worker, expires: command.expires, guest_id: 1 }, journal.state().epoch)
    if (loss.startsWith('editor-')) {
      await chromeEditor(command, worker, send, action, loss, journal, entry)
      journal.finish(command.id, entry.epoch)
      return
    }
    receiver = kind === 'comment' ? comments() : platform(command.payload.content)
    if (loss.startsWith('layout-')) {
      await chromeCommentDrift(command, worker, send, loss, journal, entry)
      journal.finish(command.id, entry.epoch)
      if (loss === 'layout-before') {
        const fresh = await send({ fresh_comment: worker })
        assert.ok(currentWrite(fresh.command, fresh.read_endpoint))
        assert.notEqual(fresh.command.id, command.id)
        assert.notEqual(fresh.command.write_attempt.id, command.write_attempt.id)
        const next = journal.begin({ ...owner, command_id: fresh.command.id, worker,
          expires: fresh.command.expires, guest_id: 2 }, journal.state().epoch)
        await chromeCommentDrift(fresh.command, worker, send, 'layout-recovered', journal, next)
        journal.finish(fresh.command.id, next.epoch)
      }
      return
    }
    const guest = { getURL: () => location.href, isLoadingMainFrame: () => false }
    const execution = new BrowserExecution(command, guest)
    execution.beforeSubmission = async () => journal.phase(command.id, entry.epoch, 'submission_started')
    if (loss === 'stop-preparation') {
      await stopPreparation({ command, execution, worker, guest, send, receiver, account, action, kind })
      execution.finish()
      return
    }
    if (kind === 'comment') {
      await commentRace({ command, execution, worker, guest, send, receiver, loss, account })
      execution.finish()
      return
    }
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
      await measurePublished(send, account, worker, action, proof, home)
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

async function measurePublished(send, account, worker, action, proof, home) {
  const request = { path: '/actions/' + action + '/sample', body: { note_id: proof.note_id } }
  for (let n = 0; n < 2; n++) assert.equal((await send(request))[0], 200)
  const [status, reply] = await send({ path: '/workspaces/worker/poll', body: {
    worker, account_id: account, read_protocol: 2, write_protocol: 1
  } })
  assert.equal(status, 200)
  const { command } = reply
  assert.equal(command.intent, 'publication.metrics')
  assert.ok(currentRead(command, reply.read_endpoint))
  assert.equal(command.write_attempt, undefined)
  const markup = `<nav><a href="/user/profile/fixture">我</a></nav><div class="note-detail">
    <div class="author"><a href="/user/profile/fixture">本人</a></div>
    <div class="like-wrapper"><span class="count">0</span></div>
    <div class="chat-wrapper"><span class="count">27</span></div>
    <div class="collect-wrapper"><span class="count">1.5万</span></div>
    <p>private</p></div>`
  const { window } = new JSDOM(markup, { url: proof.url + '?xsec_token=private' })
  expose(window)
  const execution = new BrowserExecution(command, { getURL: () => location.href })
  try {
    const result = process.argv.includes('--chrome-metrics')
      ? await chromeMetrics(command, proof.url, markup, send, worker)
      : await readMetrics(execution, true, async url => assert.equal(url, proof.url),
      async (operation, data) => {
        assert.equal(operation, 'collection')
        return new Function('return ' + collectionScript(data))()
      })
    assert.deepEqual(result.counts, { likes: 0, comments: 27 })
    const body = withAttempt(command, '/worker/ack', { worker, id: command.id, result })
    for (let n = 0; n < 2; n++) assert.equal((await send({ path: '/worker/ack', body }))[0], 200)
    const { web_metrics } = await send({ detail: true })
    assert.equal(web_metrics.samples.length, 1)
    assert.deepEqual(web_metrics.samples[0].counts, result.counts)
    assert.doesNotMatch(JSON.stringify(web_metrics), /private|endpoint|account_id/)
    console.log('published note: one read, one sample, exact zero retained, rounded counter omitted')
    const phone = process.argv.indexOf('--phone-metrics')
    if (phone > 0) {
      const { comparePhone } = await import('./android-lab/metrics.mjs')
      await comparePhone({ sdk: process.argv[phone + 1], apk: process.argv[phone + 2], home, send, action, command })
    }
  } finally {
    execution.finish()
    window.close()
  }
}

function chromeGuest(page) {
  const events = new EventTarget()
  return {
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
    getURL: () => page.url(), isLoadingMainFrame: () => false,
    getZoomFactor: () => 1,
    sendInputEvent: ({ type, x, y, button, clickCount }) => {
      if (type === 'mouseMove') return page.mouse.move(x, y)
      return type === 'mouseDown' ? page.mouse.down({ button, clickCount }) : page.mouse.up({ button, clickCount })
    },
    executeJavaScript: source => page.evaluate(source),
    loadURL: async url => {
      await page.goto(url)
      events.dispatchEvent(new HostEvent('did-stop-loading'))
    }
  }
}

async function chromeEditor(command, worker, send, identity, loss, journal, entry) {
  const { chromium } = await import('@playwright/test')
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  const after = loss === 'editor-after'
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', offline: true })
    const editor = `<button>上传图文</button><input type="file" accept="image/png">
      <div class="img-preview-area"><div class="img-container"><img></div></div>
      <input placeholder="标题"><textarea placeholder="正文"></textarea>
      <button id="go" aria-label="${after ? '发布' : '保存草稿'}"><span>发布</span></button>
      <script>
        window.submissions = 0
        document.querySelector('#go').onclick = () => window.submissions++
        document.querySelector('input[type=file]').onchange = e => {
          document.querySelector('img').src = URL.createObjectURL(e.target.files[0])
        }
      </script>`
    const pages = new Map([
      ['https://www.xiaohongshu.com/explore', '<nav><a href="/user/profile/fixture">我</a></nav>'],
      ['https://www.xiaohongshu.com/user/profile/fixture', '<p>你还没有发布任何内容哦</p>'],
      ['https://creator.xiaohongshu.com/publish/publish?source=official', editor]
    ])
    const requests = []
    await context.route('**/*', async route => {
      const request = route.request()
      if (request.method() !== 'GET' || !pages.has(request.url())) return route.abort()
      requests.push(request.url())
      await route.fulfill({ contentType: 'text/html;charset=utf-8', body: pages.get(request.url()) })
    })
    const page = await context.newPage()
    const guest = chromeGuest(page)
    const partition = 'persist:operations-' + 'a'.repeat(64)
    const home = 'https://www.xiaohongshu.com/explore'
    const probe = await context.newPage()
    const parent = document.createElement('div')
    document.body.append(parent)
    guest.getAttribute = name => name === 'partition' ? partition : null
    guest.parentElement = parent
    const attach = parent.append.bind(parent)
    parent.append = view => {
      assert.equal(view.getAttribute('partition'), partition)
      assert.equal(view.getAttribute('src'), home)
      attach(view)
      view.getURL = () => probe.url()
      view.executeJavaScript = source => probe.evaluate(source)
      void probe.goto(home).then(() => view.dispatchEvent(new Event('dom-ready')))
    }
    const load = guest.loadURL
    guest.loadURL = async url => {
      await load(url)
      if (url.startsWith('https://creator.xiaohongshu.com/')) {
        const [status] = await send({ path: '/platforms/observe', body: { worker, platform: 'xiaohongshu', state: 'unknown' } })
        assert.equal(status, 200)
      }
    }
    const api = async (path, body) => {
      if (path === '/policy') return { version: command.payload.policy_version, run_epoch: command.payload.run_epoch,
        policy: { enabled: true, account_id: 'fixture', topic: '练习', publish_method: 'normal' } }
      if (path.startsWith('/assets/')) return send({ asset: decodeURIComponent(path.slice(8)) })
      const [status, reply] = await send({ path, body: withAttempt(command, path, body) })
      assert.equal(status, 200, JSON.stringify(reply))
      if (path === '/worker/submit-permit') {
        assert.equal(after, true)
        await page.evaluate(() => document.querySelector('#go').setAttribute('role', 'button'))
      }
      return reply
    }
    const execution = new BrowserExecution(command, guest)
    execution.beforeSubmission = async () => journal.phase(command.id, entry.epoch, 'submission_started')
    const trace = createBrowserTrace(command, guest, api, worker, execution)
    const result = await executeBrowser(command, guest, api, undefined, trace, worker, execution)
    execution.finish()
    assert.equal(result.error_code, 'PUBLISH_LAYOUT_CHANGED', JSON.stringify(result))
    assert.equal(result.submitted, after)
    assert.deepEqual(requests, [...pages.keys(), ...(after ? [home] : [])])
    assert.equal(parent.childElementCount, 0)
    assert.deepEqual(await page.evaluate(() => [window.submissions, document.querySelector('img').naturalWidth,
      document.querySelector('textarea').value]), [0, 1, '练习正文'])
    await api('/worker/ack', { id: command.id, worker, result })
    const expected = { state: after ? 'unknown' : 'blocked', permits: Number(after), receipts: 1, charges: 1, active: 0, writes: 1 }
    assert.deepEqual(await send({ inspect: true }), expected)
    const { publish_hold, can_retry } = await send({ detail: true })
    assert.equal(publish_hold.pending, after)
    assert.equal(can_retry, false)
    const notice = await send({ layout_review: true })
    assert.equal(notice.action_id, identity)
    assert.equal(notice.pending, after)
    const request = { path: '/actions/' + identity + '/resume-publishing', body: { review: publish_hold.review } }
    assert.equal((await send(request))[0], after ? 400 : 200)
    assert.equal((await send(request))[0], 400)
    assert.deepEqual(await send({ layout_review: true }), after ? notice : null)
    assert.deepEqual(await send({ inspect: true }), expected)
    console.log(loss + ': offline Chrome, ' + requests.length + ' local GETs, one image, ' + expected.permits +
      ' permit(s), zero clicks, ' + (after ? 'only reconciliation allowed' : 'reviewed hold released once'))
  } finally {
    await browser.close()
  }
}

async function chromeCommentDrift(command, worker, send, loss, journal, entry) {
  const { chromium } = await import('@playwright/test')
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  const after = loss === 'layout-after'
  const recovered = loss === 'layout-recovered'
  const requests = []
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', offline: true })
    const account = '<nav><a href="/user/profile/fixture">我</a></nav>'
    const search = `<section class="note-item"><a href="/explore/${(recovered ? 'b' : 'a').repeat(24)}">目标笔记</a></section>
      <script>document.querySelector('.note-item a').onclick = event => {
        event.preventDefault()
        history.pushState({}, '', event.currentTarget.href)
        document.querySelector('section').innerHTML = '<div class="note-detail"><div id="detail-desc">正文</div>' +
          '<div class="interaction-container"><div class="comments-container"></div><div class="undertake-comment">' +
          '<p contenteditable="true"></p><span class="inner-when-not-active">说点什么...</span></div></div></div>'
        window.received = 0
        window.steps = []
        const area = document.querySelector('.undertake-comment')
        area.oninput = event => {
          window.steps.push('input:' + (document.activeElement === event.target) + ':' + event.target.childElementCount + ':' + event.target.textContent)
          area.querySelector('button').disabled = false
        }
        area.querySelector('span').onmousedown = event => {
          if (!event.isTrusted || event.button !== 0) return
          window.steps.push('open')
          setTimeout(() => {
            window.steps.push('expanded')
            area.innerHTML = '<p contenteditable="true"></p><button disabled aria-label="${after || recovered ? '发送' : '私信'}">发送</button><button>取消</button>'
            area.querySelector('button').onclick = () => {
              window.received++
              document.querySelector('.comments-container').innerHTML =
                '<div class="comment-item"><a class="avatar" href="/user/profile/fixture">头像</a>' +
                '<a class="name" href="/user/profile/fixture">作者</a><div class="content"></div></div>'
              document.querySelector('.content').textContent = area.querySelector('p').textContent
            }
          }, 150)
        }
      }</script>`
    await context.route('**/*', async route => {
      const request = route.request()
      const url = new URL(request.url())
      if (request.method() !== 'GET' || url.origin !== 'https://www.xiaohongshu.com' ||
          !['/explore', '/search_result'].includes(url.pathname)) return route.abort()
      requests.push(url.pathname)
      await route.fulfill({ contentType: 'text/html;charset=utf-8', body: account + (url.pathname === '/explore' ? '' : search) })
    })
    const page = await context.newPage()
    const guest = chromeGuest(page)
    const api = async (path, body) => {
      if (path === '/policy') return { version: command.payload.policy_version, run_epoch: command.payload.run_epoch,
        policy: { enabled: true, account_id: 'fixture', topic: '练习' } }
      const [status, reply] = await send({ path, body: withAttempt(command, path, body) })
      assert.equal(status, 200, JSON.stringify(reply))
      if (path === '/worker/submit-permit' && !recovered) {
        assert.equal(after, true)
        await page.evaluate(() => document.querySelector('button').setAttribute('role', 'button'))
      }
      return reply
    }
    const execution = new BrowserExecution(command, guest)
    execution.beforeSubmission = async () => journal.phase(command.id, entry.epoch, 'submission_started')
    const trace = createBrowserTrace(command, guest, api, worker, execution)
    const result = await executeBrowser(command, guest, api, undefined, trace, worker, execution)
    execution.finish()
    assert.deepEqual(requests, ['/explore', '/search_result'])
    assert.deepEqual(await page.evaluate(() => window.steps),
      after || recovered ? ['open', 'expanded', 'input:true:0:谢谢分享'] : ['open', 'expanded'], JSON.stringify(result))
    if (recovered) {
      assert.equal(result.state, 'confirmed', JSON.stringify(result))
      assert.equal(result.comment_id, undefined)
      assert.equal(result.matched_text, '谢谢分享')
      assert.equal(await page.evaluate(() => window.received), 1)
      await api('/worker/ack', { id: command.id, worker, result })
      assert.deepEqual(await send({ inspect: true }),
        { state: 'confirmed', permits: 1, receipts: 2, charges: 2, active: 0, writes: 2 })
      console.log('layout-recovered: new target, fresh attempt and permit, one local click and one matching receipt')
      return
    }
    assert.equal(result.error_code, 'COMMENT_LAYOUT_CHANGED', JSON.stringify(result))
    assert.equal(result.submitted, after)
    assert.equal(await page.evaluate(() => window.received), 0)
    await api('/worker/ack', { id: command.id, worker, result })
    const expected = { state: after ? 'unknown' : 'blocked', permits: Number(after), receipts: 1, charges: 1, active: 0, writes: 1 }
    assert.deepEqual(await send({ inspect: true }), expected)
    const { comment_hold } = await send({ detail: true })
    assert.equal(comment_hold, null)
    assert.equal(await send({ layout_review: true }), null)
    assert.deepEqual(await send({ inspect: true }), expected)
    console.log(loss + ': offline Chrome, 2 local GETs, ' + expected.permits + ' permit(s), zero clicks, ' +
      (after ? 'only reconciliation allowed' : 'skipped without blocking other notes'))
  } finally {
    await browser.close()
  }
}

async function chromeMetrics(command, note, markup, send, worker) {
  const { chromium } = await import('@playwright/test')
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', offline: true })
    const home = 'https://www.xiaohongshu.com/explore'
    const visited = []
    await context.route('**/*', async route => {
      const request = route.request()
      if (request.method() !== 'GET' || ![home, note].includes(request.url())) return route.abort()
      visited.push(request.url())
      const html = request.url() === note ? markup : '<nav><a href="/user/profile/fixture">我</a></nav>'
      await route.fulfill({ contentType: 'text/html;charset=utf-8', body: html })
    })
    const page = await context.newPage()
    const guest = chromeGuest(page)
    const api = async (path, body) => {
      if (path === '/policy') return { version: command.payload.policy_version, run_epoch: command.payload.run_epoch,
        policy: { enabled: true, account_id: 'fixture', topic: '离线作品', modules: { analytics: true } } }
      assert.equal(path, '/worker/steps')
      assert.doesNotMatch(JSON.stringify(body), /private|xsec_token|screenshot/)
      const [code, response] = await send({ path, body })
      assert.equal(code, 200, JSON.stringify(response))
      return response
    }
    const trace = createBrowserTrace(command, guest, api, worker)
    const result = await trace.step('execution', () => executeBrowser(command, guest, api, undefined, trace, worker))
    assert.equal(result.state, 'measured', JSON.stringify(result))
    assert.deepEqual(visited, [home, note])
    console.log('offline Chrome: authenticated fixture, two GETs fulfilled locally, no publication submission')
    return result
  } finally {
    await browser.close()
  }
}

async function readBack(send, account, firstWorker, expected, oldOnly = false) {
  const worker = firstWorker === 'web' ? 'simulated-a' : 'web'
  const [status, reply] = await send({ path: '/workspaces/worker/poll', body: {
    worker, account_id: account, read_protocol: 2, write_protocol: 1
  } })
  assert.equal(status, 200, JSON.stringify(reply))
  const { command } = reply
  assert.equal(command.kind, 'verify')
  assert.equal(command.write_attempt, undefined)
  const { payload } = command
  assert.deepEqual(payload.comment_baseline.ids, ['old'])
  if (oldOnly) {
    assert.equal(payload.comment_baseline.preexisting_id, 'old')
    assert.equal(payload.comment_baseline.after_submit, true)
  }
  const other = comments()
  const guest = { getURL: () => location.href, isLoadingMainFrame: () => false }
  const execution = new BrowserExecution(command, guest)
  try {
    const note = location.pathname
    document.body.insertAdjacentHTML('beforeend', `<section class="note-item"><a href="${note}">原帖</a></section>`)
    document.querySelector('.note-item a').addEventListener('click', event => {
      event.preventDefault()
      document.defaultView.history.pushState({}, '', note)
      if (oldOnly) return
      const old = document.querySelector('[data-comment-id="old"]').cloneNode(true)
      old.dataset.commentId = 'also-old'
      document.querySelector('.comments-container').append(old)
    })
    const result = await verifyInteraction(payload, {
      locations: { comment: 'https://www.xiaohongshu.com/search_result' },
      navigate: async url => document.defaultView.history.pushState({}, '', url),
      ready: async phase => assert.equal(phase, 'inventory'),
      page: async operation => {
        assert.ok(['open-note', 'interaction-result'].includes(operation))
        return xhsPage({ operation, payload })
      }
    }, execution)
    assert.equal(result.state, 'unknown')
    if (oldOnly) assert.equal(result.preexisting_comment.comment_id, 'old')
    else assert.equal(result.comment_candidate.comment_id, 'also-old')
    const body = withAttempt(command, '/worker/ack', { worker, id: command.id, result })
    assert.equal((await send({ path: '/worker/ack', body }))[0], 200)
    const detail = await send({ detail: true })
    assert.match(detail.issue.help, oldOnly ? /old.*发送前/ : /also-old/)
    assert.equal(detail.tracking.state, 'needs_attention')
    assert.deepEqual(await send({ inspect: true }), expected)
    assert.deepEqual(other.events, [])
  } finally {
    execution.finish()
    other.close()
  }
}

async function stopPreparation({ command, execution, worker, guest, send, receiver, account, action, kind }) {
  let denied = false
  const api = async (path, raw) => {
    const [status, reply] = await send({path, body: withAttempt(command, path, raw)})
    if (path === '/worker/submit-permit') {
      assert.equal(status, 400)
      denied = true
      throw new Error('stopped preparation')
    }
    assert.equal(status, 200)
    return reply
  }
  if (kind === 'comment') {
    const trace = createBrowserTrace(command, guest, api, worker, execution)
    const prepared = await trace.step('prepare_interaction', async () =>
      xhsPage({operation:'prepare-interaction', payload:command.payload}))
    command.payload.comment_baseline = prepared.comment_baseline
  }
  assert.ok(!(await send({detail:true})).lost_window)
  const sibling = await send({sibling:true})
  await delay(16000)
  const poll = { path:'/workspaces/worker/poll',
    body:{account_id:account, worker:'replacement', read_protocol:2, write_protocol:1} }
  const [status, held] = await send(poll)
  assert.equal(status, 200)
  assert.ok(held.write_block && !held.command)
  assert.notEqual(held.write_owner.scope.topic_id, sibling.topic_id)
  assert.deepEqual(held.write_owner,{kind,scope:command.scope,action_id:action,epoch:command.payload.run_epoch})
  assert.equal((await send({detail:true})).lost_window.review,null)
  assert.deepEqual(await send({locate:held.write_owner}),[action])
  const lost = (await send({detail:true})).lost_window
  assert.equal(lost.fence, command.write_attempt.fence)
  const stop = {path:'/actions/' + action + '/stop-preparation', body:{review:lost.review}}
  assert.equal((await send(stop))[0], 200)
  const stopped = await send({detail:true})
  assert.equal(stopped.write_attempts[0].operator_stopped, true)
  assert.equal(stopped.issue.kind, 'not_executed')
  assert.equal((await send(stop))[0], 400)
  const commit = () => pageScript(guest, execution, async () => kind === 'comment'
    ? xhsPage({operation:'commit-interaction',payload:command.payload})
    : xhsPage({operation:'commit-post',payload:command.payload.content}), '失联窗口', undefined,
  async () => {}, () => consumeWrite(execution, api, worker))
  await assert.rejects(commit())
  assert.ok(denied)
  assert.deepEqual(receiver.events, [])
  const [code, after] = await send(poll)
  assert.equal(code, 200)
  assert.ok(!after.write_block && !after.command && !after.write_owner)
  assert.deepEqual(await send({inspect:true}), {state:'blocked', permits:0, receipts:0, charges:1, active:0, writes:1})
  console.log(kind, 'located original from sibling topic, stopped before permit, original worker denied, no click, new claim or additional charge')
}

async function commentRace({ command, execution, worker, guest, send, receiver, loss, account }) {
  assert.equal(command.comment_protocol, 1)
  let permit
  const api = async (path, raw) => {
    const request = { path, body: withAttempt(command, path, raw) }
    const [status, reply] = await send(request)
    assert.equal(status, 200, JSON.stringify(reply))
    if (path === '/worker/submit-permit') {
      permit = request
      assert.equal(reply.permit.comment_bound, true)
      if (loss === 'before-click') throw new Error('lost permit response')
    }
    assert.doesNotMatch(JSON.stringify(reply), /private/)
    return reply
  }
  const trace = createBrowserTrace(command, guest, api, worker, execution)
  const page = operation => xhsPage({ operation, payload: command.payload })
  const prepared = await trace.step('prepare_interaction', async () => page('prepare-interaction'))
  assert.deepEqual(prepared.comment_baseline.ids, ['old'])
  command.payload.comment_baseline = prepared.comment_baseline
  const oldOnly = page('interaction-result')
  assert.equal(oldOnly.state, 'unknown')
  assert.equal(oldOnly.preexisting_comment.comment_id, 'old')
  assert.equal(oldOnly.matched_text, undefined)
  const commit = () => pageScript(guest, execution, async () => page('commit-interaction'), '离线评论',
    undefined, async () => {}, () => consumeWrite(execution, api, worker))
  if (loss === 'before-click') await assert.rejects(commit(), /lost/)
  else await trace.step('submit_interaction', commit)
  assert.equal((await send(permit))[0], 400)
  await assert.rejects(commit(), /许可/)
  assert.deepEqual(receiver.events, loss === 'before-click' ? [] : ['谢谢分享'])
  const ack = result => api('/worker/ack', { id: command.id, worker, result })
  const expected = { state: 'unknown', permits: 1, receipts: 1, charges: 1, active: 0, writes: 1 }
  if (loss === 'old-only') {
    document.querySelector('[data-comment-id="received"]').remove()
    const negative = await trace.step('verify_interaction', async () => page('interaction-result'))
    assert.equal(negative.state, 'unknown')
    await ack(negative)
    await readBack(send, account, worker, expected, true)
  } else if (loss === 'final-ack') {
    const proof = await trace.step('verify_interaction', async () => page('interaction-result'))
    assert.equal(proof.comment_id, 'received')
    expected.state = 'confirmed'
    assert.deepEqual(await send({ inspect: true, expire: command.id }), expected)
    await ack(proof)
  } else if (loss === 'conflict') {
    const proof = await trace.step('verify_interaction', async () => page('interaction-result'))
    const second = { ...proof, comment_id: 'another-reference' }
    await ack(proof)
    await ack(second)
    await ack(second)
    await ack(proof)
    expected.receipts = 2
    const detail = await send({ detail: true })
    assert.equal(detail.can_check_comment, false)
    assert.equal(detail.tracking.reason, 'evidence_conflict')
    assert.deepEqual(detail.tracking.evidence_conflict, ['received', 'another-reference'])
  } else {
    const lost = execution.failure(new Error('结果未知'))
    await ack(lost)
    await ack(lost)
    assert.deepEqual(await send({ inspect: true }), expected)
    if (loss === 'before-click') await readBack(send, account, worker, expected)
    if (loss === 'after-click') {
      const proof = page('interaction-result')
      assert.equal(proof.comment_id, 'received')
      await ack(proof)
      await ack(proof)
      expected.state = 'confirmed'
      expected.receipts = 2
    }
  }
  assert.deepEqual(await send({ inspect: true }), expected)
  console.log(loss + ': 3 clients, 1 claim, 1 permit, 1 charge, ' + receiver.events.length + ' comment(s), ' + expected.state)
}

for (const loss of ['before-click', 'after-click']) await race(loss)
for (const loss of ['before-click', 'after-click', 'final-ack', 'conflict', 'old-only']) await race(loss, 'comment')
if (process.argv.includes('--lost-preparation')) {
  for (const kind of ['publish', 'comment']) await race('stop-preparation', kind)
}
if (process.argv.includes('--chrome-comment-drift')) {
  for (const loss of ['layout-before', 'layout-after']) await race(loss, 'comment')
}
if (process.argv.includes('--chrome-publish-drift')) {
  for (const loss of ['editor-before', 'editor-after']) await race(loss)
}
