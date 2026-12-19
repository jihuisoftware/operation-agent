import { Button, type CronBlueprintOwner, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'

import { ArchivedPlan } from './archived-plan'
import { AssistantProfileEditor } from './assistant-profile'
import { BusinessChat, openBusinessConversation } from './business-chat'
import { FolderControls, FolderForm } from './business-folder-controls'
import { LibraryPage } from './library-page'
import { ManagerChat } from './manager-chat'
import { PlanDialogButton } from './plan-dialog'
import { PlanEditor } from './plan-editor'
import { recyclePath, RemoveScope } from './recycle-controls'
import { TopicChats } from './topic-chats'
import { TransferChecks } from './transfer-checks'
import { useOwnerContext } from './use-owner-context'
import { currentWorkspaceLink, guardWorkspaceChange, workspaceLink, WORKSPACES_PATH } from './workspace-navigation'
import { WorkspacePage } from './workspace-page'
import {
  $workspaces,
  chooseScope,
  loadWorkspaces,
  type OperationScope,
  ownerKey,
  type WorkspaceBusiness,
  type WorkspaceCatalog,
  type WorkspaceTopic
} from './workspace-state'
import { type SummaryRow, useWorkspaceSummary } from './workspace-summary'

type Manage = (body: Record<string, unknown>) => Promise<void>

export function WorkspaceManagement({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  const [params] = useSearchParams()

  if (params.get('view') === 'plan') {
    return (
      <WorkspacePage ctx={ctx} owner={owner}>
        {scoped => <TopicPlan ctx={scoped} openSchedule={params.get('planTab') === 'operations'} owner={owner} />}
      </WorkspacePage>
    )
  }

  return (
    <Directory
      create={params.get('view') === 'new'}
      ctx={ctx}
      key={ownerKey(owner) + params.get('view')}
      owner={owner}
    />
  )
}

function TopicPlan({
  ctx,
  openSchedule,
  owner
}: {
  ctx: PluginContext
  openSchedule: boolean
  owner: CronBlueprintOwner
}) {
  const state = useValue($workspaces)[ownerKey(owner)]
  const topic = state?.catalog?.topics.find(t => t.id === state.selected?.topic_id)
  const business = state?.catalog?.businesses.find(b => b.id === state.selected?.business_id)

  return (
    <section className="p-4">
      <Button onClick={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH))} variant="link">
        返回业务与主题
      </Button>
      {topic?.archived || business?.archived ? (
        <ArchivedPlan ctx={ctx} scope={state?.selected} />
      ) : (
        <PlanEditor ctx={ctx} initialTab={openSchedule ? 'operations' : 'content'} owner={owner} />
      )}
    </section>
  )
}

export function TopicPlanLink() {
  return (
    <Button onClick={() => host.navigate(currentWorkspaceLink('plan'))} size="sm" variant="link">
      查看所属运营计划
    </Button>
  )
}

export function ExecutionPlanLink({ owner, context }: { owner: CronBlueprintOwner; context: Record<string, unknown> }) {
  const active = useValue(host.state.requestOwner)

  if (ownerKey(active) !== ownerKey(owner)) {return null}
  const { business_id, topic_id } = context

  if (typeof business_id !== 'string' || !business_id || typeof topic_id !== 'string' || !topic_id) {return null}

  return (
    <Button onClick={() => host.navigate(workspaceLink('plan', { business_id, topic_id }))} size="sm" variant="link">
      查看执行记录所属计划{typeof context.topic === 'string' && context.topic ? ' · ' + context.topic : ''}
    </Button>
  )
}

