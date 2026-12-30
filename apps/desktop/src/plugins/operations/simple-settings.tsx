import { Button, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useSearchParams } from 'react-router'

import { EvidenceStorage } from './evidence-storage'
import { RecycleBin } from './recycle-bin'
import { recyclePath } from './recycle-controls'
import { guardWorkspaceChange, WORKSPACES_PATH } from './workspace-navigation'
import { WorkspacePage } from './workspace-page'
import { $workspaces, ownerKey, scopePath } from './workspace-state'

const advanced = [
  ['定时任务与执行记录', '/cron'],
  ['业务与内容方向', WORKSPACES_PATH],
  ['工作看板', '/kanban'],
  ['插件管理', '/settings?tab=plugins'],
  ['全部设置', '/settings']
]

export function SimpleSettings({ ctx }: { ctx: PluginContext }) {
  const [params, setParams] = useSearchParams()
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected
  const open = (path: string) => guardWorkspaceChange(owner, () => host.navigate(path))

  if (params.get('view') === 'trash') {return <RecycleBin ctx={ctx} key={ownerKey(owner)} />}

  if (params.get('view') === 'storage')
    {return (
      <WorkspacePage ctx={ctx}>
        {scoped => (
          <main className="mx-auto max-w-3xl space-y-5 p-5">
            <Button onClick={() => setParams({})} variant="ghost">
              返回设置
            </Button>
            <h1 className="text-xl font-semibold">存储与备份</h1>
            <EvidenceStorage ctx={scoped} expanded />
          </main>
        )}
      </WorkspacePage>
    )}

  const links = [
    ['AI 服务', '连接写稿、看图和生图服务', '/settings?tab=providers'],
    ['运营权限', '选择工作方式，核对发布与互动权限', scope ? scopePath('/operator?view=settings&planTab=operations',scope) : '/operator?view=settings&planTab=operations'],
    ['用量与费用', '查看用量和预算，单篇费用在作品详情中', '/token-usage'],
    ['通知提醒', '选择希望收到的提醒', '/settings?tab=notifications'],
    ['存储与备份', '查看占用、清理预览与业务备份', '/operations/preferences?view=storage'],
    ['回收站', '恢复业务、主题、作品和资料', recyclePath],
    ['关于与更新', '检查新版、查看版本或反馈问题', '/settings?tab=about']
  ]

  return (
    <main className="mx-auto h-full overflow-auto max-w-3xl space-y-5 p-5">
      <h1 className="text-xl font-semibold">设置</h1>
      <div className="divide-y">
        {links.map(([name, detail, path]) => (
          <button
            className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 rounded px-2 py-4 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
            key={path}
            onClick={() => open(path)}
            type="button"
          >
            <span className="font-medium">{name}</span>
            <span className="text-sm text-muted-foreground">{detail}&emsp;›</span>
          </button>
        ))}
      </div>
      <details>
        <summary className="cursor-pointer text-sm">高级设置</summary>
        <div className="flex flex-wrap gap-2 pt-3">
          {advanced.map(([name, path]) => (
            <Button key={path} onClick={() => open(path)} variant="ghost">
              {name}
            </Button>
          ))}
        </div>
      </details>
    </main>
  )
}
