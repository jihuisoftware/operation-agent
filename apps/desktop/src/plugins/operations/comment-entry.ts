import type { BrowserExecution } from './browser-execution'
import { BrowserReadinessError } from './browser-wait'
import type { Guest } from './types'

interface Entry {
  x?: number
  y?: number
  checkOnly?: boolean
  changed?: boolean
  reason?: string
}

async function openScriptedEditor(guest: Guest, execution: BrowserExecution,
  page: (operation: string) => Promise<Entry>, ready: (phase: string) => Promise<unknown>) {
  const url = guest.getURL()

  const point = async () => {
    const entry = await page('comment-entry')
    execution.assert()

    if (entry.changed || guest.getURL() !== url || guest.isLoadingMainFrame?.()) {
      throw new BrowserReadinessError('点击前目标笔记已变化', 'COMMENT_CONTEXT_CHANGED')
    }

    if (entry.checkOnly) { return null }
    const zoom = guest.getZoomFactor()

    if (!Number.isFinite(zoom) || zoom <= 0 || typeof entry.x !== 'number' || typeof entry.y !== 'number' ||
      !Number.isFinite(entry.x) || !Number.isFinite(entry.y) || entry.x < 0 || entry.y < 0) {
      throw new BrowserReadinessError(entry.reason || '无法定位评论入口', 'COMMENT_EDITOR_NOT_OPEN')
    }

    // Webview input is in guest-local device-independent pixels, not screen pixels.
    return { x: Math.round(entry.x * zoom), y: Math.round(entry.y * zoom) }
  }

  const start = await point()

  if (start) {
    await execution.wait(() => guest.sendInputEvent({ type: 'mouseMove', ...start }), 3000, true, '移至评论入口')
    // Hover can move the composer or expose another control beneath the pointer.
    const current = await point()

    if (current) {
      if (current.x !== start.x || current.y !== start.y) {
        throw new BrowserReadinessError('评论入口位置已变化，未点击', 'COMMENT_EDITOR_NOT_OPEN')
      }

      await execution.wait(async () => {
        const click = { ...current, button: 'left' as const, clickCount: 1 }
        await guest.sendInputEvent({ type: 'mouseDown', ...click })
        await guest.sendInputEvent({ type: 'mouseUp', ...click })
      }, 3000, true, '点击评论入口')
    }
  }

  // Only the page can confirm expansion. Poll the resulting UI without clicking again.
  await ready('comment-editor')
}

export async function openCommentEditor(
  guest: Guest,
  execution: BrowserExecution,
  page: (operation: string) => Promise<Entry>,
  ready: (phase: string) => Promise<unknown>
) {
  const url = guest.getURL()

  try {
    return await openScriptedEditor(guest, execution, page, ready)
  } catch (error) {
    const hybrid = execution.strategy

    if (!hybrid || !(error instanceof BrowserReadinessError) || error.code !== 'COMMENT_EDITOR_NOT_OPEN') {
      throw error
    }

    const check = async () => {
      execution.assert()

      if (guest.getURL() !== url || guest.isLoadingMainFrame?.()) {
        throw Error('笔记已变化，停止恢复')
      }

      const entry = await page('comment-entry')

      if (entry.changed || entry.checkOnly) {
        throw Error('评论区已变化，请核对目标和草稿')
      }
    }

    const actor = execution.command.payload.account_id

    if (!actor || !(await hybrid.recover('comment', 'comment', actor, check))) {
      throw error
    }

    try {
      await ready('comment-editor')
    } catch (failure) {
      await hybrid.verify('comment', false)
      throw failure
    }

    await hybrid.verify('comment', true)
  }
}