export function TopicHistory({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  const state = useValue($workspaces)[ownerKey(owner)]

  const archived =
    state?.catalog?.topics.some(t => t.id === state.selected?.topic_id && t.archived) ||
    state?.catalog?.businesses.some(b => b.id === state.selected?.business_id && b.archived)

  return (
    <>
      <TopicPlanLink />
      <h2 className="px-4 font-medium">运营台账与临时任务</h2>
      <LibraryPage ctx={ctx} readOnly={archived} section="history" />
    </>
  )
}

function Directory({ ctx, owner, create }: { ctx: PluginContext; owner: CronBlueprintOwner; create: boolean }) {
  const state = useValue($workspaces)[ownerKey(owner)]
  const bound = useOwnerContext(ctx, owner)
  const [busy, setBusy] = useState(false)
  const [chatError, setChatError] = useState('')
  const saving = useRef<symbol | undefined>(undefined)
  useEffect(() => () => {
    saving.current = undefined
  }, [])
  useEffect(() => {
    void loadWorkspaces(ctx, owner)
  }, [ctx, owner])
  const catalog = state?.catalog
  const [params] = useSearchParams()
  const focusBusiness = params.get('focus') === 'folder' ? params.get('business_id') : null
  useEffect(() => {
    if (catalog && focusBusiness)
      {document.getElementById('business-folder-' + focusBusiness)?.scrollIntoView?.({ block: 'center' })}
  }, [catalog, focusBusiness])
  const { rows, error } = useWorkspaceSummary(bound, catalog, !create)
  const open = (scope: OperationScope) => guardWorkspaceChange(owner, () => host.navigate(workspaceLink('plan', scope)))

  const manage: Manage = async body => {
    if (saving.current) {return}
    const operation = Symbol()
    saving.current = operation
    const valid = () => saving.current === operation && ownerKey(host.state.requestOwner.get()) === ownerKey(owner)
    setBusy(true)

    try {
      const result = await bound.rest<OperationScope | WorkspaceCatalog>('/workspaces', {
        method: 'POST',
        body: { ...body, expected_epoch: catalog?.run_epoch }
      })

      if (!valid()) {return}
      await loadWorkspaces(ctx, owner)

      if (!valid()) {return}

      if ('topic_id' in result) {
        const next = $workspaces.get()[ownerKey(owner)]?.catalog
        const business = next?.businesses.find(b => b.id === result.business_id)

        if (business && !body.business_id && body.action === 'create') {
          chooseScope(owner, { business_id: result.business_id, topic_id: result.topic_id }, false)
          setChatError('')

          try {
            await openBusinessConversation({ ctx, owner, business }, valid)
          } catch (reason) {
            if (valid())
              {setChatError(`「${business.name}」已创建。会话暂时无法打开，请从侧栏点击业务名称重试。${String(reason)}`)}
          }
        } else {open(result)}
      } else if (body.kind === 'businesses' && body.action === 'resume') {
        const activeTopic = result.topics.find(t => t.business_id === body.id && !t.archived)

        if (activeTopic) {chooseScope(owner, { business_id: activeTopic.business_id, topic_id: activeTopic.id })}
      }
    } finally {
      if (saving.current === operation) {
        saving.current = undefined
        setBusy(false)
      }
    }
  }

  if (!catalog)
    {return (
      <p role="status">
        {state?.error || '正在读取业务与主题…'}
        {state?.error && <Button onClick={() => void loadWorkspaces(ctx, owner)}>重试</Button>}
      </p>
    )}

  return (
    <main aria-label="业务与主题" className="mx-auto h-full max-w-4xl space-y-4 overflow-auto p-5">
      <h1 className="text-xl font-semibold">{create ? '新建业务' : '业务与主题'}</h1>
      {!create && (
        <Button onClick={() => host.navigate(recyclePath)} variant="link">
          回收站
        </Button>
      )}
      {chatError && <p role="alert">{chatError}</p>}
      {(error || state.error) && <p role="alert">{error || state.error}</p>}
      <fieldset className="space-y-3" disabled={busy}>
        {catalog.current_business_id ? (
          <p>新业务保存成功后，当前业务会停止运营。</p>
        ) : (
          <p role="status">此处当前没有运行中的业务。选择要运营的业务并恢复运行后，其他业务会保持停止。</p>
        )}
        {create ? (
          <FolderForm
            cancel={() => host.navigate(WORKSPACES_PATH)}
            ctx={ctx}
            initiallyOpen
            owner={owner}
            save={body => manage({ ...body, action: 'create' })}
            title="新建业务"
          />
        ) : (
          <Button onClick={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH + '?view=new'))}>
            新建业务
          </Button>
        )}
        {!create &&
          catalog.businesses.map(b => (
            <BusinessGroup
              business={b}
              catalog={catalog}
              ctx={ctx}
              key={b.id}
              manage={manage}
              owner={owner}
              selected={state.selected}
              summaries={rows}
            />
          ))}
      </fieldset>
      {!create && (
        <details className="space-y-2 text-sm">
          <summary className="cursor-pointer">高级 · 跨业务管理</summary>
          <ManagerChat ctx={ctx} owner={owner} />
        </details>
      )}
    </main>
  )
}

