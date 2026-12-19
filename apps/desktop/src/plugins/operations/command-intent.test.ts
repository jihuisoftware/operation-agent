import { expect, it, vi } from 'vitest'

import { runBrowserCommand } from './browser-command'
import { commandIntent } from './command-intent'
import samples from './fixtures/command-intents.json'
import type { Api, BrowserCommand, Guest } from './types'

it.each(samples)('classifies $kind / $payload using the same effects as the server', sample => {
  const intent = commandIntent(sample.kind, sample.payload)
  expect(intent?.name ?? null).toBe(sample.intent)

  if (intent) { expect(intent.maySubmit).toBe(sample.submit) }
})

it('refuses a conflicting intent before touching a guest and acknowledges non-submission', async () => {
  const api = vi.fn().mockResolvedValue({ ok: true })
  const guest = new Proxy({}, { get() { throw new Error('unexpected guest access') } }) as Guest

  const command: BrowserCommand = { id: 'one', kind: 'interact', intent: 'account.check',
    payload: { kind: 'comment' }, expires: Date.now() / 1000 + 60 }

  const result = await runBrowserCommand(command, guest, api as Api, 'worker',
    { current: { pending: null } }, async () => {}, vi.fn(), () => true)

  expect(result).toMatchObject({ state: 'blocked', submitted: false, dispatch_state: 'not_started' })
  expect(api).toHaveBeenCalledOnce()
  expect(api).toHaveBeenCalledWith('/worker/ack', { id: 'one', worker: 'worker', result })
})
