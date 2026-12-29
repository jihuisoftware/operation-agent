import type { BrowserCommand, ReadEndpoint } from './types'

export function lessonWindow(endpoint?: ReadEndpoint) {
  if (endpoint?.ready !== true || typeof endpoint.id !== 'string' || !endpoint.id ||
    !Number.isSafeInteger(endpoint.generation) || endpoint.generation < 1) { return undefined }

  return endpoint.id + ':' + endpoint.generation
}

export function boundInventory(command: BrowserCommand) {
  return command.kind === 'account' &&
    ['xiaohongshu_collection', 'xiaohongshu_metrics', 'xiaohongshu_peers'].includes(command.payload.readonly_inventory)
}

export function currentRead(command: BrowserCommand, endpoint?: ReadEndpoint) {
  const attempt = command.read_attempt

  // Legacy peers agree by omitting both fields. A partial negotiation is unsafe.
  const metrics = command.payload.readonly_inventory === 'xiaohongshu_metrics'

  if (attempt === undefined && endpoint === undefined) { return !metrics && command.payload.readonly_inventory !== 'xiaohongshu_peers' }

  if (!boundInventory(command)) { return attempt === undefined }

  return Boolean(attempt && endpoint?.ready === true && typeof attempt.id === 'string' && attempt.id.length > 0 &&
    typeof endpoint.id === 'string' && endpoint.id.length > 0 && Number.isSafeInteger(endpoint.generation) &&
    endpoint.generation > 0 && attempt.endpoint_id === endpoint.id && attempt.generation === endpoint.generation)
}
