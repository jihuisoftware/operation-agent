/** A packaged desktop may hand off only one fixed sample to the disposable inbox. */
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, realpath } from 'node:fs/promises'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { setTimeout as delay } from 'node:timers/promises'
import { expect } from '@playwright/test'
import { emulator } from './android-lab/emulator.mjs'
import { receiveTrial } from './android-lab/trial-recipient.mjs'
import { deviceChecks, servePhone } from './package-phone.mjs'
import { act, installPrompts } from './package-transfer.mjs'
import { initialObservation } from './package-website.mjs'

const active = 'org.operations.inbox'
const trial = 'content://org.operations.inbox.reference/trial/'
const draft = 'content://org.operations.inbox.reference/draft'
const sample = '街角书店\n周日见面。'
const digest = createHash('sha256').update(sample).digest('hex')
const link = 'https://reading.example.org/book'

async function transport(phone, interrupt, reopen) {
  const fixed = await deviceChecks(phone, active)
  const ledger = await realpath(await readFile('lesson-topic', 'utf8'))
  assert.ok(ledger.startsWith(await realpath('home/profile') + path.sep))
  const events = { attempts: 0, writes: 0, denied: 0 }

  function held() {
    const db = new DatabaseSync(ledger, { readOnly: true })
    try {
      return db.prepare("SELECT count(*) AS n FROM objects WHERE kind='trial_handoff' AND json_extract(data,'$.held')=1").get().n
    } finally {
      db.close()
    }
  }

  async function forward(request) {
    const args = Array.isArray(request) ? request : request.args
    assert.ok(Array.isArray(args) && args.every(v => typeof v === 'string' && !/\s/.test(v)))
    if (args.join(' ') === 'devices -l') return Buffer.from(phone.serial + ' device usb:1 model:TestPhone transport_id:7\n')
    const signal = AbortSignal.timeout(4200)
    if (args[2] === 'shell') {
      assert.ok(!reopen && ++events.attempts === 1)
      assert.deepEqual(args.slice(0, -1), ['-t', '7', 'shell', '-T', 'content', 'write', '--user', '0', '--uri'])
      assert.ok(request.payload === Buffer.from(digest + '\n' + sample).toString('base64'))
      assert.equal(held(), 1, 'the durable reservation must precede any write')
      await phone.focus()
      const slot = await phone.adb('exec-out', 'content', 'query', '--user', '0', '--uri', draft)
      const ticket = /^Row: 0 reference=trial1\.([a-f0-9-]{36})\.ready$/.exec(slot)?.[1]
      assert.ok(ticket && args.at(-1) === trial + ticket)
      if (interrupt) return Buffer.alloc(0)
      events.writes++
      return phone.runner(args, signal, 1024, Buffer.from(request.payload, 'base64'))
    }
    assert.deepEqual(args.slice(0, 3), ['-t', '7', 'exec-out'])
    if (!fixed.has(args.slice(3).join(' '))) {
      assert.equal(args.slice(3).join(' '), 'content query --user 0 --uri ' + draft)
      await phone.focus()
    }
    return phone.runner(args, signal, 4 * 1024 * 1024)
  }

  return { ...await servePhone(forward, events), held }
}

async function open(window) {
  await window.bringToFront()
  await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({ timeout: 15000 })
  await initialObservation()
  await act(window, '连接手机')
  const panel = window.getByRole('dialog')
  await act(panel, '检查 USB 设备')
  await expect(panel).toContainText('TestPhone')
  await act(panel, '只读连接')
  await expect(panel).toContainText('已只读连接')
  await act(panel, '交接试运营样稿')
  return panel
}

async function verifyReport(panel) {
  await expect(panel.getByText(link, { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(panel.getByText(/发布账号 demo/)).toBeVisible()
  await expect(panel.getByText('交给这部手机')).toHaveCount(0)
}

async function handoff(panel, phone, composer, interrupt, held) {
  await expect(panel).toContainText('街角书店')
  await phone.controls()
  await phone.tap('在手机预览电脑稿件')
  await delay(450)
  await phone.controls()
  await phone.tap('接收人工试运营样稿 · 90 秒')
  await act(panel, '交给这部手机')
  await expect(panel).toContainText('已取消，未发送稿件', { timeout: 20000 })
  assert.equal(held(), 0)
  await act(panel, '交给这部手机')
  if (interrupt) {
    await expect(panel).toContainText('未核对到本次稿件的显示回执', { timeout: 25000 })
    assert.doesNotMatch(await phone.controls(), /街角书店|周日见面/)
    return
  }
  await expect(panel).toContainText('试运营样稿已显示', { timeout: 25000 })
  await receiveTrial(phone, composer)
  await panel.getByText('登记已发布作品', {exact:true}).click()
  await panel.getByLabel('实际发布日期').fill(await readFile('trial-day', 'utf8'))
  await panel.getByLabel('发布账号标识').fill('demo')
  await panel.getByLabel('公开作品链接').fill(link)
  await expect(panel.getByRole('button', { name: '登记已人工发布' })).toBeDisabled()
  await panel.getByLabel('已在平台核对账号、日期和作品').check()
  await act(panel, '登记已人工发布')
  await verifyReport(panel)
}

export async function exerciseTrial(instance, window, home) {
  const [sdk, apk, composer, consoleHome] = process.argv.slice(process.argv.indexOf('--phone-trial') + 1)
  const reopen = process.argv.includes('--reopen-trial')
  const interrupt = process.argv.includes('--interrupt-trial')
  const phone = await emulator(sdk, apk, active, process.cwd(), false, false, consoleHome)
  const { server, events, held } = await transport(phone, interrupt, reopen)
  try {
    await phone.adb('shell', 'wm', 'density', '160')
    await phone.adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.ShareActivity')
    const prompts = await installPrompts(instance, home, phone.sha, apk)
    const panel = await open(window)
    try {
      if (!reopen) {
        await handoff(panel, phone, composer, interrupt, held)
      } else if (interrupt) {
        await expect(panel).toContainText('手机交接待核对')
        await expect(panel.getByText('交给这部手机')).toHaveCount(0)
      } else {
        await verifyReport(panel)
      }
      assert.equal(held(), 1)
      assert.deepEqual(await prompts.jsonValue(), reopen ? ['只读连接'] :
        ['只读连接', '取消交接', '交给手机一次', '选择收件 APK'])
      assert.deepEqual(events, { attempts: reopen ? 0 : 1, writes: interrupt || reopen ? 0 : 1, denied: 0 })
      console.log('packaged trial', { reopen, interrupt, ...events })
    } catch (error) {
      console.error('trial', events, await prompts.jsonValue(), (await panel.getByRole('alert').allTextContents()).join(' ').slice(0, 160))
      throw error
    }
  } finally {
    server.close()
    await phone.adb('shell', 'am', 'force-stop', active)
    await phone.adb('shell', 'wm', 'density', 'reset')
  }
}