interface BusinessGroupProps {
  business: WorkspaceBusiness
  catalog: WorkspaceCatalog
  manage: Manage
  owner: CronBlueprintOwner
  summaries: SummaryRow[]
  selected?: OperationScope
  ctx: PluginContext
}

function BusinessGroup({ business, catalog, owner, manage, summaries, selected, ctx }: BusinessGroupProps) {
  const topics = catalog.topics.filter(topic => topic.business_id === business.id)

  return (
    <details className="space-y-2 rounded border p-3" id={'business-folder-' + business.id} open>
      <summary className="cursor-pointer">
        <h2 className="inline font-medium">
          {business.name}
          {business.archived ? '（已归档）' : business.paused ? '（已暂停）' : ''}
        </h2>
      </summary>
      <BusinessChat business={business} ctx={ctx} owner={owner} />
      {!business.archived && business.transfer_checks && catalog.run_epoch !== undefined && (
        <TransferChecks business={business} ctx={ctx} epoch={catalog.run_epoch}
          key={JSON.stringify([ownerKey(owner), business.id, catalog.run_epoch])} owner={owner} />
      )}
      {catalog.current_business_id === business.id &&
        !business.paused &&
        !business.archived &&
        catalog.run_epoch !== undefined && (
          <AssistantProfileEditor
            business={business}
            ctx={ctx}
            epoch={catalog.run_epoch}
            key={business.id + ':' + catalog.run_epoch}
            owner={owner}
          />
        )}
      {topics[0] && (
        <FolderControls
          business={business}
          ctx={ctx}
          owner={owner}
          refresh={() => loadWorkspaces(ctx, owner)}
          scope={{ business_id: business.id, topic_id: (topics.find(t => !t.archived) || topics[0]).id }}
        />
      )}
      {!topics.length && <p>还没有内容方向，请在下方管理菜单中新建独立主题。</p>}
      {business.archived ? (
        <RemoveScope business={business.id} ctx={ctx} />
      ) : (
        <BusinessActions business={business} ctx={ctx} manage={manage} owner={owner} />
      )}
      {topics.map(t => (
        <TopicRow
          business={business}
          ctx={ctx}
          key={t.id}
          manage={manage}
          owner={owner}
          selected={selected?.topic_id === t.id}
          summary={summaries.find(row => row.id === t.id)}
          topic={t}
        />
      ))}
    </details>
  )
}

function topicStatus(summary?: SummaryRow) {
  if (!summary) {return ''}

  if (summary.unavailable) {return '状态暂不可用'}

  if (summary.running.length) {return '执行中'}

  if (summary.paused) {return '已暂停'}

  if (summary.enabled) {return '已启用'}

  return summary.version ? '已保存' : '待配置'
}

interface TopicRowProps extends Pick<BusinessGroupProps, 'business' | 'manage' | 'owner' | 'ctx'> {
  topic: WorkspaceTopic
  selected: boolean
  summary?: SummaryRow
}

