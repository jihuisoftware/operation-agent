import { appendFile, mkdir, mkdtemp, readdir, readFile, rm } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'

import { afterEach, expect, it } from 'vitest'

import { createLoginLog } from './login-diagnostic-log'

const directories: string[] = []
afterEach(async () => {
  for (const directory of directories.splice(0)) { await rm(directory, { recursive: true, force: true }) }
})

async function fixture(limit?: number) {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'operations-login-'))
  directories.push(dir)

  const desktop = path.join(dir, 'desktop')
  const logDir = path.join(dir, 'logs')
  await mkdir(desktop)

  return { desktop, logDir, log: createLoginLog(logDir, 'abc123', limit) }
}

it('serializes concurrent writes and exports only the selected task with safe fields', async () => {
  const { log, desktop, logDir } = await fixture()
  const file = path.join(logDir, 'login-diagnostics.txt')
  const run = 'a'.repeat(32)

  const entry = { event: 'LOGIN_DOM_EVIDENCE', source: 'task', run_id: run, keyword: '登录',
    url: 'https://example.org/?token=secret', account_id: 'private', cookie: 'private', path: '/private' } as const

  await Promise.all([log.record(entry), log.record({ ...entry, run_id: 'b'.repeat(32) })])
  const raw = await readFile(file, 'utf8')
  expect(raw.trim().split('\n')).toHaveLength(2)
  expect(raw).not.toMatch(/private|secret|cookie|account_id/)
  await appendFile(file, 'broken line\n', 'utf8')
  const reopened = createLoginLog(logDir, 'def456')
  const report = await reopened.export([run], desktop)
  expect(report.count).toBe(1)
  const row = JSON.parse(await readFile(path.join(desktop, report.filename!), 'utf8'))
  expect(row).toMatchObject({ run_id: run, keyword: '登录', build: 'abc123' })
})

it('preserves the cause before the abort even when their timestamps are identical', async () => {
  const { log, logDir, desktop } = await fixture()
  const run_id = '4'.repeat(32)
  const events = ['LOGIN_CHECK_START', 'LOGIN_STATE_CHANGE', 'LOGIN_DOM_EVIDENCE', 'LOGIN_ABORT']

  const input = events.map(event => JSON.stringify({
    time: '2026-12-18T02:00:00.000Z', event, source: 'task', run_id
  })).join('\n')

  await mkdir(logDir)
  await appendFile(path.join(logDir, 'login-diagnostics.txt'), input)
  const result = await log.export([run_id], desktop)
  const text = await readFile(path.join(desktop, result.filename!), 'utf8')
  expect(text.trim().split('\n').map(line => JSON.parse(line).event)).toEqual(events)
})

it('keeps the last rotated file available for command-specific exports', async () => {
  const { log, desktop, logDir } = await fixture(300)
  const command = 'd'.repeat(32)
  await log.record({ event: 'LOGIN_ABORT', source: 'monitor', command_id: command, error_code: 'AUTH_REQUIRED' })
  await log.record({ event: 'LOGIN_CHECK_START', source: 'task', command_id: 'e'.repeat(32), platform: 'xiaohongshu' })
  expect(await readFile(path.join(logDir, 'login-diagnostics.previous.txt'), 'utf8')).toContain(command)
  expect((await log.export(['f'.repeat(32)], desktop)).count).toBe(0)
  expect(await readdir(desktop)).toEqual([])
  expect((await log.export([command], desktop)).count).toBe(1)
})

it('retains redacted worker routing in a task export and drops raw identifiers', async () => {
  const { desktop, logDir, log } = await fixture()
  const command_id = 'c'.repeat(32)

  const claim = { event: 'WORKER_CLAIM', source: 'worker', command_id, worker_hash: 'a'.repeat(12),
    account_hash: 'b'.repeat(12), connection: 'named', connection_hash: 'c'.repeat(12),
    profile: 'default', active_owner: false, renderer_id: 'd'.repeat(12) } as const

  const unsafe = { ...claim, account_id: 'private-account', profile_hash: 'private-profile',
    worker_id: 'private-worker', connection_id: 'private-connection' }

  await log.record(unsafe)
  const report = await log.export([command_id], desktop)

  for (const file of [path.join(logDir, 'login-diagnostics.txt'), path.join(desktop, report.filename!)]) {
    const text = await readFile(file, 'utf8')
    expect(text).not.toContain('private')
    expect(JSON.parse(text)).toMatchObject(claim)
  }
})

it('keeps background and task records internal until an explicit export, even after rotation', async () => {
  const { log, desktop } = await fixture(300)
  const legacy = path.join(desktop, '营运智能体-登录诊断.txt')

  await appendFile(legacy, 'original file')
  await log.record({ event: 'WORKER_STARTED', source: 'worker', worker_hash: 'a'.repeat(12) })
  await log.record({ event: 'LOGIN_ABORT', source: 'task', command_id: 'c'.repeat(32), error_code: 'AUTH_REQUIRED' })
  expect(await readdir(desktop)).toEqual([path.basename(legacy)])
  expect(() => log.export([], desktop)).toThrow('没有有效的任务编号')
  const report = await log.export('all', desktop)

  expect(report.count).toBe(2)
  expect(await readFile(legacy, 'utf8')).toBe('original file')
  expect(await readdir(desktop)).toHaveLength(2)
  const content = await readFile(path.join(desktop, report.filename!), 'utf8')

  expect(content.trim().split('\n').map(line => JSON.parse(line).event)).toEqual(['WORKER_STARTED', 'LOGIN_ABORT'])
})
