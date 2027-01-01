/** Minified desktop lesson + two Chrome documents + private, temporary topic API. */
import assert from 'node:assert/strict'
import { chromium, expect } from '@playwright/test'
import { panelBundle } from './lesson-host.mjs'
import { lessonService } from './search-service.mjs'
import { locateOriginal } from './notification-origin.mjs'
import { checkSelfReply } from './notification-self-reply.mjs'

const origin = 'https://draft.invalid'
const url = origin + '/talk/updates'
const heading = process.argv.includes('--heading')
const channels = process.argv.includes('--channels')
const versions = process.argv.includes('--versions')
const checking = process.argv.includes('--check-reply')

function notificationPage() {
  const list = (heading ? '<h2 id="comments">评论与回复</h2><ol aria-labelledby="comments">' : '<ol aria-label="收到的评论">') +
    '<li data-comment-id="c-104"><p>请介绍春茶 🍃</p></li><li data-comment-id="c-105"><p>秋天采的呢？</p></li></ol>'
  const other = '<section aria-label="视频互动"><ol aria-label="收到的评论">' +
    '<li data-comment-id="v-201"><p>其他视频的问题</p></li></ol></section>' +
    '<ol aria-label="收到的回复"><li data-comment-id="r-202"><p>另一条回复</p></li></ol>'
  const content = channels ? '<section aria-label="文章互动">' + list + '</section>' + other : list

  return '<nav><a href="/profile/demo-author">我的主页</a></nav><main>' + content + '</main>'
}
const bundle = await panelBundle(`
  import {createRoot} from 'react-dom/client'
  import {NotificationLesson} from './notification-lesson'
  import {NotificationOrigin} from './notification-origin'
  window.mount = (site, url) => {
    const guest = Object.assign(document.createElement('div'), {getURL:()=>url, executeJavaScript:window.inspect})
    document.body.append(guest)
    window.moved = () => guest.dispatchEvent(new Event('did-start-navigation'))
    const root=createRoot(document.querySelector('main'))
    window.copies=[]
    window.refreshes=0
    const lesson=()=>root.render(
      <NotificationLesson guest={guest} site={site} home="https://draft.invalid/" worker="desktop"
        api={window.api} acquire={()=>window.api("acquire")} release={()=>window.api("release")}
        back={()=>{window.finished=true}}/>)
    window.focusOriginal=target=>root.render(<NotificationOrigin guest={guest} target={target}
      site={site} home="https://draft.invalid/" worker="desktop" api={window.api}
      acquire={()=>window.api("acquire")} release={()=>window.api("release")} back={lesson}
      inbox={{received:()=>{window.refreshes++},open:id=>{window.returned=id;return true}}} />)
    lesson()
  }
`)

