/** Compare an actual emulator lead to synthetic comments in an offline desktop panel. */
import assert from 'node:assert/strict'
import path from 'node:path'
import { chromium } from '@playwright/test'
import { build } from 'esbuild'

const component = `
import React, { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { PhoneObservations } from './phone-observations'

const ctx = { rest: window.localInbox }
function Panel() {
  const [revision, set] = useState(0)
  return <PhoneObservations platform="" source="reply" ctx={ctx} revision={revision}
    refresh={() => set(x => x + 1)} openMessage={() => { throw new Error('unexpected navigation') }} />
}
createRoot(document.getElementById('root')).render(<Panel />)
`
const controls = `
export const Button = 'button'
export const formatTimestamp = value => value
export function ConfirmDialog({ title, description, confirmLabel, onConfirm, onClose }) {
  return <div role="dialog">{title}{description}
    <button onClick={onClose}>取消</button><button onClick={onConfirm}>{confirmLabel}</button>
  </div>
}
`

export async function compare(root, request, scope) {
  const resolveDir = path.join(root, 'apps/desktop/src/plugins/operations')
  const compiled = await build({
    stdin: { contents: component, loader: 'tsx', resolveDir }, bundle: true, jsx: 'automatic',
    platform: 'browser', format: 'iife', write: false, define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [{
      name: 'isolated-controls',
      setup(builder) {
        builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'controls', namespace: 'fixture' }))
        builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({ resolveDir, contents: controls, loader: 'tsx' }))
      }
    }]
  })
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  const actions = []
  const alerts = []
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  try {
    const context = await browser.newContext({ offline: true, serviceWorkers: 'block', viewport: { width: 480, height: 720 } })
    await context.route('**/*', route => { alerts.push(route.request().method()); return route.abort() })
    const page = await context.newPage()
    page.on('pageerror', error => alerts.push(error.message))
    page.setDefaultTimeout(5000)
    await page.exposeFunction('localInbox', (route, options) => {
      if (route === '/messages/phone-observations?before=0' && !options) return request({ leads: true })
      assert.equal(route, '/messages/phone-observations')
      const { body } = options
      assert.ok(['compare_options', 'remember_comparison', 'clear_comparison'].includes(body.action))
      assert.doesNotMatch(JSON.stringify(body), /营业|关门/)
      actions.push(body.action)
      return request({ path: '/api/plugins/operations' + route + '?' + query, body })
    })
    await page.setContent('<!doctype html><div id="root"></div>')
    await page.addScriptTag({ content: compiled.outputFiles[0].text })
    await page.getByText(/手机线索 · 小红书/).click()
    const button = name => page.getByRole('button', { name })
    await button(/对照同笔记评论/).click()
    await page.getByText(/周日营业/).waitFor()
    await page.getByText(/晚上几点/).waitFor()
    assert.equal(await button(/选择评论/).count(), 2)
    await button('选择评论 choice2').click()
    await button('取消').click()
    assert.deepEqual(actions, ['compare_options'])
    await button('选择评论 choice1').click()
    await button('记录对照').click()
    await page.getByText(/已人工对照评论 choice1/).waitFor()
    const saved = (await request({ leads: true })).items.find(item => item.post === 'post3')
    assert.equal(saved.state, 'manual')
    assert.equal(saved.comment, '')
    assert.equal(saved.message, undefined)
    assert.equal(saved.comparison.comment, 'choice1')
    assert.equal(await button('查看原消息').count(), 2)
    assert.equal((await request({ results: true })).filter(row => row.length === 1).length, 2)
    await button(/撤销对照/).click()
    await button(/对照同笔记评论/).waitFor()
    assert.deepEqual(actions, ['compare_options', 'remember_comparison', 'clear_comparison'])
    assert.deepEqual(alerts, [])
    console.log('Offline Chrome: two candidates, cancel, compare and undo, zero extra links or commands')
  } finally {
    await browser.close()
  }
}