function TopicRow({ topic, business, owner, manage, selected, summary, ctx }: TopicRowProps) {
  const readonly = !!(topic.archived || business.archived)

  return (
    <div className="flex flex-wrap items-center gap-2 border-t py-2">
      <span>{topic.name}</span>
      {selected && <strong>当前主题</strong>}
      <span>{readonly ? '已归档' : topicStatus(summary)}</span>
      <details>
        <summary className="cursor-pointer text-xs text-muted-foreground">高级对话</summary>
        <TopicChats
          archived={readonly || Boolean(business.paused)}
          ctx={ctx}
          label={business.name + ' / ' + topic.name}
          owner={owner}
          scope={{ business_id: business.id, topic_id: topic.id }}
        />
      </details>
      {readonly ? (
        <Button
          onClick={() =>
            guardWorkspaceChange(owner, () =>
              host.navigate(
                workspaceLink('plan', {
                  business_id: business.id,
                  topic_id: topic.id
                })
              )
            )
          }
          size="sm"
        >
          查看只读详情
        </Button>
      ) : (
        <PlanDialogButton businessId={business.id} ctx={ctx} name={topic.name} owner={owner} topicId={topic.id}>
          打开运营计划
        </PlanDialogButton>
      )}
      {readonly && !business.archived && <RemoveScope business={business.id} ctx={ctx} topic={topic.id} />}
      {!readonly && (
        <details>
          <summary>主题管理</summary>
          <WorkspaceAction
            body={{ action: 'create', business_id: business.id, copy_topic: topic.id }}
            manage={manage}
            owner={owner}
            title="复制配置为新主题"
          />
          <FolderForm
            ctx={ctx}
            owner={owner}
            save={body => manage({ ...body, action: 'create', copy_topic: topic.id })}
            title="复制配置为新业务"
          />
          <RemoveScope business={business.id} ctx={ctx} topic={topic.id} />
        </details>
      )}
    </div>
  )
}

function BusinessActions({
  ctx,
  business: b,
  manage,
  owner
}: {
  ctx: PluginContext
  business: WorkspaceBusiness
  manage: Manage
  owner: CronBlueprintOwner
}) {
  return (
    <details>
      <summary>管理「{b.name}」</summary>
      <div className="space-y-2">
        <WorkspaceAction
          body={{ action: 'create', business_id: b.id }}
          manage={manage}
          owner={owner}
          title="新建独立主题"
        />
        <WorkspaceAction
          body={{ action: 'rename', kind: 'businesses', id: b.id }}
          manage={manage}
          owner={owner}
          title="重命名业务"
        />
        <WorkspaceAction
          body={{ action: b.paused ? 'resume' : 'pause', kind: 'businesses', id: b.id }}
          impact={b.paused ? '切换后将停止其他业务的运营任务，平台保持登录。' : '暂停此业务全部主题。'}
          manage={manage}
          owner={owner}
          title={b.paused ? '恢复业务' : '暂停业务'}
        />
        <RemoveScope business={b.id} ctx={ctx} />
      </div>
    </details>
  )
}

function WorkspaceAction({
  title,
  impact,
  body,
  manage,
  owner
}: {
  title: string
  impact?: string
  body: Record<string, string>
  manage: Manage
  owner: CronBlueprintOwner
}) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [error, setError] = useState('')

  const submit = () =>
    guardWorkspaceChange(owner, () => {
      setError('')
      void manage(impact ? body : { ...body, name: name.trim() }).then(
        () => {
          setOpen(false)
          setName('')
        },
        reason => setError(String(reason))
      )
    })

  if (!open)
    {return (
      <Button onClick={() => setOpen(true)} size="sm" variant="outline">
        {title}
      </Button>
    )}

  return (
    <div className="space-x-2 py-1">
      {impact ? (
        <span>{impact}</span>
      ) : (
        <label>
          {title}名称{' '}
          <input
            className="rounded border bg-background px-2 py-1"
            maxLength={120}
            onChange={e => setName(e.target.value)}
            value={name}
          />
        </label>
      )}
      <Button disabled={!impact && !name.trim()} onClick={submit} size="sm">
        确认{title}
      </Button>
      <Button onClick={() => setOpen(false)} size="sm" variant="ghost">
        取消
      </Button>
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
