/** Compile real OperationsWorker components from two revisions and cross them with the private routers. */
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { mkdir, mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'

const root = fileURLToPath(new URL('../../', import.meta.url))
const baseline = '1992246c0c7014377bc097153f0225288217bcbb'
const desktop = 'apps/desktop'
const area = 'src/plugins/operations'
const origin = 'https://operations.invalid'
const platform = 'https://www.xiaohongshu.com'
const note = 'a'.repeat(24)
const resultUrl = platform + '/search_result/' + note + '?xsec_token=fixture'
const home = platform + '/explore'
const search = platform + '/search_result?keyword=coffee'
const notice = platform + '/notification'
const notificationPage = `
  <div class="reds-tabs-list"><div class="reds-tab-item active"><span>评论和@</span></div></div>
  <div class="tabs-content-container"><div class="container" note-id="post1" data-comment-id="c1">
    <div class="user-info"><a href="/user/profile/user">访客</a></div>
    <div class="interaction-hint"><span>评论了你的笔记</span></div>
    <div class="interaction-content">可以介绍一下吗</div>
    <button>回复</button><textarea></textarea><button class="send-btn">发送</button>
  </div></div>
  <script>
    window.sent = []
    document.querySelector('.send-btn').onclick = () => {
      const editor = document.querySelector('textarea')
      window.sent.push(editor.value)
      editor.value = ''
      document.querySelector('.container').insertAdjacentHTML('beforeend',
        '<div class="my-reply">离线答复</div><span role="status">回复成功</span>')
    }
  </script>`

function mount() {
  const create = document.createElement.bind(document)
  document.createElement = (tag, options) => {
    const element = create(tag, options)
    if (tag !== 'webview') return element
    let location = 'https://www.xiaohongshu.com/explore'
    return Object.assign(element, {
      getURL: () => location, isLoadingMainFrame: () => false, canGoBack: () => false,
      executeJavaScript: window.evaluateGuest,
      loadURL: async url => {
        element.dispatchEvent(new Event('did-start-loading'))
        location = await window.navigateGuest(url)
        element.dispatchEvent(new Event('did-stop-loading'))
      }
    })
  }
}

async function renderer(source) {
  const resolveDir = path.join(source, desktop, area)
  const common = { bundle: true, write: false, platform: 'browser', format: 'esm', target: 'chrome125',
    loader: { '.css': 'empty', '.jpg': 'dataurl' },
    nodePaths: [path.join(root, desktop, 'node_modules'), path.join(root, 'node_modules')] }
  const shell = `
    import { atom } from 'nanostores'
    export { useStore as useValue } from '@nanostores/react'
    export { safeLoginDiagnostic } from './electron/login-diagnostic-data'
    const hidden = () => null
    export { hidden as Button, hidden as Checkbox, hidden as Codicon, hidden as ConfirmDialog, hidden as CopyButton,
      hidden as Dialog, hidden as DialogContent, hidden as DialogDescription, hidden as DialogHeader,
      hidden as DialogFooter, hidden as DialogTitle, hidden as Favicon, hidden as Input, hidden as formatTimestamp }
    const requestOwner = atom({ connectionId:'local', profile:'fixture' })
    export const host = {
      state: { requestOwner, gateway:atom('open') },
      activeConnectionId:()=> 'local', paneVisibility:()=>atom(true), notify:()=>{},
      revealPane:()=>{}, openWorkspace:()=>()=>{}
    }`
  const entry = `
    import { createRoot } from 'react-dom/client'
    import { OperationsWorker } from './worker'
    import { $workspaces } from './workspace-state'
    ;(${mount.toString()})()
    window.shortcutMasked = () => {
      const catalog = Object.values($workspaces.get())[0]?.catalog
      const site = catalog?.accounts[0]?.manual_platforms?.[0]
      return site?.needs_home_confirmation && site.url === 'https://books.example/' &&
        !document.querySelector('webview[src*="books.example"]') &&
        !JSON.stringify(catalog).includes('FixtureShortcutOnly') && !document.body.innerHTML.includes('FixtureShortcutOnly')
    }
    const ctx = { rest: (path, {method='GET', body}={}) => window.privateRequest({path, method, body}) }
    createRoot(document.getElementById('root')).render(<OperationsWorker ctx={ctx}/>)`
  const app = await build({ ...common, jsx: 'automatic', define: { 'process.env.NODE_ENV': '"production"' },
    stdin: { contents: entry, loader: 'tsx', resolveDir },
    plugins: [{ name: 'isolated-shell', setup(builder) {
      builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'shell', namespace: 'fixture' }))
      builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({
        contents: shell, resolveDir: path.join(source, desktop)
      }))
    } }]
  })
  const clock = await build({ ...common, entryPoints: [path.join(resolveDir, 'execution-clock.worker.ts')] })
  return { app: app.outputFiles[0].text, clock: clock.outputFiles[0].text }
}

