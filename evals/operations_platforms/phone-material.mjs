/** Exercise the actual phone links panel with one approved source and a lost pin reply. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { expect } from '@playwright/test'
import { build } from 'esbuild'

export async function verifyPhoneMaterial(guest, service, title, text) {
  const resolveDir = fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
  const bundle = await build({
    stdin: { resolveDir, loader: 'tsx', contents: `
      import {createRoot} from 'react-dom/client'
      import {PhoneArticleLinks} from './phone-article-links'
      window.start = info => {
        const ctx = {rest:window.localRequest}
        createRoot(document.getElementById('root')).render(<PhoneArticleLinks ctx={ctx} info={info}
          select={()=>{throw new Error('Unexpected detail request')}} refresh={()=>{window.refreshed=true}} />)
      }`
    },
    bundle: true, write: false, minify: true, jsx: 'automatic', define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [{name:'isolated-controls', setup(builder) {
      builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'controls', namespace: 'fixture' }))
      builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({ contents: `
        export const Button='button', Dialog='section', DialogContent='div', DialogHeader='header',
          DialogTitle='h2', DialogDescription='p', DialogFooter='footer', ConfirmDialog=()=>null, formatTimestamp=String
      ` }))
    }}]
  })
  const info = await service.send({ phoneMaterial: false })
  assert.equal(info.count, 1)
  assert.equal(info.supports_reuse, true)
  const panel = await guest.context().browser().newPage({ serviceWorkers: 'block' })
  const calls = []
  const visits = []
  try {
    await panel.route('**/*', route => { visits.push(route.request().url()); return route.abort() })
    await panel.exposeFunction('localRequest', async (path, {method, body}) => {
      assert.equal(path, '/workspaces/phone-articles')
      assert.equal(method, 'POST')
      assert.doesNotMatch(JSON.stringify(body), /https:|演练资料|演练文章/)
      calls.push(body.action)
      const result = await service.send({phone: body})
      if (body.action === 'pin_material') throw new Error('dropped committed response')
      return result
    })
    await panel.setContent('<div id="root"></div>')
    await panel.addScriptTag({ content: bundle.outputFiles[0].text })
    await panel.evaluate(info => window.start(info), info)
    const click = name => panel.getByRole('button', { name }).click({ timeout: 10000 })
    await panel.getByText('手机文章线索 · 1 条').click({ timeout: 10000 })
    await click(/核对长期复用.*手机 [12] · 线索 [12]/)
    await expect(panel.getByText(title, { exact: true })).toBeVisible()
    await expect(panel.getByText(text, { exact: true })).toBeVisible()
    await click('确认加入长期素材')
    await expect(panel.getByRole('alert')).toContainText('未确认')
    await service.send({phoneMaterial: true})
    await click('重新核对复用状态')
    await click('确认取消长期复用')
    await expect(panel.getByRole('status')).toContainText('已取消长期复用')
    await click('完成')
    assert.equal(await panel.evaluate(() => window.refreshed), true)
    assert.deepEqual(await service.send({phoneMaterial: false}), info)
    assert.deepEqual(calls, ['list', 'review_material', 'pin_material', 'review_material', 'unpin_material'])
    assert.deepEqual(visits, [])
    console.log('phone source reused across days, lost response checked without replay, one unpin, no navigation')
  } finally {
    await panel.close()
  }
}
