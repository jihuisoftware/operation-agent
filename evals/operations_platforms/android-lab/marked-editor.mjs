/** Real Tiptap editor and private route responses, isolated shell primitives, no network. */
import assert from 'node:assert/strict'
import path from 'node:path'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'

const component = `
import React from 'react'
import { createRoot } from 'react-dom/client'
import { writer } from './controller'
import { WritingEditor } from './editor'
import { WritingSources } from './sources'
import { SubmissionChoice } from './submission-choice'
import { blankDraft } from './types'

window.startEditor = ({ draft, options, id, target, assets }) => {
  const calls = []
  const ctx = { rest: async (route, body) => {
    if (!body && Object.hasOwn(assets, route)) return assets[route]
    calls.push(route)
    const url = new URL(route, 'https://offline.invalid')
    if (body || url.pathname !== '/content/editor-options' ||
        url.searchParams.get('from_content') !== id ||
        url.searchParams.get('from_revision') !== draft.origin.content_revision) {
      throw new Error('unexpected editor request')
    }
    return options
  } }
  const controller = writer(ctx, 'isolated', { draft: { ...blankDraft('demo'), ...draft }, dirty: false })
  window.inspectDraft = () => ({ dirty: controller.state.get().dirty, calls: calls.length })
  window.reviewUpdate = () => createRoot(document.getElementById('review')).render(
    <SubmissionChoice target={target} busy={false} cancel={() => {}}
      submit={mode => { if (mode === 'update') window.confirmed = target.feedback.version }} />
  )
  createRoot(document.getElementById('root')).render(<>
    <aside style={{position:'fixed', right:0, width:260, top:0}}>
      <WritingSources controller={controller} ctx={ctx} preview={null} />
    </aside>
    <main style={{width:500, paddingTop:900}}>
      <input ref={controller.navigation.title} aria-label="稿件标题" defaultValue={draft.title} />
      <WritingEditor controller={controller} ctx={ctx} disabled={false} />
    </main>
  </>)
}
`

export async function checkEditor(root, data, line) {
  const resolveDir = path.join(root, 'apps/desktop/src/plugins/operations/writing')
  const compiled = await build({
    stdin: { contents: component, loader: 'tsx', resolveDir }, bundle: true, jsx: 'automatic',
    platform: 'browser', loader: { '.css': 'empty' }, format: 'iife', write: false,
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [{
      name: 'isolated-shell',
      setup(builder) {
        builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'controls', namespace: 'fixture' }))
        builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({
          resolveDir, contents: 'export { useStore as useValue } from "@nanostores/react"; export const Button="button", PreviewImage="img"'
        }))
      }
    }]
  })
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  try {
    const context = await browser.newContext({ offline: true, serviceWorkers: 'block', viewport: { width: 900, height: 500 } })
    const requests = []
    await context.route('**/*', route => { requests.push(route.request().method()); return route.abort() })
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.setContent('<!doctype html><div id="root"></div><div id="review"></div>')
    await page.addScriptTag({ content: compiled.outputFiles[0].text })
    await page.evaluate(payload => window.startEditor(payload), data)
    await page.getByLabel('正文编辑器').waitFor()
    const target = page.getByRole('button', { name: line ? '定位正文第 2 行' : '定位标题' })
    await target.waitFor()
    assert.equal(await page.evaluate(() => window.scrollY), 0)
    await target.click()
    const text = await page.evaluate(() => {
      const active = document.activeElement
      return active instanceof HTMLInputElement
        ? active.value.slice(active.selectionStart, active.selectionEnd)
        : window.getSelection().toString()
    })
    assert.equal(text, line ? '带上一本书。' : '街角书店')
    await page.waitForFunction(() => window.scrollY > 0, undefined, { timeout: 3000 })
    if (line) await page.locator('[data-writing-image] img').waitFor({ timeout: 3000 })
    assert.deepEqual(await page.evaluate(() => window.inspectDraft()), { dirty: false, calls: 1 })
    await page.evaluate(() => window.reviewUpdate())
    const review = page.getByRole('region', { name: '选择提交方式' })
    await review.getByText(text, { exact: true }).waitFor({ timeout: 3000 })
    const update = review.getByRole('button', { name: '确认更新原文章' })
    assert.equal(await update.isDisabled(), true)
    await review.getByLabel('已核对原稿上的手机建议').check()
    await update.click()
    assert.deepEqual(errors, [])
    assert.deepEqual(requests, [])
    console.log('Offline Chrome editor: selected original field', line, 'and scrolled only on click, no writes')
    return await page.evaluate(() => window.confirmed)
  } finally {
    await browser.close()
  }
}
