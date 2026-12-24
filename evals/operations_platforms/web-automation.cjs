// Electron only. Exercise the production, minified guest scripts with HTTPS fully intercepted.
const { app, BrowserWindow, session, ipcMain, webContents } = require('electron')
const assert = require('node:assert/strict')
const path = require('node:path')
const { mkdtempSync, writeFileSync } = require('node:fs')
const { tmpdir } = require('node:os')
const { buildSync } = require('esbuild')
const root = path.resolve(__dirname, '../../apps/desktop')
const dir = mkdtempSync(path.join(tmpdir(), 'operations-hybrid-'))
app.setPath('userData', dir)
app.commandLine.appendSwitch('host-resolver-rules', 'MAP * ~NOTFOUND')
const build = (entry, platform, format) =>
  buildSync({
    entryPoints: [path.join(root, entry)],
    platform,
    bundle: true,
    minify: true,
    format,
    globalName: 'hybrid',
    write: false,
    target: 'es2022'
  }).outputFiles[0].text
writeFileSync(path.join(dir, 'ax.cjs'), build('electron/operations-accessibility.ts', 'node', 'cjs'))
writeFileSync(
  path.join(dir, 'inbox.js'),
  build('src/plugins/operations/site-notifications.ts', 'browser', 'iife') + ';window.siteInbox=hybrid;'
)
const { accessibleControls } = require(path.join(dir, 'ax.cjs'))
writeFileSync(
  path.join(dir, 'assistant.js'),
  build('src/plugins/operations/web-automation/assistant.ts', 'browser', 'iife')
)
writeFileSync(
  path.join(dir, 'preload.cjs'),
  "const {contextBridge,ipcRenderer}=require('electron');contextBridge.exposeInMainWorld('hermesDesktop',{operationsAX:(id,url)=>ipcRenderer.invoke('ax',id,url)})"
)
writeFileSync(
  path.join(dir, 'index.html'),
  '<meta charset="utf-8"><script src="inbox.js"></script><script src="assistant.js"></script><webview style="display:flex;width:800px;height:580px" partition="test-web-assistant"></webview>'
)
ipcMain.handle('ax', (e, id, url) => accessibleControls(e.sender, webContents.fromId(id), url))
async function run() {
  const ses = session.fromPartition('test-web-assistant')
  const html = body =>
    new Response('<meta charset="utf-8">' + body, { headers: { 'content-type': 'text/html;charset=utf-8' } })
  ses.protocol.handle('https', req => {
    const u = new URL(req.url)
    if (req.method !== 'GET') return new Response('', { status: 403 })
    if (u.hostname === 'platform.invalid') {
      const profile = '<header><a href="/u/verified">个人主页</a></header>'
      if (u.pathname === '/signed') return html(profile + '<nav><a href="/notice">通知中心</a></nav>')
      if (u.pathname === '/notice')
        return html(
          profile +
            '<section class="notification-list"><div data-notification-id="n1" data-type="reply">用户评论了你</div><div data-notification-id="n2" data-type="like">用户赞了你</div><div data-notification-id="n3">私信：评论了你</div></section>'
        )
      if (u.pathname === '/login-test')
        return html(
          '<style>body{margin:0}span{position:fixed;left:40vw;top:40vh;width:20vw;height:20vh}</style><span>登录</span><form hidden><input type=password></form><script>window.counts={login:0,input:0,submit:0};document.oninput=()=>counts.input++;document.onsubmit=e=>{e.preventDefault();counts.submit++};document.querySelector("span").onclick=()=>{counts.login++;document.querySelector("form").hidden=false}</script>'
        )
      if (u.pathname === '/activity') return html('<main><h1>活动列表</h1></main>')
      return html(
        '<nav><button class="nav-login-button">登录/注册</button><a href="/activity">赛事活动</a><a href="/guide"><img alt="帮助中心" width="60" height="25"></a></nav><div role="tablist"><button role="tab" aria-selected="false" onclick="if(event.isTrusted)this.ariaSelected=String(true)">作品管理</button></div><article><a href="/delete">活动</a></article>'
      )
    }
    if (u.hostname === 'www.xiaohongshu.com')
      return html(
        '<nav><a href="/user/profile/me">我</a></nav><div id="noteContainer"><div class="interactions"><div class="input-box"><div class="not-active" style="padding:20px">说点什么...</div></div></div><button id="send">发送</button></div><script>window.events={press:0,send:0,input:0};document.oninput=()=>events.input++;document.querySelector("#send").onclick=()=>events.send++;document.querySelector(".not-active").onmousedown=e=>{if(e.isTrusted){events.press++;document.querySelector(".input-box").innerHTML=\'<textarea class="comment-input"></textarea>\';document.querySelector("textarea").focus()}}</script>'
      )
    return new Response('', { status: 403 })
  })
  const win = new BrowserWindow({
    width: 850,
    height: 660,
    webPreferences: { sandbox: true, contextIsolation: true, webviewTag: true, preload: path.join(dir, 'preload.cjs') }
  })
  await win.loadFile(path.join(dir, 'index.html'))
  const evaluate = code => win.webContents.executeJavaScript(code)
  await evaluate(
    `new Promise(resolve=>{window.g=document.querySelector('webview');g.addEventListener('did-stop-loading',()=>resolve(true),{once:true});g.src='https://platform.invalid/home'})`
  )
  await evaluate(
    `window.calls=[];window.ctx={guest:g,origin:'https://platform.invalid',guard:()=>{},check:async()=>{},binding:{site:'manual-test',worker:'test',version:1},api:async(path,b)=>{calls.push(path);if(path.endsWith('web-resolve')){if(b.local<0)throw Error('unexpected model call '+JSON.stringify([b.task,b.summary,await g.executeJavaScript('window.events')]));return {ticket:'demo',method:b.method,index:b.local}}}};window.runStep=async(kind,name)=>hybrid.perform(ctx,{kind,name},await hybrid.observe(ctx));true`
  )
  console.log(
    'ready',
    await evaluate('[g.getURL(),g.isConnected,g.isLoadingMainFrame(),window.hybrid&&Object.keys(hybrid)]')
  )
  assert.match(await evaluate("runStep('account','检查登录')"), /未登录/)
  console.log('account checked')
  assert.match(await evaluate("runStep('locate','帮助中心')"), /无障碍树/)
  console.log('AX checked')
  assert.match(await evaluate("runStep('open','作品管理')"), /已核验 作品管理/)
  console.log('SPA tab selection checked')
  assert.match(await evaluate("runStep('open','活动')"), /赛事活动/)
  assert.equal(await evaluate('g.getURL()'), 'https://platform.invalid/activity')
  await evaluate("g.loadURL('https://platform.invalid/signed')")
  const inbox = await evaluate(
    `siteInbox.receiveSite({id:'test-read',payload:{site_origin:ctx.origin,platform:'manual-test',notification_sources:['reply'],expected_identity:'verified'}},g,async path=>({ok:path==='/worker/site-check'}),{assert:()=>{},wait:fn=>fn()},ms=>new Promise(r=>setTimeout(r,ms)),'desk')`
  )
  assert.equal(inbox.platform_identity, 'verified')
  assert.deepEqual(Object.keys(inbox.groups), ['reply'])
  assert.deepEqual(
    inbox.groups.reply.map(item => item.id),
    ['n1']
  )
  console.log('PASS · confirmed custom site login, open notifications, filter source and private messages')
  await evaluate("g.loadURL(ctx.origin+'/login-test')")
  const login = await evaluate(`(async()=>{
    const path=[]
    const local={...ctx,visual:true,api:async(route,b)=>{
      if(route.endsWith('web-observe')){path.push(b.ok?'verified':'failed');return {}}
      if(b.screenshot&&b.visual_consent){path.push('vision');return {index:-1,method:'vision',point:[500,500]}}
      if(b.local===0){path.push('local');return {index:0,method:'dom',ticket:'mock-ticket'}}
      if(b.choices.length!==0||!b.ask)throw Error('expected empty candidate recovery')
      path.push('model');return {index:-1,method:'model'}
    }}
    const run=async()=>hybrid.perform(local,{kind:'login',name:'打开登录页'},await hybrid.observe(local))
    await run()
    await run()
    return {path,counts:await g.executeJavaScript('window.counts')}
  })()`)
  assert.deepEqual(login, { path: ['model', 'vision', 'local', 'verified'], counts: { login: 1, input: 0, submit: 0 } })
  console.log('PASS · zero candidates, mock model + local screenshot, verified login, no repeat or submit')
  await evaluate(
    "ctx.origin='https://www.xiaohongshu.com';ctx.binding.site='xiaohongshu';g.loadURL(ctx.origin+'/explore/abcdef123456789')"
  )
  console.log('link checked', await evaluate('[g.getURL(),g.isLoadingMainFrame()]'))
  assert.match(await evaluate("runStep('comment','打开空评论框')"), /未发送/)
  assert.deepEqual(await evaluate("g.executeJavaScript('window.events')"), { press: 1, send: 0, input: 0 })
  console.log('PASS · DOM, Chromium AX, same-origin navigation, trusted mouse, empty comment focus, zero writes')
}
const timer = setTimeout(() => {
  console.error('offline webview timeout')
  app.exit(1)
}, 35000)
app
  .whenReady()
  .then(run)
  .then(
    () => {
      clearTimeout(timer)
      app.exit(0)
    },
    error => {
      console.error(error)
      app.exit(1)
    }
  )
