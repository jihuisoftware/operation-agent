/** Real wall clock, renderer and private API. No external requests, accounts or saved terms. */
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'
import { lessonService } from './search-service.mjs'

const origin = 'https://timer.example'
const materials = process.argv.includes('--materials')
const reading = process.argv.includes('--reading')
const lost = process.argv.includes('--lost-series')
const series = lost || reading || materials || process.argv.includes('--series')

async function saveMaterial(service) {
  const call = service.api
  const {attempt:search} = await call('begin',{mode:'search',keyword:'茶',guard_version:1})
  for (const phase of ['navigate','observe']) await call('gate',{attempt:search,phase})
  await call('finish',{attempt:search,ids:['post_guide','post_other','post_item','post_tea']})
  for (const [mode, slug] of [['teach','guide'],['trial','other'],['trial','item'],['read','tea']]) {
    if (reading && mode === 'read') break
    const path = '/post/' + slug
    const {attempt} = await call('article_begin',{search,path,mode,guard_version:1})
    await call('article_observe',{search,path,attempt})
    const title = '已保存的山茶资料'
    const text = '这段合成文字用于确认以前保存过的资料能从本次搜索中重复找到。'
    const digest = mode === 'read' ? createHash('sha256').update(JSON.stringify([path,title,text])).digest('hex') : ''
    const sample = await call('article_finish',{search,attempt,layout:'article',digest})
    if (mode === 'teach') await call('article_adopt',{search,path,layout:'article',candidate:sample.candidate})
    if (mode === 'read') await call('article_save',{search,path,title,text,preview:sample.preview})
  }
}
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
    const detail = reading && url.pathname === '/post/tea' && !url.search
    if (url.origin !== origin || route.request().method() !== 'GET' || !(detail || ['/', '/find'].includes(url.pathname))) {
      errors.push('unexpected request')
      return route.abort()
    }
    requests.push({url:url.href,time:Date.now()})
    if (detail) return route.fulfill({contentType:'text/html; charset=utf-8',body:
      '<main><article><h1>先前出现的茶园</h1><p>这篇公开文章只用于测试定时搜索结束后重新确认阅读与保存。</p></article></main>'})
    const repeat = materials || reading ? 'other' : 'tea'
    const hits = requests.length < 3 ? ['tea'] : requests.length === 3 ? ['newtea', repeat] : [repeat, 'newtea']
    return route.fulfill({contentType:'text/html; charset=utf-8',body:
      '<form action="/find"><input type="search" name="q"></form><main>' +
      hits.map(id => '<article><a href="/post/' + id + '">公开资料</a></article>').join('') + '</main>'})
  })
  const guest = await context.newPage()
  await guest.goto(origin)
  const panel = await context.newPage()
  panel.setDefaultTimeout(6000)
  panel.on('pageerror', e=>errors.push(e.message))
  // A secure renderer origin provides the same SubtleCrypto API as the desktop.
  await panel.route('https://desktop.invalid/', route => route.fulfill({
    contentType:'text/html; charset=utf-8', body:'<!doctype html><div id="root"></div>'
  }))
  await panel.goto('https://desktop.invalid/')
  assert.equal(await panel.evaluate(() => !!globalThis.crypto.subtle), true)
  const api = service = await lessonService({}, {origin})
  const scope = await api.send({handshake:true})
  await api.api('status')
  await api.save({path:'/find',parameter:'q',layout:'article'})
  for (const keyword of ['coffee','tea']) {
    const permit = await api.api('begin',{keyword,mode:'trial',guard_version:1})
    for (const phase of ['navigate','observe']) await api.api('gate',{attempt:permit.attempt,phase})
    await api.api('finish',{attempt:permit.attempt, ids:['post_'+keyword]})
  }
  if (materials || reading) await saveMaterial(api)
  const dailySchedule = materials ? 'materials' : true
  let approved
  const actions=[]
  await panel.exposeFunction('localRequest',async (path,{body})=>{
    assert.equal(path,'/workspaces/search-lesson')
    actions.push(body.action)
    const result=await api.send(body)
    if (lost && body.action === 'schedule_create') {
      assert.equal(result.request_id,body.request_id)
      throw new Error('预约回执中断')
    }
    if (lost && body.action === 'finish') {
      assert.equal(result.previous_id,approved.timing.booking.id)
      assert.equal(result.timing.booking.state,'waiting')
      throw new Error('结果回执中断')
    }
    if (body.action === 'schedule_pin' && body.enabled) throw new Error('模拟丢失复用回执')
    if(['schedule_create','schedule_series','schedule_reading'].includes(body.action)) approved=result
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
  const format = new Intl.DateTimeFormat('sv-SE',{timeZone:settings.zone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
  const clock = format.format(target)
  async function book(multiple = false) {
    await click('预约今日搜索')
    await panel.getByLabel('预约时间').fill(clock)
    if (multiple) {
      for (let i = 1; i < (reading ? 2 : 4); i++) {
        await click('添加时间')
        await panel.getByLabel('预约时间 ' + (i + 1)).fill(format.format(target + i * 60000))
      }
      if (reading) await panel.getByRole('checkbox', {name: /暂存本组未入库/}).check()
    }
    await click('核对预约')
    assert.match(await panel.getByRole('dialog').textContent(), /timer.example\/find\?q=山茶/)
    await click(multiple ? (reading ? '确认预约 2 次' : '确认预约 4 次') : '确认预约一次')
    if (lost && !multiple) {
      await panel.getByText(/预约未确认，本窗口不会执行/).waitFor()
      return
    }
    await panel.getByText(/已预约/).waitFor()
    assert.equal(approved.timing.booking.due*1000,target)
  }
  await book()
  if (lost) {
    await click('暂停并收起')
    await click('学习搜索')
    await panel.getByLabel('搜索关键词').fill('山茶')
    assert.equal(actions.filter(a => a === 'schedule_abandon').length,1)
    assert.equal((await api.api('status')).timing.booking.state,'cancelled')
  } else await click('取消预约')
  await panel.getByRole('button',{name:'预约今日搜索'}).waitFor()
  await book(series)
  const plan=JSON.stringify(await api.send({dailySchedule}))
  assert.ok(plan.includes(clock) && plan.includes('预约搜索') && !plan.includes('山茶'))
  while (Date.now()<target-3000) {
    await api.api('status')
    await wait(Math.min(4000,target-3000-Date.now()))
  }
  assert.equal(requests.length,1)
  await panel.getByText(lost ? '预约结果未确认，请重新打开学习搜索核对记录' : '已核对 1 条结果。',{exact:true}).waitFor({timeout:20000})
  const dispatch = series ? 'schedule_next' : 'schedule_begin'
  assert.equal(actions.filter(action=>action===dispatch).length,1)
  assert.equal(requests.length,2)
  assert.ok(requests[1].time>=target)
  assert.equal(new URL(requests[1].url).searchParams.get('q'),'山茶')
  assert.match(JSON.stringify(await api.send({dailySchedule})),/收到 1 条结果/)
  if (lost) {
    await click('学习搜索')
    await panel.getByRole('button',{name:'预约今日搜索'}).waitFor()
    const current = await api.api('status')
    assert.equal(current.timing.booking.state,'cancelled')
    assert.deepEqual(current.timing.booking.completed,[{at:clock,count:1}])
    assert.equal(current.ticket,undefined)
    assert.equal(actions.filter(a => a === 'cancel').length,1)
    assert.equal(actions.filter(a => a === 'finish').length,1)
    while (Date.now() < target + 62000) {
      await api.api('status')
      await wait(Math.min(4000,target+62000-Date.now()))
    }
    assert.equal(requests.length,2)
    assert.equal(actions.filter(a => a === dispatch).length,1)
    console.log('two dropped acknowledgements, one scheduled GET, one committed count, no second dispatch')
  } else if (reading) {
    while (Date.now() < target + 57000) {
      await api.api('status')
      await wait(Math.min(4000, target + 57000 - Date.now()))
    }
    await panel.getByText(/本组新增 2 条/).waitFor({timeout:20000})
    assert.equal(requests.length, 3)
    assert.ok(!(await guest.locator('a[href="/post/tea"]').count()))
    await click('核对待读网址')
    assert.ok((await panel.getByRole('dialog').textContent()).includes(origin + '/post/tea'))
    assert.equal(requests.length, 3)
    await click('确认只打开这篇')
    await panel.getByText(/已打开待读文章/).waitFor()
    assert.deepEqual(actions.slice(-3), ['article_list_open','article_list_go','article_list_landed'])
    assert.equal(requests[3].url, origin + '/post/tea')
    await click('仅预览当前正文')
    await panel.getByText('先前出现的茶园').waitFor()
    await api.send({dailySchedule:true})
    await click('确认公开并加入资料库')
    await panel.getByText(/已保存到当前主题/).waitFor()
    await api.send({dailySchedule:'materials'})
    assert.equal(requests.length, 4)
    console.log('first-slot unsaved link recovered, one authorized visit, separate preview and one save')
  } else if (series) {
    for (let i = 1; i < 4; i++) {
      const due = target + i * 60000
      while (Date.now() < due - 3000) {
        await api.api('status')
        await wait(Math.min(4000, due - 3000 - Date.now()))
      }
      assert.equal(requests.length, i + 1)
      if (i === 3) {
        await wait(Math.max(0, due + 2000 - Date.now()))
        assert.equal(requests.length, 4)
        break
      }
      await panel.getByText('本组新增 ' + (i === 1 ? materials ? 2 : 1 : 0) + ' 条', {exact:false}).waitFor({timeout:20000})
      assert.equal(requests.length, i + 2)
      assert.ok(requests.at(-1).time >= due)
      assert.equal(new URL(requests.at(-1).url).searchParams.get('q'), '山茶')
    }
    assert.equal(actions.filter(action=>action===dispatch).length,3)
    assert.match(JSON.stringify(await api.send({dailySchedule})),materials ? /新增 2 条.*没有新增/ : /新增 1 条.*没有新增/)
    if (materials) {
      await click('查看本组已入库资料')
      await panel.getByText('已保存的山茶资料').waitFor()
      await panel.getByText('命中时段 ' + clock).waitFor()
      await click('加入长期素材')
      await click('确认长期复用')
      await panel.getByRole('alert').waitFor()
      await click('查看本组已入库资料')
      await click('取消长期复用')
      await click('确认移除复用标记')
      await panel.getByRole('button',{name:'加入长期素材'}).waitFor()
      assert.deepEqual(actions.filter(a => a.startsWith('schedule_p')), ['schedule_pin','schedule_pin'])
      assert.equal(requests.length,4)
      console.log('first-slot source survived later results, lost pin response reconciled, no additional site navigation')
    }
    console.log('four times approved, three searches, reordering did not dispatch the fourth')
  } else console.log('one cancellation, one scheduled GET after deadline, one result in today’s plan, no article read')
  assert.deepEqual(errors,[])
} catch (error) {
  console.error((await browser.contexts()[0]?.pages().at(-1)?.locator('body').innerText())?.slice(0,500))
  throw error
} finally {
  await browser.close()
  if (service) await service.close()
}
