/** Local end-to-end repair review. Uses the desktop controls, compiled CSS and authenticated private routes. */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { chromium, expect } from '@playwright/test'
import { build } from 'esbuild'

const root = fileURLToPath(new URL('../../', import.meta.url))
const src = path.join(root, 'apps/desktop/src')
const assets = path.join(root, 'apps/desktop/dist/assets')
const sheet = (await readdir(assets)).find(name => /^index-.*\.css$/.test(name))
assert.ok(sheet, 'Build the desktop before running this check')
const bundle = await build({
  stdin: {
    loader: 'tsx',
    resolveDir: src,
    contents: `
    import {createRoot} from 'react-dom/client'
    import {SourceRefresh} from './plugins/operations/source-refresh'
    const ctx={rest:window.request}
    window.start=(row)=>createRoot(document.querySelector('main')).render(
      <SourceRefresh ctx={ctx} row={row} refresh={async()=>{window.refreshed=true}}/>
    )
  `
  },
  alias: { '@': src },
  bundle: true,
  write: false,
  minify: true,
  jsx: 'automatic',
  define: { 'process.env.NODE_ENV': '"production"' },
  plugins: [
    {
      name: 'desktop-controls',
      setup(builder) {
        builder.onResolve({ filter: /^(@hermes\/plugin-sdk|@\/i18n)$/ }, ({ path }) => ({ path, namespace: 'local' }))
        builder.onLoad({ filter: /.*/, namespace: 'local' }, ({ path }) => ({
          resolveDir: src,
          contents:
            path === '@/i18n'
              ? 'export const useI18n=()=>({t:{common:{close:"关闭"}}})'
              : `export * from './components/ui/dialog'
         export {Button} from './components/ui/button'
         export {Checkbox} from './components/ui/checkbox'
         export const host={},formatTimestamp=String`
        }))
      }
    }
  ]
})
const fixture = `
import json, sys
# The RPC host redirects stdout to logs on import. Keep the fixture response channel separate.
reply=sys.stdout
from starlette.testclient import TestClient
from state.store import SessionDB
SessionDB().close()
from hermes_cli import web_server
from plugins.operations import source_documents, organization
from plugins.operations.store import Store
store=Store()
scope=dict(business_id=store.scope["business_id"],topic_id=store.scope["id"])
_, policy=store.policy()
ids = []
for i in (1,2):
    key = store.put("source",dict(title=f"资料 {i}",text="春季路线。" * 350 + "九点开放",truncated=True,url=f"https://doc.invalid/{i}"))
    ids.append(key)
sources={v["id"]:v for v in store.objects("source")}
vers=[organization.material_id(policy,sources[key]) for key in ids]
store.put("content",dict(title="路线开放安排",body="上午开放。",source_ids=ids,asset_ids=[],organization_ids=vers),"draft")
for row in sources.values():
    source_documents._finish_repair(store,policy,"2026-12-26",row,source_documents.prepared(row["text"] + "，节日延后一小时。"),None)
base="/api/plugins/operations/content/draft"
with TestClient(web_server.app) as client:
    client.headers[web_server._SESSION_HEADER_NAME]=web_server._SESSION_TOKEN
    for line in sys.stdin:
        data=json.loads(line)
        res=(client.get(base+"/details",params=scope) if data is None else
             client.post(base+"/source-refresh",params=scope,json=data))
        print("@reply"+json.dumps([res.status_code,res.json()]), file=reply, flush=True)
assert len(store.objects("content_edit_history"))==1 and not store.objects("content_release")
with store.connection() as db:
    assert not db.execute("SELECT 1 FROM commands UNION ALL SELECT 1 FROM actions UNION ALL SELECT 1 FROM write_permits").fetchone()
`
const home = await mkdtemp(path.join(tmpdir(), 'ops-refresh-'))
let browser, child
try {
  await writeFile(path.join(home, 'config.yaml'), '{}')
  child = spawn(process.env.HERMES_PYTHON || process.env.__HERMES_TEST_PYTHON || 'python3', ['-u', '-c', fixture], {
    cwd: root,
    env: {
      PATH: process.env.PATH,
      HOME: home,
      HERMES_HOME: home,
      HERMES_RUNTIME_DIR: home,
      PYTHONDONTWRITEBYTECODE: '1'
    },
    stdio: ['pipe', 'pipe', 'inherit'],
    timeout: 60000
  })
  const done = new Promise(resolve => child.once('close', resolve))
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
  async function send(data) {
    child.stdin.write(JSON.stringify(data) + '\n')
    while (true) {
      const next = await lines.next()
      assert.ok(!next.done, 'Private API closed')
      if (!next.value.startsWith('@reply')) continue
      const [code, result] = JSON.parse(next.value.slice(6))
      assert.equal(code, 200, JSON.stringify(result))
      return result
    }
  }
  const row = (await send(null)).content
  assert.ok(row.source_refresh)
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  const page = await browser.newPage({ serviceWorkers: 'block', viewport: { width: 1100, height: 760 } })
  await page.route('**/*', route =>
    route.request().url() === 'https://editor.invalid/'
      ? route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><main></main>' })
      : route.abort()
  )
  const actions = []
  await page.exposeFunction('request', (url, options) => {
    assert.equal(url, '/content/draft/source-refresh')
    assert.equal(options.method, 'POST')
    assert.doesNotMatch(JSON.stringify(options.body), /九点开放|节日|资料 [12]/)
    actions.push(options.body.action)
    return send(options.body)
  })
  await page.goto('https://editor.invalid/')
  await page.addStyleTag({ path: path.join(assets, sheet) })
  await page.addScriptTag({ content: bundle.outputFiles[0].text })
  await page.evaluate(row => window.start(row), row)
  const button = name => page.getByRole('button', { name, exact: true })
  const dialog = page.getByRole('dialog')
  const confirm = button('更新引用并退回待审核')
  for (const width of [390, 1100]) {
    await page.setViewportSize({ width, height: 730 })
    await button('核对补全的来源').click()
    await expect(dialog).toBeVisible()
    await expect(confirm).toBeDisabled()
    await expect(dialog.getByText('资料 1')).toBeVisible()
    await expect(dialog.getByLabel('补全后的正文', { exact: true })).toContainText('节日延后一小时')
    await expect(dialog.getByLabel('引用时的正文', { exact: true })).not.toContainText('节日')
    await button('展开完整正文').click()
    await expect(dialog.getByLabel('引用时的正文', { exact: true })).toContainText('春季路线。'.repeat(350))
    assert.ok(
      await dialog.evaluate(
        node => node.scrollWidth <= node.clientWidth + 1 && node.getBoundingClientRect().height < innerHeight
      )
    )
    if (width === 390) {
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
      assert.deepEqual(actions, ['preview'])
    }
  }
  await page.getByRole('checkbox').click()
  await expect(confirm).toBeDisabled()
  await button('下一条').click()
  await expect(dialog.getByText('资料 2')).toBeVisible()
  await page.getByRole('checkbox').click()
  await confirm.click()
  await page.waitForFunction(() => window.refreshed)
  const saved = (await send(null)).content
  assert.deepEqual(actions, ['preview', 'preview', 'apply'])
  assert.equal(saved.refreshed_sources, 2)
  assert.equal(saved.require_operator_release, true)
  assert.equal(saved.state, 'needs_material')
  assert.equal(saved.body, row.body)
  assert.notEqual(saved.content_revision, row.content_revision)
  assert.ok(!saved.material_problem && !saved.source_refresh)
  child.stdin.end()
  assert.equal(await done, 0)
  console.log(
    'Desktop comparison at 390/1100px, Escape, both confirmations, one private revision, no automatic cover or publication.'
  )
} finally {
  if (browser) await browser.close()
  if (child?.exitCode === null) child.kill()
  await rm(home, { recursive: true, force: true })
}
