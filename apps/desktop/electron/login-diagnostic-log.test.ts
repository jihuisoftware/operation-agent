import { appendFile, mkdtemp, readFile, rm } from 'node:fs/promises'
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

  return { dir, log: createLoginLog(dir, path.join(dir, 'backup'), 'abc123', limit) }
}

it('serializes concurrent writes and exports only the selected task with safe fields', async () => {
  const { log, dir } = await fixture()
  const file = path.join(dir, '营运智能体-登录诊断.txt')
  const run = 'a'.repeat(32)

  const entry = { event: 'LOGIN_DOM_EVIDENCE', source: 'task', run_id: run, keyword: '登录',
    url: 'https://example.org/?token=secret', account_id: 'private', cookie: 'private', path: '/private' } as const

  await Promise.all([log.record(entry), log.record({ ...entry, run_id: 'b'.repeat(32) })])
  const raw = await readFile(file, 'utf8')
  expect(raw.trim().split('\n')).toHaveLength(2)
  expect(raw).not.toMatch(/private|secret|cookie|account_id/)
  await appendFile(file, 'broken line\n', 'utf8')
  const reopened = createLoginLog(dir, path.join(dir, 'backup'), 'def456')
  const report = await reopened.export([run])
  expect(report.count).toBe(1)
  const row = JSON.parse(await readFile(path.join(dir, report.filename!), 'utf8'))
  expect(row).toMatchObject({ run_id: run, keyword: '登录', build: 'abc123' })
})

it('preserves the cause before the abort even when their timestamps are identical', async () => {
  const { log, dir } = await fixture()
  const run_id = '4'.repeat(32)
  const events = ['LOGIN_CHECK_START', 'LOGIN_STATE_CHANGE', 'LOGIN_DOM_EVIDENCE', 'LOGIN_ABORT']

  const input = events.map(event => JSON.stringify({
    time: '2026-12-18T02:00:00.000Z', event, source: 'task', run_id
  })).join('\n')

  await appendFile(path.join(dir, '营运智能体-登录诊断.txt'), input)
  const result = await log.export([run_id])
  const text = await readFile(path.join(dir, result.filename!), 'utf8')
  expect(text.trim().split('\n').map(line => JSON.parse(line).event)).toEqual(events)
})

it('keeps the last rotated file available for command-specific exports', async () => {
  const { log, dir } = await fixture(300)
  const command = 'd'.repeat(32)
  await log.record({ event: 'LOGIN_ABORT', source: 'monitor', command_id: command, error_code: 'AUTH_REQUIRED' })
  await log.record({ event: 'LOGIN_CHECK_START', source: 'task', command_id: 'e'.repeat(32), platform: 'xiaohongshu' })
  expect(await readFile(path.join(dir, '营运智能体-登录诊断-上一份.txt'), 'utf8')).toContain(command)
  expect((await log.export([command])).count).toBe(1)
  expect((await log.export(['f'.repeat(32)])).count).toBe(0)
})

it('retains redacted worker routing in a task export and drops raw identifiers', async () => {
  const { dir, log } = await fixture()
  const command_id = 'c'.repeat(32)

  const claim = { event: 'WORKER_CLAIM', source: 'worker', command_id, worker_hash: 'a'.repeat(12),
    account_hash: 'b'.repeat(12), connection: 'named', connection_hash: 'c'.repeat(12),
    profile: 'default', active_owner: false, renderer_id: 'd'.repeat(12) } as const

  const unsafe = { ...claim, account_id: 'private-account', profile_hash: 'private-profile',
    worker_id: 'private-worker', connection_id: 'private-connection' }

  await log.record(unsafe)
  const report = await log.export([command_id])

  for (const file of ['营运智能体-登录诊断.txt', report.filename!]) {
    const text = await readFile(path.join(dir, file), 'utf8')
    expect(text).not.toContain('private')
    expect(JSON.parse(text)).toMatchObject(claim)
  }
})
