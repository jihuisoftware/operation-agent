/** Real private queue and minified worker, with all six editor sites intercepted in offline Chrome. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { chromium } from '@playwright/test'
import { build } from 'esbuild'

import { clipBytes, editor, sampleSites } from './distribution-pages.mjs'

const root = fileURLToPath(new URL('../../', import.meta.url))
const desktop = path.join(root, 'apps/desktop')
const bundle = await build({
  stdin: {
    contents: ['browser-command', 'site-login', 'write-session', 'site-publisher-page', 'login-page']
      .map(file => "export * from './src/plugins/operations/" + file + "'")
      .join('\n'),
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
const {
  runBrowserCommand,
  notificationPage,
  readSiteLogin,
  withAttempt,
  publicationPage,
  inspectLoginPage,
  inspectSiteLogin
} = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const program = `
import sys,json
from urllib.parse import parse_qsl
from fastapi import FastAPI,Depends
from starlette.testclient import TestClient
from plugins.operations.dashboard import workspace_api,worker_api,browser_api,content_api
from plugins.operations.store import Store
from evals.operations_platforms.distribution_sample import seed
app=FastAPI()
for module in (workspace_api,worker_api,browser_api,content_api):
    app.include_router(module.router,dependencies=[Depends(workspace_api.scope_dependency)])
store=Store()
s=store.scope
params=dict(business_id=s["business_id"],topic_id=s["id"])
site,image=seed(store)
print(json.dumps(dict(account=s["account"],site=site,image=image)))
with TestClient(app) as client:
    for line in sys.stdin:
        data=json.loads(line)
        if data["path"]=="recovery_tick":
            from plugins.operations import runtime
            from datetime import datetime
            runtime.tick(Store(),datetime.fromisoformat(data["body"]["when"]),scheduled=True)
            print(json.dumps([200,True]))
        elif data["path"]=="ledger":
            with store.connection() as db:
                proof=dict(permits=db.execute("SELECT count(*) FROM write_permits").fetchone()[0],
                    charges=db.execute("SELECT count(*) FROM directory.charges WHERE kind='publish'").fetchone()[0],
                    clips=db.execute("SELECT count(*) FROM site_clips").fetchone()[0],
                    samples=db.execute("SELECT count(*) FROM objects WHERE kind='metric'").fetchone()[0])
                print(json.dumps([200,proof]))
        else:
            path,_,query=data["path"].partition("?")
            response=client.request("POST" if "body" in data else "GET",path,params={**dict(parse_qsl(query)),**params},json=data.get("body"))
            print(json.dumps([response.status_code,response.json()]))
`
const home = await mkdtemp(path.join(tmpdir(), 'site-publications-'))
const child = spawn(process.env.HERMES_PYTHON, ['-u', '-c', program], {
  cwd: root,
  stdio: ['pipe', 'pipe', 'inherit'],
  env: { PATH: process.env.PATH, HOME: home, HERMES_HOME: home, HERMES_RUNTIME_DIR: home, PYTHONDONTWRITEBYTECODE: '1' }
})
const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
async function receive() {
  const line = await lines.next()
  assert.ok(!line.done, 'isolated worker exited')
  return JSON.parse(line.value)
}
async function api(path, body) {
  child.stdin.write(JSON.stringify({ path, body }) + '\n')
  const [status, data] = await receive()
  assert.equal(status, 200, path + ' ' + JSON.stringify(data).slice(0, 150))
  return data
}
let browser
try {
  const scope = await receive()
  const clip = clipBytes(process.argv[2] || 'ffmpeg')
  const video = {
    authorized: true,
    name: 'tea.mp4',
    data: clip.toString('base64'),
    sha256: createHash('sha256').update(clip).digest('hex')
  }
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  const context = await browser.newContext({ offline: true, serviceWorkers: 'block' })
  const sites = sampleSites(scope.site)
  const worker = 'web'
  const poll = (protocol = true) =>
    api('/workspaces/worker/poll', {
      worker,
      account_id: scope.account,
      read_protocol: 2,
      write_protocol: 1,
      web_protocol: 1,
      ...(protocol ? { site_publish_protocol: 1, site_editor_protocol: 1 } : {})
    })
  const route = '/content/sample/distribution'
  const guests = {}
  const requests = []
  await poll()
  for (const [site, [host, actor, profile]] of Object.entries(sites)) {
    const page = await context.newPage()
    const url = 'https://' + host
    const rich = ['zhihu', 'wechat', scope.site].includes(site)
    await page.route('**/*', request => {
      const req = request.request()
      requests.push([req.method(), req.url()])
      if (req.method() !== 'GET' || new URL(req.url()).origin !== url) return request.abort()
      const home = req.url() === url + '/'
      return request.fulfill({
        contentType: 'text/html;charset=utf-8',
        body: home ? profile + '<nav><a href="/new">写文章</a></nav>' : editor(profile, actor, rich, site === 'douyin')
      })
    })
    await page.goto(url + '/')
    const guest = Object.assign(new EventTarget(), {
      isConnected: true,
      getURL: () => page.url(),
      isLoadingMainFrame: () => false,
      executeJavaScript: source => page.evaluate(source),
      loadURL: async href => {
        await page.goto(href)
        guest.dispatchEvent(new Event('did-stop-loading'))
      }
    })
    const login = await readSiteLogin(guest, site, url)
    assert.equal(login.account_id, actor, site)
    await api('/platforms/observe', { worker, platform: site, state: login.state, account_id: actor })
    guests[site] = guest
  }
  const original = guests[scope.site]
  const origin = 'https://reader.example'
  await original.loadURL(origin + '/new')
  const edition = {
    origin,
    platform: scope.site,
    account_id: 'reader',
    title: '春茶',
    body: '测试正文',
    media: [],
    video: ''
  }
  const step = async (phase, extra = {}) =>
    original.executeJavaScript(
      '(' +
        publicationPage.toString() +
        ')(' +
        [
          JSON.stringify({ phase, edition, until: Date.now() + 5000, ...extra }),
          inspectLoginPage.toString(),
          inspectSiteLogin.toString()
        ].join(',') +
        ')'
    )
  const { mark } = await step('locate')
  await original.executeJavaScript('document.querySelector("input").value="手写内容"')
  await assert.rejects(step('fill', { mark, files: [] }), /已有文字/)
  assert.deepEqual(await original.executeJavaScript('window.events'), [])
  await original.loadURL(origin + '/new')
  await assert.rejects(step('fill', { mark, files: [] }), /文档/)
  const fresh = await step('locate')
  await step('fill', { mark: fresh.mark, files: [] })
  await original.executeJavaScript('document.querySelector("input").value="改过的标题"')
  await assert.rejects(step('commit', { mark: fresh.mark }), /不符/)
  await original.executeJavaScript(
    'document.querySelector("input").value="春茶"; document.querySelector("nav a").href="/u/new"'
  )
  await assert.rejects(step('commit', { mark: fresh.mark }), /本人账号/)
  assert.deepEqual(await original.executeJavaScript('window.events'), ['input', 'input'])
  await original.loadURL(origin + '/')
  const initial = await api(route)
  assert.equal(initial.options.length, 6)
  async function inspectSites(video_mode, expected) {
    const targets = Object.fromEntries(initial.options.filter(o => expected[o.site]).map(o => [o.site, o.binding]))
    await api(route, { action: 'inspect', targets, review: initial.review, video_mode })
    assert.equal((await poll(false)).command, null)
    for (const key of Object.keys(targets)) {
      const { command } = await poll()
      const site = notificationPage(command)
      assert.equal(command.intent, 'site.editor.inspect')
      assert.ok(!command.write_attempt)
      assert.ok(!('title' in command.payload || 'body' in command.payload || 'media' in command.payload))
      const before = guests[site].getURL()
      const result = await runBrowserCommand(
        command,
        guests[site],
        api,
        worker,
        { current: {} },
        sleep,
        () => assert.fail('replaced ' + key),
        () => true
      )
      assert.equal(result.editor, expected[site], site + ' ' + JSON.stringify(result))
      assert.equal(guests[site].getURL(), before)
      assert.deepEqual(await guests[site].executeJavaScript('window.events || []'), [])
    }
    const checks = (await api(route)).inspections.filter(i => i.video === video_mode)
    assert.deepEqual(Object.fromEntries(checks.map(i => [i.site, i.state])), expected)
    assert.deepEqual(await api('ledger'), { permits: 0, charges: 0, clips: 0, samples: 0 })
  }
  await guests.douyin.loadURL('https://www.douyin.com/new')
  await original.loadURL(origin + '/new')
  await original.executeJavaScript('document.querySelector("input").value="已有手写标题"')
  await guests.weibo.loadURL('https://weibo.com/new')
  await guests.weibo.executeJavaScript('document.querySelector("input[type=file]").accept=".jpg"')
  await inspectSites(false, { [scope.site]: 'occupied', zhihu: 'entry', douyin: 'upload', weibo: 'upload' })
  await inspectSites(true, { douyin: 'ready' })
  await original.loadURL(origin + '/')
  await guests.weibo.executeJavaScript('document.querySelector("input[type=file]").accept=".png,.jpg"')
  console.log('只读检查已核对入口、预填内容、图片和视频类型，零输入、零扣额')
  for (const withVideo of [false, true]) {
    const targets = Object.fromEntries(
      initial.options.filter(o => (o.site === 'douyin') === withVideo).map(o => [o.site, o.binding])
    )
    await api(route, {
      action: 'approve',
      targets,
      review: initial.review,
      confirmed: true,
      ...(withVideo ? { video, auto_check: true } : {})
    })
  }
  assert.equal((await poll(false)).command, null)
  const seen = new Set()
  async function run(verification = false) {
    const { command } = await poll()
    assert.ok(command)
    const site = notificationPage(command)
    if (!verification) {
      assert.ok(!seen.has(site))
      seen.add(site)
    }
    assert.equal(command.intent, verification ? 'site.publication.verify' : 'site.publish')
    const bound = async (path, body) => {
      if (site === 'douyin' && path === '/worker/ack' && !verification) {
        assert.equal(body.result.state, 'confirmed', JSON.stringify(body.result))
        body = { ...body, result: { state: 'unknown', submitted: true } }
      }
      return api(path, withAttempt(command, path, body))
    }
    const power = {
      begin: async () => ({}),
      phase: async () => {},
      interrupted: async () => null,
      finish: async () => {},
      abandon: async () => {}
    }
    const result = await runBrowserCommand(
      command,
      guests[site],
      bound,
      worker,
      { current: {} },
      sleep,
      () => assert.fail('replaced ' + site),
      () => true,
      power
    )
    assert.equal(result.state, 'confirmed', site + ' ' + JSON.stringify(result))
    assert.deepEqual(await guests[site].executeJavaScript('window.events'), ['input', 'input', 'change', 'publish'])
    assert.deepEqual(result.post.media, [site === 'douyin' ? video.sha256 : scope.image])
    console.log(verification ? '只读核对' : '核实作品', site.startsWith('manual-') ? '自定义网站' : site)
  }
  for (let i = 0; i < 6; i++) await run()
  const pending = (await api(route)).releases.find(r => r.site === 'douyin')
  assert.equal(pending.state, 'unknown')
  assert.ok(pending.reconcile_at)
  const attention = await api('/content/distribution?status=attention')
  assert.equal(attention.total, 1)
  assert.equal(attention.items[0].id, pending.id)
  assert.equal(attention.counts.published, 5)
  assert.ok(!('body' in attention.items[0]))
  await api('recovery_tick', { when: pending.reconcile_at })
  await run(true)
  assert.equal((await api('/content/distribution?status=attention')).total, 0)
  assert.equal((await poll()).command, null)
  const final = await api(route)
  assert.ok(final.releases.every(row => row.state === 'published' && row.counts.likes === 8))
  const checks = await api('/platforms/task-checks')
  for (const site of seen) {
    const item = checks.platforms.find(p => p.site === site)
    assert.ok(item.verified_account && item.distribution)
    const states = Object.fromEntries(item.receipts.map(receipt => [receipt.intent, receipt.state]))
    assert.equal(states['site.publish'], site === 'douyin' ? 'unknown' : 'confirmed')
    if (site === 'douyin') assert.equal(states['site.publication.verify'], 'confirmed')
    if (site === scope.site) assert.equal(states['site.editor.inspect'], 'blocked')
  }
  assert.ok(!JSON.stringify(checks).includes('春茶'))
  assert.deepEqual(await api('ledger'), { permits: 12, charges: 6, clips: 0, samples: 6 })
  assert.ok(requests.every(([method]) => method === 'GET'))
  console.log('PASS · 六站各一份，图片、MP4、普通和富文本输入，公开计数，丢失回执后零重发')
} finally {
  child.stdin.end()
  if (child.exitCode === null) child.kill()
  await browser?.close()
  await rm(home, { recursive: true, force: true })
}