const browser = await chromium.launch({ channel: 'chrome', headless: true })
let service
try {
  const context = await browser.newContext({ serviceWorkers: 'block' })
  const rejected = []
  await context.route('**/*', route => {
    const target = route.request().url()
    if (![url, 'https://panel.invalid/'].includes(target) || route.request().method() !== 'GET') {
      rejected.push(target)
      return route.abort()
    }
    const page = target === url ? notificationPage() : '<main></main>'
    return route.fulfill({ contentType: 'text/html;charset=utf-8', body: '<!doctype html>' + page })
  })
  const guest = await context.newPage()
  const panel = await context.newPage()
  service = await lessonService(null, { origin }, { comments: true })
  const { site } = await service.send({ handshake: true })
  const calls = []
  let lostReceipt = false
  const api = (draftLesson, body) => service.send({ draftLesson, body })
  const secrets=[]
  await panel.exposeFunction('inspect', async script => {
    assert.doesNotMatch(script,/周末整理一份春茶笔记/)
    assert.ok(!secrets.some(value=>script.includes(value)))
    const result=await guest.evaluate(script)
    if (calls.at(-1)?.startsWith('comment_')) {
      assert.doesNotMatch(JSON.stringify(result),/春茶|秋天|c-104|c-105|candidate-reply/)
    }
    return result
  })
  await panel.exposeFunction('api', (route, body) => {
    const raw = JSON.stringify(body || {})
    assert.doesNotMatch(raw, /talk|updates|draft.invalid|demo-author|其他视频|另一条回复|文章互动|视频互动|v-201|r-202/)
    if (body?.action !== 'receive') assert.doesNotMatch(raw, /c-10|春茶|秋天/)
    calls.push(body?.action || route)
    return api(route, body).then(result=>{
      if (body?.action === 'receive' && !lostReceipt) {
        lostReceipt = true
        throw Error('Simulated response loss after local commit')
      }
      if (body?.action === 'receipt') {
        assert.equal(calls.at(-2), 'receive')
        assert.ok(!('rows' in body))
        assert.deepEqual(result, { added: 2, skipped: 0 })
      }
      if (versions && route === '/worker/web-check') assert.equal(result.lesson_versions, 1)
      if (['library', 'restore_list'].includes(body?.action)) {
        assert.doesNotMatch(JSON.stringify([body, result]), /path_digest|demo-author|c-10|春茶|秋天|话题|draft\.invalid/)
      }
      if(result.ticket)secrets.push(result.ticket)
      return result
    })
  })

  await panel.goto('https://panel.invalid/')
  await panel.addScriptTag({ content: bundle })
  await panel.evaluate(args => window.mount(...args), [site, url])
  const click = name => panel.getByRole('button', { name, exact: true }).click({ timeout: 6000 })
  const scan = () => click('接管并识别评论列表')
  const select = () => click('标出并选择文章 · ' + (heading ? '评论与回复' : '收到的评论'))
  const inspect = async () => {
    await scan()
    if (channels) await select()
  }
  const seen = () => guest.evaluate(() => window.reads)
  const received = () => calls.filter(action => action === 'receive').length
  async function open(first = false) {
    await panel.evaluate(() => window.moved())
    await guest.goto(url)
    await guest.evaluate(() => {
      window.reads = 0
      window.readIds = []
      window.unselectedReads = 0
      window.clicks = 0
      document.addEventListener('click', () => window.clicks++)
      for (const node of document.querySelectorAll('p')) {
        for (const key of ['innerText', 'textContent']) {
          const proto = key === 'innerText' ? HTMLElement.prototype : Node.prototype
          const getter = Object.getOwnPropertyDescriptor(proto, key).get
          Object.defineProperty(node, key, { get() {
            window.reads++
            window.readIds.push(node.closest('li')?.dataset.commentId)
            if (!node.closest('section[aria-label="文章互动"]')) window.unselectedReads++
            return getter.call(this)
          } })
        }
      }
    })
    if (!channels || !first) return inspect()

    await scan()
    const candidates = panel.getByRole('region', { name: '可选评论栏目' })
    await expect(candidates.getByRole('button')).toHaveCount(3)
    await expect(panel.getByText('确认列表示范')).toHaveCount(0)
    await expect(panel.getByText('预览本页评论')).toHaveCount(0)
    await guest.evaluate(() => {
      const overlay = document.createElement('div')
      overlay.id = 'mask'
      overlay.style.cssText = 'position:fixed;inset:0;z-index:100;background:white'
      document.body.append(overlay)
    })
    await select()
    await expect(panel.getByRole('alert')).toContainText('遮挡')
    await guest.evaluate(() => document.querySelector('#mask').remove())
    await scan()
    await click('标出并选择视频 · 收到的评论')
    await expect(panel.getByRole('status')).toContainText('已标出')
    const outlines = () => guest.evaluate(() => [...document.querySelectorAll('ol,p')].map(n => n.getAnimations().length))
    assert.deepEqual(await outlines(), [0, 0, 0, 1, 1, 0, 0])
    await click('改选栏目')
    await select()
    await expect(panel.getByRole('status')).toContainText('已标出')
    assert.deepEqual(await outlines(), [1, 1, 0, 0, 0, 0, 0])
    assert.deepEqual(await guest.evaluate(() => [window.clicks, window.reads, scrollY]), [0, 0, 0])
    assert.equal(calls.includes('adopt'), false)
  }

  await open(true)
  await click('确认列表示范')
  await expect(panel.getByRole('status')).toContainText('每次打开只计一次')
  assert.equal(await seen(), 0)
  for (let pass = 1; pass <= 2; pass++) {
    await open()
    await click('验证本页列表')
    await expect(panel.getByText('已验证 ' + pass + '/2 次', { exact: false })).toBeVisible()
    assert.equal(await seen(), 0)
  }
  await click('预览本页评论')
  await expect(panel.getByRole('alert')).toBeVisible()
  assert.equal(await seen(), 0)
  assert.deepEqual(await api('inbox'), [])
  await api('enableComments')
  const preview = async () => {
    await inspect()
    await click('预览本页评论')
    await expect(panel.getByRole('dialog')).toContainText('请介绍春茶 🍃')
  }
  await preview()
  await click('取消')
  await expect(panel.getByRole('dialog')).toHaveCount(0)
  await preview()
  await guest.evaluate(() => { document.querySelector('p').firstChild.nodeValue = '临时修改' })
  await click('确认接收 2 条')
  await expect(panel.getByRole('alert')).toContainText('已变化')
  assert.equal(received(), 0)
  await guest.evaluate(() => { document.querySelector('p').firstChild.nodeValue = '请介绍春茶 🍃' })
  await preview()
  await panel.evaluate(() => window.moved())
  await expect(panel.getByRole('dialog')).toHaveCount(0)
  await preview()
  await panel.evaluate(() => window.dispatchEvent(new Event('pagehide')))
  await expect(panel.getByRole('dialog')).toHaveCount(0)
  await expect(panel.getByText('请介绍春茶 🍃')).toHaveCount(0)
  assert.equal(received(), 0)
  assert.deepEqual(await api('inbox'), [])
  for (const count of [2, 0]) {
    await preview()
    await click('确认接收 2 条')
    await expect(panel.getByRole('status')).toContainText('新增 ' + count + ' 条')
  }
  assert.equal(received(), 2)
  assert.deepEqual(calls.filter(action => ['receive','receipt'].includes(action)), ['receive', 'receipt', 'receive'])
  console.log('Recovered a committed import with one local count lookup. No automatic re-import.')
  if (channels) {
    assert.deepEqual(await guest.evaluate(() => [window.clicks, window.unselectedReads, scrollY]), [0, 0, 0])
    await scan()
    await click('标出并选择视频 · 收到的评论')
    await expect(panel.getByRole('button', { name:'确认列表示范' })).toBeVisible()
    await expect(panel.getByText('预览本页评论')).toHaveCount(0)
  }
  assert.deepEqual((await api('inbox')).sort(), ['秋天采的呢？', '请介绍春茶 🍃'])
  if(process.argv.includes('--origin')||checking){
    const target=await api('chooseOrigin')
    secrets.push(target.message,target.match)
    await locateOriginal({guest,panel,target,calls,click})
    if(checking){
      const pending=await api('reportReply',{id:target.message})
      secrets.push(pending.match)
      await checkSelfReply({guest,panel,target:pending,calls,click,api})
    }
  }
  await guest.evaluate(() => {
    for (const row of document.querySelectorAll('li')) {
      row.dataset.notificationId = row.dataset.commentId
      delete row.dataset.commentId
    }
  })
  await inspect()
  await click('确认列表变化并冻结')
  await click('用本页重新示范')
  await expect(panel.getByRole('button', { name:'回退列表规则' })).toBeVisible()
  if (!versions) {
    await click('回退列表规则')
    await click('恢复并重新验证')
    await expect(panel.getByText(/版本 3/)).toContainText('已验证 0/2 次')
  }
  await expect(panel.getByText('预览本页评论')).toHaveCount(0)
  const channel = (channels ? '文章 · ' : '') + (heading ? '评论与回复' : '收到的评论')
  const reads = await seen()
  await guest.evaluate(() => {
    document.querySelector('main').innerHTML = '<input type="password">'
  })
  await click('接管并管理栏目')
  await expect(panel.getByRole('alert')).toContainText('敏感')
  assert.equal(calls.includes('library'), false)
  await guest.evaluate(() => document.querySelector('main').replaceChildren())
  await click('接管并管理栏目')
  const library = panel.getByRole('region', { name: '已学评论栏目' })
  await expect(library).toContainText(channel)
  if (versions) {
    const deliveries = received()
    await expect(library).toContainText('已验证的历史版式')
    await library.getByText(/已验证的历史版式/).click()
    await click('回退' + channel + '到版本 1')
    await click('确认回退规则')
    await expect(library).toContainText('版本 3 · 已验证 0/2 次')
    assert.equal(calls.filter(x => x === 'restore_list').length, 1)
    assert.equal(await seen(), reads)
    assert.equal(received(), deliveries)
    console.log('Missing list: restored an unverified candidate without reading or receiving messages.')
  }
  await click('停用' + channel)
  await click('取消')
  assert.equal(calls.includes('pause_list'), false)
  await click('停用' + channel)
  await guest.evaluate(() => { document.querySelector('a').href = '/profile/different' })
  await click('确认停用规则')
  await expect(panel.getByRole('alert')).toContainText('已变化')
  assert.equal(calls.includes('pause_list'), false)
  await guest.evaluate(() => { document.querySelector('a').href = '/profile/demo-author' })
  await click('接管并管理栏目')
  await click('停用' + channel)
  await click('确认停用规则')
  await expect(library).toContainText('已停用')
  await click('删除' + channel)
  await click('确认删除规则')
  await expect(library).toContainText('没有已学')
  assert.deepEqual((await api(checking?'checkedInbox':'inbox')).sort(), ['秋天采的呢？', '请介绍春茶 🍃'])
  assert.equal(await seen(), reads)
  assert.equal(await guest.evaluate(() => window.clicks), 0)
  console.log('Missing list managed safely. Sensitive screen, cancel and wrong login stopped. Two manual messages retained.')
  await click('结束接管')
  await panel.waitForFunction(() => window.finished)
  assert.equal(guest.url(), url)
  assert.deepEqual(rejected, [])
  if (channels) console.log('Three sections. Blocked overlay, highlighted, corrected selection. No reads from other lists or page clicks.')
  console.log(heading ? 'Linked heading.' : 'Aria label.', 'Comment list verified. No body reads before opt-in. Reviewed manual inbox, drift, rollback and duplicates checked.')
} finally {
  await browser.close()
  await service?.close()
}
