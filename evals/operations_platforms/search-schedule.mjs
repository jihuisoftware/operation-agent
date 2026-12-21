/** Real wall clock, renderer and private API. No external requests, accounts or saved terms. */
import assert from 'node:assert/strict'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'
import { lessonService } from './search-service.mjs'

const origin = 'https://timer.example'
const resolveDir = fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
const bundle = await build({
  stdin: {contents: `
    import {createRoot} from 'react-dom/client'
    import {SearchLesson} from './search-lesson'
    window.mount = ({scope,site,origin}) => {
      const owner={account_id:scope.account}
      const page={id:site,url:origin+'/',name:'演练'}
      window.state={local:{
        selected:{topic_id:scope.topic,business_id:scope.business},
        catalog:{topics:[{id:scope.topic,business_id:scope.business,name:'茶'}],
          accounts:[{id:scope.account,manual_platforms:[page]}], run_epoch:scope.epoch,current_business_id:scope.business}
      }}
      const guest = Object.assign(document.createElement('div'), {
        getURL:()=>window.address,
        executeJavaScript:window.inspect,
        loadURL: async url => {
          guest.dispatchEvent(new Event('did-start-navigation'))
          window.address=await window.openResult(url)
        }
      })
      window.address=page.url
      document.body.appendChild(guest)
      createRoot(document.getElementById('root')).render(
        <SearchLesson ctx={{rest: window.localRequest}} guest={guest} owner={owner} page={page} worker="desktop"/>)
    }
  `, resolveDir, loader: 'tsx'},
  bundle: true, write:false, minify:true, jsx:'automatic', define:{'process.env.NODE_ENV':'"production"'},
  plugins: [{name:'local-desktop',setup(builder) {
    builder.onResolve({filter:/^(@hermes\/plugin-sdk|\.\/workspace-state)$/}, args=>({path:args.path,namespace:'fixture'}))
    builder.onLoad({filter:/.*/,namespace:'fixture'}, args=>({resolveDir,loader:'tsx',contents:
      args.path==='./workspace-state' ? 'export const $workspaces={get:()=>window.state}, ownerKey=()=>"local", scopePath=path=>path' : `
        export const Button='button',Input='input',CopyButton='button',Dialog='div',DialogContent='div',
          DialogDescription='p',DialogTitle='h3',DialogHeader='div',formatTimestamp=String,
          host={state:{requestOwner:{get:()=>({})},gateway:{get:()=>'open'}}},useValue=atom=>atom.get()
        export function ConfirmDialog({title,description,onConfirm,onClose,confirmLabel}) {
          return <section role="dialog">{title}{description}<button onClick={()=>{onConfirm();onClose()}}>{confirmLabel}</button></section>
        }`}))
  }}]
})

const browser = await chromium.launch({channel:'chrome',headless:true})
let service
try {
  const context = await browser.newContext({serviceWorkers:'block'})
  const requests = []
  const errors = []
  await context.route('**/*', route => {
    const url = new URL(route.request().url())
    if (url.origin !== origin || route.request().method() !== 'GET' || !['/', '/find'].includes(url.pathname)) {
      errors.push('unexpected request')
      return route.abort()
    }
    requests.push({url:url.href,time:Date.now()})
    return route.fulfill({contentType:'text/html; charset=utf-8',body:
      '<form action="/find"><input type="search" name="q"></form><main><article><a href="/post/tea">公开资料</a></article></main>'})
  })
  const guest = await context.newPage()
  await guest.goto(origin)
  const panel = await context.newPage()
  panel.setDefaultTimeout(6000)
  panel.on('pageerror', e=>errors.push(e.message))
  await panel.setContent('<!doctype html><div id="root"></div>')
  const api = service = await lessonService({}, {origin})
  const scope = await api.send({handshake:true})
  await api.api('status')
  await api.save({path:'/find',parameter:'q',layout:'article'})
  for (const keyword of ['coffee','tea']) {
    const permit = await api.api('begin',{keyword,mode:'trial',guard_version:1})
    for (const phase of ['navigate','observe']) await api.api('gate',{attempt:permit.attempt,phase})
    await api.api('finish',{attempt:permit.attempt, ids:['post_'+keyword]})
  }
  let approved
  const actions=[]
  await panel.exposeFunction('localRequest',async (path,{body})=>{
    assert.equal(path,'/workspaces/search-lesson')
    actions.push(body.action)
    const result=await api.send(body)
    if(body.action==='schedule_create') approved=result
    return result
  })
  await panel.exposeFunction('inspect',code=>guest.evaluate(code))
  await panel.exposeFunction('openResult',async url=>{ await guest.goto(url); return guest.url() })
  await panel.addScriptTag({content:bundle.outputFiles[0].text})
  await panel.evaluate(args=>window.mount(args),{...scope,origin})
  const click = name=>panel.getByRole('button',{name,exact:true}).click()
  await click('学习搜索')
  await panel.getByLabel('搜索关键词').fill('山茶')
  const settings = (await api.api('status')).timing
  const target = Math.ceil((Date.now()+12000)/60000)*60000
  const clock = new Intl.DateTimeFormat('sv-SE',{timeZone:settings.zone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(target)
  async function book() {
    await click('预约今日搜索')
    await panel.getByLabel('预约时间').fill(clock)
    await click('核对预约')
    assert.match(await panel.getByRole('dialog').textContent(), /timer.example\/find\?q=山茶/)
    await click('确认预约一次')
    await panel.getByText(/已预约/).waitFor()
    assert.equal(approved.timing.booking.due*1000,target)
  }
  await book()
  await click('取消预约')
  await panel.getByRole('button',{name:'预约今日搜索'}).waitFor()
  await book()
  const plan=JSON.stringify(await api.send({dailySchedule:true}))
  assert.ok(plan.includes(clock) && plan.includes('预约搜索') && !plan.includes('山茶'))
  while (Date.now()<target-3000) {
    await api.api('status')
    await wait(Math.min(4000,target-3000-Date.now()))
  }
  assert.equal(requests.length,1)
  await panel.getByText('已核对 1 条结果。',{exact:true}).waitFor({timeout:20000})
  assert.equal(actions.filter(action=>action==='schedule_begin').length,1)
  assert.equal(requests.length,2)
  assert.ok(requests[1].time>=target)
  assert.equal(new URL(requests[1].url).searchParams.get('q'),'山茶')
  assert.match(JSON.stringify(await api.send({dailySchedule:true})),/收到 1 条结果/)
  assert.deepEqual(errors,[])
  console.log('one cancellation, one scheduled GET after deadline, one result in today’s plan, no article read')
} catch (error) {
  console.error((await browser.contexts()[0]?.pages().at(-1)?.locator('body').innerText())?.slice(0,500))
  throw error
} finally {
  await browser.close()
  if (service) await service.close()
}