function peer(folder, source, scenario) {
  const child = spawn(process.env.HERMES_PYTHON, ['-B', path.join(root, 'evals/operations_platforms/worker_peer.py'),
    source, scenario], { cwd: folder, stdio: ['pipe', 'pipe', 'inherit'],
    env: { PATH: process.env.PATH, PYTHONPATH: root, HOME: folder, HERMES_HOME: folder,
      HERMES_RUNTIME_DIR: folder, PYTHONNOUSERSITE: '1', HERMES_DISABLE_LAZY_INSTALLS: '1', UV_OFFLINE: '1' } })
  const closed = new Promise(resolve => child.once('close', resolve))
  const replies = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
  const receive = async () => {
    const { done, value } = await replies.next()
    assert(!done, 'Private service exited before replying')
    return JSON.parse(value)
  }
  const send = request => {
    child.stdin.write(JSON.stringify(request) + '\n')
    return receive()
  }
  return { send, receive, async close() {
    child.stdin.end()
    assert.equal(await closed, 0)
  } }
}

async function install(context, bundle, visits, notification) {
  const html = '<nav><a href="/user/profile/fixture">我</a></nav>'
  const pages = notification ? [home, notice] : [home, search]
  await context.route('**/*', route => {
    const url = route.request().url()
    if (new URL(url).hostname === 'books.example') visits.push('books.example')
    if (route.request().method() !== 'GET') return route.abort()
    const page = body => route.fulfill({ contentType: 'text/html;charset=utf-8', body })
    const script = body => route.fulfill({ contentType: 'application/javascript', body })
    if (url === origin + '/') return page('<div id="root"></div><script type="module" src="/worker.js"></script>')
    if (url === origin + '/worker.js') return script(bundle.app)
    if (url === origin + '/execution-clock.worker.ts') return script(bundle.clock)
    if (!pages.includes(url)) return route.abort()
    visits.push(url)
    if (url === notice) return page(html + notificationPage)
    return page(html + (url === search ? '<section class="note-item"><a href="' + resultUrl + '">咖啡</a></section>' : ''))
  })
  const guest = await context.newPage()
  await guest.goto(home)
  const host = await context.newPage()
  await host.exposeFunction('evaluateGuest', script => guest.evaluate(script))
  await host.exposeFunction('navigateGuest', async url => {
    if (new URL(url).hostname === 'books.example') visits.push('books.example')
    assert(pages.includes(url))
    await guest.goto(url)
    return guest.url()
  })
  return { host, guest }
}

async function verifyNotification(scenario, guest, calls, result) {
  const revoked = scenario === 'notice-takeover'
  const attempts = calls.filter(call => call.path.startsWith('/worker/message-review-check?') && call.body.submitting)
  assert.deepEqual(attempts.map(call => call.status), [revoked ? 400 : 200])
  assert.equal(result.notification.state, 'done')
  assert.equal(result.charges, 1)
  assert.equal(result.permits, revoked ? 0 : 1)
  assert.equal(result.tick, '没有可执行的已通过通知')
  assert.equal(result.flow, revoked ? 'verify' : 'done')
  assert.deepEqual(await guest.evaluate(() => window.sent), revoked ? [] : ['离线答复'])
  assert.equal(result.notification.result.state === 'confirmed', !revoked)
  console.log(scenario, result.permits, 'legacy permits and matching offline sends')
}

