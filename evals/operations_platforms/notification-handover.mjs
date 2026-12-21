/** Offline notification handover. Actual command admission, approval and Chrome readback. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'
import { build } from 'esbuild'

const root = fileURLToPath(new URL('../../', import.meta.url))
const stop = process.argv.includes('--stop-preparation')
const armed = process.argv.includes('--lost-like-permit')
assert.ok(!(stop && armed), 'Use a separate profile for each disconnection')
const steps = stop || armed || process.argv.includes('--step-progress')
const desktop = path.join(root, 'apps/desktop')
const bundle = await build({
  stdin: { contents: [
    "export * from './src/plugins/operations/browser-execution'",
    "export * from './src/plugins/operations/login-page'",
    "export * from './src/plugins/operations/notification-row'",
    "export * from './src/plugins/operations/reviewed-notification'"
  ].join('\n'), resolveDir: desktop },
  alias: { '@hermes/plugin-sdk': path.join(desktop, 'electron/login-diagnostic-data.ts') },
  bundle: true, format: 'esm', platform: 'node', target: 'node22', write: false
})
const { BrowserExecution, executeReviewed, readNotificationRow, inspectLoginPage } =
  await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))

const setup = `
import json,sys
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard import workspace_api, worker_api, browser_api, message_api
from plugins.operations.workspaces import Workspaces
from plugins.operations import login_status, messages, message_review, workflow
from plugins.operations.notification_intake import _normalize
from plugins.operations.policy import local_day
app=FastAPI()
for router in (workspace_api.router,worker_api.router,browser_api.router,message_api.router):
    app.include_router(router,dependencies=[Depends(workspace_api.scope_dependency)])
store=Workspaces().store()
scope=store.scope
version,policy=store.policy()
policy.update(enabled=True,paused=False,topic='通知',goal='跨端核对',account_id='fixture')
policy['modules']['dm']=True
version=store.configure(policy,version)
store.claim('web',busy=True)
login=dict(platform='xiaohongshu',state='logged_in',account_id='fixture',worker='web')
login_status.observe(store,login)
workflow.generate=lambda *a,**k: dict(actions=['like','reply'] if sys.argv[1]=='steps' else ['reply'],reply='离线答复',reason='合成通知')
day=local_day(policy)
print(json.dumps(dict(business=scope['business_id'],topic=scope['id'],account=scope['account'],epoch=scope['run_epoch'])))
with TestClient(app) as client, ThreadPoolExecutor(1) as checks:
    pending=None
    for line in sys.stdin:
        request=json.loads(line)
        if 'seed' in request:
            rows=_normalize('reply',[request['seed']])
            messages.read_items(store,'reply','fixture',rows,auto=False,day=day)
            item,=messages.listing(store)['items']
            print(json.dumps([200,item]))
        elif 'tick' in request:
            store=Workspaces().store()
            store.claim('web',busy=True)
            login_status.observe(store,login)
            message_review.execute_approved_notifications(store,policy,day,version)
            print(json.dumps([200,True]))
        elif 'inspect' in request:
            with store.connection() as db:
                print(json.dumps([200,dict(permits=db.execute("SELECT count(*) FROM write_permits").fetchone()[0],
                    charges=db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0],
                    checks=db.execute("SELECT count(*) FROM commands WHERE json_extract(payload,'$.verify_only')=1").fetchone()[0])]))
        else:
            params=dict(business_id=scope['business_id'],topic_id=scope['id'])
            if request.get('start_check'):
                assert pending is None and request['body']['operation']=='verify_review'
                pending=checks.submit(client.post,request['path'],params=params,json=request['body'])
                print(json.dumps([200,True]))
                continue
            if request.get('finish_check'):
                response=pending.result(timeout=15)
                pending=None
            elif request.get('get'):
                response=client.get(request['path'],params={**params,**request['get']})
            else:
                response=client.post(request['path'],params=params,json=request['body'])
            print(json.dumps([response.status_code,response.json()]))
`

const url = 'https://www.xiaohongshu.com/notification'
const html = `<nav><a href="/user/profile/fixture">我</a></nav>
  <div class="reds-tabs-list"><div class="reds-tab-item active"><span>评论和@</span></div></div>
  <div class="tabs-content-container"><div class="container" note-id="post1" data-comment-id="c1">
    <div class="user-info"><a href="/user/profile/user">访客</a></div>
    <div class="interaction-hint"><span>评论了你的笔记</span></div>
    <div class="interaction-content">可以介绍一下吗</div>
    <button>回复</button><textarea></textarea><button class="send-btn">发送</button>`
const home = await mkdtemp(path.join(tmpdir(), 'operations-handover-'))
const child = spawn(process.env.HERMES_PYTHON, ['-u', '-c', setup, steps ? 'steps' : 'handover'], {
  cwd: root, env: { PATH: process.env.PATH, HOME: home, HERMES_HOME: home, HERMES_RUNTIME_DIR: home, PYTHONDONTWRITEBYTECODE: '1' },
  stdio: ['pipe', 'pipe', 'inherit']
})
const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
const receive = async () => JSON.parse((await lines.next()).value)
const send = async (data, expected = 200) => {
  child.stdin.write(JSON.stringify(data) + '\n')
  const [status, result] = await receive()
  assert.equal(status, expected, JSON.stringify(result))
  return result
}
let browser
try {
  const scope = await receive()
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  const context = await browser.newContext({ serviceWorkers: 'block', offline: true })
  let manual = false
  let visibleReply = ''
  const requests = []
  await context.route('**/*', route => {
    if (route.request().method() !== 'GET' || route.request().url() !== url) return route.abort()
    requests.push(url)
    return route.fulfill({ contentType: 'text/html;charset=utf-8',
      body: html + (steps ? '<button class="like-btn" aria-pressed="false">点赞</button>' : '') +
        (manual ? '<div class="my-reply">离线答复</div>' : visibleReply) + '</div></div>' })
  })
  const page = await context.newPage()
  await page.addInitScript(() => {
    window.mutations = 0
    window.likes = window.sends = 0
    document.addEventListener('click', event => {
      if (event.target.matches('.send-btn')) window.sends++
      if (event.target.matches('.like-btn')) {
        window.likes++
        event.target.setAttribute('aria-pressed', 'true')
      }
    })
    for (const event of ['click', 'input', 'submit']) document.addEventListener(event, () => window.mutations++)
  })
  await page.goto(url)
  const seed = await page.evaluate('(' + readNotificationRow.toString() + ')(document.querySelector(".container"),"reply")')
  const item = await send({ seed })
  const path = '/messages/' + item.id
  const detail = () => send({ path, get: { source: 'reply' } })
  const act = async operation => send({ path, body: { operation, revision: (await detail()).revision } })
  const worker = 'web'
  const web = process.argv.includes('--web')
  const poll = () => send({ path: '/workspaces/worker/poll', body: {
    worker, account_id: scope.account, read_protocol: 2, write_protocol: 1
  } })
  async function execute(reading) {
    const { command } = await poll()
    assert.equal(command.payload.verify_only, reading)
    assert.equal(Boolean(command.write_attempt), !reading)
    if (steps) {
      const other = await send({path:'/workspaces/worker/poll',body:{
        worker:'observer',account_id:scope.account,read_protocol:2,write_protocol:1,busy:true
      }})
      if (reading) {
        assert.ok(!other.write_owner)
        assert.deepEqual((await detail()).review_steps, {like:'confirmed',reply:'checking'})
      } else {
        assert.deepEqual(other.write_owner,{kind:'notification',message_id:item.id,epoch:scope.epoch,scope:command.scope})
        assert.deepEqual((await detail()).review_steps,{like:'preparing',reply:'preparing'})
      }
    }
    const events = new EventTarget()
    const guest = {
      getURL: () => page.url(), isLoadingMainFrame: () => false,
      addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
      loadURL: async href => { await page.goto(href); events.dispatchEvent(new Event('did-stop-loading')) },
      executeJavaScript: source => page.evaluate(source)
    }
    const execution = new BrowserExecution(command, guest)
    const api = async (path, body) => {
      assert.equal(path, '/worker/message-review-check')
      if (reading) assert.equal(body.submitting, false)
      const response = await send({ path, body })
      if (!reading && body.submitting) {
        assert.deepEqual((await detail()).review_steps,{like:'permitted',reply:body.step==='like'?'preparing':'permitted'})
        if (body.step === 'reply') throw new Error('模拟丢失回复许可响应')
      }
      return response
    }
    const result = await executeReviewed(command, guest, api, worker, execution, ms => new Promise(resolve => setTimeout(resolve, ms)))
    execution.finish()
    if (reading) assert.equal(await page.evaluate(() => window.mutations), 0)
    else assert.deepEqual(await page.evaluate(() => [window.likes, window.sends]), [1, 0])
    await send({ path: '/worker/ack', body: { id: command.id, worker, result, write_attempt: command.write_attempt } })
    return result
  }
  const readBack = () => execute(true)

  if (stop || armed) {
    for (const action of ['generate','approve','execute']) await act(action)
    const {command} = await poll()
    const check = step => ({path:'/worker/message-review-check',body:{
      command_id:command.id, worker, step, submitting:true, write_attempt:command.write_attempt
    }})
    const replacement = () => send({path:'/workspaces/worker/poll',body:{
      worker:'replacement',account_id:scope.account,read_protocol:2,write_protocol:1
    }})
    if (armed) {
      const {permit} = await send(check('like'))
      assert.equal(permit.operation,'like')
    }
    assert.equal(await page.evaluate(() => window.mutations),0)
    await page.close()
    assert.ok(!(await detail()).lost_window)
    await new Promise(resolve => setTimeout(resolve,16000))
    const held = await replacement()
    assert.equal(held.write_owner.message_id, item.id)
    assert.equal(held.command,null)
    const current = await detail()
    const lost = current.lost_window
    assert.equal(lost.fence,command.write_attempt.fence)
    const end = {path,body:{operation:'stop_preparation',revision:current.revision,review:lost.review}}
    const old = {path:'/worker/ack',body:{id:command.id,worker,write_attempt:command.write_attempt,
      result:{state:'blocked',submitted:false,dispatch_state:'read_only'}}}
    if (stop) {
      assert.ok(lost.review)
      await send(end)
      await send(end,409)
      await send(check('like'),400)
      await send(old,400)
      const stopped = await detail()
      assert.equal(stopped.state,'review_pending')
      assert.equal(stopped.lost_window,undefined)
      assert.deepEqual(stopped.review_steps,{like:'blocked',reply:'blocked'})
      await send({path,body:{operation:'execute',revision:stopped.revision}},409)
    } else {
      assert.equal(lost.review,null)
      await send(end,409)
      assert.ok((await replacement()).write_block)
      await send(check('reply'),400)
      await send(old)
      const pending = await detail()
      assert.equal(pending.state,'review_verify')
      assert.equal(pending.can_retry,false)
    }
    await send({tick:true})
    const after = await replacement()
    assert.ok(!after.command && !after.write_owner && !after.write_block)
    assert.deepEqual(await send({inspect:true}),{permits:armed ? 1 : 0,charges:1,checks:0})
    console.log(armed ? 'Lost first permit: no stop, no second grant, old failure remains unconfirmed' :
      'Lost preparation: both steps returned for review, old grant and old receipt denied, no automatic claim')
  } else if (steps) {
    for (const action of ['generate','approve','execute']) await act(action)
    assert.deepEqual((await detail()).review_steps, {like:'queued',reply:'queued'})
    await execute(false)
    const pending = await detail()
    assert.deepEqual(pending.review_steps, {like:'confirmed',reply:'pending'})
    assert.equal(pending.can_retry, false)
    await send({path,body:{operation:'retry_review',revision:pending.revision}},409)
    // Recovery after a transport failure must service the real account probe
    // while the manual check request is waiting for it.
    await send({path,start_check:true,body:{operation:'verify_review',revision:pending.revision}})
    let probe
    for (let i = 0; i < 60 && !probe; i++) {
      probe = (await poll()).command
      if (!probe) await new Promise(resolve => setTimeout(resolve,100))
    }
    assert.equal(probe?.kind,'account')
    assert.equal(probe.payload.resume_probe,true)
    const login = await page.evaluate('(' + inspectLoginPage.toString() + ')("xiaohongshu")')
    assert.equal(login.account_id,'fixture')
    await send({path:'/worker/ack',body:{id:probe.id,worker,result:login}})
    await send({finish_check:true})
    manual = true
    await readBack()
    assert.deepEqual((await detail()).review_steps, {like:'confirmed',reply:'confirmed'})
    assert.deepEqual(await send({inspect:true}),{permits:2,charges:1,checks:1})
    console.log('Notification: linked by ID, one like, lost reply permit response, one read-only match, no reply click')
  } else if (process.argv.includes('--reply-check')) {
    const {account, epoch} = scope
    const phone = (action, fields) => send({path:'/messages/phone-observations',body:{action,...fields}})
    const link = await phone('prepare', {account,epoch})
    const device = 'c'.repeat(64)
    await phone('receive', {account,epoch,device,version:link.version,principal:link.principal,review:link.review,
      post:'post1',comment:'c1',event:randomUUID()})
    await act('generate')
    await act('approve')
    const message = item.id
    await phone('assign_reply', {message,review:(await detail()).phone_reply.choices[0].review})
    const draft = (action, fields) => send({path:'/workspaces/phone-draft',body:{action,account,epoch,...fields}})
    const [card] = (await draft('reply_list', {})).items
    const fields = {id:message,revision:card.revision,device,event:randomUUID()}
    const prepared = await draft('reply_prepare',fields)
    const text = await draft('reply_read',{...fields,review:prepared.review})
    const digest = createHash('sha256').update(text.title + '\n' + text.body).digest('hex')
    await draft('reply_receipt',{...fields,digest})
    const self = '<div data-author-id="fixture" class="my-reply">离线答复</div>'
    const nested = '<div data-reply-to-id="other">' + self + '</div>'
    for (const evidence of ['',self.replace('fixture','visitor'), nested, self + self, self]) {
      visibleReply = evidence
      const check = (await detail()).phone_reply.assigned.web_check
      await phone('verify_reply',{message,review:check.review})
      assert.equal((await detail()).phone_reply.assigned.web_check.state,'checking')
      const result = await readBack()
      const matches = evidence === self
      assert.equal(result.state, matches ? 'confirmed' : 'unknown', JSON.stringify(result))
      const observed = await detail()
      assert.equal(observed.state, matches ? 'handled' : 'phone_assigned')
      if (!matches) assert.equal(observed.phone_reply.assigned.web_check.state,'unknown')
      await send({tick:true})
      assert.equal((await poll()).command, null)
    }
    assert.equal(requests.length, 6)
    assert.deepEqual(await send({inspect:true}),{permits:0,charges:0,checks:5})
    console.log('Phone reply: absent, wrong author, nested and duplicate held; exact reply confirmed, no input, sends or charges')
  } else {
    for (const action of ['generate', 'approve', 'execute']) await act(action)
    if (web) {
      const before = await detail()
      const request = await send({ path: '/worker/takeover-if-idle', body: { worker } })
      assert.equal(request.needs_confirmation, true)
      assert.equal((await detail()).revision, before.revision)
      const control = active => send({ path: '/worker/takeover', body: { worker, active } })
      assert.equal((await control(true)).held, true)
      manual = true
      assert.equal((await control(false)).held, false)
    } else {
      const id = randomUUID()
      const control = body => send({ path: '/workspaces/phone-control', body })
      assert.equal((await control({ ...scope, id, action: 'pause' })).state, 'held')
      manual = true
      assert.equal((await control({ id, action: 'release' })).state, 'released')
    }
    assert.equal((await poll()).command, null)
    await send({ tick: true })
    assert.equal((await poll()).command, null)
    const pending = await detail()
    assert.equal(pending.flow_state, 'verify')
    assert.equal(web ? pending.web_recheck : pending.phone_recheck, true)
    assert.equal(pending.can_retry, false)
    for (const operation of ['execute', 'retry_review']) {
      await send({ path, body: { operation, revision: pending.revision } }, 409)
    }
    await act('verify_review')
    const result = await readBack()
    assert.equal(result.state, 'confirmed', JSON.stringify(result))
    assert.deepEqual(requests, [url, url])
    assert.equal((await detail()).state, 'handled')
    assert.deepEqual(await send({ inspect: true }), { permits: 0, charges: 1, checks: 1 })
    console.log(web ? 'Web' : 'Phone', 'handover: stale approval fenced after restart, one read, no input or writes, original reply confirmed')
  }
} finally {
  child.stdin.end()
  await new Promise(resolve => child.exitCode === null ? child.once('exit', resolve) : resolve())
  await browser?.close()
  await rm(home, { recursive: true, force: true })
}
