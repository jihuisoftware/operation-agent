/** Exercise the installed client, real mobile provider and a completely local notification page. */
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import {readFile,realpath} from 'node:fs/promises'
import path from 'node:path'
import {DatabaseSync} from 'node:sqlite'
import {setTimeout as delay} from 'node:timers/promises'
import {expect} from '@playwright/test'
import {emulator} from './android-lab/emulator.mjs'
import {shareComment} from './android-lab/share-comment.mjs'
import {deviceChecks,servePhone} from './package-phone.mjs'
import {act,installPrompts} from './package-transfer.mjs'

const active = 'org.operations.inbox'
const draft = 'content://org.operations.inbox.reference/draft'
const actual = 'editedReply426'
const sample = '小红书 · 账号 fixture · 评论 comment1\n演示答复'
const digest = createHash('sha256').update(sample).digest('hex')

export async function installSite(instance) {
  return instance.evaluateHandle(({app,webContents},actual) => {
    const state = {reads:0, notifications:0, denied:0}
    const base = app.getPath('userData') + '/Partitions/'
    const seen = new Set()
    function install(session) {
      const folder = session.storagePath
      if (seen.has(session) || !folder?.startsWith(base) || !/^operations-[a-f0-9]{64}$/.test(folder.slice(base.length))) return
      seen.add(session)
      session.protocol.handle('https',req => {
        const url = new URL(req.url)
        if (req.method !== 'GET' || url.origin !== 'https://www.xiaohongshu.com' ||
            !['/explore','/notification','/'].includes(url.pathname)) {
          if (req.method !== 'GET') state.denied++
          return new Response('',{status:404})
        }
        state.reads++
        let html = '<nav><a href="/user/profile/fixture">我</a></nav>'
        if (url.pathname === '/notification') {
          state.notifications++
          html += '<div class="reds-tabs-list"><div class="reds-tab-item active"><span>评论和@</span></div></div>' +
            '<div class="tabs-content-container"><div class="container" note-id="post1" data-comment-id="comment1">' +
            '<div class="user-info"><a href="/user/profile/user">访客</a></div>' +
            '<div class="interaction-hint"><span>评论了你的笔记</span></div><div class="interaction-content">可以介绍一下吗</div>' +
            '<div class="my-reply" data-author-id="fixture">' + actual + '</div></div></div>'
        }
        return new Response('<!doctype html><meta charset="utf-8">' + html, {headers:{
          'Content-Type':'text/html;charset=utf-8','Cache-Control':'no-store',
          'Content-Security-Policy':"default-src 'none'; form-action 'none'; base-uri 'none'"
        }})
      })
    }
    app.on('session-created',install)
    for (const view of webContents.getAllWebContents()) install(view.session)
    return state
  },actual)
}

async function transport(phone) {
  const fixed = await deviceChecks(phone,active)
  const ledger = await realpath(await readFile('lesson-directory','utf8'))
  assert.ok(ledger.startsWith(await realpath('home/profile') + path.sep) && path.basename(ledger) === 'workspaces.db')
  const events = {writes:0,denied:0}
  async function forward(request) {
    const args = Array.isArray(request) ? request : request.args
    assert.ok(Array.isArray(args) && args.every(v => typeof v === 'string' && !/\s/.test(v)))
    if (args.join(' ') === 'devices -l') return Buffer.from(phone.serial + ' device usb:1 model:TestPhone transport_id:7\n')
    const signal = AbortSignal.timeout(4200)
    if (args[2] === 'shell') {
      assert.equal(++events.writes,1)
      assert.deepEqual(args.slice(0,-1),['-t','7','shell','-T','content','write','--user','0','--uri'])
      assert.ok(request.payload === Buffer.from(digest + '\n' + sample).toString('base64'))
      const db = new DatabaseSync(ledger,{readOnly:true})
      try {
        const row = db.prepare("SELECT status,json_extract(history,'$[#-1].event') AS event FROM inbound_messages WHERE target='comment1'").get()
        assert.equal(row.status,'phone_assigned')
        assert.equal(row.event,'phone_preview')
      } finally {db.close()}
      await phone.focus()
      const ready = await phone.adb('exec-out','content','query','--user','0','--uri',draft)
      const ticket = /^Row: 0 reference=reply1\.([a-f0-9-]{36})\.ready$/.exec(ready)?.[1]
      assert.ok(ticket && args.at(-1) === 'content://org.operations.inbox.reference/reply/' + ticket)
      return phone.runner(args,signal,1024,Buffer.from(request.payload,'base64'))
    }
    assert.deepEqual(args.slice(0,3),['-t','7','exec-out'])
    if (!fixed.has(args.slice(3).join(' '))) {
      assert.deepEqual(args.slice(3,8),['content','query','--user','0','--uri'])
      assert.ok(args.length === 9 && [draft,'content://org.operations.inbox.reference/current'].includes(args[8]))
      await phone.focus()
    }
    return phone.runner(args,signal,4 * 1024 * 1024)
  }
  return servePhone(forward,events)
}

