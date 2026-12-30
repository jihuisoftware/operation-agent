/** Two actual scheduler slots, private worker routes and offline Chrome. No user profile or live traffic. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'
import { build } from 'esbuild'

const root = fileURLToPath(new URL('../../', import.meta.url))
const desktop = path.join(root, 'apps/desktop')
const bundle = await build({
  stdin: {
    contents: [
      "export * from './src/plugins/operations/browser-command'",
      "export * from './src/plugins/operations/site-login'",
      "export * from './src/plugins/operations/write-session'"
    ].join('\n'),
    resolveDir: desktop
  },
  alias: { '@hermes/plugin-sdk': path.join(desktop, 'electron/login-diagnostic-data.ts') },
  bundle: true,
  minify: true,
  format: 'esm',
  platform: 'node',
  target: 'node22',
  write: false
})
const { runBrowserCommand, notificationPage, readSiteLogin, withAttempt } = await import(
  'data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64')
)

const program = `
import json,sys
from datetime import datetime,timedelta
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI,Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard import workspace_api,worker_api,browser_api,plan_api,message_api
from plugins.operations import messages,runtime,manual_platforms,scheduled_inboxes
from plugins.operations.policy import local_day
from plugins.operations.store import Store
from tests.plugins.operations_support import record_agent_requests
from pytest import MonkeyPatch
requests=record_agent_requests(MonkeyPatch(),lambda _:{"reply":"多谢你的建议。"})
app=FastAPI()
for router in (workspace_api.router,worker_api.router,browser_api.router,plan_api.router,message_api.router):
    app.include_router(router,dependencies=[Depends(workspace_api.scope_dependency)])
store=Store()
s=store.scope
params=dict(business_id=s["business_id"],topic_id=s["id"])
site=manual_platforms.change(store.workspace,dict(action="add_platform",business_id=s["business_id"],
    account_id=s["account"],name="读者社区",url="https://reader.example/"))["manual_platforms"][0]["id"]
sites=["wechat","bilibili","douyin","weibo",site]
workspace_api.save_pull_platforms(dict(platforms=sites))
print(json.dumps(dict(account=s["account"],site=site)))
with TestClient(app) as client, ThreadPoolExecutor(1) as scheduler:
    for line in sys.stdin:
        data=json.loads(line)
        if "start" in data:
            if not data["start"]:
                version,policy=store.policy()
                with store.connection() as db:
                    options=scheduled_inboxes.options(store,db)
                policy.update(topic="读者留言",goal="跨站收件",enabled=True,receive_reactions=False,
                    inbox_drafts=[site,"wechat","douyin"],notification_platforms=["weibo"],scheduled_inboxes={r["site"]:r["binding"] for r in options})
                assert set(policy["scheduled_inboxes"])==set(sites),options
                policy["modules"]["dm"]=True
                store.configure(policy,version)
            when=datetime.fromisoformat(local_day(policy)+"T10:00:00+08:00")+timedelta(hours=3*data["start"])
            future=scheduler.submit(runtime.tick,Store(),when,scheduled=True)
            print(json.dumps([200,True]))
        elif "ids" in data:
            ids={}
            for key in sites:
                items=messages.listing(store,account_view=True,platform=key)["items"]
                ids[key]=next(i["id"] for i in items if "读者评论" in i["text"])
            print(json.dumps([200,ids]))
        elif "ledger" in data:
            with store.connection() as db:
                permits=db.execute("SELECT count(*) FROM write_permits").fetchone()[0]
                charges=db.execute("SELECT count(*) FROM directory.charges WHERE kind='reply'").fetchone()[0]
            print(json.dumps([200,[permits,charges]]))
        elif "join" in data:
            future.result(timeout=50)
            print(json.dumps([200,True]))
        elif "finish" in data:
            with store.connection() as db:
                row=db.execute("SELECT state,detail FROM runs WHERE stage='dm' ORDER BY rowid DESC LIMIT 1").fetchone()
                assert row and row["state"]=="completed",dict(row) if row else None
                assert not db.execute("SELECT 1 FROM actions").fetchone()
            assert len(requests)==3,len(requests)
            for request in requests:
                assert json.loads(request[-1]["content"])=={"comment":"读者评论","fact":""}
            for key in policy["inbox_drafts"]:
                item,=messages.listing(store,account_view=True,platform=key)["items"]
                assert item["draft_state"]=="suggested" and not item.get("flow_state")
                offer=messages.detail(store,item["id"],account_view=True)["site_reply"]
                assert offer.get("text")=="多谢你的建议。",(key,offer.get("state"),offer.get("reason"))
            counts={key:messages.listing(store,account_view=True,platform=key)["total"] for key in sites}
            print(json.dumps([200,dict(detail=row["detail"],counts=counts)]))
        else:
            response=client.request("POST" if "body" in data else "GET",data["path"],params=params,json=data.get("body"))
            print(json.dumps([response.status_code,response.json()]))
`
const profiles = {
  'mp.weixin.qq.com':
    '<div class="weui-desktop-account"><span class="weui-desktop-account__nickname">读者中心</span><span class="weui-desktop-account__original">gh_a123456789ab</span><a>退出登录</a></div>',
  'www.douyin.com': '<header><a href="/user/author">我的主页</a></header>',
  'reader.example': '<nav><a href="/u/author">我</a></nav>',
  'weibo.com':
    '<header><a href="/u/123">我的主页</a></header><nav><a href="/comment/inbox">评论</a><a href="/at/weibo">提到我的</a><a href="/like/inbox">赞</a></nav>'
}
function html(url) {
  if (['www.bilibili.com', 'message.bilibili.com'].includes(url.hostname)) {
    return (
      '<div class="bili-header__bar"><div class="header-avatar-wrap"><a href="https://space.bilibili.com/123">我</a></div></div>' +
      ['reply', 'at']
        .map(
          route =>
            '<div class="' +
            route +
            '-list"><div class="interaction-item" data-id="1"><span class="interaction-item__action">回复我的评论</span><span class="interaction-item__msg">' +
            (route === 'reply' ? '读者评论' : '提及') +
            '</span><span class="interaction-item__time">2026-12-29 11:00</span></div></div>'
        )
        .join('')
    )
  }
  assert.ok(Object.hasOwn(profiles, url.hostname))
  if (url.hostname === 'weibo.com')
    return (
      profiles[url.hostname] +
      '<main><div data-notification-id="' +
      (url.pathname === '/comment/inbox' ? '1' : '2') +
      '"><span data-comment-text>' +
      (url.pathname === '/comment/inbox' ? '读者评论' : '提及') +
      '</span></div></main>'
    )
  return (
    profiles[url.hostname] +
    '<div data-notification-list><div data-notification-type="reply" data-notification-id="1"><span data-comment-text>读者评论</span></div><div data-notification-type="dm" data-notification-id="2">私信</div></div>'
  )
}
const home = await mkdtemp(path.join(tmpdir(), 'operations-scheduled-inboxes-'))
const child = spawn(process.env.HERMES_PYTHON, ['-u', '-c', program], {
  cwd: root,
  stdio: ['pipe', 'pipe', 'inherit'],
  env: { PATH: process.env.PATH, HOME: home, HERMES_HOME: home, HERMES_RUNTIME_DIR: home, PYTHONDONTWRITEBYTECODE: '1' }
})
const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
const receive = async () => JSON.parse((await lines.next()).value)
async function send(data) {
  child.stdin.write(JSON.stringify(data) + '\n')
  const [code, result] = await receive()
  assert.equal(code, 200, JSON.stringify(result))
  return result
}
const api = (path, body) => {
  if (path === '/worker/ack' && body.result?.error)
    console.error('worker error', body.result.error, body.result.error_code)
  return send({ path, body })
}
let browser
try {
  const scope = await receive()
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  const context = await browser.newContext({ offline: true, serviceWorkers: 'block' })
  const writes = []
  await context.route('**/*', route => {
    if (route.request().method() !== 'GET') {
      writes.push(route.request().method())
      return route.abort()
    }
    return route.fulfill({ contentType: 'text/html;charset=utf-8', body: html(new URL(route.request().url())) })
  })
  await context.exposeFunction('recordWrite', type => writes.push(type))
  await context.addInitScript(() => {
    for (const type of ['input', 'submit']) document.addEventListener(type, () => window.recordWrite(type))
  })
  const worker = 'reader'
  const poll = () =>
    api('/workspaces/worker/poll', {
      account_id: scope.account,
      worker,
      web_protocol: 1,
      read_protocol: 2,
      site_reply_protocol: 1,
      write_protocol: 1
    })
  await poll()
  const guests = {}
  async function refreshLogin(site) {
    const guest = guests[site]
    const { state, account_id } = await readSiteLogin(guest, site, new URL(guest.getURL()).origin)
    assert.ok(state === 'logged_in' && account_id, site)
    await api('/platforms/observe', { platform: site, worker, state, account_id, manual: true })
  }
  for (const [site, host] of Object.entries({
    wechat: 'mp.weixin.qq.com',
    douyin: 'www.douyin.com',
    bilibili: 'www.bilibili.com',
    weibo: 'weibo.com',
    [scope.site]: 'reader.example'
  })) {
    const page = await context.newPage()
    const origin = 'https://' + host
    await page.goto(origin)
    const guest = Object.assign(new EventTarget(), {
      get isConnected() {
        return !page.isClosed()
      },
      getURL: () => page.url(),
      isLoadingMainFrame: () => false,
      loadURL: async url => {
        await page.goto(url)
        guest.dispatchEvent(new Event('did-stop-loading'))
      },
      executeJavaScript: source => page.evaluate(source)
    })
    guests[site] = guest
    await refreshLogin(site)
  }
  for (const start of [0, 1]) {
    await send({ start })
    const seen = new Set()
    const end = Date.now() + 45000
    while (seen.size < 5 && Date.now() < end) {
      const { command } = await poll()
      if (!command) {
        await sleep(100)
        continue
      }
      assert.equal(command.intent, 'notifications.read')
      const platform = notificationPage(command)
      assert.ok(!seen.has(platform))
      seen.add(platform)
      const result = await runBrowserCommand(
        command,
        guests[platform],
        api,
        worker,
        { current: {} },
        sleep,
        () => assert.fail('replaced ' + platform),
        () => true
      )
      assert.ok(!result.error, platform + ' ' + result.error)
    }
    assert.equal(seen.size, 5)
    await send({ join: true })
    await poll()
    await refreshLogin(scope.site)
    const { detail, counts } = await send({ finish: true })
    assert.deepEqual(counts, { wechat: 1, douyin: 1, bilibili: 2, weibo: 2, [scope.site]: 1 })
    assert.deepEqual(writes, [])
    console.log(detail)
  }
  if (process.argv.includes('--reply')) {
    const ids = await send({ ids: true })
    for (const site of [scope.site, 'douyin', 'wechat', 'weibo', 'bilibili']) {
      await poll()
      await refreshLogin(site)
      const route = '/messages/' + ids[site]
      let draft = await api(route)
      const review = async (row, operation, extra) =>
        api(route, { operation, review: row.site_reply.review, revision: row.revision, ...extra })
      if (draft.site_reply.state === 'available') {
        await review(draft, 'site_suggest', { fact: '', confirmed: true })
        draft = await api(route)
      }
      await review(draft, 'site_review', { text: '收到，感谢反馈！' })
      const ready = await api(route)
      assert.ok(ready.site_reply.can_send)
      const guest = guests[site]
      if (site === 'weibo') await guest.loadURL('https://weibo.com/comment/inbox')
      if (site === 'bilibili') await guest.loadURL('https://message.bilibili.com/#/reply')
      await guest.executeJavaScript(`(() => {
        const row = document.querySelector('[data-notification-id="1"],.reply-list .interaction-item')
        row.insertAdjacentHTML('beforeend','<textarea aria-label="回复"></textarea><button type="button">发送回复</button>')
        row.querySelector('button').onclick = () => {
          window.recordWrite('reply')
          const response = document.createElement('div')
          response.dataset.replyId = 'r1'
          response.dataset.authorId = location.hostname==='mp.weixin.qq.com' ? 'gh_a123456789ab' : location.hostname==='weibo.com' || location.hostname==='message.bilibili.com' ? '123':'author'
          response.innerHTML = '<span data-reply-text></span>'
          response.firstChild.textContent = row.querySelector('textarea').value
          row.append(response)
        }
      })()`)
      await review(ready, 'site_send', { confirmed: true })
      const run = async (verify, lose = false) => {
        const { command } = await poll()
        assert.equal(command.intent, verify ? 'site.verify' : 'site.reply')
        assert.equal(notificationPage(command), site)
        const power = {
          begin: async () => ({}),
          phase: async () => {},
          interrupted: async () => null,
          finish: async () => {},
          abandon: async () => {}
        }
        const bound = async (name, body) => {
          if (lose && name === '/worker/ack') {
            assert.equal(body.result.state, 'confirmed')
            body = { ...body, result: { state: 'unknown', submitted: true } }
          }
          return api(name, withAttempt(command, name, body))
        }
        const result = await runBrowserCommand(
          command,
          guest,
          bound,
          worker,
          { current: {} },
          sleep,
          () => assert.fail('replaced'),
          () => true,
          power
        )
        assert.equal(result.state, 'confirmed', JSON.stringify(result))
      }
      await run(false, site === 'douyin')
      if (site === 'douyin') {
        const unknown = await api(route)
        assert.equal(unknown.site_delivery.state, 'unknown')
        await api(route, { operation: 'site_verify', revision: unknown.revision })
        await run(true)
      }
      const done = await api(route)
      assert.equal(done.site_delivery.state, 'confirmed')
      assert.equal(done.reply, '收到，感谢反馈！')
    }
    assert.deepEqual(writes, Array(5).fill(['input', 'reply']).flat())
    assert.deepEqual(await send({ ledger: true }), [5, 5])
    const checked = await api('/platforms/task-checks')
    for (const site of Object.keys(guests)) {
      const row = checked.platforms.find(item => item.site === site)
      assert.equal(row.inbox, 'selected')
      const states = Object.fromEntries(row.receipts.map(r => [r.intent, r.state]))
      assert.equal(states['notifications.read'], 'read', site)
      assert.equal(states['site.reply'], site === 'douyin' ? 'unknown' : 'confirmed', site)
      if (site === 'douyin') assert.equal(states['site.verify'], 'confirmed')
    }
    assert.deepEqual(await send({ ledger: true }), [5, 5])
    console.log('PASS · 五站分别一次提交、一次扣额，丢失回执后只读核对')
  }
} finally {
  child.stdin.end()
  if (child.exitCode === null) child.kill()
  await browser?.close()
  await rm(home, { recursive: true, force: true })
}
