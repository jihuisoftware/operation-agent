/** Offline interaction between the real draft panel, guest reader and private topic API. */
import assert from 'node:assert/strict'
import { chromium, expect } from '@playwright/test'
import { panelBundle } from './lesson-host.mjs'
import { manuscript, publicReader } from './draft-observation.mjs'
import { verifyOpenedArticle } from './draft-direct.mjs'
import { checkUncertain, readReceipts, retireDraft } from './draft-library.mjs'
import { lessonService } from './search-service.mjs'

const origin = 'https://draft.invalid'
const plaintext = process.argv.includes('--plaintext')
const linked = process.argv.includes('--linked')
const semantic = linked || process.argv.includes('--semantic')
const titleField = semantic ? 'customHeading' : 'title'
const bodyField = semantic ? 'customText' : 'body'
const heading = linked
  ? '<label for="local-caption">文章标题</label><input name="customHeading" id="local-caption" placeholder="标题" maxlength="2">'
  : semantic
    ? '<input name="customHeading" placeholder="标题" aria-label="文章标题" maxlength="2">'
    : '<input name="title" placeholder="标题" maxlength="2">'
const learned = process.argv.includes('--learn-path')
const training = process.argv.includes('--training')
const manageOnly = process.argv.includes('--library')
const versions = process.argv.includes('--versions')
const lookup = process.argv.includes('--lookup')
assert.ok(!lookup || !training)
assert.ok(!versions || !manageOnly)
const drift = process.argv.find(arg => arg.startsWith('--drift='))?.slice(8)
assert.ok(!drift || ['reset', 'replace', 'account', 'captcha'].includes(drift) || (linked && drift === 'caption'))
const outcome = drift ? 'uncertain' : 'filled'
const draftPath = learned ? '/studio/story-pad' : '/drafts/new'
const teach = learned ? '确认学习这个新建页' : '确认字段示范'
const editor = plaintext
  ? '<div role="textbox" aria-multiline="true" aria-label="文章正文" contenteditable="plaintext-only" style="white-space:pre-wrap;min-height:5em"></div>'
  : linked
    ? '<label>文章正文<textarea name="customText" placeholder="正文"></textarea></label>'
    : semantic
      ? '<textarea name="customText" placeholder="正文" aria-label="文章正文"></textarea>'
      : '<textarea name="body" placeholder="正文"></textarea>'
const bundle = await panelBundle(`
    import {createRoot} from 'react-dom/client'
    import {DraftLesson} from './draft-lesson'
    import {WebCandidate} from '../training/web-candidate'
    window.trainingPanel = workbook => {
      const panel = createRoot(document.querySelector('main'))
      function render(data) {
        const item = data.sessions[0]
        const row = item.versions[0]
        const run = async (action, fields) => {
          const request = {action, ...fields, request_id:crypto.randomUUID(), stamp:data.stamp, scope:data.scope, platform:data.platform}
          render(await window.workbook(request))
          return true
        }
        panel.render(<WebCandidate key={data.stamp} room={{data,run}} item={item} row={row} changed={false}/>)
      }
      render(workbook)
    }
    window.openPanel = site => {
      const view = document.createElement('div')
      document.body.append(view)
      const guest = Object.assign(view, { getURL: () => window.guestURL, executeJavaScript:window.inspect })
      window.navigate = url => {
        window.guestURL = url
        guest.dispatchEvent(new Event('did-start-navigation'))
      }
      createRoot(document.querySelector('main')).render(<DraftLesson guest={guest} site={site} home="https://draft.invalid/"
        worker="desktop" api={window.api} acquire={()=>window.api("acquire")} release={()=>window.api("release")}
        back={()=>{window.finished=true}}/>)
    }
  `)

