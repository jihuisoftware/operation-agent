import { afterEach, expect, it, vi } from 'vitest'

import { pageScript } from './browser-document'
import { BrowserExecution } from './browser-execution'
import type { Api, BrowserCommand, Guest } from './types'
import { consumeWrite, currentWrite, withAttempt } from './write-session'

afterEach(() => vi.useRealTimers())

it('binds the observed comment list to its single grant and rejects an older server that ignores it', async () => {
  const { command, api, permit, consume, attempt } = setup()
  const baseline = { target: 'note:one', ids: ['before'] }
  Object.assign(command, { kind: 'interact', comment_protocol: 1, payload: { run_epoch: 8, kind: 'comment',
    target: baseline.target, comment_baseline: baseline } })
  permit.operation = 'comment.create'
  await expect(consume()).rejects.toThrow(/许可/)
  expect(api).toHaveBeenCalledWith('/worker/submit-permit', {
    id: 'post', worker: 'web', epoch: 8, write_attempt: attempt, comment_baseline: baseline
  })
  expect(withAttempt(command, '/worker/steps', { name: 'verify_interaction', phase: 'started' })).toMatchObject({
    write_attempt: attempt
  })
  expect(withAttempt(command, '/worker/steps', { name: 'account' })).not.toHaveProperty('write_attempt')
})

function setup() {
  const attempt = { id: 'a'.repeat(32), endpoint_id: 'b'.repeat(32), generation: 4, fence: 7 }

  const command: BrowserCommand = { id: 'post', kind: 'publish', payload: { run_epoch: 8 },
    expires: Date.now() / 1000 + 120, write_attempt: attempt }

  const permit = { id: 'c'.repeat(32), attempt_id: attempt.id, operation: 'publish.post', fence: 7, expires: Date.now() / 1000 + 8 }
  const state = { loading: false, url: 'https://creator.xiaohongshu.com/publish/publish' }
  const guest = { getURL: () => state.url, isLoadingMainFrame: () => state.loading, remove: vi.fn() } as unknown as Guest
  const execution = new BrowserExecution(command, guest)
  const journal = vi.fn(async () => {})
  execution.beforeSubmission = journal
  const click = vi.fn(async () => 'submitted')
  const api = vi.fn(async (_path: string, _body: unknown) => ({ ok: true, permit }))
  const consume = () => consumeWrite(execution, api as unknown as Api, 'web')
  const preflight = vi.fn(async () => {})
  const submit = () => pageScript(guest, execution, click, '提交', undefined, preflight, async () => { await consume() })

  return { attempt, command, execution, api, consume, submit, preflight, click, state, permit, journal }
}

it('requires the complete negotiated binding on writes, leaves old read receipts intact and scopes only acknowledgments', () => {
  const { command, attempt } = setup()
  const endpoint = { id: attempt.endpoint_id, generation: 4, ready: true, write_protocol: 1 }
  expect(currentWrite(command, endpoint)).toBe(true)
  expect(currentWrite(command)).toBe(false)
  expect(currentWrite(command, { ...endpoint, generation: 5 })).toBe(false)
  expect(currentWrite({ ...command, write_attempt: undefined }, endpoint)).toBe(false)
  expect(currentWrite({ ...command, kind: 'account' }, endpoint)).toBe(false)
  expect(currentWrite({ ...command, write_attempt: undefined })).toBe(true)
  expect(withAttempt(command, '/worker/ack', { id: 'post' })).toEqual({ id: 'post', write_attempt: attempt })
  expect(withAttempt(command, '/worker/steps', {})).toEqual({})
})

it('can repeat a preflight across page loading but requests a single permit and clicks once', async () => {
  vi.useFakeTimers()
  const { preflight, journal, state, submit, click, api, attempt } = setup()
  preflight.mockImplementationOnce(async () => {
    state.loading = true
    setTimeout(() => { state.loading = false }, 250)
  })
  const pending = submit()
  await vi.advanceTimersByTimeAsync(500)
  expect(await pending).toBe('submitted')
  expect(preflight).toHaveBeenCalledTimes(2)
  expect(journal).toHaveBeenCalledBefore(api)
  expect(api).toHaveBeenCalledWith('/worker/submit-permit', { id: 'post', epoch: 8, worker: 'web', write_attempt: attempt })
  expect(api).toHaveBeenCalledBefore(click)
  await expect(submit()).rejects.toThrow(/许可/)
  expect(api).toHaveBeenCalledOnce()
  expect(click).toHaveBeenCalledOnce()
})

it.each(['wrong-fence', 'expired', 'wrong-step', 'redirect', 'reload', 'lost', 'missing', 'aborted'])(
  'stops before a click on %s and refuses to re-request an uncertain grant', async change => {
    const { execution, state, api, click, permit, submit, consume } = setup()
    api.mockImplementationOnce(async () => {
      if (change === 'lost') { throw new Error('response lost') }

      if (change === 'aborted') { execution.abort('已接管', 'CONTROL_PAUSED') }

      if (change === 'wrong-fence') { permit.fence++ }

      if (change === 'expired') { permit.expires = 1 }

      if (change === 'wrong-step') { permit.operation = 'comment.create' }

      if (change === 'missing') { permit.id = '' }

      if (change === 'redirect') { state.url = 'https://www.xiaohongshu.com/' }

      if (change === 'reload') { state.loading = true }

      return { ok: true, permit }
    })
    await expect(submit()).rejects.toThrow()
    await expect(consume()).rejects.toThrow()
    expect(click).not.toHaveBeenCalled()
    expect(api).toHaveBeenCalledOnce()
    expect(execution.failure(new Error('failure'))).toMatchObject({ state: 'unknown', submitted: true })
  })

it('allows independent verified steps within one review but never a repeated step', async () => {
  const { command, execution, permit, api, attempt } = setup()
  command.kind = 'message_review'
  command.payload = { run_epoch: 8, source: 'reply', verify_only: false, proposal: { actions: ['like', 'reply'] } }
  const request = (step: string) => consumeWrite(execution, api as unknown as Api, 'web', step)
  permit.operation = 'like'
  await request('like')
  await expect(request('like')).rejects.toThrow(/许可/)
  permit.operation = 'reply'
  await request('reply')
  expect(api).toHaveBeenCalledTimes(2)
  expect(api).toHaveBeenLastCalledWith('/worker/message-review-check', {
    command_id: 'post', worker: 'web', submitting: true, step: 'reply', write_attempt: attempt
  })
})
