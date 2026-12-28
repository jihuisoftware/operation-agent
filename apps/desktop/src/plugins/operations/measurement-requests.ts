import type { PluginContext } from '@hermes/plugin-sdk'

export function measurementMessage(reason: unknown) {
  const text = reason instanceof Error ? reason.message : String(reason)
  const detail = text.match(/"detail"\s*:\s*"([^"]+)"/u)?.[1]

  return detail || (/[\u4e00-\u9fff]/u.test(text) ? text : '暂时无法连接，请稍后再试。')
}

export function rejected(reason: unknown) {
  // Electron may wrap the HTTP status in an IPC error. Never infer a
  // rejection from a number or a word inside the message body.
  const text = reason instanceof Error ? reason.message : String(reason)

  return /(?:^|Error: )(?:400|409|422):\s*\{/u.test(text)
}

export interface Entry {
  action_id: string
  day: string
  time: string
  value: number
}

export interface Batch {
  target_topic: string
  week_start: string
  key: string
  after?: string
  items: Entry[]
}

interface PreviewRow {
  action_id: string
  state: 'new' | 'recorded'
  later_sample: boolean
}

interface Preview {
  state: 'preview'
  items: PreviewRow[]
  review: string
}

export interface Selection {
  body: Batch
  preview: Preview
  additions: number
}

interface Receipt {
  state: 'saved' | 'recorded' | 'missing'
  saved?: number
  missing?: string[]
}

const path = '/operator/weekly-measurements/'

export async function previewBatch(ctx: PluginContext, body: Batch): Promise<Selection> {
  const preview = await ctx.rest<Preview>(path + 'preview', { method: 'POST', body })

  if (preview.state !== 'preview' || !/^[a-f0-9]{64}$/.test(preview.review) ||
    !Array.isArray(preview.items) || preview.items.length !== body.items.length ||
    preview.items.some((row, index) => !row || row.action_id !== body.items[index].action_id ||
      !['new', 'recorded'].includes(row.state) || typeof row.later_sample !== 'boolean')) {
    throw Error('预览与所选作品不一致，请刷新复盘后重新填写。')
  }

  return { body, preview, additions: preview.items.filter(row => row.state === 'new').length }
}

export async function checkBatch(ctx: PluginContext, { body }: Selection) {
  const result = await ctx.rest<Receipt>(path + 'check', { method: 'POST', body })

  if (result.state === 'recorded') {return result}

  const selected = new Set(body.items.map(item => item.action_id))

  if (result.state !== 'missing' || !Array.isArray(result.missing) || !result.missing.length ||
    result.missing.some(key => !selected.has(key))) {
    throw Error('核对结果不完整。')
  }

  return result
}

export async function saveBatch(ctx: PluginContext, { body, preview, additions }: Selection) {
  const result = await ctx.rest<Receipt>(path + 'save', {
    method: 'POST', body: { ...body, review: preview.review }
  })

  if (result.state === 'saved' && result.saved === additions) {return result}

  if (result.state === 'recorded' && result.saved === 0) {return result}

  throw Error('登记结果未确认。')
}
