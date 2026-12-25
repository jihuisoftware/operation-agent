import { type BrowserExecution, evidenceDeadline } from './browser-execution'
import type { RecoveryReceipt } from './web-automation/recovery'

/** Poll read-only evidence; submission callbacks must never be passed here. */
export async function waitForRead<T>(
  read: () => Promise<T>,
  ready: (value: T) => boolean,
  timeoutMs = 15000,
  allowUnknown = false,
  sleep: (ms: number) => Promise<unknown> = ms => new Promise(resolve => setTimeout(resolve, ms)),
  execution?: BrowserExecution,
  phase: string | false = 'read'
): Promise<T> {
  const now = () => (execution ? execution.workNow() : Date.now())
  let deadline = now() + timeoutMs
  let misses = 0
  let finish: RecoveryReceipt | undefined
  let previous: { value: T } | undefined

  try {
    for (;;) {
      execution?.assert()

      if (previous && now() >= deadline) {
        if (allowUnknown) {
          return previous.value
        }

        throw new BrowserReadinessError('等待网页就绪超时，未执行后续提交')
      }

      // The callback composes independently bounded backend/load/script work. A second
      // short timer here would charge network loading against the script's budget again.
      const value = execution
        ? await execution.wait(read, execution.remainingMs(), false, '只读复合步骤')
        : await evidenceDeadline(
            read,
            Date.now() / 1000 + Math.max(timeoutMs, 10000) / 1000,
            Math.max(timeoutMs, 10000)
          )

      previous = { value }

      if (ready(value)) {
        const observe = finish
        finish = undefined
        await observe?.(confirmed(value))

        return value
      }

      misses++

      if (phase && execution?.strategy && (misses === 8 || (misses === 12 && finish?.learned))) {
        const start = now()
        const expired = finish
        finish = undefined
        await expired?.(false)
        finish = await execution.strategy.recovery.begin(phase, sleep)
        // Model latency must not consume the remaining local polls. The command deadline still applies.
        deadline += now() - start
      }

      if (now() >= deadline) {
        if (allowUnknown) {
          return value
        }

        throw new BrowserReadinessError('等待网页就绪超时，未执行后续提交.')
      }

      if (execution) {
        await execution.wait(() => sleep(500), 5000, false, '轮询时钟')
      } else {
        await sleep(500)
      }
    }
  } finally {
    await finish?.(false)
  }
}

function confirmed(value: unknown) {
  if (!value || typeof value !== 'object') {
    return Boolean(value)
  }

  const row = value as Record<string, unknown>

  return (
    !row.error &&
    !row.unavailable &&
    !row.inactive &&
    row.ready !== false &&
    !['unknown', 'failed', 'blocked', 'logged_out', 'verification'].includes(String(row.state))
  )
}

export class BrowserReadinessError extends Error {
  constructor(
    message: string,
    readonly code = 'PAGE_NOT_READY'
  ) {
    super(message)
  }
}
