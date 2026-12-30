/** Drive the actual approval UI. The isolated gateway owns the queue, permits and receipts. */
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { expect } from '@playwright/test'
import { clipBytes, editor, sampleSites } from './distribution-pages.mjs'

export async function install(instance) {
  const ids = JSON.parse(await readFile('distribution-sites.json', 'utf8'))
  const custom = Object.keys(ids).find(id => id.startsWith('manual-'))
  assert(custom)
  const pages = {}
  for (const [site, [host, actor, profile]] of Object.entries(sampleSites(custom))) {
    assert.equal(ids[site], actor)
    pages[host] = {
      home: profile + '<nav><a href="/new">写文章</a></nav>',
      editor: editor(profile, actor, ['zhihu', 'wechat', custom].includes(site), site === 'douyin')
    }
  }

  return instance.evaluateHandle(({ app, webContents }, pages) => {
    const base = app.getPath('userData') + '/Partitions/'
    const seen = new Set()
    const state = { visits: [], blocked: 0, submitted: [] }
    const listen = session => {
      const dir = session.storagePath
      if (seen.has(session) || !dir?.startsWith(base) || !/^operations-[a-f0-9]{64}$/.test(dir.slice(base.length)))
        return
      seen.add(session)
      session.protocol.handle('https', req => {
        const { host, pathname } = new URL(req.url)
        const page = Object.hasOwn(pages, host) && pages[host]
        if (req.method !== 'GET') {
          state.blocked++
          return new Response('', { status: 405 })
        }
        if (!page || !['/', '/new', '/clicked'].includes(pathname)) return new Response('', { status: 404 })
        if (pathname === '/clicked') {
          state.submitted.push(host)
          return new Response('ok')
        }
        state.visits.push(host + pathname)
        const body =
          pathname === '/'
            ? page.home
            : page.editor +
              '<script>document.querySelector("button").addEventListener("click",()=>fetch("/clicked"))</script>'
        return new Response('<!doctype html><meta charset="utf-8">' + body, {
          headers: {
            'Content-Type': 'text/html;charset=utf-8',
            'Cache-Control': 'no-store',
            'Content-Security-Policy':
              "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src blob:; media-src blob:; connect-src 'self' blob:; form-action 'none'; base-uri 'none'"
          }
        })
      })
    }
    app.on('session-created', listen)
    for (const view of webContents.getAllWebContents()) listen(view.session)
    return state
  }, pages)
}

const button = (area, name) => area.getByRole('button', { name, exact: true })
const published = area => area.getByText('已核实发布', { exact: true })

async function feedback(window) {
  await button(window, '创作工具').click({ timeout: 15000 })
  await window.getByRole('menuitem', { name: '选题', exact: true }).click({ timeout: 15000 })
  await button(window, '根据已发布作品调整选题').click({ timeout: 15000 })
  const area = window.getByRole('region', { name: '发布后的选题反馈' })
  await expect(area.getByRole('group', { name: / · 春茶$/ })).toHaveCount(6, { timeout: 15000 })
  const weibo = area.getByRole('group', { name: '微博 · 春茶' })
  await button(weibo, '换个角度').click()
  await expect(button(weibo, '换个角度')).toHaveAttribute('aria-pressed', 'true')
  const clip = area.getByRole('group', { name: '抖音 · 春茶' })
  await clip.getByText('按 24 小时数据调整').click()
  await button(clip, '点赞数').click()
  await expect(clip).toContainText('本篇缺少可核实的 24 小时读数')
  await button(weibo, '查看分发记录').click()
  await expect(published(window.getByRole('region', { name: '跨平台分发进度' }))).toHaveCount(1, { timeout: 15000 })
}

export async function exercise(window, pages, ffmpeg) {
  window.on('pageerror', error => console.error('窗口错误', error.message.slice(0, 200)))
  await window.locator('[data-tour="sidebar-nav-operations:content-nav"]').click({ timeout: 15000 })
  const tabs = window.getByRole('navigation', { name: /^内容(?:作品)?分类$/ })
  await button(tabs, '待审核').click({ timeout: 15000 })
  await button(window.locator('article[data-content="sample"]'), '跨平台分发').click({ timeout: 30000 })
  const dialog = window.getByRole('dialog', { name: '跨平台分发' })
  const sites = Object.values(sampleSites('reader')).map(([host]) => host)
  const video = 'www.douyin.com'
  try {
    for (const withVideo of [false, true]) {
      const target = sites.filter(host => (host === video) === withVideo)
      for (const host of target) {
        const box = dialog.getByRole('checkbox', { name: new RegExp('https://' + host.replaceAll('.', '[.]')) })
        await box.check({ timeout: 12000 })
      }
      if (withVideo) {
        await dialog
          .locator('input[type=file]')
          .setInputFiles({ name: 'tea.mp4', mimeType: 'video/mp4', buffer: clipBytes(ffmpeg) })
      }
      const before = await pages.jsonValue()
      await button(dialog, '只读检查所选发布页').click({ timeout: 15000 })
      await expect(dialog.getByText(/已找到新建入口/)).toHaveCount(target.length, { timeout: 80000 })
      const inspected = await pages.jsonValue()
      assert.deepEqual(inspected.submitted, before.submitted)
      assert.deepEqual(
        inspected.visits.filter(path => path.endsWith('/new')),
        before.visits.filter(path => path.endsWith('/new'))
      )
      await dialog.getByRole('checkbox', { name: /已核对目标账号/ }).check({ timeout: 12000 })
      await button(dialog, '批准并立即分发').click({ timeout: 15000 })
      await expect(published(dialog)).toHaveCount(withVideo ? 6 : 5, { timeout: 105000 })
    }
    await window.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await button(tabs, '跨平台分发').click({ timeout: 15000 })
    await expect(published(window.getByRole('region', { name: '跨平台分发进度' }))).toHaveCount(6, { timeout: 15000 })
    if (process.argv.includes('--feedback')) await feedback(window)
    const result = await pages.jsonValue()
    assert.equal(result.blocked, 0)
    assert.deepEqual(result.submitted.sort(), sites.sort())
    console.log('桌面预检、逐稿批准和分发历史通过，六站各点击一次，未发送外网请求')
  } catch (error) {
    console.error('执行状态', await window.locator('[role=status]').allTextContents())
    console.error('模拟网页', await pages.jsonValue(), (await dialog.allTextContents()).join(' ').slice(0, 1000))
    throw error
  }
}
