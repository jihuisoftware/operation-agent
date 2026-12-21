/** A local HTTPS fixture in a fresh guest partition. No web or model credentials. */
import assert from 'node:assert/strict'
import { readFile, realpath, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { expect } from '@playwright/test'

const origin = 'https://classroom.invalid'
const collection = process.argv.includes('--collection-articles')
const detail = collection ? '/ja/community/posts/' : '/ja/post/'
const search = (collection ? detail : '/ja/') + 'find?q='
const loading = process.argv.includes('--loading')
const reading = process.argv.includes('--reading')

function pages() {
  const keywords = { demo: ['sample'], tea: ['a'], coffee: ['a'], none: [], fruit: ['b'], book: ['demo', 'a', 'b', 'public'] }
  if (reading) Object.assign(keywords, { watch: ['public'], later: ['b'] })
  const files = {
    '/': '<form action="' + (collection ? 'ja/community/posts/find' : '/ja/find') +
      '"><input type="search" name="q"><button>搜索</button></form>',
    [search + 'drift']: '<section aria-label="搜索结果"><article><a href="' + detail + 'revised">改版</a></article></section>'
  }
  for (const [word, items] of Object.entries(keywords)) {
    const cards = items.map(id => '<li><a href="' + detail + id + '">' + id + '</a></li>').join('')
    const paid = '<li data-sponsored><a href="' + detail + 'promo-' + word + '">推广</a></li>'
    let content = cards ? '<ul>' + paid + cards + '</ul>' : '<p role="status" data-search-empty>无结果</p>'
    if (collection) {
      const posts = '<section><h3>帖子</h3>' + content + '</section>'
      const other = '<section><h3>文章</h3><article><a href="/ja/forum/posts/public">不同栏目</a></article></section>'
      content = word === 'book' ? posts + other : other + posts
    }
    files[search + word] = '<ul><li><a href="/ja/post/related">相似文章</a></li></ul>' +
      '<section aria-labelledby="result-' + word + '"><h2 id="result-' + word + '">検索結果</h2>' +
      content + '</section>'
  }
  if (collection) {
    for (const key of Object.keys(files)) {
      if (key.startsWith(search)) files[key] = '<form><input type="search" name="q"></form>' + files[key]
    }
  }
  if (loading) {
    // A stale, distinct result could falsely pass the second trial. A stale
    // duplicate could wrongly fail it. Exercise both in the actual webview.
    files[search + 'stuck'] = files[search + 'fruit'].replace('<section ', '<section aria-busy="true" ')
    files[search + 'fruit'] = files[search + 'tea'].replace('<section ', '<section aria-busy="true" ')
  }
  for (const id of keywords.book) {
    files[detail + id] = '<nav><a href="' + search + 'book">返回</a></nav>' +
      '<article><header><h1>公开资料 ' + id + '</h1></header><section itemprop="articleBody">' +
      '<p>本机模拟文章，用于核对在手机和网页共享信息之前的确认步骤。</p></section></article>'
  }
  return files
}

async function install(instance) {
  return instance.evaluateHandle(({ app }, { target, fixtures, query }) => {
    const state = { served: [], rejected: 0, visits: [] }
    const base = app.getPath('userData') + '/Partitions/'
    app.on('session-created', session => {
      const location = session.storagePath
      if (!location?.startsWith(base) || !/^operations-[a-f0-9]{64}$/.test(location.slice(base.length))) return
      session.protocol.handle('https', request => {
        const url = new URL(request.url)
        const key = url.pathname + url.search
        if (request.method !== 'GET' || url.origin !== target || !Object.hasOwn(fixtures, key)) {
          if (url.origin === target && url.pathname !== '/favicon.ico') state.rejected++
          return new Response('', { status: 404 })
        }
        const page = key === query + 'watch' && state.visits.length ? query + 'later' : key
        if (key === query + 'watch') state.visits.push(Date.now())
        state.served.push(key)
        return new Response('<!doctype html><meta charset="utf-8"><main>' + fixtures[page] + '</main>', {
          headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store',
            'Content-Security-Policy': "default-src 'none'; form-action 'none'; base-uri 'none'" }
        })
      })
    })
    return state
  }, { target: origin, fixtures: pages(), query: search })
}

function button(area, name) {
  return area.getByRole('button', { name, exact: true })
}