function verify(scenario, keys, calls, result, visits) {
  const legacyWorker = scenario === 'legacy-worker' || scenario === 'legacy'
  const negotiated = ['current', 'busy-recovery', 'late-lock'].includes(scenario)
  const polls = calls.filter(call => call.path === '/workspaces/worker/poll')
  if (scenario === 'busy-recovery') {
    const blocked = polls.shift()
    assert.equal(blocked.status, 503)
    assert.match(blocked.response.detail, /运营数据库暂时繁忙/)
    const { heartbeat_issues: issues, heartbeat_topics: connected, command } = polls[0].response
    assert.equal(command.id, keys.probe)
    assert.deepEqual(connected, [command.scope.topic_id])
    assert.equal(issues.topics.length, 1)
    assert.equal(issues.topics[0].reason, 'busy')
    assert.notEqual(issues.topics[0].topic_id, command.scope.topic_id)
    const resumed = polls.find(call => call.response.command?.id === keys.read).response
    assert(!resumed.heartbeat_issues)
    assert.deepEqual(resumed.heartbeat_topics.toSorted(), [...connected, issues.topics[0].topic_id].toSorted())
  }
  assert(polls.length >= 2)
  for (const {body, response} of polls) {
    assert.equal(body.read_protocol, legacyWorker ? undefined : 2)
    assert.equal(body.write_protocol, legacyWorker ? undefined : 1)
    assert.equal(Boolean(response.read_endpoint), negotiated)
    assert.equal(response.read_endpoint?.write_protocol, negotiated ? 1 : undefined)
    assert(!response.command?.write_attempt)
  }
  assert.equal(result.actions, 0)
  assert.equal(result.charges, 0)
  assert.equal(result.probe.result.account_id, 'fixture')
  assert.deepEqual(result.read.result.urls, [resultUrl], JSON.stringify(result.read))
  assert.equal(visits.filter(url => url === search).length, 1)
  assert(!calls.some(call => call.path.startsWith('/worker/submit-permit')))
  const acks = calls.filter(call => call.path.startsWith('/worker/ack?'))
  for (const name of ['probe', 'read']) {
    const matching = polls.filter(call => call.response.command?.id === keys[name])
    const received = acks.filter(call => call.body.id === keys[name])
    assert.equal(matching.length, 1)
    assert.equal(received.length, 1)
    const {command, read_endpoint: endpoint} = matching[0].response
    const {body, path: route} = received[0]
    const params = new URL(route, origin).searchParams
    assert.equal(params.get('business_id'), command.scope.business_id)
    assert.equal(params.get('topic_id'), command.scope.topic_id)
    assert.equal(body.worker, matching[0].body.worker)
    assert.equal(body.worker, result[name].worker)
    assert.equal(result[name].state, 'done')
    assert.equal(Boolean(command.read_attempt), negotiated && name === 'read')
    assert.deepEqual(body.read_attempt, command.read_attempt)
    if (command.read_attempt) {
      assert.equal(command.read_attempt.endpoint_id, endpoint.id)
      assert.equal(command.read_attempt.generation, endpoint.generation)
    }
  }
  if (scenario === 'legacy-worker') {
    assert.equal(result.extra.state, 'queued')
    assert.equal(result.extra.worker, null)
  }
  if (scenario === 'legacy-server') {
    assert.equal(result.extra.result.error_code, 'UNSUPPORTED_COMMAND')
    assert.equal(result.extra.result.submitted, false)
    assert(!calls.some(call => call.path.startsWith('/worker/steps') && call.body.command_id === keys.extra))
  }
}

