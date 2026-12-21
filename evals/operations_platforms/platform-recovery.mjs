/** Hold an older directory read and drop a committed reply from the isolated workspace API. */
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { expect, chromium } from '@playwright/test'
import { build } from 'esbuild'
import { lessonService } from './search-service.mjs'

const origin = 'https://directory.invalid'
const resolveDir = fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/', import.meta.url))
const controls = `
  export { useStore as useValue } from '@nanostores/react'
  export { safeLoginDiagnostic } from '../../../electron/login-diagnostic-data'
  export const CopyButton='button'
  export const Dialog='section', DialogHeader='header', DialogTitle='h2', DialogContent='div',
    DialogFooter='footer', DialogDescription='p', Badge='span', Input='input', Button='button'
  export const Codicon=()=>null, Favicon=()=>null, ConfirmDialog=()=>null, formatTimestamp=String
  export const host={state:{requestOwner:{get:()=>({})},gateway:{get:()=>'open'}}}
`
const bundle = await build({
  stdin: { loader: 'tsx', resolveDir, contents: `
    import { createRoot } from 'react-dom/client'
    import { useStore } from '@nanostores/react'
    import { AddPlatform, ManualPlatforms } from './manual-platform-controls'
    import { $workspaces, loadWorkspaces, ownerKey } from './workspace-state'
    window.start = async owner => {
      const ctx = { rest: (path, options) => window.directory(path, options) }
      await loadWorkspaces(ctx, owner)
      window.hold = () => new Promise(ready => {
        const delayed = { rest: async (...args) => {
          const snapshot = await ctx.rest(...args)
          await new Promise(resume => { window.resume = resume; ready() })
          return snapshot
        }}
        const pending = loadWorkspaces(delayed, owner)
        window.release = () => { window.resume(); return pending }
      })
      function Panel() {
        const account = useStore($workspaces)[ownerKey(owner)].catalog.accounts.find(row => row.id === owner.account_id)
        const props = { owner, ctx, pages: account.manual_platforms }
        return <><AddPlatform {...props}/><ManualPlatforms {...props}/></>
      }
      createRoot(document.getElementById('root')).render(<Panel/>)
    }
  ` },
  bundle: true, write: false, minify: true, jsx: 'automatic', define: { 'process.env.NODE_ENV': '"production"' },
  plugins: [{name:'offline-controls',setup(builder) {
    builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'controls', namespace: 'fixture' }))
    builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({ contents: controls, resolveDir }))
  }}]
})

const browser = await chromium.launch({ channel: 'chrome', headless: true })
let service
try {
  service = await lessonService(null, { origin })
  const { scope } = await service.send({ handshake: true })
  const owner = { connectionId: 'local', profile: 'fixture', business_id: scope.business, account_id: scope.account }
  const context = await browser.newContext({ serviceWorkers: 'block' })
  const visits = []
  await context.route('**/*', route => { visits.push(route.request().url()); return route.abort() })
  const page = await context.newPage()
  const writes = []
  await page.exposeFunction('directory', async (path, options) => {
    assert.equal(path, '/workspaces')
    assert.deepEqual(options.owner, owner)
    const body = options.body ?? null
    assert.equal(options.method, body ? 'POST' : undefined)
    const response = await service.send({ directory: body })
    if (body) {
      writes.push(body.url)
      if (writes.length === 2) throw new Error('添加响应中断')
    }
    return response
  })
  await page.setContent('<div id="root"></div>')
  await page.addScriptTag({ content: bundle.outputFiles[0].text })
  await page.evaluate(owner => window.start(owner), owner)
  const button = name => page.getByRole('button', { name, exact: true })
  const urls = ['https://first.invalid/news', 'https://second.invalid/forum']
  for (const [i, url] of urls.entries()) {
    const name = ['新闻站', '社区站'][i]
    await page.evaluate(() => window.hold())
    await button('添加平台').click()
    await page.getByLabel('平台名称或网址').fill(url)
    await page.getByLabel('显示名称').fill(name)
    await button('确认添加').click()
    if (i === 1) {
      await expect(page.getByRole('alert')).toContainText('添加响应中断')
      await button('核对是否已添加').click()
    }
    await expect(button('确认添加')).toHaveCount(0)
    await expect(button(name + '打开／登录')).toBeVisible()
    await page.evaluate(() => window.release())
    await expect(button(name + '打开／登录')).toBeVisible()
  }
  assert.deepEqual(writes, urls)
  const saved = await service.send({ directory: null })
  const account = saved.accounts.find(row => row.id === scope.account)
  assert.deepEqual(account.manual_platforms.map(site => site.url), [origin + '/', ...urls])
  assert.deepEqual(visits, [])
  console.log('two delayed catalog reads, two saved sites, one lost receipt recovered without repost or site visit')
} finally {
  await browser.close()
  await service?.close()
}