async function connect(window) {
  await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({timeout:15000})
  await act(window,'连接手机')
  const panel = window.getByRole('dialog')
  await act(panel,'检查 USB 设备')
  await expect(panel).toContainText('TestPhone')
  await act(panel,'只读连接')
  await expect(panel).toContainText('已只读连接',{timeout:15000})
  return panel
}

async function original(window) {
  await window.keyboard.press('Escape')
  await window.locator('[data-tour="sidebar-nav-operations:interactions-nav"]').click({timeout:15000})
  const inbox = window.getByRole('region',{name:'消息处理',exact:true})
  await inbox.getByText('手机线索 · 小红书公开评论',{exact:true}).click({timeout:15000})
  await act(inbox,'查看原消息')
  return inbox.getByRole('article',{name:'消息详情'})
}

export async function exercise(instance,window,home,site) {
  if (process.argv.includes('--reopen-reply')) {
    const detail = await original(window)
    await expect(detail).toContainText('网页核对到与手机输入一致的本账号回复',{timeout:15000})
    await expect(detail).toContainText('来源记录 · 2 个来源')
    await expect(detail).not.toContainText(actual)
    await expect(detail.getByRole('button',{name:/立刻执行|交给手机|登记手机已回复|确认未发/})).toHaveCount(0)
    assert.equal((await site.jsonValue()).notifications,0)
    console.log('packaged reply after restart: handled, two sources, no check or send repeated')
    return
  }
  const [sdk,apk,consoleHome] = process.argv.slice(process.argv.indexOf('--phone-reply') + 1)
  const phone = await emulator(sdk,apk,active,process.cwd(),false,false,consoleHome)
  const {server,events} = await transport(phone)
  const prompts = await installPrompts(instance,home,phone.sha,apk)
  let stage = 'connect'
  try {
    await phone.adb('shell','wm','density','160')
    await window.bringToFront()
    let panel = await connect(window)
    stage = 'receive'
    await shareComment(phone,'post1','comment1')
    await panel.getByText('接收手机评论线索',{exact:true}).click()
    await act(panel,'读取本条线索')
    await expect(panel).toContainText('已关联网页原通知',{timeout:20000})
    stage = 'approve'
    const detail = await original(window)
    await expect(detail).toContainText('演示答复')
    await act(detail,'审核通过')
    await expect(detail.getByRole('button',{name:'立刻执行'})).toBeVisible()
    await act(detail,'交给手机 1 回复')
    await act(window.getByRole('dialog'),'确认交给手机 1')
    await expect(detail).toContainText('已接手')
    stage = 'preview'
    panel = await connect(window)
    await phone.adb('shell','am','start','-W','-S','-n',active + '/.ShareActivity')
    await phone.controls()
    await phone.tap('在手机预览电脑稿件')
    await delay(500)
    await phone.controls()
    await phone.tap('仅预览评论回复 · 90 秒')
    await act(panel,'预览已审核的评论回复')
    await act(panel,'传到接手手机预览一次')
    await expect(panel).toContainText('已核对接手手机的显示回执',{timeout:25000})
    assert.match(await phone.controls(),/演示答复/)
    stage = 'compare'
    await shareComment(phone,'post1','comment1',actual)
    await panel.getByText('接收手机评论线索',{exact:true}).click()
    await act(panel,'读取本条线索')
    await expect(panel).toContainText('网页只读核对请求已登记',{timeout:20000})
    await expect.poll(async () => (await site.jsonValue()).notifications,{timeout:45000}).toBe(1)
    stage = 'outcome'
    await delay(1200)
    const result = await original(window)
    await expect(result).toContainText('网页核对到与手机输入一致的本账号回复',{timeout:15000})
    await expect(result).not.toContainText(actual)
    assert.deepEqual(events,{writes:1,denied:0})
    assert.equal((await site.jsonValue()).denied,0)
    const choices = await prompts.jsonValue()
    assert.ok(!choices.includes('denied') && choices.includes('仅预览一次') && choices.includes('确认只读核对'))
    console.log('packaged reply: one transfer and one original notification read, edited text confirmed',events)
  } catch(error) {
    console.error(stage,events,await prompts.jsonValue(),await site.jsonValue(),(await window.getByRole('alert').allTextContents()).join(' ').slice(0,160))
    throw error
  } finally {
    server.close()
    await phone.adb('shell','am','force-stop',active)
    await phone.adb('shell','wm','density','reset')
  }
}