async function exercise(browser, directory, source, bundle, scenario) {
  const folder = path.join(directory, scenario)
  await mkdir(folder)
  const server = peer(folder, source, scenario)
  const context = await browser.newContext({ offline: true, serviceWorkers: 'block' })
  const calls = [], visits = []
  let finish, fail
  const complete = new Promise((resolve, reject) => { finish = resolve; fail = reject })
  let timer
  try {
    const keys = await server.receive()
    const { host, guest } = await install(context, bundle, visits, Boolean(keys.notification))
    host.on('pageerror', fail)
    await host.exposeFunction('privateRequest', async request => {
      const [status, response] = await server.send(request)
      calls.push({ ...request, status, response })
      if (scenario === 'busy-recovery' && request.path === '/workspaces/worker/poll' && status === 503) {
        throw new Error(response.detail)
      }
      if (scenario === 'notice-takeover' && request.path.startsWith('/worker/message-review-check?') &&
          request.body.submitting && status === 400) throw new Error(response.detail)
      if (status !== 200) fail(new Error(request.path + ' ' + status + ' ' + JSON.stringify(response)))
      if (request.path.startsWith('/worker/ack') && request.body.id === (keys.notification || keys.read)) finish()
      return response
    })
    timer = setTimeout(() => fail(new Error('Worker timeout')), 35000)
    const loaded = host.goto(origin).then(async () => {
      if (scenario === 'busy-recovery') {
        await host.waitForFunction(() => document.body.textContent.includes('运营数据库暂时繁忙'))
        await host.waitForFunction(() => !document.body.textContent.includes('运营数据库暂时繁忙'))
      }
    })
    await Promise.all([loaded, complete])
    const summary = await server.send({ summary:true })
    if (keys.notification) {
      await verifyNotification(scenario, guest, calls, summary)
      return
    }
    verify(scenario, keys, calls, summary, visits)
    if (scenario === 'legacy-server') {
      assert(calls.some(call => call.path === '/workspaces' && JSON.stringify(call.response).includes('FixtureShortcutOnly')))
      assert.equal(await host.evaluate(() => window.shortcutMasked()), true)
      assert(!visits.some(url => url.includes('books.example')))
      console.log('legacy shortcut: masked in the current desktop catalog and never navigated')
    }
    console.log(scenario, 'account and collection receipts matched, protocol verified, zero writes')
  } catch (error) {
    console.error(scenario, calls.slice(-8).map(call => call.path.split('?')[0]), visits, error.message)
    throw error
  } finally {
    clearTimeout(timer)
    await context.close()
    await server.close()
  }
}

const directory = await mkdtemp(path.join(tmpdir(), 'operations-versions-'))
let browser
try {
  const legacy = path.join(directory, 'v0.3.0-source')
  await mkdir(legacy)
  const archive = execFileSync('git', ['archive', baseline, 'plugins/operations', desktop + '/' + area,
    desktop + '/electron/login-diagnostic-data.ts'], { cwd:root, maxBuffer: 50 * 1024 * 1024 })
  execFileSync('tar', ['-xf', '-', '-C', legacy], { input:archive })
  const current = await renderer(root)
  const previous = await renderer(legacy)
  browser = await chromium.launch({ channel:'chrome', headless:true })
  await exercise(browser, directory, legacy, previous, 'legacy')
  await exercise(browser, directory, root, previous, 'legacy-worker')
  await exercise(browser, directory, legacy, current, 'legacy-server')
  await exercise(browser, directory, root, current, 'current')
  await exercise(browser, directory, root, current, 'busy-recovery')
  await exercise(browser, directory, root, current, 'late-lock')
  await exercise(browser, directory, root, previous, 'notice-granted')
  await exercise(browser, directory, root, previous, 'notice-takeover')
} finally {
  await browser?.close()
  await rm(directory, { recursive:true, force:true })
}
