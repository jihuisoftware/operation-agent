/** T07: synthesized web markup and test account, real share activity, provider and store. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'
import { dualSession, emulator } from './emulator.mjs'
import { lostReceipts } from './lost-receipts.mjs'
import { shareComment } from './share-comment.mjs'

const [sdk, apk] = process.argv.slice(2)
const reportPhoneReply = process.argv.includes('--phone-reply')
const assignPhoneReply = process.argv.includes('--assign-reply')
const previewReply = process.argv.includes('--reply-preview')
const editedReply = process.argv.includes('--edited-reply')
if (process.argv.includes('--lost-web-check')) assert.ok(editedReply, 'Use --edited-reply to lose a comparison receipt')
const dailyReply = process.argv.includes('--daily-reply-report')
if (dailyReply) assert.ok(previewReply, 'A report rehearsal needs --reply-preview')
if (editedReply) assert.ok(assignPhoneReply, 'Use an assigned test phone')
const dropReceipt = process.argv.includes('--drop-display-receipt')
const loseReceiptAck = process.argv.includes('--lose-display-ack')
if (dropReceipt || loseReceiptAck) assert.ok(previewReply && dropReceipt !== loseReceiptAck, 'Use one display fault with --reply-preview')
if (previewReply) assert.ok(assignPhoneReply, 'Select an original phone first')
if (assignPhoneReply) assert.ok(reportPhoneReply, 'Use --phone-reply with --assign-reply')
if (reportPhoneReply) assert.ok(process.argv.includes('--dual-phone'), 'Use two test phones for the shared reply')
const active = 'org.operations.inbox'
const root = fileURLToPath(new URL('../../../', import.meta.url))
const temp = await mkdtemp(path.join(tmpdir(), 'inbox-emulator-'))
const first = await emulator(sdk, apk, active, temp)
const peer = process.argv.includes('--dual-phone') ? await emulator(sdk, apk, active, temp, false, true) : null
const { usbRequest, sha, adb, tap, serial } = first
const session = peer ? await dualSession(first, peer, temp) : first.session
const bundle = await build({
  stdin: { contents: "export * from './notification-row'; export * from './reviewed-notification-page'",
    resolveDir: path.join(root, 'apps/desktop/src/plugins/operations') },
  bundle: true, format: 'esm', platform: 'node', target: 'node22', write: false
})
const { readNotificationRow, reviewedRow } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
globalThis.location = new URL('https://www.xiaohongshu.com/notification')
const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', `
import json, sys
from fastapi import FastAPI, Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard.workspace_api import scope_dependency, router as workspace
from plugins.operations.dashboard.message_api import router
from plugins.operations.dashboard import worker_api,browser_api
from plugins.operations.workspaces import Workspaces
from plugins.operations import login_status, messages, message_review, workflow
from plugins.operations.notification_intake import _normalize
app = FastAPI()
app.include_router(router, prefix='/api/plugins/operations', dependencies=[Depends(scope_dependency)])
app.include_router(workspace, prefix='/api/plugins/operations', dependencies=[Depends(scope_dependency)])
for routes in (worker_api.router,browser_api.router):
    app.include_router(routes,prefix='/api/plugins/operations',dependencies=[Depends(scope_dependency)])
store=Workspaces().store()
scope=store.scope
version,policy=store.policy()
policy.update(enabled=True,paused=False,topic="公开评论",goal="收件",receive={"reply":True,"dm":False,"follow":False})
policy["modules"].update(dm=True)
store.configure(policy,version)
store.claim("web",busy=True)
login_status.observe(store,dict(platform="xiaohongshu",state="logged_in",worker="web",account_id="fixture"))
workflow.generate=lambda *args: dict(actions=["reply"],reply="演示答复",reason="合成通知")
print(json.dumps(dict(business=scope["business_id"],topic=scope["id"],account=scope["account"],epoch=scope["run_epoch"])))
with TestClient(app) as client:
    for line in sys.stdin:
        req=json.loads(line)
        if "switch" in req:
            other=store.workspace.create("撤回前切换" if req["switch"] == "withdraw" else "窗口切换",business=scope["business_id"])
            for selected in (other,dict(business_id=scope["business_id"],topic_id=scope["id"])):
                client.put("/api/plugins/operations/workspaces/selection",json=selected).raise_for_status()
            print(json.dumps([200,True]))
        elif "checkEmpty" in req:
            with store.connection() as db:
                for table in ("directory.phone_comment_events","directory.phone_comment_refs","commands","actions"):
                    assert not db.execute("SELECT 1 FROM "+table).fetchone()
            print(json.dumps([200,True]))
        elif "web" in req:
            items=_normalize("reply",[req["web"]])
            messages.read_items(store,"reply","fixture",items,auto=False,day="2026-12-19")
            print(json.dumps([200,True]))
        elif "leads" in req:
            reply=client.get("/api/plugins/operations/messages/phone-observations",
                             params=dict(business_id=scope["business_id"],topic_id=scope["id"]))
            print(json.dumps([reply.status_code,reply.json()]))
        elif "results" in req:
            rows=messages.listing(store)["items"]
            details=[messages.detail(store,r["id"])["observations"] for r in rows]
            with store.connection() as db:
                assert not db.execute("SELECT 1 FROM commands WHERE json_extract(payload,'$.verify_only') IS NOT 1").fetchone()
            print(json.dumps([200,details]))
        elif "original" in req:
            reply=client.get("/api/plugins/operations/messages/"+req["original"],
                             params=dict(business_id=scope["business_id"],topic_id=scope["id"]))
            print(json.dumps([reply.status_code,reply.json()]))
        elif "daily" in req:
            from plugins.operations.execution.quality import report
            from plugins.operations.policy import local_day
            from plugins.operations.report import daily_report
            from plugins.operations.report_reader import reader
            if req["daily"] == "start":
                day=local_day(store.policy()[1])
                initial=daily_report(store,day)
                current=report(store,day)["phone_replies"]
                assert initial["phone_replies"] == current["activity"]
                assert current["pending"]["total"] == 1
            else:
                assert daily_report(store,day)["markdown"] == initial["markdown"]
                current=report(store,day)["phone_replies"]
                revised=daily_report(store,day,revision_id="after-receipt")
                assert revised["phone_replies"] == current["activity"]
                shown=reader(store,record=initial["id"])["report"]["markdown"]
                assert shown.startswith(initial["markdown"]) and shown.count("补充手机回复记录")==1
                assert "editedReply426" not in shown and "演示答复" not in shown
                assert current["pending"]["total"] == 0
            print(json.dumps([200,current["activity"]]))
        elif "closed" in req:
            row=messages.detail(store,req["closed"])
            assert row["state"]=="handled" and not row["receipt"] and not row.get("phone_reply")
            assert sum(step["event"] in ("phone_reply","phone_reply_verified") for step in row["history"])==1
            try:
                message_review.decide(store,row["id"],dict(operation="generate",revision=row["revision"]))
            except messages.Conflict:
                pass
            else:
                raise AssertionError("A reported phone reply was reopened")
            with store.connection() as db:
                assert not db.execute("SELECT 1 FROM commands WHERE json_extract(payload,'$.verify_only') IS NOT 1 UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
                assert not db.execute("SELECT 1 FROM directory.charges WHERE kind='reply'").fetchone()
            print(json.dumps([200,True]))
        elif "approveOnly" in req:
            ident=req["approveOnly"]
            for op in ("generate","approve"):
                revision=messages.detail(store,ident)["revision"]
                message_review.decide(store,ident,dict(operation=op,revision=revision))
            print(json.dumps([200,messages.detail(store,ident)["phone_reply"]]))
        elif "approve" in req:
            row,=[m for m in messages.listing(store)["items"] if m["target"]==req["approve"]]
            for op in ("generate","approve","execute"):
                revision=messages.detail(store,row["id"])["revision"]
                message_review.decide(store,row["id"],dict(operation=op,revision=revision))
            command=store.claim("web")
            assert command["kind"]=="message_review" and store.claim("other") is None
            message_review.check_execution(store,command["id"],"web",submitting=True)
            print(json.dumps([200,command]))
        elif "ack" in req:
            store.acknowledge(req["ack"],"web",dict(state="confirmed",verified={"reply":"合成页面原评论已显示回复"}))
            assert store.claim("other") is None
            print(json.dumps([200,True]))
        else:
            reply=client.post(req["path"],json=req["body"])
            print(json.dumps([reply.status_code,reply.json()]))
`], { cwd: root, env: { PATH: process.env.PATH, HOME: temp, HERMES_HOME: temp, HERMES_RUNTIME_DIR: temp, PYTHONDONTWRITEBYTECODE: '1' },
  stdio: ['pipe', 'pipe', 'inherit'] })
const lines = createInterface({ input: python.stdout })[Symbol.asyncIterator]()
const receive = async () => JSON.parse((await lines.next()).value)
async function request(data, expected = 200) {
  python.stdin.write(JSON.stringify(data) + '\n')
  const [status, result] = await receive()
  assert.equal(status, expected, JSON.stringify(result))
  return result
}
const receipts = lostReceipts()
let switching = process.argv.includes('--switch-review')
const rejected = []
let allowPreview = false
const replyCalls = []
const sources = new Set()
const caller = {
  id: 42, current: () => true, confirm: async () => true,
  confirmDraft: async review => {
    assert.equal(review.digest, sha)
    assert.equal(review.reply, true)
    assert.match(review.title, /fixture.*comment1/)
    assert.doesNotMatch(JSON.stringify(review), /演示答复/)
    return allowPreview
  },
  confirmReference: async review => {
    if (switching && review.post) await request({ switch: true })
    return review.digest === sha && review.principal === 'fixture'
  },
  dispatch: async (req, connection) => {
    assert.equal(connection, 'local')
    assert.ok(!JSON.stringify(req).includes(serial))
    if (peer) assert.ok(!JSON.stringify(req).includes(peer.serial))
    assert.doesNotMatch(JSON.stringify(req), /https:|SECRET|xsec_token|editedReply426/)
    if (req.body.action.startsWith('reply_')) {
      if (req.body.action === 'reply_prepare') {
        assert.equal(sources.size, 2)
        const other = [...sources].find(alias => alias !== req.body.device)
        assert.ok(other && sources.has(req.body.device))
        await request({...req,body:{...req.body,device:other}},400)
      }
      replyCalls.push(req.body.action)
      if (req.body.action === 'reply_receipt' && replyCalls.filter(a => a === 'reply_receipt').length === 1) {
        if (dropReceipt) throw new Error('Simulated interruption before delivery of the receipt')
        if (loseReceiptAck) {
          assert.equal((await request(req)).state, 'displayed')
          throw new Error('Simulated loss of an accepted receipt response')
        }
      }
      return request(req)
    }
    if (switching && req.body.action !== 'prepare') {
      python.stdin.write(JSON.stringify(req) + '\n')
      const [code, result] = await receive()
      assert.equal(code, 400)
      assert.match(result.detail, /重新核对手机操作/)
      rejected.push(req.body.action)
      throw new Error('Stale review')
    }
    if (req.body.action === 'receive' && req.body.comment === 'comment1') sources.add(req.body.device)
    return receipts.deliver(req, await request(req))
  }
}
const invoke = async (action, fields = {}) => {
  const input = usbRequest({ connectionId: 'local', profile: 'lab', action, ...fields })
  assert.ok(input)
  const result = await session.invoke(caller, input)
  assert.notEqual(result.kind, 'error', JSON.stringify(result))
  return result
}
const share = (post, comment, phone = first, actual = '') => shareComment(phone, post, comment, actual)

function checkLabel(response, row) {
  assert.ok(response.message.includes('手机 ' + row.phone + ' · 线索 ' + row.sequence))
}

async function assign(path, message, offer, keep, remove) {
  const send = (action, review, code = 200) => request({ path, body: { action, message, review } }, code)
  const choice = (current, ref) => current.choices.find(item => item.sequence === ref.sequence && item.phone === ref.phone)
  const original = () => request({ original: message })
  await send('assign_reply', choice(offer, keep).review)
  await send('assign_reply', choice(offer, remove).review, 400)
  const held = await original()
  assert.equal(held.phone_reply.assigned.phone, keep.phone)
  assert.equal(held.flow_state, 'tracking')
  await send('return_reply', held.phone_reply.assigned.review)
  const returned = await original()
  assert.equal(returned.state, 'phone_returned')
  assert.equal(returned.flow_state, 'generate')
  const next = previewReply ? await request({approveOnly:message}) : returned.phone_reply
  await send('assign_reply', choice(next, remove).review)
  const linked = (await request({ leads: true })).items
  assert.deepEqual(linked.map(item => item.reply_phone), [remove.phone, remove.phone])
  console.log('Competing assignment denied, returned without dispatch, both sources show the new phone')
}

async function displayReply(scope, ticket, message) {
  const query = new URLSearchParams({business_id:scope.business, topic_id:scope.topic})
  const list = () => request({ path:'/api/plugins/operations/workspaces/phone-draft?' + query,
    body:{action:'reply_list',account:scope.account,epoch:scope.epoch} })
  const [card] = (await list()).items
  assert.equal(card.id, message)
  assert.doesNotMatch(JSON.stringify(card), /演示答复/)
  const {adb,controls,tap} = peer
  await adb('shell','am','start','-W','-S','-n',active + '/.ShareActivity')
  await controls()
  await tap('在手机预览电脑稿件')
  await delay(500)
  await controls()
  await tap('仅预览评论回复 · 90 秒')
  await delay(300)
  const slot = () => adb('exec-out','content','query','--user','0','--uri','content://org.operations.inbox.reference/draft')
  assert.match(await slot(), /reference=reply1\..*\.ready$/)
  const send = () => invoke('draft',{ticket,scope,draft:{id:card.id,revision:card.revision,reply:true}})
  assert.match((await send()).message, /取消/)
  assert.match(await slot(), /\.ready$/)
  allowPreview = true
  assert.match((await send()).message, dropReceipt ? /未确认显示回执/ : /已核对.*显示回执/)
  const expected = ['reply_prepare','reply_prepare','reply_read','reply_receipt']
  if (dropReceipt || loseReceiptAck) expected.push('reply_probe')
  assert.deepEqual(replyCalls, expected)
  const displayed = await slot()
  assert.match(displayed, /\.([0-9a-f]{64})$/)
  if (dropReceipt) {
    const [pending] = (await list()).pending
    assert.equal(pending.id, card.id)
    assert.equal((await request({original:message})).phone_reply.assigned.displayed, false)
    const check = () => invoke('draft',{ticket,scope,draft:{id:pending.id,revision:pending.revision,reply:true,receipt:true}})
    allowPreview = false
    assert.match((await check()).message, /取消/)
    allowPreview = true
    assert.match((await check()).message, /已核对.*显示回执/)
    assert.deepEqual(replyCalls, [...expected, 'reply_probe','reply_probe','reply_receipt'])
    assert.equal(await slot(), displayed)
  }
  const view = await controls()
  assert.match(view, /演示答复/)
  assert.doesNotMatch(view, /确认将全文|修改建议|合成通知/)
  assert.equal((await list()).items.length, 0)
  const assigned = (await request({original:message})).phone_reply.assigned
  assert.equal(assigned.previewed, true)
  assert.equal(assigned.displayed, true)
  assert.deepEqual((await list()).pending, [])
  assert.equal(replyCalls.filter(a => a === 'reply_read').length, 1)
  console.log('Display receipt confirmed; reply text released once', dropReceipt ? 'after a fresh check' : loseReceiptAck ? 'after lost ack' : 'directly')
  assert.equal(assigned.can_return, false)
  await adb('shell','input','keyevent','HOME')
  await delay(450)
  assert.match(await slot(), /reference=closed$/)
  console.log('Unassigned source denied, one authorized reply preview, cancellation retained the slot, focus loss cleared the screen')
}

async function checkPair(scope, ticket, web) {
  const devices = (await invoke('list')).devices
  assert.deepEqual(devices.map(item => item.state), ['occupied', 'device'])
  const other = devices[1].ticket
  await invoke('open', { ticket: other })
  const replies = await Promise.all([ticket, other].map(key => invoke('reference', { scope, ticket: key })))
  for (const reply of replies) assert.match(reply.message, /等待网页/)
  const { items, review } = await request({ leads: true })
  assert.match(review, /^[a-f0-9]{64}$/)
  assert.deepEqual(items.map(row => [row.phone, row.sequence]), [[2, 2], [1, 1]])
  const [keep, remove] = replies.map(reply => items.find(row => reply.message.includes('手机 ' + row.phone + ' · 线索 ' + row.sequence)))
  assert.ok(keep && remove && keep.id !== remove.id)
  await request({ web })
  const [observations] = await request({ results: true })
  assert.deepEqual(observations.map(item => item.surface), ['web', 'android', 'android'])
  assert.deepEqual(observations.slice(1).map(row => [row.phone, row.sequence]), [[1, 1], [2, 2]])
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/messages/phone-observations?' + query
  if (reportPhoneReply) {
    const { items: linked } = await request({ leads: true })
    const message = linked[0].message
    assert.equal(linked[1].message, message)
    const { phone_reply: offer } = await request({ original: message })
    assert.equal(offer.comment, 'comment1')
    if (assignPhoneReply) {
      await assign(path, message, offer, keep, remove)
      if (previewReply) await displayReply(scope, other, message)
      if (dailyReply) assert.deepEqual(await request({daily:'start'}),{
        involved:1,assigned:1,requested:1,displayed:1,returned:1,reported:0,verified:0,input_verified:0,held:1
      })
      if (editedReply) {
        const actual = 'editedReply426'
        await share('post1','comment1',peer,actual)
        const result = await invoke('reference',{scope,ticket:other})
        assert.match(result.message,/只读核对/)
        const { compareActual } = await import('./edited-reply.mjs')
        await compareActual(root,scope,request,message,actual)
      }
    } else {
      const report = { path, body: { action: 'record_reply', message, review: offer.review } }
      assert.deepEqual(await request(report), { state: 'handled', message })
      await request(report, 400)
      assert.deepEqual((await request({ leads: true })).items.map(item => item.reply_state), ['phone', 'phone'])
    }
  }
  const body = { action: 'withdraw', id: remove.id, review }
  await request({ switch: 'withdraw' })
  assert.match((await request({ path, body }, 400)).detail, /重新核对手机操作/)
  const rechecked = await request({ leads: true })
  assert.deepEqual(rechecked.items.map(row => row.id), items.map(row => row.id))
  assert.notEqual(rechecked.review, review)
  assert.equal((await request({ path, body: { ...body, review: rechecked.review } })).state, 'withdrawn')
  await invoke('close', { ticket: other })
  if (!previewReply || editedReply) await peer.tap('停止并清空')
  const remaining = (await request({ leads: true })).items
  assert.equal(remaining.length, 1)
  assert.equal(remaining[0].state, 'linked')
  assert.equal(remaining[0].id, keep.id)
  if (reportPhoneReply) {
    await request({ web })
    if (assignPhoneReply && !editedReply) {
      const message = remaining[0].message
      assert.equal(remaining[0].reply_phone, remove.phone)
      const { phone_reply: offer } = await request({ original: message })
      assert.equal(offer.assigned.phone, remove.phone)
      const report = { path, body: { action: 'record_reply', message, review: offer.review } }
      assert.deepEqual(await request(report), { state: 'handled', message })
      await request(report, 400)
    }
    assert.equal((await request({ leads: true })).items[0].reply_state, editedReply ? 'verified' : 'phone')
    await request({ closed: remaining[0].message })
    if (dailyReply) {
      const verified = Number(editedReply)
      assert.deepEqual(await request({daily:'end'}),{
        involved:1,assigned:1,requested:1,displayed:1,returned:1,reported:1-verified,verified,input_verified:verified,held:0
      })
      console.log('Daily receipts: one unique comment, original unchanged, one supplement, one terminal result', {verified})
    }
    console.log('Two phone sources, one result, repeat sync and withdrawal, zero write commands or charges')
  }
  checkLabel(replies[0], remaining[0])
  console.log('Two phones and one web notification, stale withdrawal blocked, rechecked and withdrawn once')
}

try {
  const scope = await receive()
  const sourcePages = new Map()
  await adb('shell', 'wm', 'density', '160')
  if (peer) await peer.adb('shell', 'wm', 'density', '160')
  if (switching) {
    await share('post0', 'comment0')
    const ticket = (await invoke('list')).devices[0].ticket
    await invoke('open', { ticket })
    const input = usbRequest({ connectionId: 'local', profile: 'lab', action: 'reference', scope, ticket })
    const reply = await session.invoke(caller, input)
    assert.equal(reply.kind, 'error')
    assert.deepEqual(rejected, ['receive', 'receipt'])
    assert.equal(await request({ checkEmpty: true }), true)
    switching = false
    await tap('停止并清空')
    console.log('Topic switched during confirmation: no new phone reference, event, command or reply')
  }
  for (const [post, comment, order] of [['post1', 'comment1', 'phone'], ['post2', 'comment2', 'web'], ['post3', '', 'manual']]) {
    const dom = new JSDOM('<div class="tabs-content-container"><div class="container" note-id="' + post + '" data-comment-id="' + comment + '">' +
      '<div class="user-info"><a href="/user/profile/user">访客</a></div><div class="interaction-hint"><span>评论了你的笔记</span></div>' +
      '<div class="interaction-content">可以介绍一下吗</div></div></div>')
    const web = readNotificationRow(dom.window.document.querySelector('.container'), 'reply')
    if (order === 'manual' && process.argv.includes('--compare')) {
      const row = dom.window.document.querySelector('.container')
      for (const [id, text] of [['choice1', '周日营业吗？'], ['choice2', '晚上几点关门？']]) {
        row.dataset.commentId = id
        row.querySelector('.interaction-content').textContent = text
        await request({ web: readNotificationRow(row, 'reply') })
      }
    }
    if (comment) sourcePages.set(comment, dom.window)
    if (order === 'web') await request({ web })
    const paired = peer && order === 'phone'
    if (paired) await Promise.all([first, peer].map(phone => share(post, comment, phone)))
    else await share(post, comment)
    const ticket = (await invoke('list')).devices[0].ticket
    await invoke('open', { ticket })
    if (paired) await checkPair(scope, ticket, web)
    else {
      const response = await invoke('reference', { scope, ticket })
      assert.match(response.message, order === 'web' ? /已关联/ : order === 'manual' ? /人工核对/ : /等待网页/)
      checkLabel(response, (await request({ leads: true })).items[0])
      console.log(order, response.message)
    }
    await invoke('close', { ticket })
    if (order === 'phone' && !paired) await request({ web })
    await tap('停止并清空')
    assert.equal(await adb('exec-out', 'content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/current'), 'Row: 0 reference=closed')
  }
  receipts.verify(editedReply ? 5 : peer ? 4 : 3)
  if (process.argv.includes('--compare')) {
    const { compare } = await import('./compare.mjs')
    await compare(root, request, scope)
  }
  const rows = await request({ results: true })
  const linked = rows.filter(row => row.length > 1)
  assert.equal(linked.length, 2)
  for (const row of linked) assert.deepEqual(row.map(item => item.surface), ['web', 'android'])
  assert.deepEqual(rows.filter(row => row.length <= 1).map(row => row.map(item => item.surface)),
    process.argv.includes('--compare') ? [['web'], ['web']] : [])
  console.log('Two orders, two messages with two sources each, weak reference isolated; no write before approval.')
  for (const [comment, win] of sourcePages) {
    if (reportPhoneReply && comment === 'comment1') continue
    const { id, payload } = await request({ approve: comment })
    assert.equal(payload.target, comment)
    for (const name of ['document', 'Event', 'HTMLTextAreaElement', 'HTMLInputElement', 'MutationObserver']) {
      globalThis[name] = win[name]
    }
    win.HTMLElement.prototype.getClientRects = () => [{}]
    const row = document.querySelector('.container')
    row.insertAdjacentHTML('beforeend', '<textarea></textarea><button class="send-btn">发送</button>')
    let count = 0
    row.querySelector('button').onclick = () => {
      count++
      assert.equal(row.querySelector('textarea').value, payload.proposal.reply)
      row.insertAdjacentHTML('beforeend', '<div class="my-reply">演示答复</div><span role="status">回复成功</span>')
    }
    const invokeRow = phase => reviewedRow({ ...payload, account: payload.account_id, post: payload.item.note_id,
      key: payload.item.notification_key, reply: payload.proposal.reply }, 'reply', phase, readNotificationRow, () => 'fixture')
    assert.equal(await invokeRow('commit'), true)
    assert.equal(await invokeRow('verify'), true)
    assert.equal(count, 1)
    await request({ ack: id })
    console.log(comment, 'one approved reply in isolated DOM, receipt accepted')
  }
} finally {
  python.stdin.end()
  const code = await new Promise(resolve => python.exitCode === null ? python.once('exit', resolve) : resolve(python.exitCode))
  await adb('shell', 'wm', 'density', 'reset')
  if (peer) await peer.adb('shell', 'wm', 'density', 'reset')
  await rm(temp, { recursive: true, force: true })
  assert.equal(code, 0)
}