async function open(window) {
  await window.bringToFront()
  await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({ timeout: 15000 })
  await button(window, '添加平台').click({ timeout: 15000 })
  const dialog = window.getByRole('dialog')
  await dialog.getByLabel('平台名称或网址').fill(origin + '/')
  await dialog.getByLabel('显示名称').fill('教学站')
  await expect(dialog.getByLabel('显示名称')).toHaveValue('教学站')
  const submit = button(dialog, '确认添加')
  await expect(submit).toBeEnabled()
  await submit.focus()
  await expect(submit).toBeFocused()
  await submit.press('Enter')
  try {
    await expect(dialog).toBeHidden({timeout: 15000})
    await button(window, '教学站打开／登录').click({timeout: 15000})
  } catch (error) {
    console.error('site registration', await dialog.getByRole('button').allTextContents(),
      (await window.getByRole('alert').allTextContents()).join(' ').slice(-180),
      await window.getByRole('button', {name: /打开／登录/}).count())
    throw error
  }
  const area = window.getByRole('region', { name: '教学站页面' })
  await expect(area).toBeVisible({ timeout: 15000 })
  return area
}

async function ready(guest, path) {
  await expect.poll(() => guest.evaluate(view =>
    view.isLoadingMainFrame() ? null : view.getURL()), { timeout: 15000 }).toBe(origin + path)
}

async function follow(guest, from, to) {
  await ready(guest, from)
  // Equivalent to the operator choosing a link on the simulated site.
  assert.ok(Object.hasOwn(pages(), to))
  await guest.evaluate((view, { current, href }) => {
    if (view.getURL() !== current) throw new Error('演练页面已切换')
    return view.executeJavaScript('document.querySelector(' + JSON.stringify('a[href="' + href + '"]') + ').click()')
  }, { current: origin + from, href: to })
  await ready(guest, to)
}

async function lessonDatabase() {
  const root = await realpath(process.cwd())
  const file = await realpath(await readFile(path.join(root, 'lesson-directory'), 'utf8'))
  assert.ok(file.startsWith(root + path.sep) && path.basename(file) === 'workspaces.db')
  return new DatabaseSync(file, { readOnly: true })
}

export async function initialObservation() {
  // A first login observation can arrive while the user is still teaching.
  // It must invalidate any prior article permission, even on the offline site.
  const db = await lessonDatabase()
  try {
    const probe = db.prepare("SELECT count(*) AS n FROM account_logins WHERE platform='xiaohongshu'")
    await expect.poll(() => probe.get().n, { timeout: 30000 }).toBe(1)
  } finally {
    db.close()
  }
}

export async function waitForRelease(stage) {
  // Let the real worker finish any foreground lease before closing the
  // application. Never delete a lease to make the next version's probe pass.
  const db = await lessonDatabase()
  try {
    const leases = db.prepare('SELECT count(*) AS n FROM account_leases WHERE expires > unixepoch()')
    let idleSince = null
    let occupied = false
    await expect.poll(() => {
      if (leases.get().n) {
        occupied = true
        idleSince = null
        return false
      }
      idleSince ??= Date.now()
      return Date.now() - idleSince >= 2500
    }, { timeout: 65000, intervals: [250] }).toBe(true)
    console.log(stage, 'account free before closing packaged window, observed lease:', occupied)
  } finally {
    db.close()
  }
}

async function replaceBusyList(guest) {
  await ready(guest, search + 'fruit')
  const db = await lessonDatabase()
  try {
    const pending = db.prepare(`SELECT count(*) AS n FROM search_lessons
       WHERE json_extract(data, '$.pending.next')='observe'
         AND json_extract(data, '$.pending.wait_for_results') IS NULL`)
    await expect.poll(() => pending.get().n, { timeout: 3000, intervals: [40] }).toBe(1)
    await guest.evaluate((view, {current, base}) => {
      if (view.getURL() !== current) throw new Error('演练页面已切换')
      return view.executeJavaScript(`new Promise(resolve => setTimeout(() => {
        const region = document.querySelector('section[aria-busy="true"]')
        const base = ${JSON.stringify(base)}
        const link = region?.querySelector('a[href="' + base + 'a"]')
        if (!link) return resolve(false)
        link.setAttribute('href', base + 'b')
        region.removeAttribute('aria-busy')
        resolve(true)
      }, 300))`)
    }, { current: origin + search + 'fruit', base: detail }).then(updated => assert.equal(updated, true))
  } finally {
    db.close()
  }
}