const browser = await chromium.launch({ channel: 'chrome', headless: true })
let service
try {
  const context = await browser.newContext({ serviceWorkers: 'block' })
  const requests = []
  const calls = []
  await context.route('**/*', route => {
    const url = route.request().url()
    requests.push(url)
    if (route.request().method() !== 'GET') return route.abort()
    const page = body => route.fulfill({ contentType: 'text/html;charset=utf-8', body: '<!doctype html>' + body })
    if (url === 'https://panel.invalid/') return page('<main></main>')
    if (url === origin + '/') return page(
      '<nav><a href="/profile/demo-author">我的主页</a> ' +
        '<a id="new" href="' + draftPath + '">写文章</a> ' +
        '<a href="/posts/new">发帖</a> ' +
        '<a href="/messages/new">写文章</a> ' +
        '<a href="https://external.invalid/new">写文章</a></nav>')
    if (![origin + draftPath, origin + '/posts/new'].includes(url)) return route.abort()
    const fields = url.endsWith('/posts/new')
      ? '<textarea name="content" placeholder="Content"></textarea><input name="headline" placeholder="Title">'
      : heading + editor
    return page(
      '<nav><a href="/profile/demo-author">我的主页</a></nav><main>' +
        (learned && url === origin + draftPath ? '<h1>写文章</h1>' : '') + '<form>' +
        fields +
        '<button>提交</button></form></main>'
    )
  })
  const guest = await context.newPage()
  const observation = await publicReader(guest, origin)
  service = await lessonService(observation.reader, observation.session, { training })
  const { site } = await service.send({ handshake: true })
  const panel = await context.newPage()
  let transfers = 0
  await panel.exposeFunction('inspect', async code => {
    if (calls.at(-1) === 'review_fill') assert.doesNotMatch(code, /review_fill|reopen|resolution|已自行处理|[a-f0-9]{64}/)
    assert.doesNotMatch(code, /私有内容|早茶随笔|另一篇内容|本地记录/)
    if (lookup && calls.at(-1) !== 'fill') assert.doesNotMatch(code, /🍵/)
    if (/茶🍵|春天的茶/.test(code)) {
      assert.equal(calls.at(-1), 'fill')
      assert.equal(++transfers, 1)
    }
    const result = await guest.evaluate(code)
    if (calls.at(-1)?.startsWith('public_')) assert.doesNotMatch(JSON.stringify(result) ?? '', /茶🍵|春天的茶/)
    assert.doesNotMatch(JSON.stringify(result) ?? '', /customHeading|customText|renamedHeading|local-caption|文章标题|文章正文/)
    return result
  })
  await panel.exposeFunction('api', async (route, body) => {
    assert.doesNotMatch(JSON.stringify(body ?? {}), /茶🍵|春天的茶|demo-author|private-input|draft\.invalid|<input/)
    assert.doesNotMatch(JSON.stringify(body ?? {}), /story-pad|写文章|customHeading|customText|renamedHeading|local-caption|文章标题|文章正文/)
    if (body?.rule?.title === 'semantic') assert.match(body.rule.field_digest, /^[a-f0-9]{64}$/)
    calls.push(body?.action ?? route)
    const result = await service.send({ draftLesson: route, body })
    if (body?.action === 'lookup') {
      assert.equal(body.query, '🍵')
      assert.equal(body.include_training, undefined)
      assert.doesNotMatch(JSON.stringify(result), /另一篇内容|私有内容|本地记录|春天的茶/)
    } else if (body) {
      assert.equal(body.query, undefined)
    }
    if (versions && route === '/worker/web-check') assert.equal(result.lesson_versions, 1)
    if (['library', 'pause_draft', 'erase_draft', 'restore_draft'].includes(body?.action)) {
      assert.doesNotMatch(JSON.stringify([body, result]), /demo-author|draft\.invalid|story-pad|茶🍵|path_digest|field_digest|ticket|option/)
      if (body.action === 'erase_draft') throw Error('Simulated loss after the service committed')
    }
    if (body?.action === 'history' || body?.action === 'review_fill') {
      assert.doesNotMatch(JSON.stringify(result), /tea|draft\.invalid|demo-author|春天|茶🍵|effect|attempt|digest|"review"|ticket|"choice"|option/)
      for (const item of result.items) {
        for (const token of Object.values(item.choices ?? {})) assert.match(token, /^[a-f0-9]{64}$/)
      }
      assert.equal(result.total, 1)
      assert.equal(result.uncertain, drift ? 1 : 0)
    }
    return result
  })
  await panel.goto('https://panel.invalid/')
  await panel.addScriptTag({ content: bundle })
  await panel.evaluate(id => window.openPanel(id), site)
  const click = name => panel.getByRole('button', { name, exact: true }).click({ timeout: 8000 })
  const check = () => click('接管并识别空白草稿页')
  const clean = async () => assert.deepEqual(await guest.evaluate(() => window.events), [])
  async function open(path) {
    await guest.goto(origin + path)
    await guest.evaluate(() => {
      window.events = []
      for (const event of ['submit', 'input', 'beforeinput', 'change', 'click', 'focusin', 'keydown'])
        document.addEventListener(event, () => window.events.push(event))
      for (const node of document.querySelectorAll('input,textarea')) {
        const descriptor = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), 'value')
        Object.defineProperty(node, 'value', {
          get() {
            window.events.push('read')
            return descriptor.get.call(this)
          },
          set(value) {
            window.events.push('write')
            descriptor.set.call(this, value)
          }
        })
      }
      const region = document.querySelector('[contenteditable]')
      if (region) {
        Object.defineProperty(region, 'textContent', {
          get() {
            window.events.push('read')
            return Object.getOwnPropertyDescriptor(Node.prototype, 'textContent').get.call(region)
          }
        })
      }
    })
    await panel.evaluate(url => window.navigate(url), guest.url())
    if (path === '/') await click('接管并查找新建入口')
    else await check()
  }
  await open('/')
  const choices = panel.getByRole('region', { name: '候选新建入口' })
  await expect(choices.getByRole('button')).toHaveCount(2)
  await expect(choices).not.toContainText('/messages/new')
  await expect(choices.getByText(/待示范/)).toHaveCount(2)
  await guest.evaluate(() => { document.querySelector('#new').href = '/studio/changed' })
  await click('标出入口 ' + draftPath)
  await expect(panel.getByRole('alert')).toContainText('入口已变化')
  await expect(choices).toHaveCount(0)
  await clean()
  await guest.evaluate(path => { document.querySelector('#new').href = path }, draftPath)
  await click('接管并查找新建入口')
  await click('标出入口 ' + draftPath)
  await expect(choices.getByRole('status')).toContainText('已在网页中标出')
  assert.equal(await guest.evaluate(() => document.querySelector('#new').getAnimations().length), 1)
  assert.equal(guest.url(), origin + '/')
  assert.equal(calls.includes('adopt'), false)
  await clean()
  await open(draftPath)
  await expect(choices).toHaveCount(0)
  await expect(panel.getByRole('button', { name: teach })).toBeVisible()
  const focus = () => guest.evaluate(() => [document.activeElement.tagName, scrollX, scrollY, location.href])
  const before = await focus()
  const outlines = () => guest.evaluate(() => document.getAnimations().map(anim => anim.effect.target.tagName))
  await click('标出标题框')
  await expect(panel.getByText(/已标出标题框/)).toBeVisible()
  assert.deepEqual(await outlines(), ['INPUT'])
  await click('标出正文框')
  await expect(panel.getByText(/已标出正文框/)).toBeVisible()
  assert.deepEqual(await outlines(), [plaintext ? 'DIV' : 'TEXTAREA'])
  assert.deepEqual(await focus(), before)
  assert.equal(calls.filter(x => x === 'locate').length, 2)
  assert.ok(!calls.some(x => ['adopt','verify','preview','fill'].includes(x)))
  await clean()
  await guest.evaluate(() => {
    const cover = document.createElement('div')
    cover.id = 'obstruction'
    cover.style.cssText = 'position:fixed;inset:0;background:white;z-index:100'
    document.body.append(cover)
  })
  await click('标出标题框')
  await expect(panel.getByRole('alert')).toContainText('无法标出字段')
  assert.ok(!(await outlines()).includes('INPUT'))
  await expect(panel.getByRole('button', { name: teach })).toHaveCount(0)
  await guest.evaluate(() => document.querySelector('#obstruction').remove())
  await check()
  await expect(panel.getByRole('button', { name: teach })).toBeVisible()
  await clean()
  if (learned) {
    await expect(panel.getByText(/当前页 · 新建文章/)).toContainText(draftPath)
    await guest.evaluate(() => { document.querySelector('h1').textContent = '新建帖子' })
    await click(teach)
    await expect(panel.getByRole('alert')).toContainText('页面、账号或计划已变化')
    assert.equal(calls.includes('adopt'), false)
    await guest.evaluate(() => { document.querySelector('h1').textContent = '写文章' })
    await check()
    await expect(panel.getByText(/当前页 · 新建文章/)).toContainText(semantic ? '标题（标签识别）' : '标题（title）')
  }
  if (semantic) await expect(panel.getByText(/按占位提示和关联标签识别/)).toBeVisible()
  await guest.evaluate(name => document.querySelector('input').setAttribute('name', name), semantic ? 'renamedHeading' : 'headline')
  await click(teach)
  await expect(panel.getByRole('alert')).toContainText('页面、账号或计划已变化')
  assert.equal(calls.includes('adopt'), false)
  await guest.evaluate(name => document.querySelector('input').setAttribute('name', name), titleField)
  await check()
  await click(teach)
  await expect(panel.getByText(/同一页面只计一次/)).toBeVisible()
  await check()
  await expect(panel.getByText(/同一页面只计一次/)).toBeVisible()
  await expect(panel.getByRole('button', { name: '验证当前空白页' })).toHaveCount(0)
  await expect(panel.getByRole('button', { name: '核对本地草稿长度' })).toHaveCount(0)
  await clean()
  for (let pass = 1; pass <= 2; pass++) {
    await open(draftPath)
    await expect(panel.getByText(/两次一致的长度限制/)).toContainText('标题上限 2')
    await click('验证当前空白页')
    await expect(panel.getByText('已验证 ' + pass + '/2 次', { exact: false })).toBeVisible()
    const target = await service.send({draftLesson:'trainingTarget'})
    assert.equal(target.verified, pass === 2)
    assert.deepEqual(target.limits, {title:pass === 2 ? 2 : -1, body:-1})
    if (pass === 2) {
      assert.equal(target.editor, plaintext ? '纯文本编辑区' : '多行文本框')
      assert.equal(target.purpose, learned ? '新建文章' : '新建草稿')
    }
    await clean()
  }
  if (semantic) {
    await guest.evaluate(() => document.querySelector('input').setAttribute('name', 'renamedHeading'))
    await check()
    await expect(panel.getByRole('button', {name:'确认变化并冻结'})).toBeVisible()
    await expect(panel.getByText(/字段名称或标签已变化/)).toBeVisible()
    await click('标出标题框')
    await expect(panel.getByText(/已标出标题框/)).toBeVisible()
    assert.deepEqual(await outlines(), ['INPUT'])
    await expect(panel.getByRole('button', {name:'确认变化并冻结'})).toBeVisible()
    await expect(panel.getByRole('button', {name:'核对本地草稿长度'})).toHaveCount(0)
    await guest.evaluate(name => document.querySelector('input').setAttribute('name', name), titleField)
    await check()
    await expect(panel.getByText(/字段已验证/)).toBeVisible()
    await clean()
  }
  if (linked) {
    const label = guest.locator('label[for]')
    await label.evaluate(node => { node.textContent = '标题' })
    await check()
    await expect(panel.getByRole('button', {name:'确认变化并冻结'})).toBeVisible()
    await label.evaluate(node => { node.style.visibility = 'hidden' })
    await check()
    await expect(panel.getByRole('alert')).toContainText('没有找到唯一的空白标题和正文框')
    await label.evaluate(node => { node.style.visibility = ''; node.textContent = '文章标题' })
    await check()
    await expect(panel.getByText(/字段已验证/)).toBeVisible()
    await clean()
  }
  if (training) {
    const data = await service.send({draftLesson:'workbook'})
    const pasted = await service.send({draftLesson:'workbook',body:{
      action:'paste', platform:site, stamp:data.stamp, scope:data.scope, request_id:'private',
      title:'茶🍵',body:manuscript,scene:'日常记录'
    }})
    await click('核对本地草稿长度')
    await expect(panel.getByText('没有可核对的公开草稿。')).toBeVisible()
    const desk = await context.newPage()
    await desk.exposeFunction('workbook', body => service.send({draftLesson:'workbook',body}))
    await desk.goto('https://panel.invalid/')
    await desk.addScriptTag({content:bundle})
    await desk.evaluate(workbook => window.trainingPanel(workbook), pasted)
    const button = name => desk.getByRole('button', {name,exact:true})
    const choose = async () => {
      await button('选作网页草稿').click()
      await desk.getByLabel('网页候选的公开依据').selectOption('tea')
      await expect(button('仅列为本站候选')).toBeDisabled()
      await desk.getByRole('checkbox').check()
      await button('仅列为本站候选').click()
      await expect(button('撤回网页候选')).toBeVisible()
    }
    await choose()
    await click('核对本地草稿长度')
    await expect(panel.getByText('本站训练稿 · 第 1 版')).toBeVisible()
    await button('撤回网页候选').click()
    await expect(button('选作网页草稿')).toBeVisible()
    await click('核对本地草稿长度')
    await expect(panel.getByText('没有可核对的公开草稿。')).toBeVisible()
    await choose()
    await desk.close()
    assert.equal(transfers, 0)
    await clean()
  }
  await click('核对本地草稿长度')
  await expect(panel.getByText('茶🍵')).toBeVisible()
  await expect(panel.getByText('标题 3/2（超出 1） · 正文 ' + manuscript.length + '（上限未知）')).toBeVisible()
  await expect(panel.locator('body')).not.toContainText(/春天的茶|私有内容/)
  await expect(panel.getByRole('button', { name: '预览并核对填写' })).toHaveCount(0)
  await guest.evaluate(() => {
    document.querySelector('input').maxLength = 4
  })
  await click('核对本地草稿长度')
  await expect(panel.getByRole('alert')).toContainText('页面、账号或计划已变化')
  assert.equal(calls.filter(x => x === 'compare').length, training ? 4 : 1)
  await expect(panel.getByText('茶🍵')).toHaveCount(0)
  await clean()
  await check()
  await click('核对本地草稿长度')
  await click('预览并核对填写')
  await expect(panel.getByRole('dialog')).toContainText('春天的茶')
  if (training) await expect(panel.getByRole('dialog')).toContainText('本站训练稿 · 第 1 版')
  await expect(panel.getByRole('dialog')).toContainText(draftPath)
  await expect(panel.getByRole('dialog')).toContainText('demo-author')
  await expect(panel.getByRole('button', { name: '填写一次' })).toBeDisabled()
  await panel.getByRole('checkbox').check()
  await click('取消')
  assert.equal(calls.includes('fill'), false)
  await click('预览并核对填写')
  await panel.getByRole('checkbox').check()
  await panel.evaluate(() => window.dispatchEvent(new Event('pagehide')))
  await expect(panel.getByRole('dialog')).toHaveCount(0)
  await expect(panel.locator('body')).not.toContainText('春天的茶')
  assert.equal(calls.includes('fill'), false)
  await clean()
  await check()
  await click('核对本地草稿长度')
  if (plaintext) {
    await click('预览并核对填写')
    await expect(panel.getByRole('dialog')).toContainText('空白纯文本编辑区')
    await guest.evaluate(() => { document.querySelector('[contenteditable]').contentEditable = 'true' })
    await panel.getByRole('checkbox').check()
    await click('填写一次')
    await expect(panel.getByRole('alert')).toContainText('没有找到唯一的空白标题和正文框')
    assert.equal(calls.includes('fill'), false)
    await clean()
    await guest.evaluate(() => { document.querySelector('[contenteditable]').contentEditable = 'plaintext-only' })
    await check()
    await click('核对本地草稿长度')
  }
  await click('预览并核对填写')
  await expect(panel.getByRole('dialog')).toContainText('demo-author')
  await guest.evaluate(() => {
    document.querySelector('nav a').href = '/profile/other'
  })
  await expect(panel.getByRole('button', { name: '填写一次' })).toBeDisabled()
  await panel.getByRole('checkbox').check()
  await click('填写一次')
  await expect(panel.getByRole('alert')).toContainText('页面、账号或计划已变化')
  assert.equal(calls.includes('fill'), false)
  await clean()
  await guest.evaluate(() => {
    document.querySelector('nav a').href = '/profile/demo-author'
  })
  if (lookup) await service.send({draftLesson:'moreDrafts'})
  await check()
  await click('核对本地草稿长度')
  async function chooseOlder() {
    await expect(panel.getByText('本地记录')).toBeVisible()
    await expect(panel.getByText('茶🍵')).toHaveCount(0)
    await panel.getByRole('textbox', { name: '普通草稿标题' }).fill('🍵')
    await click('查找普通草稿')
    await expect(panel.getByText(/早茶随笔/)).toHaveCount(10)
    await expect(panel.getByText('茶🍵')).toHaveCount(0)
    await click('下一页')
    await expect(panel.getByText('普通草稿 · 第 2 页')).toBeVisible()
    await expect(panel.getByText('茶🍵')).toBeVisible()
    await expect(panel.getByRole('button', { name: '下一页' })).toBeDisabled()
    await expect(panel.locator('body')).not.toContainText(/春天的茶|私有内容|另一篇内容/)
  }
  if (lookup) {
    await chooseOlder()
    await click('上一页')
    await expect(panel.getByText(/早茶随笔/)).toHaveCount(10)
    await click('下一页')
    await expect(panel.getByText('茶🍵')).toBeVisible()
    assert.equal(transfers, 0)
  }
  await click('预览并核对填写')
  await expect(panel.getByRole('button', { name: '填写一次' })).toBeDisabled()
  await panel.getByRole('checkbox').check()
  if (drift) {
    await guest.evaluate(mode => {
      const title = document.querySelector('input')
      const body = document.querySelector('textarea,[contenteditable]')
      const heading = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')
      const text = body instanceof HTMLTextAreaElement
        ? Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')
        : Object.getOwnPropertyDescriptor(Node.prototype, 'textContent')
      const onFrame = () => {
        if (!heading.get.call(title)) return requestAnimationFrame(onFrame)
        setTimeout(() => {
          if (mode === 'reset') text.set.call(body, '手动接管')
          if (mode === 'replace') body.replaceWith(body.cloneNode(true))
          if (mode === 'account') document.querySelector('nav a').href = '/profile/other'
          if (mode === 'captcha') document.querySelector('main').setAttribute('data-captcha', '')
          if (mode === 'caption') document.querySelector('label[for]').textContent = '标题'
          window.changed = mode
        }, 100)
      }
      requestAnimationFrame(onFrame)
    }, drift)
  }
  await click('填写一次')
  if (drift) {
    await expect(panel.getByRole('alert')).toContainText('填写结果未确认')
    assert.equal(await guest.evaluate(() => window.changed), drift)
    assert.equal(calls.includes('record'), false)
  } else {
    await expect(panel.getByText(/已核对两个输入框/)).toBeVisible()
  }
  assert.equal(transfers, 1)
  if (training) {
    const result = await service.send({draftLesson:'workbook'})
    assert.deepEqual(Object.values(result.website.picks).map(pick => pick.state), [outcome])
    console.log('Scoped training exercise:', outcome, 'No published manuscript.')
  }
  await clean()
  assert.deepEqual(await guest.evaluate(name => new FormData(document.querySelector('form')).getAll(name), titleField), ['茶🍵'])
  if (plaintext) {
    assert.deepEqual(await guest.evaluate(() => {
      const region = document.querySelector('[contenteditable]')
      return [region.childNodes.length, region.firstChild.nodeType, region.firstChild.nodeValue]
    }), [1, 3, drift === 'reset' ? '手动接管' : manuscript])
  } else {
    assert.deepEqual(await guest.evaluate(name => new FormData(document.querySelector('form')).getAll(name), bodyField), [
      drift === 'reset' ? '手动接管' : manuscript
    ])
  }
  await open(draftPath)
  await click('核对本地草稿长度')
  if (lookup) await chooseOlder()
  await expect(panel.getByText(drift ? /填写结果未确认/ : /曾填入网页/)).toBeVisible()
  if (lookup) console.log('Older local draft found twice. Search stayed local. One transfer and no retry.')
  await expect(panel.getByRole('button', { name: '预览并核对填写' })).toHaveCount(0)
  assert.deepEqual(
    calls.filter(x => ['fill', 'record'].includes(x)),
    drift ? ['fill'] : ['fill', 'record']
  )
  await clean()
  await open('/')
  await expect(choices.getByText(/路径已验证/)).toHaveCount(1)
  await expect(choices.getByText(/待示范/)).toHaveCount(1)
  await clean()
  if (manageOnly) {
    await retireDraft({guest,panel,service,calls,click,clean})
    await readReceipts({guest,panel,click,calls,training,outcome}, false)
    if (drift) await checkUncertain({guest,panel,click,calls})
    await clean()
  } else {
    await open('/posts/new')
    await click('确认变化并冻结')
    await click('保存为新版本')
    if (versions) {
      await expect(panel.getByRole('button', { name: '回退字段规则' })).toBeVisible()
      await open('/')
      await guest.evaluate(() => document.querySelector('#new').remove())
      await click('接管并管理草稿规则')
      const rules = panel.getByRole('region', { name: '已学草稿规则' })
      await expect(rules).toContainText('已验证的历史版式')
      await rules.getByText(/已验证的历史版式/).click()
      await click('回退草稿字段到版本 1')
      await click('取消')
      assert(!calls.includes('restore_draft'))
      await click('回退草稿字段到版本 1')
      await click('确认回退规则')
      await expect(panel.getByText(/版本 3 · 已验证 0\/2 次/)).toBeVisible()
      await clean()
      for (let pass = 1; pass <= 2; pass++) {
        await open(draftPath)
        await click('验证当前空白页')
        await expect(panel.getByText('已验证 ' + pass + '/2 次', { exact: false })).toBeVisible()
        const target = await service.send({draftLesson:'trainingTarget'})
        assert.equal(target.verified, pass === 2)
        await clean()
      }
      assert.equal(transfers, 1)
      console.log('Missing editor: recovered version 1 from the library, revalidated twice, no extra transfer.')
    } else {
      await click('回退字段规则')
      await click('恢复并重新验证')
      await expect(panel.getByText(/版本 3.*已验证 0\/2 次/)).toBeVisible()
    }
    await clean()
    await guest.evaluate(() => {
      document.querySelector('textarea').value = 'private-input'
      window.events = []
    })
    const count = calls.filter(x => x === 'inspect').length
    await check()
    await expect(panel.getByRole('alert')).toContainText('空白标题')
    assert.equal(calls.filter(x => x === 'inspect').length, count)
    await clean()
  }
  await click('结束接管')
  await expect.poll(() => panel.evaluate(() => window.finished)).toBe(true)
  assert.deepEqual(
    calls.filter(x => ['adopt', 'verify', 'restore', 'restore_draft'].includes(x)),
    ['adopt', 'verify', 'verify', ...(manageOnly ? [] : ['verify', 'adopt']),
      ...(versions ? ['restore_draft', 'verify', 'verify'] : manageOnly ? [] : ['restore'])]
  )
  assert.deepEqual(requests, [
    'https://panel.invalid/',
    origin + '/',
    ...Array(3).fill(origin + draftPath),
    ...(training ? ['https://panel.invalid/'] : []),
    origin + draftPath,
    origin + '/',
    ...(manageOnly ? [] : [origin + '/posts/new']),
    ...(versions ? [origin + '/', origin + draftPath, origin + draftPath] : [])
  ])
  await observation.verify(service, site)
  if (manageOnly) {
    // Return to the same signed-in account after checking that the public
    // reader rejected the identity switch. No navigation or new editor.
    await guest.evaluate(() => { document.querySelector('nav a').href='/profile/demo-author' })
    await panel.evaluate(url => {
      window.finished=false
      window.navigate(url)
    }, guest.url())
    await click('接管并管理草稿规则')
    await expect(panel.getByText(/没有已学的草稿规则/)).toBeVisible()
    await readReceipts({guest,panel,click,calls,training,outcome}, true)
    await click('结束接管')
    await expect.poll(() => panel.evaluate(() => window.finished)).toBe(true)
    console.log('Read-only history and latest byline check retained after deletion. Original result unchanged.')
  }
  if (training) {
    const result = await service.send({draftLesson:'workbook'})
    const [picked] = Object.values(result.website.picks)
    assert.equal(picked.state, outcome)
    assert.equal(picked.public_check.state, 'different')
    assert.deepEqual(Object.keys(picked.public_check).sort(), ['observed_at','state'])
    console.log('Training version retained its own readback and the subsequent public byline discrepancy.')
  }
  if (process.argv.includes('--public')) {
    await verifyOpenedArticle({ guest, origin, panel, click, calls, outcome })
    assert.equal(transfers, 1)
  }
  console.log(draftPath, linked ? 'linked' : semantic ? 'semantic' : 'standard', plaintext ? 'Plaintext region' : 'Native textarea', drift ?? 'stable', outcome,
    calls.filter(x => x === 'locate').length, 'location checks,',
    'verified: one explicit transfer, no submits, model calls or extra requests. Deduplication and public evidence checked.')
} finally {
  await browser.close()
  await service?.close()
}
