import type { PluginContext } from '@hermes/plugin-sdk'

export function revisionBody(revision?: string) {
  return revision === undefined ? {} : { action_revision: revision }
}

interface Conclusion {
  result?: { action_revision?: string }
}

export async function confirmUnpublished(ctx: PluginContext, id: string, revision?: string) {
  const response = await ctx.rest<Conclusion>(`/actions/${encodeURIComponent(id)}/resolve`, {
    method: 'POST',
    body: { state: 'confirmed_not_published', evidence: '操作员在重发时确认原稿未发布', ...revisionBody(revision) }
  })

  const next = response?.result?.action_revision

  if (revision !== undefined && (!next || next === revision)) {
    throw new Error('未取得最新核对版本，已停止重新发布。请刷新后核对记录。')
  }

  return next
}