async function teachSearch(area, guest) {
  // The entry itself must wait for the account heartbeat. A second click
  // would hide a race between the first poll and the guest loading.
  await button(area, '学习搜索').click({ timeout: 25000 })
  await button(area, '查找搜索入口').click({ timeout: 10000 })
  await area.getByLabel('探索关键词').fill('demo')
  await button(area, '允许本次探索').click()
  if (collection) {
    await expect(area.getByRole('group', { name: '选择结果分类' })).toBeVisible()
    await expect(button(area, '确认步骤')).toHaveCount(0)
    await button(area, '「帖子」中的列表').click()
    await expect(area).toContainText('请保持栏目搜索框可见')
    await expect(area).toContainText('「帖子」中的列表')
  } else await expect(area).toContainText('「搜索结果」区的列表')
  await expect(area).toContainText('本次发现 1 条')
  await button(area, '确认步骤').click()
  await expect(area).toContainText('试跑已通过 0/2 次')
  const input = area.getByLabel('搜索关键词')
  for (const [term, result] of [['tea', '试跑已通过 1/2 次'], ['coffee', '与第一次相同'],
    ['none', '没有找到结果'], ...(loading ? [['stuck', '搜索结果仍在加载']] : []), ['fruit', '搜索已验证']]) {
    await input.fill(term)
    await button(area, '允许本次试跑').click()
    if (loading && term === 'fruit') await replaceBusyList(guest)
    await expect(area).toContainText(result, { timeout: 10000 })
    if (term === 'stuck') await expect(area).toContainText('试跑已通过 1/2 次')
  }
  await initialObservation()
  await input.fill('book')
  await button(area, '仅搜索一次').click()
  await expect(area).toContainText('已核对 4 条结果')
  console.log('packaged webview: search discovered, rotating promotion ignored,', loading ? '2/5' : '2/4', 'passed, four public IDs')
}

async function checkTrial(area, guest) {
  const root = await realpath(process.cwd())
  const file = await realpath(await readFile('lesson-topic', 'utf8'))
  assert.ok(file.startsWith(path.join(root, 'home/profile') + path.sep))
  const midnight = await readFile('trial-midnight', 'utf8')
  assert.ok(Number.isFinite(Date.parse(midnight)))
  const db = new DatabaseSync(file, {readOnly:true})
  try {
    const known = db.prepare("SELECT json_extract(data,'$.visibility') AS visibility, json_extract(data,'$.value') AS value FROM objects WHERE kind='metric'")
    const compare = async (author, iso, label, hidden) => {
      await guest.evaluate((view, {expected, author, iso}) => {
        if (view.getURL() !== expected) throw new Error('核对页面已变化')
        return view.executeJavaScript(`(() => {
          const header = document.querySelector('article > header')
          header.querySelectorAll('a,time').forEach(node => node.remove())
          const author = document.createElement('a')
          author.rel = 'author'
          author.href = ${JSON.stringify('/profile/' + author)}
          author.textContent = '署名'
          const time = document.createElement('time')
          time.setAttribute('itemprop', 'datePublished')
          time.dateTime = ${JSON.stringify(iso)}
          time.textContent = '发布时间'
          header.append(author, time)
        })()`)
      }, { expected: origin + detail + 'public', author, iso })
      await button(area, '仅预览当前正文').click()
      await button(area, '同时核对公开署名和日期').click()
      await expect(area).toContainText(label, {timeout:15000})
      const [sample] = known.all()
      assert.equal(sample.value, 7)
      assert.equal(sample.visibility, hidden ? 'trial_disputed' : null)
    }
    await compare('different', new Date(Date.parse(midnight) - 1000).toISOString(), '署名、发布日期仍有差异', true)
    await button(area, '仅预览当前正文').click()
    await button(area, '与已登记样稿核对').click()
    await expect(area).toContainText('未核验发布账号和日期。署名、发布日期仍有差异')
    assert.equal(known.get().visibility, 'trial_disputed')
    await compare('demo', midnight, '公开署名标识一致，发布日期一致', false)
    assert.equal(db.prepare("SELECT count(*) AS n FROM objects WHERE kind='source'").get().n, 0)
    console.log('packaged trial: mismatch suppressed reading, text alone kept hold, full recheck restored reading')
  } finally {
    db.close()
  }
}

