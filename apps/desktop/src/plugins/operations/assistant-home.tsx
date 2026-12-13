import { Button, host, type CronBlueprintOwner, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { AssistantAvatar } from './assistant-avatar'
import { BusinessChat, openBusinessConversation } from './business-chat'
import { CoffeeDemo } from './coffee-demo'
import { $workspaces, loadWorkspaces, ownerKey } from './workspace-state'
import { guardWorkspaceChange, WORKSPACES_PATH, workspaceLink } from './workspace-navigation'
import { recyclePath } from './recycle-controls'
import { simpleProblem } from './simple-problem'

export function AssistantHome({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  return <Landing key={ownerKey(owner)} ctx={ctx} owner={owner} />
}

interface LandingProps {
  ctx: PluginContext
  owner: CronBlueprintOwner
}
function Landing({ ctx, owner }: LandingProps) {
  const state = useValue($workspaces)[ownerKey(owner)]
  const [phase, setPhase] = useState<'loading' | 'fresh' | 'empty' | 'paused' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const [demo, showDemo] = useState(false)
  const catalog = state?.catalog
  const business = catalog?.businesses.find(b => b.id === catalog.current_business_id)
  useEffect(() => {
    let live = true
    const key = ownerKey(owner)
    const valid = () => live && key === ownerKey(host.state.requestOwner.get())
    const start = async () => {
      setPhase('loading')
      setError('')
      await loadWorkspaces(ctx, owner)
      if (!valid()) return
      const snapshot = $workspaces.get()[key]
      const model = snapshot?.catalog
      if (!model || snapshot.error) throw new Error(snapshot?.error || '无法读取当前业务')
      const current = model.businesses.find(b => b.id === model.current_business_id)
      if (!current || current.archived || current.paused) {
        setPhase('paused')
        return
      }
      if (!model.topics.some(t => t.business_id === current.id && !t.archived)) {
        setPhase('empty')
        return
      }
      const initial = snapshot.selected
      const stillCurrent = () =>
        valid() &&
        $workspaces.get()[key]?.catalog?.run_epoch === model.run_epoch &&
        $workspaces.get()[key]?.selected === initial
      const primary = await ctx.rest<{
        session_id: string | null
        read_only: boolean
        business: string
        epoch: number
        name: string
        assistant: NonNullable<typeof current.assistant>
      }>('/assistant/business-chat?' + new URLSearchParams({ business: current.id }), { owner })
      if (!stillCurrent()) {
        if (valid()) setPhase('ready')
        return
      }
      if (primary.business !== current.id || primary.read_only || primary.epoch !== model.run_epoch)
        throw new Error('业务已变化，请刷新')
      if (
        !primary.session_id &&
        !current.folder &&
        current.name === '我的业务' &&
        model.topics.length === 1 &&
        model.topics[0].name === '未设置主题'
      ) {
        setPhase('fresh')
        return
      }
      await openBusinessConversation({ ctx, owner, business: current }, stillCurrent, primary)
      if (valid()) setPhase('ready')
    }
    void start().catch(reason => {
      if (valid()) {
        setError(String(reason))
        setPhase('error')
      }
    })
    return () => {
      live = false
    }
  }, [ctx, owner, attempt])
  const go = (path: string) => guardWorkspaceChange(owner, () => host.navigate(path))
  if (demo)
    return (
      <main className="h-full overflow-auto">
        <CoffeeDemo close={() => showDemo(false)} />
      </main>
    )
  const topic = catalog?.topics.find(t => t.business_id === business?.id && !t.archived)
  const plan = topic ? workspaceLink('plan', { business_id: topic.business_id, topic_id: topic.id }) : WORKSPACES_PATH
  return (
    <main className="flex h-full overflow-auto p-6">
      <div className="m-auto flex max-w-xl flex-col items-center gap-5 text-center">
        {business && (
          <AssistantAvatar ctx={ctx} owner={owner} business={business.id} profile={business.assistant} size={64} />
        )}
        {phase === 'loading' && <p role="status">正在打开运营助手…</p>}
        {phase === 'error' && (
          <>
            <p role="alert">{simpleProblem(error)}</p>
            <Button onClick={() => retry(n => n + 1)}>重新连接</Button>
          </>
        )}
        {phase === 'fresh' && (
          <>
            <h1 className="text-2xl font-semibold">你想让我帮你运营什么？</h1>
            <p className="text-muted-foreground">
              用一句话介绍你的业务，我会先帮你准备草稿。没有你的授权，不会发布或回复。
            </p>
            <div className="flex flex-wrap justify-center gap-2">
              <Button onClick={() => go(WORKSPACES_PATH + '?view=new')}>介绍我的业务</Button>
              <Button variant="outline" onClick={() => go(plan)}>
                先试写一篇
              </Button>
            </div>
          </>
        )}
        {phase === 'ready' && business && (
          <>
            <h1 className="text-xl font-semibold">{business.name}</h1>
            <BusinessChat ctx={ctx} owner={owner} business={business} />
            <Button variant="link" onClick={() => go(plan)}>
              试写或调整每日安排
            </Button>
          </>
        )}
        {phase === 'empty' && (
          <>
            <h1 className="text-xl font-semibold">{business?.name} 还没有内容方向</h1>
            <Button onClick={() => go(WORKSPACES_PATH)}>设置内容方向</Button>
          </>
        )}
        {phase === 'paused' && (
          <>
            <h1 className="text-xl font-semibold">当前没有运行中的业务</h1>
            <p>你可以创建业务，或从回收站恢复。</p>
            <Button onClick={() => go(WORKSPACES_PATH + '?view=new')}>新建业务</Button>
          </>
        )}
        {phase !== 'loading' && (
          <div className="flex flex-wrap justify-center gap-2">
            {['empty', 'paused'].includes(phase) && (
              <Button variant="ghost" onClick={() => go(recyclePath)}>
                回收站
              </Button>
            )}
            <Button variant="ghost" onClick={() => showDemo(true)}>
              体验咖啡店演示
            </Button>
            <Button variant="ghost" onClick={() => go(WORKSPACES_PATH)}>
              管理业务
            </Button>
          </div>
        )}
      </div>
    </main>
  )
}
