/** Exercise the real handoff report form and plan, talking only to the local fixture API. */
import assert from 'node:assert/strict'
import path from 'node:path'
import { build } from 'esbuild'
import { chromium } from '@playwright/test'

const source = `
import { createRoot } from 'react-dom/client'
import { AndroidTrial } from './android-trial'
import { TrialRecord } from './trial-record'

window.start = ({scope, plan}) => {
  const unexpected = () => { throw new Error('unexpected operation') }
  createRoot(document.getElementById('root')).render(<>
    <section aria-label="工作台"><TrialRecord row={plan} change={unexpected}/></section>
    <section aria-label="手机交接">
      <AndroidTrial ctx={{rest: window.localTrial}} account={scope.account} topic={scope.topic}
        epoch={scope.epoch} busy={false} send={unexpected}/>
    </section>
  </>)
}
`

export async function report(root, scope, plan, url, post, loseResponse, { sighting = false } = {}) {
  const resolveDir = path.join(root, 'apps/desktop/src/plugins/operations')
  const bundle = await build({
    stdin: { contents: source, resolveDir, loader: 'tsx' }, jsx: 'automatic', platform: 'browser', bundle: true,
    format: 'iife', write: false, define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [{
      name: 'offline-inputs',
      setup(builder) {
        builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'controls', namespace: 'fixture' }))
        builder.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({
          contents: 'export const Button="button",Input="input",ConfirmDialog=()=>null', resolveDir
        }))
      }
    }]
  })
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  try {
    const context = await browser.newContext({ offline: true, serviceWorkers: 'block' })
    const errors = []
    const actions = []
    await context.route('**/*', route => { errors.push(route.request().method()); return route.abort() })
    const page = await context.newPage()
    page.setDefaultTimeout(5000)
    page.on('pageerror', e => errors.push(e.message))
    await page.exposeFunction('localTrial', async (route, { method, body }) => {
      assert.equal(method, 'POST')
      const write = route === '/operator/trials/' + plan.id && body.action === 'release'
      assert.ok(write || (route === '/workspaces/phone-draft' && body.action === 'trial_list'))
      actions.push(body.action)
      const result = await post(route, body)
      if (write && loseResponse) throw new Error('lost report')
      return result
    })
    await page.setContent('<!doctype html><div id="root"></div>')
    await page.addScriptTag({ content: bundle.outputFiles[0].text })
    await page.evaluate(args => window.start(args), { scope, plan })
    await page.getByLabel('工作台').getByText(/手机交接待核对/).waitFor()
    const phone = page.getByRole('region', {name:'手机交接', exact:true})
    await phone.getByText('交接试运营样稿', {exact:true}).click()
    if (plan.handoff?.reconcile_only) {
      await phone.getByText(/仅核对原交接/).waitFor()
      assert.equal(await phone.getByText('交给这部手机').count(), 0)
    }
    await phone.getByText('登记已发布作品').click()
    await phone.getByLabel('实际发布日期').fill(plan.day)
    await phone.getByLabel('发布账号标识').fill('demo')
    const link = phone.getByLabel('公开作品链接')
    if (sighting) {
      assert.equal(await link.inputValue(), '')
      await phone.getByText(url, { exact: true }).waitFor()
      await phone.getByRole('button', { name: '填入网址 1' }).click()
      assert.equal(await link.inputValue(), url)
      assert.deepEqual(actions, ['trial_list'])
    } else {
      await link.fill(url)
    }
    const submit = phone.getByRole('button', {name:'登记已人工发布'})
    assert.equal(await submit.isDisabled(), true)
    await phone.getByLabel('已在平台核对账号、日期和作品').check()
    await submit.click()
    if (loseResponse) {
      await phone.getByRole('alert').waitFor()
      await phone.getByRole('button', { name: '刷新试运营样稿' }).click()
    }
    await phone.getByRole('region', { name: '手机交接后的人工登记' }).getByText(url).waitFor()
    assert.deepEqual(actions, ['trial_list', 'release', 'trial_list'])
    assert.deepEqual(errors, [])
    console.log(plan.handoff?.reconcile_only ? 'stopped' : 'active',
      'trial, one confirmed report, read back after', loseResponse ? 'lost response' : 'success')
  } finally {
    await browser.close()
  }
}