async function readEarlier(window, area, guest, log) {
  const timeZone = await readFile('test-reading', 'utf8')
  const format = new Intl.DateTimeFormat('sv-SE', { timeZone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
  const target = Math.ceil((Date.now() + 12000) / 60000) * 60000
  const times = [format.format(target), format.format(target + 60000)]
  await writeFile('expected-slots', JSON.stringify(times), { flag: 'wx' })
  await area.getByLabel('搜索关键词').fill('watch')
  await button(area, '预约今日搜索').click()
  await area.getByLabel('预约时间').fill(times[0])
  await button(area, '添加时间').click()
  await area.getByLabel('预约时间 2').fill(times[1])
  await area.getByRole('checkbox', { name: /暂存本组未入库/ }).check()
  await button(area, '核对预约').click()
  const dialog = window.getByRole('dialog')
  await expect(dialog).toContainText(origin + search + 'watch')
  await expect(dialog).toContainText(times.join('、'))
  await button(dialog, '确认预约 2 次').click()
  await expect(area).toContainText('已预约')
  await expect(area).toContainText('已核对 1 条结果', { timeout: 90000 })
  await expect(area).toContainText('本组新增 1 条', { timeout: 90000 })
  await ready(guest, search + 'watch')
  const { visits, served } = await log.jsonValue()
  assert.equal(visits.length, 2)
  visits.forEach((time, i) => assert.ok(time >= target + i * 60000 && time < target + (i + 1) * 60000))
  assert.deepEqual(served.slice(-2), [search + 'watch', search + 'watch'])
  await button(area, '核对待读网址').click()
  await expect(dialog).toContainText(origin + detail + 'public')
  assert.deepEqual((await log.jsonValue()).served, served)
  await button(dialog, '确认只打开这篇').click()
  await expect(area).toContainText('已打开待读文章')
  await ready(guest, detail + 'public')
  console.log('packaged reading: two scheduled searches, first result opened only after explicit approval')
}

async function teachArticle(area, guest, window, log) {
  const list = search + 'book'
  for (const [id, n] of [['demo', 0], ['a', 1], ['b', 2]]) {
    await follow(guest, list, detail + id)
    if (n === 0) {
      await button(area, '识别当前文章').click()
      await expect(area).toContainText('文章页头和单独标记的正文区')
      await button(area, '确认正文步骤').click()
    } else {
      await button(area, '试跑当前文章').click()
    }
    await expect(area).toContainText(n === 2 ? '已验证，每次单独确认' : '试跑 ' + n + '/2')
    await expect(area.getByText('公开资料 ' + id, { exact: true })).toHaveCount(0)
    await follow(guest, detail + id, list)
  }
  if (reading) await readEarlier(window, area, guest, log)
  else await follow(guest, list, detail + 'public')
  await button(area, '仅预览当前正文').click()
  await expect(area).toContainText('公开资料 public')
  await button(area, '丢弃预览').click()
  await expect(button(area, '确认公开并加入资料库')).toHaveCount(0)
  if (process.argv.includes('--check-trial')) await checkTrial(area, guest)
  await button(area, '仅预览当前正文').click()
  await button(area, '确认公开并加入资料库').click()
  await expect(area).toContainText('已保存到当前主题的资料库')
}

async function restore(area, guest) {
  await follow(guest, detail + 'public', search + 'book')
  await area.getByLabel('搜索关键词').fill('drift')
  await button(area, '仅搜索一次').click()
  await expect(area).toContainText('已暂停 · 结果布局变化')
  await expect(button(area, '仅搜索一次')).toHaveCount(0)
  await button(area, '重新识别当前页').click()
  await expect(area).toContainText('「搜索结果」区的文章卡片')
  await button(area, '保存为新版本并重新验证').click()
  await button(area, '历史版本').click()
  await expect(area).toContainText(loading ? '试跑 · 成功 2/5 次（40%）' : '试跑 · 成功 2/4 次（50%）')
  await expect(area).toContainText('失败中有 1 次没有结果，1 次结果与第一次相同')
  await button(area, '回退到版本 1 并重新验证').click()
  await expect(area).toContainText('版本 3 · 试跑已通过 0/2 次')
  await expect(button(area, '仅搜索一次')).toHaveCount(0)
  await expect(button(area, '仅预览当前正文')).toHaveCount(0)
  console.log('packaged webview: layout frozen, version 2 confirmed, version 1 restored as unverified version 3')
}

export async function exercise(instance, window) {
  const log = await install(instance)
  const area = await open(window)
  const guest = area.locator('webview')
  try {
    await ready(guest, '/')
    await teachSearch(area, guest)
    await teachArticle(area, guest, window, log)
    const drift = process.argv.includes('--drift')
    if (drift) await restore(area, guest)
    const result = await log.jsonValue()
    assert.equal(result.rejected, 0)
    const list = search + 'book'
    const terms = ['demo', 'tea', 'coffee', 'none', ...(loading ? ['stuck'] : []), 'fruit', 'book']
    assert.deepEqual(result.served, ['/', ...terms.map(term => search + term),
      detail + 'demo', list, detail + 'a', list, detail + 'b', list,
      ...(reading ? [search + 'watch', search + 'watch'] : []), detail + 'public',
      ...(drift ? [list, search + 'drift'] : [])])
    console.log('packaged webview: article demo, two trials, discarded preview, confirmed preview,', result.served.length, 'requests')
  } catch (error) {
    console.error('synthetic site', await log.jsonValue())
    if (await area.isVisible()) console.error('teaching controls:', (await area.innerText()).slice(-420))
    throw error
  }
}
