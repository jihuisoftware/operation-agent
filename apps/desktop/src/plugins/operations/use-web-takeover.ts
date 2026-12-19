import { type RefObject, useCallback, useRef } from 'react'

import type { BrowserExecution } from './browser-execution'
import type { Api, Guest } from './types'

export interface WebControlState { held: boolean; owned: boolean; phone?: boolean }

interface Props {
  api: Api
  guest: Guest
  worker: string
  execution: RefObject<{ pending: Promise<unknown> | null; context?: BrowserExecution | null }>
  onStatus: (message: string) => void
}

export function useWebTakeover({ api, guest, worker, execution, onStatus }: Props) {
  const manual = useRef(false)
  const phone = useRef(false)
  const revision = useRef(0)
  const changing = useRef(false)
  const queue = useRef<Promise<unknown>>(Promise.resolve())

  const send = useCallback((active: boolean, onlyIfIdle = false) => {
    const request = () => api<{ held: boolean; needs_confirmation?: boolean }>(onlyIfIdle ? '/worker/takeover-if-idle' : '/worker/takeover', { worker, active })
    const result = queue.current.then(request, request)
    queue.current = result

    return result
  }, [api, worker])

  const acquire = useCallback(async (allowInterrupt?: () => boolean) => {
    let current = ++revision.current
    const previous = manual.current
    manual.current = true
    changing.current = true

    try {
      if (allowInterrupt) {
        const result = await send(true, true)

        if (revision.current !== current) {return false}

        if (result.needs_confirmation) {
          if (!allowInterrupt()) {
            manual.current = previous

            return false
          }

          await send(true)
        } else if (!result.held) {
          throw new Error('未能接管该账号的运营画面')
        }
      } else {
        await send(true)
      }

      if (revision.current !== current) { return false }
      changing.current = false
      current = ++revision.current
      execution.current.context?.abort('已进入人工接管，停止当前网页任务', 'CONTROL_PAUSED')
      onStatus('已暂停，等待当前网页操作退出…')
      await execution.current.pending?.then(() => undefined, error => {
        if (revision.current === current) { onStatus(String(error)) }
      })

      if (revision.current !== current || !manual.current) { return false }
      guest.style.pointerEvents = 'auto'
      onStatus('网页已接管，开始网页任务时会自动结束接管')

      return true
    } catch (reason) {
      if (revision.current === current) { manual.current = previous; throw reason }

      return false
    } finally {
      if (revision.current === current && changing.current) { changing.current = false; revision.current += 1 }
    }
  }, [send, execution, guest, onStatus])

  const takeOver = useCallback(async () => { await acquire() }, [acquire])

  const release = useCallback(async () => {
    const current = ++revision.current
    changing.current = true

    try {
      await send(false)

      if (revision.current !== current) { return }
      manual.current = false
      guest.style.pointerEvents = 'none'
      onStatus('已结束接管，网页动作按后续排期执行')
    } catch (reason) {
      if (revision.current === current) { throw reason }
    } finally {
      if (revision.current === current) { changing.current = false; revision.current += 1 }
    }
  }, [send, guest, onStatus])

  const reconcile = useCallback((state: WebControlState | undefined, observedRevision: number) => {
    if (!state || changing.current || observedRevision !== revision.current) { return }

    if (state.phone) {
      execution.current.context?.abort('手机正在人工接管，停止当前网页操作', 'CONTROL_PAUSED')
      manual.current = false
      guest.style.pointerEvents = 'none'

      if (!phone.current) { onStatus('手机正在人工接管。请在运营平台连接原手机，核对后结束接管。') }
      phone.current = true

      return
    }

    if (state.owned === manual.current && !phone.current) { return }
    phone.current = false
    manual.current = state.owned
    guest.style.pointerEvents = state.owned ? 'auto' : 'none'
    onStatus(state.owned ? '网页正在人工接管，开始网页任务时会自动结束接管' : state.held ? '其他窗口正在人工接管' : '接管已结束；如需手动操作，请重新接管')
  }, [execution, guest, onStatus])

  return { manual, revision, takeOver, acquire, release, reconcile }
}
