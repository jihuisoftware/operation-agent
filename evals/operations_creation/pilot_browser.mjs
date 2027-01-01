// A throwaway, offline browser exercise. No answers are written to a participant's folder.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium, expect } from '@playwright/test'

const folder = mkdtempSync(join(tmpdir(), 'creative-pilot-test-'))
const python = process.env.HERMES_PYTHON || 'python'
const local = (...args) => execFileSync(python, ['-B', ...args], {
  encoding: 'utf8', env: { ...process.env, HERMES_HOME: join(folder, 'home'), HERMES_RUNTIME_DIR: join(folder, 'runtime') }
})
const run = (...args) => local('-m', 'evals.operations_creation.pilot', ...args)
let browser

async function download(page, name) {
  const event = page.waitForEvent('download')
  await page.locator('#export').click()
  const target = join(folder, name + '.json')
  await (await event).saveAs(target)
  return target
}

async function screen(page) {
  await page.goto(pathToFileURL(join(folder, '候选标注.html')).href)
  await expect(page.locator('nav button')).toHaveCount(12)
  await expect(page.locator('button[aria-pressed=true]')).toHaveCount(0)
  await expect(page.locator('#export')).toBeDisabled()
  for (let i = 0; i < 12; i++) {
    await page.locator('nav button').nth(i).click()
    await page.getByRole('button', { name: ['值得写', '待补素材', '放弃'][i % 3], exact: true }).click()
    await page.getByRole('button', { name: i % 3 === 1 ? '缺少' : '不缺少', exact: true }).click()
    if (i === 0) {
      await page.locator('textarea').fill('仅限演练的评语')
      await page.reload()
      await expect(page.locator('textarea')).toHaveValue('仅限演练的评语')
    }
  }
  const votes = await download(page, 'labels')
  run('seal', folder, '--input', votes)
  const input = JSON.parse(readFileSync(join(folder, 'screen-input.json'), 'utf8'))
  assert.equal(input.cases.length, 12)
  assert.ok(!JSON.stringify(input).includes('仅限演练的评语'))
}

async function pairs(page, title) {
  const stage = title ? 'title' : 'writing'
  await page.goto(pathToFileURL(join(folder, title ? '标题盲选.html' : '新稿盲评.html')).href)
  await expect(page.locator('#export')).toBeDisabled()
  const payload = await page.evaluate(() => Object.keys(data))
  assert.deepEqual(payload.sort(), ['cases', 'demo', 'stage', 'trial'])
  const visible = await page.evaluate(() => JSON.stringify(data.cases))
  assert.doesNotMatch(visible, /new-code|base-code|合成初稿|hard_failure|input_id|基线|新版/)
  await expect(page.locator('main')).not.toContainText('合成初稿')
  const n = title ? 6 : 10
  for (let i = 0; i < n; i++) {
    await page.locator('nav button').nth(i).click()
    const columns = page.locator('article')
    await expect(columns).toHaveCount(2)
    if (title) {
      await expect(columns.locator('h3')).toHaveCount(1)
      const images = await page.locator('article img').evaluateAll(nodes => nodes.map(img => img.src))
      assert.equal(images.length, 2)
      assert.equal(images[0], images[1])
      const copy = await page.locator('article .copy').allTextContents()
      assert.equal(copy[0], copy[1])
    }
    if (!title && i === 9) {
      await page.getByRole('button', { name:'确认保留本组' }).click()
      continue
    }
    for (const at of [0,1]) {
      const card = columns.nth(at)
      const rating = i === 0 ? '不发' : at === 0 ? '原样可发' : '只改标题'
      await card.getByRole('button', { name: rating }).click()
      if (rating === '只改标题') await card.getByRole('button', { name: '是', exact: true }).click()
    }
    await page.getByRole('button', { name: i === 0 ? '都不发' : '左边', exact: true }).click()
  }
  const votes = await download(page, stage)
  const report = JSON.parse(run('score-' + stage, folder, '--input', votes))
  assert.equal(report.题数, n)
  assert.equal(report.选择.都不发, 1)
  if (!title) {
    assert.equal(report.选择.未能对照, 1)
    assert.equal(report.可进入人工复核, false)
  }
}

try {
  local('-c', `
from pathlib import Path
import sys
from tests.evals.test_operations_creation_pilot import prepared, pair_results
from evals.operations_creation import pilot
root = prepared(Path(sys.argv[1]))
pilot.titles(root)
results = pair_results(root)
for name in ('新版', '基线'):
    results['pairs'][-1][name].update(status='timeout',final=None,calls=[])
pilot.writing(root, results)
`, folder)
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  const context = await browser.newContext({ offline: true, viewport: { width: 1080, height: 860 } })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => { if (/^https?:/.test(request.url())) errors.push('意外网络请求') })
  page.setDefaultTimeout(5000)
  await screen(page)
  await pairs(page, true)
  await page.setViewportSize({ width: 390, height: 790 })
  await pairs(page, false)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  assert.deepEqual(errors, [])
  console.log('离线评审页面通过，候选 12 题，标题 6 组，写稿 10 组。只使用临时合成数据。')
} finally {
  await browser?.close()
  rmSync(folder, { recursive:true, force:true })
}
