import type { BrowserCommand, ReadEndpoint } from './types'

export function currentRead(command: BrowserCommand, endpoint?: ReadEndpoint) {
  const attempt = command.read_attempt

  // Legacy peers agree by omitting both fields. A partial negotiation is unsafe.
  if (attempt === undefined && endpoint === undefined) { return true }
  const collection = command.kind === 'account' && command.payload.readonly_inventory === 'xiaohongshu_collection'

  if (!collection) { return attempt === undefined }

  return Boolean(attempt && endpoint?.ready === true && typeof attempt.id === 'string' && attempt.id.length > 0 &&
    typeof endpoint.id === 'string' && endpoint.id.length > 0 && Number.isSafeInteger(endpoint.generation) &&
    endpoint.generation > 0 && attempt.endpoint_id === endpoint.id && attempt.generation === endpoint.generation)
}
