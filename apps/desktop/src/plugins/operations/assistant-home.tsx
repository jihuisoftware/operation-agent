import { Button, type CronBlueprintOwner, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useMemo, useState } from 'react'

import { AssistantAvatar } from './assistant-avatar'
import { BusinessChat, openBusinessConversation } from './business-chat'
import { CoffeeDemo } from './coffee-demo'
import { FirstDraft } from './first-draft'
import { GettingStarted } from './getting-started'
import { recyclePath } from './recycle-controls'
import { simpleProblem } from './simple-problem'
import { guardWorkspaceChange, workspaceLink, WORKSPACES_PATH } from './workspace-navigation'
import { $workspaces, loadWorkspaces, ownerKey, scopedContext, scopePath } from './workspace-state'

export function AssistantHome({ ctx, chat=false }: { ctx: PluginContext; chat?: boolean }) {
  const owner = useValue(host.state.requestOwner)

  return <Landing chat={chat} ctx={ctx} key={ownerKey(owner)} owner={owner} />
}

interface LandingProps {
  chat: boolean
  ctx: PluginContext
  owner: CronBlueprintOwner
}

function Landing({ ctx, owner, chat }: LandingProps) {
  const state = useValue($workspaces)[ownerKey(owner)]
  const [phase, setPhase] = useState<'loading' | 'fresh' | 'empty' | 'paused' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const [demo, showDemo] = useState(false)
  const [writing, setWriting] = useState(false)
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

      if (!valid()) {return}
      const snapshot = $workspaces.get()[key]
      const model = snapshot?.catalog

      if (!model || snapshot.error) {throw new Error(snapshot?.error || '无法读取当前业务')}
      const current = model.businesses.find(b => b.id === model.current_business_id)

      if (!current || current.archived || current.paused) {
        setPhase('paused')

        return
      }

      const activeTopics = model.topics.filter(t => t.business_id === current.id && !t.archived)

      if (!activeTopics.length) {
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
        if (valid()) {setPhase('ready')}

        return
      }

      if (primary.business !== current.id || primary.read_only || primary.epoch !== model.run_epoch)
        {throw new Error('业务已变化，请刷新')}

      if (!chat && !primary.session_id && isNewBusiness(current,model.topics)) {

        setPhase('fresh')

        return
      }

      if (chat) {
        await openBusinessConversation({ ctx, owner, business: current }, stillCurrent, primary)
      } else {
        const topic = activeTopics.find(t => t.id === initial?.topic_id) ?? activeTopics[0]
        host.navigate(scopePath('/overview', { business_id:current.id, topic_id:topic.id }))
      }

      if (valid()) {setPhase('ready')}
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
  }, [ctx, owner, attempt, chat])
  const topic = catalog?.topics.find(t => t.business_id === business?.id && !t.archived)
  const businessId = topic?.business_id
  const topicId = topic?.id

  const trial = useMemo(() => {
    if (!businessId || !topicId) { return null }
    const scope = { business_id: businessId, topic_id: topicId }

    return { scope, ctx: scopedContext(ctx, owner, scope) }
  }, [businessId, topicId, ctx, owner])

  const go = (path: string) => guardWorkspaceChange(owner, () => host.navigate(path))

  if (demo)
    {return (
      <main className="h-full overflow-auto">
        <CoffeeDemo close={() => showDemo(false)} />
      </main>
    )}

  if (phase === 'fresh' && writing && trial) {
    return (
      <main className="mx-auto h-full w-full max-w-xl overflow-auto p-6">
        <FirstDraft close={() => setWriting(false)} ctx={trial.ctx} key={JSON.stringify(trial.scope)} navigate={go}
          scope={trial.scope} />
      </main>
    )
  }

  if (phase === 'fresh' && trial) {
    return <GettingStarted demo={()=>showDemo(true)} navigate={go} setup={()=>go(scopePath('/operator?view=settings',trial.scope))}
      startWriting={()=>setWriting(true)}
      write={()=>go(scopePath('/create?new='+crypto.randomUUID(),trial.scope))}/>
  }

  const plan = topic ? workspaceLink('plan', { business_id: topic.business_id, topic_id: topic.id }) : WORKSPACES_PATH

  return (
    <main className="flex h-full overflow-auto p-6">
      <div className="m-auto flex max-w-xl flex-col items-center gap-5 text-center">
        {business && (
          <AssistantAvatar business={business.id} ctx={ctx} owner={owner} profile={business.assistant} size={64} />
        )}
        {phase === 'loading' && <p role="status">正在打开运营助手…</p>}
        {phase === 'error' && (
          <>
            <p role="alert">{simpleProblem(error)}</p>
            <Button onClick={() => retry(n => n + 1)}>重新连接</Button>
          </>
        )}
        {phase === 'ready' && business && (
          <>
            <h1 className="text-xl font-semibold">{business.name}</h1>
            <BusinessChat business={business} ctx={ctx} owner={owner} />
            <Button onClick={() => go(plan)} variant="link">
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
              <Button onClick={() => go(recyclePath)} variant="ghost">
                回收站
              </Button>
            )}
            <Button onClick={() => showDemo(true)} variant="ghost">
              体验咖啡店演示
            </Button>
            <Button onClick={() => go(WORKSPACES_PATH)} variant="ghost">
              管理业务
            </Button>
          </div>
        )}
      </div>
    </main>
  )
}

function isNewBusiness(current:{folder?:string|null; name:string},topics:{name:string}[]){
  return !current.folder && current.name==='我的业务' && topics.length===1 && topics[0].name==='未设置主题'
}
