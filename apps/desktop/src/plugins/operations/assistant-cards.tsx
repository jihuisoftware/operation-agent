import { Button, host, type PluginContext, useChatSurface } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { useBusinessIdentity, type BusinessIdentity } from './chat-persona'
import { PlanCard, TaskList, type BusinessCard, type PlanTask } from './operator-tasks'
import { scopePath } from './workspace-state'

interface Scope {
  business_id: string
  topic_id: string
}
interface Proposal extends Scope {
  topic: string
  action: string
  publication?: { account: string; title: string; text: string; images: string[]; publish_at: string }
}
interface Receipt extends Scope {
  id: string
  state: string
  result: { detail?: string; path?: string; report_id?: string; topic_id?: string; name?: string }
}
interface Cards {
  identity?: BusinessIdentity | null
  plan?: BusinessCard | null
  pending: Proposal[]
  receipts: Receipt[]
}

function Picture({
  ctx,
  proposal,
  id,
  index,
  owner
}: {
  ctx: PluginContext
  proposal: Proposal
  id: string
  index: number
  owner: { connectionId: string | null; profile: string | null }
}) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    let active = true
    ctx
      .rest<{ data: string; mime: string }>(
        scopePath('/assets/' + encodeURIComponent(id) + '?thumbnail=true', proposal),
        { owner }
      )
      .then(r => {
        if (active) setSrc('data:' + r.mime + ';base64,' + r.data)
      })
      .catch(() => {
        if (active) setSrc('')
      })
    return () => {
      active = false
    }
  }, [ctx, id, proposal.business_id, proposal.topic_id, owner.connectionId, owner.profile])
  return src ? (
    <img alt={'第' + (index + 1) + '张发布图片'} className="h-20" src={src} />
  ) : (
    <span>
      第{index + 1}张图片 · {id.slice(0, 12)}
    </span>
  )
}

export function AssistantCards({ ctx }: { ctx: PluginContext }) {
  const surface = useChatSurface()
  return (
    <SessionCards
      key={JSON.stringify([surface.connectionId, surface.profile, surface.storedId])}
      ctx={ctx}
      surface={surface}
    />
  )
}

