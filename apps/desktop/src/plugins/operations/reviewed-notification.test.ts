import { expect, it, vi } from 'vitest'

import { BrowserExecution } from './browser-execution'
import { executeReviewed } from './reviewed-notification'
import type { BrowserCommand, Guest } from './types'

it('keeps a database-busy review check separate from browser failures', async () => {
  const guest = document.createElement('div') as unknown as Guest
  document.body.append(guest)
  const command: BrowserCommand = { id: 'review', kind: 'message_review', expires: Date.now() / 1000 + 120, payload: { verify_only: true } }
  const execution = new BrowserExecution(command, guest)
  try {
    const api = vi.fn().mockRejectedValue(new Error('503: 运营数据库暂时繁忙'))
    expect(await executeReviewed(command, guest, api, 'worker', execution, vi.fn())).toMatchObject({
      state: 'failed', error_code: 'REVIEW_CHECK_FAILED', submitted: false, verified: {}
    })
  } finally {
    execution.finish()
    guest.remove()
  }
})
