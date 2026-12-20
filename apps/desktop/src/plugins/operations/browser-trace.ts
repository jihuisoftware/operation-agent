import { type BrowserExecution, evidenceDeadline } from './browser-execution'
import { BACKEND_MS } from './browser-timeouts'
import type { Api, BrowserCommand, Guest } from './types'

export interface BrowserTrace {
  step<T>(name: string, operation: () => Promise<T>): Promise<T>
}
export const unrecordedTrace: BrowserTrace = { step: (_name, operation) => operation() }

export function createBrowserTrace(command: BrowserCommand, guest: Guest, api: Api, worker: string, execution?: BrowserExecution): BrowserTrace {
  const privateMessage = command.payload?.kind === 'dm'
  const redact = privateMessage || command.payload?.readonly_inventory === 'xiaohongshu_metrics'
  const failure = privateMessage ? '私信页面核对失败' : '公开作品读数核对失败'
  let sequence = 0

  const send = (body: Record<string, unknown>) => api('/worker/steps', { command_id: command.id, worker, ...body })

  const capture = async (step: number) => {
    const evidence = await capturePage()
    execution?.login.capture(step, Boolean(evidence.screenshot))

    return evidence
  }

  const capturePage = async (): Promise<Record<string, unknown>> => {
    const evidence: Record<string, unknown> = { login_check: execution?.login.evidence() }

    if (redact) { return evidence }
    const expires = Math.min(command.expires || Infinity, Date.now() / 1000 + 3)

    if (execution?.quarantined) { return { ...evidence, capture_error: '网页已隔离，使用已保存的步骤证据' } }

    try {
      evidence.page = await evidenceDeadline(() => guest.executeJavaScript(`({ title: document.title, summary: (document.body?.innerText || '').slice(0, 1600) })`), expires)
    } catch (error) { evidence.page_error = String(error) }

    try {
      const image = await evidenceDeadline(() => guest.capturePage!(), expires)
      const data = image.resize({ width: 900 }).toDataURL()

      if (data.length <= 1_500_000) { evidence.screenshot = data } else { evidence.capture_error = '截图超过保存上限' }
    } catch (error) { evidence.capture_error = String(error) }

    return evidence
  }

  return {
    async step<T>(name: string, operation: () => Promise<T>) {
      const number = ++sequence
      execution?.login.setStep(number)
      const started = new Date().toISOString()
      const tick = performance.now()
      const record = { sequence: number, name, started }
      // A durable start must precede side effects. A failed end write never retries the operation.
      const start = () => send({ ...record, phase: 'started', url: redact ? '' : guest.getURL() })

      if (execution) { await execution.wait(start, BACKEND_MS, false, `保存步骤 ${name}`); execution.assert() } else { await start() }

      try {
        const result = await operation()
        const problem = result as { state?: string; error?: string; error_code?: string; publication?: { content: string; platform: string } } | null
        const failed = problem?.error || problem?.error_code || ['unknown', 'blocked'].includes(problem?.state || '') || problem?.publication?.content === 'mismatch'
        const evidence = failed ? { error_code: 'PAGE_RESULT_UNCONFIRMED', ...await capture(number) } : {}

        const privateCheck = name === 'account' && problem?.state && ['logged_in', 'logged_out', 'verification'].includes(problem.state)
          ? { state: problem.state } : undefined

        await evidenceDeadline(() => send({ ...record, phase: failed ? 'failed' : 'completed', ended: new Date().toISOString(),
          duration_ms: Math.round(performance.now() - tick), url: redact ? '' : guest.getURL(), result: redact ? privateCheck : result,
          ...evidence }), Date.now() / 1000 + 3)

        return result
      } catch (error) {
        const evidence = await capture(number)
        await evidenceDeadline(() => send({ ...record, phase: 'failed', ended: new Date().toISOString(), duration_ms: Math.round(performance.now() - tick),
          url: redact ? '' : guest.getURL(), error_code: 'BROWSER_STEP_FAILED', error: redact ? failure : String(error), ...evidence }), Date.now() / 1000 + 3)
        throw error
      }
    }
  }
}