function SessionCards({ ctx, surface }: { ctx: PluginContext; surface: ReturnType<typeof useChatSurface> }) {
  const { storedId, busy, connectionId, profile } = surface
  const [data, setData] = useState<Cards>()
  const [revision, refresh] = useState(0)
  useBusinessIdentity(ctx, surface, data?.identity)
  useEffect(() => {
    if (!storedId) return
    let active = true
    let loading = false
    const refresh = async () => {
      if (loading || document.hidden) return
      loading = true
      try {
        const result = await ctx.rest<Cards>('/assistant/cards?session_id=' + encodeURIComponent(storedId), {
          owner: { connectionId, profile }
        })
        if (active) setData(result)
      } catch {
        if (active) setData(undefined)
      } finally {
        loading = false
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, busy ? 2000 : 30000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [ctx, storedId, busy, connectionId, profile, revision])
  if (
    !data?.pending?.length &&
    !data?.receipts?.length &&
    !data?.plan?.tasks.length &&
    !data?.plan?.followups?.length &&
    !data?.plan?.reports?.length &&
    !data?.plan?.shared_at
  )
    return null
  return (
    <section aria-label="运营变更" className="max-h-64 space-y-2 overflow-auto px-3 text-sm">
      {data.identity && (
        <div className="flex flex-wrap items-center gap-2">
          {data.identity.read_only && <span className="text-muted-foreground">已停止 · 无法执行运营任务</span>}
          {data.plan?.topic_id && (
            <Button
              variant="link"
              size="sm"
              onClick={() =>
                host.navigate(
                  scopePath('/operator', { business_id: data.plan!.business_id, topic_id: data.plan!.topic_id! })
                )
              }
            >
              今日计划与运营经验
            </Button>
          )}
          {data.plan?.reports?.map(r => (
            <Button
              key={r.topic_id + r.id}
              variant="link"
              size="sm"
              onClick={() =>
                host.navigate(
                  scopePath('/overview?tab=reports&record=' + encodeURIComponent(r.id), {
                    business_id: data.plan!.business_id,
                    topic_id: r.topic_id
                  })
                )
              }
            >
              查看{r.topic}日报
            </Button>
          ))}
        </div>
      )}
      {data.plan && <PlanCard key={data.plan.plan_id} plan={data.plan} />}
      {data.plan && data.identity && !data.identity.read_only && (
        <PlanDecisions
          key={storedId}
          ctx={ctx}
          plan={data.plan}
          epoch={data.identity.epoch}
          owner={{ connectionId, profile }}
          refresh={() => refresh(n => n + 1)}
        />
      )}
      {data.pending.map(
        p =>
          p.publication && (
            <div key={p.topic_id}>
              <strong>{p.topic} · 发布确认</strong>
              <p>
                账号 {p.publication.account} ·{' '}
                {p.publication.publish_at ? new Date(p.publication.publish_at).toLocaleString('zh-CN') : '等待排期'}
              </p>
              <p>{p.publication.title}</p>
              <p className="whitespace-pre-wrap">{p.publication.text}</p>
              <div className="flex gap-1">
                {p.publication.images.map((id, index) => (
                  <Picture
                    ctx={ctx}
                    id={id}
                    index={index}
                    key={id + index}
                    owner={{ connectionId, profile }}
                    proposal={p}
                  />
                ))}
              </div>
            </div>
          )
      )}
      {!!data.receipts.length && (
        <details>
          <summary>最近运营回执（{data.receipts.length}）</summary>
          {data.receipts.map(r => (
            <p key={r.id}>
              {r.result?.name || r.result?.detail || r.topic_id} ·{' '}
              {(
                {
                  completed: '完成',
                  accepted: '已受理，待核对结果',
                  executing: '处理中',
                  refused: '未执行',
                  needs_review: '需核对'
                } as Record<string, string>
              )[r.state] || r.state}
              <Button
                onClick={() =>
                  host.navigate(
                    scopePath(
                      r.result?.path ||
                        (r.result?.report_id
                          ? '/overview?tab=reports&record=' + encodeURIComponent(r.result.report_id)
                          : '/operations/workspaces?view=plan'),
                      { business_id: r.business_id, topic_id: r.result?.topic_id || r.topic_id }
                    )
                  )
                }
                variant="link"
              >
                打开记录
              </Button>
            </p>
          ))}
        </details>
      )}
    </section>
  )
}

interface DecisionProps {
  ctx: PluginContext
  plan: BusinessCard
  epoch: number
  owner: { connectionId: string | null; profile: string | null }
  refresh: () => void
}
function PlanDecisions({ ctx, plan, epoch, owner, refresh }: DecisionProps) {
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const pending = plan.tasks.filter(task => task.status === 'review')
  const change = async (task: PlanTask, action: string, instruction?: string) => {
    if (saving || task.business_id !== plan.business_id) return
    setSaving(true)
    setError('')
    try {
      await ctx.rest(scopePath('/operator/tasks/' + encodeURIComponent(task.id), task), {
        method: 'POST',
        owner,
        body: { target_topic: task.topic_id, epoch, action, instruction, revision: task.revision }
      })
      refresh()
    } catch (e) {
      setError(String(e))
    } finally {
      setSaving(false)
    }
  }
  if (!pending.length) return null
  return (
    <details>
      <summary className="cursor-pointer">处理待决定事项（{pending.length}）</summary>
      <fieldset disabled={saving}>
        <TaskList tasks={pending} onChange={change} />
      </fieldset>
      {error && (
        <p role="alert">
          {error}
          <Button size="sm" variant="link" onClick={refresh}>
            刷新计划
          </Button>
        </p>
      )}
    </details>
  )
}
