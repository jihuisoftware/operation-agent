import { createHash } from 'node:crypto'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { expect, it, vi } from 'vitest'

const prompts = vi.hoisted(() => ({ showMessageBox: vi.fn(), showOpenDialog: vi.fn() }))
vi.mock('electron', () => ({ dialog: prompts }))

import { lab } from './android-lesson-adb'
import { confirmLesson } from './android-lesson-confirm'

it('defaults to keeping an unissued reservation and names the specific card', async () => {
  const info = { operation: 'boardCancel' as const, phone: '演练手机', origin: 'https://lesson.example.org',
    card: '演示账号甲 · 书店一日', pin: false }

  prompts.showMessageBox.mockResolvedValueOnce({ response: 0 })
  expect(await confirmLesson({} as Electron.BrowserWindow, 'shop', info, new AbortController().signal)).toBe(false)
  expect(prompts.showMessageBox.mock.calls.at(-1)?.[1]).toMatchObject({
    buttons: ['保留领取', '取消本次领取'], defaultId: 0, cancelId: 0,
    detail: expect.stringContaining('演示账号甲 · 书店一日')
  })
})

it('requires explicit review and a matching local APK before opening the teaching provider', async () => {
  const dir = mkdtempSync(path.join(tmpdir(), 'lesson-apk-'))

  try {
    const apk = path.join(dir, 'lesson.apk')
    const digest = createHash('sha256').update('expected').digest('hex')
    const app = { package: lab, version: '1', installer: 'null', digest }
    const info = { app, phone: 'phone', origin: 'https://site.example', operation: 'bind' as const, pin: true }
    const ask = () => confirmLesson({} as Electron.BrowserWindow, 'shop', info, new AbortController().signal)
    prompts.showMessageBox.mockResolvedValueOnce({ response: 0 })
    expect(await ask()).toBe(false)
    expect(prompts.showOpenDialog).not.toHaveBeenCalled()
    prompts.showMessageBox.mockResolvedValue({ response: 1 })
    prompts.showOpenDialog.mockResolvedValue({ filePaths: [apk], canceled: false })
    writeFileSync(apk, 'wrong')
    await expect(ask()).rejects.toThrow('不一致')
    writeFileSync(apk, 'expected')
    expect(await ask()).toBe(true)
    expect(prompts.showMessageBox.mock.calls[0][1]).toMatchObject({ defaultId: 0, cancelId: 0 })
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})
