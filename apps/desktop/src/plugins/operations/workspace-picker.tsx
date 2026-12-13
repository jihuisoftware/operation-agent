import {
  Button,
  Codicon,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  host,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { useEffect } from 'react'

import { BusinessChat } from './business-chat'
import { useSidebarLoginStatus } from './login-activity'
import { guardWorkspaceChange, WORKSPACES_PATH } from './workspace-navigation'
import { $workspaces, chooseScope, loadWorkspaces, ownerKey } from './workspace-state'

export function WorkspacePicker({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  useSidebarLoginStatus(ctx, owner)
  const state = useValue($workspaces)[ownerKey(owner)]
  useEffect(() => {
    void loadWorkspaces(ctx, owner)
  }, [ctx, owner])

  const { catalog, selected } = state || {}
  const choices =
    catalog?.businesses.flatMap(business =>
      catalog.topics
        .filter(
          topic =>
            topic.business_id === business.id &&
            (topic.id === selected?.topic_id || (!topic.archived && !business.archived))
        )
        .map(topic => ({
          topic,
          label: business.name + ' / ' + topic.name + (business.archived || topic.archived ? '（已归档）' : '')
        }))
    ) ?? []
  const current = choices.find(choice => choice.topic.id === selected?.topic_id)
  const title = current?.label ?? state?.error ?? (catalog ? '选择业务与主题' : '读取业务空间…')

  const active = catalog?.businesses.find(b => b.id === catalog.current_business_id)
  const stopped = catalog?.businesses.filter(b => b.id !== active?.id) ?? []
  return (
    <>
      <div className="flex items-center justify-between px-2 text-xs text-muted-foreground [-webkit-app-region:no-drag]">
        <span>我的业务</span>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH + '?view=new'))}
        >
          <Codicon name="add" />
          新建业务
        </Button>
      </div>
      {active ? (
        choices.some(({ topic }) => topic.business_id === active.id && !topic.archived) ? (
          <BusinessChat sidebar key={ownerKey(owner) + active.id} ctx={ctx} owner={owner} business={active} />
        ) : (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH))}
          >
            {active.name} · 设置内容方向
          </Button>
        )
      ) : (
        catalog && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH))}
          >
            {catalog.businesses.length ? '查看已停止的业务' : '管理业务与回收站'}
          </Button>
        )
      )}
      {stopped.length > 0 && (
        <details className="mb-1 text-xs [-webkit-app-region:no-drag]">
          <summary className="cursor-pointer px-2 py-1 text-muted-foreground">历史业务 · {stopped.length}</summary>
          <div className="max-h-32 overflow-auto">
            {stopped.map(b => (
              <BusinessChat sidebar key={ownerKey(owner) + b.id} ctx={ctx} owner={owner} business={b} />
            ))}
          </div>
        </details>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            aria-label={'当前业务与主题，' + title}
            className="mb-1 w-full justify-between [-webkit-app-region:no-drag]"
            size="sm"
            title={title}
            variant="ghost"
          >
            <span className="truncate text-muted-foreground">
              {active && current?.topic.business_id === active.id && !current.topic.archived
                ? '内容方向 · ' + current.topic.name
                : title}
            </span>
            <Codicon className="size-3 shrink-0" name="chevron-down" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" aria-label="业务与主题">
          {choices.map(({ topic, label }) => (
            <DropdownMenuItem
              aria-current={topic.id === selected?.topic_id || undefined}
              key={topic.id}
              onSelect={() => {
                if (topic.id !== selected?.topic_id)
                  guardWorkspaceChange(owner, () =>
                    chooseScope(owner, { business_id: topic.business_id, topic_id: topic.id })
                  )
              }}
            >
              <span className="min-w-0 truncate" title={label}>
                {label}
              </span>
              {topic.id === selected?.topic_id && <Codicon className="ml-auto size-3 shrink-0" name="check" />}
            </DropdownMenuItem>
          ))}
          {choices.length > 0 && <DropdownMenuSeparator />}
          <DropdownMenuItem onSelect={() => guardWorkspaceChange(owner, () => host.navigate(WORKSPACES_PATH))}>
            管理业务与主题
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  )
}
