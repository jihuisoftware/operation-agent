import { type BrowserExecution, BrowserExecutionError } from './browser-execution'
import { resolveCommandIntent } from './command-intent'
import type { Api, BrowserCommand, ReadEndpoint, WriteAttempt } from './types'

const used = new WeakMap<BrowserExecution, Set<string>>()
const stale = '写入许可未确认或已失效，已停止操作，请先核对原结果。'

interface Grant {
  comment_bound?: boolean
  id: string
  attempt_id: string
  operation: string
  fence: number
  expires: number
}

function validAttempt(value: WriteAttempt) {
  return typeof value.id === 'string' && /^[a-f0-9]{32}$/.test(value.id) &&
    typeof value.endpoint_id === 'string' && /^[a-f0-9]{32}$/.test(value.endpoint_id) &&
    Number.isSafeInteger(value.generation) && value.generation > 0 &&
    Number.isSafeInteger(value.fence) && value.fence > 0
}

export function currentWrite(command: BrowserCommand, endpoint?: ReadEndpoint) {
  const attempt = command.write_attempt

  if (attempt === undefined) { return endpoint?.write_protocol === undefined || !resolveCommandIntent(command)?.maySubmit }

  return Boolean(attempt && validAttempt(attempt) && resolveCommandIntent(command)?.maySubmit &&
    endpoint?.write_protocol === 1 && endpoint.ready && endpoint.id === attempt.endpoint_id &&
    endpoint.generation === attempt.generation)
}

export function withAttempt(command: BrowserCommand, path: string, body: unknown) {
  if (path === '/worker/steps' && command.comment_protocol === 1 && command.write_attempt &&
      (body as { name?: string })?.name === 'verify_interaction') {
    return { ...(body as object), write_attempt: command.write_attempt }
  }

  if (path !== '/worker/ack') { return body }

  if (command.write_attempt) { return { ...(body as object), write_attempt: command.write_attempt } }

  if (command.read_attempt) { return { ...(body as object), read_attempt: command.read_attempt } }

  return body
}

function requireGrant(permit: Grant | undefined, attempt: WriteAttempt, operation: string, command: BrowserCommand, started: number) {
  if (!permit || typeof permit.id !== 'string' || !/^[a-f0-9]{32}$/.test(permit.id) ||
      permit.attempt_id !== attempt.id || permit.fence !== attempt.fence || permit.operation !== operation ||
      !Number.isFinite(permit.expires) || permit.expires > command.expires || permit.expires * 1000 <= Date.now() ||
      performance.now() - started >= 10000) {
    throw new BrowserExecutionError(stale, 'SUBMISSION_UNCONFIRMED')
  }
}

/** Called after the host journal transition. A lost response never earns another request. */
export async function consumeWrite(execution: BrowserExecution, api: Api, worker?: string, step?: string) {
  execution.assert()
  const command = execution.command
  const attempt = command.write_attempt
  const epoch = command.payload.run_epoch

  if (!attempt) {
    if (epoch !== undefined && step === undefined) {
      await api('/worker/submit-permit', { id: command.id, worker, epoch })
    }

    execution.assert()

    return
  }

  const intent = resolveCommandIntent(command)
  const operation = step ?? intent?.name

  if (!worker || !validAttempt(attempt) || !operation || !intent?.maySubmit || !Number.isSafeInteger(epoch) ||
      (command.kind === 'message_review') !== Boolean(step)) {
    throw new BrowserExecutionError(stale, 'SUBMISSION_UNCONFIRMED')
  }

  const consumed = used.get(execution) ?? new Set<string>()

  if (consumed.has(operation)) { throw new BrowserExecutionError(stale, 'SUBMISSION_UNCONFIRMED') }
  consumed.add(operation)
  used.set(execution, consumed)
  const started = performance.now()

  const binding = commentBinding(command, operation)

  const request = step
    ? { path: '/worker/message-review-check', body: { command_id: command.id, worker, submitting: true, step, write_attempt: attempt } }
    : { path: '/worker/submit-permit', body: { id: command.id, worker, epoch, write_attempt: attempt, ...binding } }

  const response = await execution.wait(() => api<{ ok: boolean; permit?: Grant }>(request.path, request.body),
    10000, false, '确认一次性写入许可')

  execution.assert()
  requireGrant(response?.ok === true ? response.permit : undefined, attempt, operation, command, started)

  if (binding && response.permit?.comment_bound !== true) {
    throw new BrowserExecutionError(stale, 'SUBMISSION_UNCONFIRMED')
  }

  if (step || command.kind === 'site_publish') {return response.permit?.expires}
}

function commentBinding(command: BrowserCommand, operation: string) {
  if (command.comment_protocol === undefined) {return}
  const baseline = command.payload.comment_baseline

  if (command.comment_protocol !== 1 || operation !== 'comment.create' || !baseline ||
      baseline.target !== command.payload.target || !Array.isArray(baseline.ids)) {
    throw new BrowserExecutionError(stale, 'SUBMISSION_UNCONFIRMED')
  }

  return { comment_baseline: { target: baseline.target, ids: baseline.ids } }
}

export async function prepareSiteMedia(execution: BrowserExecution, api: Api, worker: string) {
  const {command}=execution
  const attempt=command.write_attempt

  if (!attempt || !validAttempt(attempt) || resolveCommandIntent(command)?.name!=='site.publish') {
    throw new BrowserExecutionError(stale,'SUBMISSION_UNCONFIRMED')
  }

  const started=performance.now()

  const response=await execution.wait(()=>api<{permit:Grant;files:{name:string;data:string}[]}>(
    '/worker/site-publication/prepare',{id:command.id,worker,write_attempt:attempt}
  ),30000,false,'确认分发素材与填写许可')

  execution.assert()
  requireGrant(response?.permit,attempt,'site.prepare',command,started)

  return {files:response.files,until:response.permit.expires*1000}
}
