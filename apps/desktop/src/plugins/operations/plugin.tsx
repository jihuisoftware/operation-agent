import { COMPOSER_AREAS } from '@hermes/plugin-sdk'
import {
  CRON_BLUEPRINTS_AREA,
  type CronBlueprintContribution,
  type HermesPlugin,
  onProfileCacheChange,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  SIDEBAR_NAV_PREFS_AREA,
  SIDEBAR_TOP_AREA,
  type SidebarNavContribution,
  type SidebarNavPrefsContribution,
  TITLEBAR_AREAS
} from '@hermes/plugin-sdk'
import { createRoot } from 'react-dom/client'

import { AccountsRoute } from './accounts'
import { analysisSamplesZh } from './analysis-samples-zh'
import { AssistantCards } from './assistant-cards'
import { AssistantHome } from './assistant-home'
import { registerAssistantRefresh } from './assistant-refresh'
import { AttentionPage } from './attention-page'
import { CollectionSettings } from './collection-settings'
import { collectionSummaryZh } from './collection-summary-zh'
import { DailyWork } from './daily-work'
import { LiveViewButton } from './live-view-button'
import { $loginActivity } from './login-activity'
import { OverviewPage } from './overview'
import { PauseDetailsPage } from './pause-details'
import { platformResearchZh } from './platform-research-zh'
import { RecentRunsPage } from './recent-runs-page'
import { type Section, SectionPage, sections } from './section-page'
import { SimpleSettings } from './simple-settings'
import { TodayTasks } from './today-tasks'
import { TokenUsagePage } from './token-usage/page'
import { UpcomingOperations } from './upcoming'
import { OperationsWorker } from './worker'
import { ExecutionPlanLink, TopicHistory, TopicPlanLink, WorkspaceManagement } from './workspace-management'
import { workspaceLink, WORKSPACES_PATH } from './workspace-navigation'
import { WorkspaceNavigationGuard } from './workspace-navigation-guard'
import { WorkspacePage } from './workspace-page'
import { WorkspacePicker } from './workspace-picker'
import { changeProfile } from './writing/journal'
import { CreationPage, LegacyWriter } from './writing/page'

declare const __OPERATIONS_DEBUG__: boolean

export default {
  id: 'operations',
  name: '每日自动运营',
  description: '目标、信息来源、规则执行与每日总结',
  register(ctx) {
    ctx.i18n.register({ zh: {
      platformResearch: platformResearchZh,
      analysisSamples: analysisSamplesZh,
      collectionSummary: collectionSummaryZh
    } })
    registerAssistantRefresh(ctx)
    ctx.register({
      id: 'assistant-home',
      area: ROUTES_AREA,
      title: '运营助手',
      data: { path: '/assistant-home' },
      render: () => <AssistantHome ctx={ctx} />
    })
    ctx.register({
      id: 'assistant-chat',
      area: ROUTES_AREA,
      title: 'AI 助手',
      data: { path: '/operations/assistant' },
      render: () => <AssistantHome chat ctx={ctx} />
    })
    ctx.register({
      id: 'assistant-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/operations/assistant', label: 'AI 助手', codicon: 'comment' } satisfies SidebarNavContribution
    })
    ctx.register({
      id: 'preferences',
      area: ROUTES_AREA,
      title: '设置',
      data: { path: '/operations/preferences' },
      render: () => <SimpleSettings ctx={ctx} />
    })
    ctx.register({
      id: 'operator',
      area: ROUTES_AREA,
      title: '工作计划',
      data: { path: '/operator' },
      render: () => <WorkspacePage ctx={ctx}>{scoped => <DailyWork ctx={scoped} />}</WorkspacePage>
    })
    ctx.register({
      id: 'operator-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/operator', label: '工作计划', codicon: 'calendar' } satisfies SidebarNavContribution
    })
    ctx.register({ id: 'assistant-cards', area: COMPOSER_AREAS.top, render: () => <AssistantCards ctx={ctx} /> })
    ctx.onDispose(
      onProfileCacheChange(change => {
        void changeProfile(change).catch(error => console.error('写作草稿恢复副本更新失败', error))
      })
    )
    ctx.register({
      id: 'writing',
      area: ROUTES_AREA,
      title: '写作草稿',
      data: { path: '/content/write' },
      render: () => <LegacyWriter />
    })
    ctx.register({
      id: 'creation',
      area: ROUTES_AREA,
      title: '创作',
      data: { path: '/create' },
      render: () => <WorkspacePage ctx={ctx}>{scoped => <CreationPage ctx={scoped} />}</WorkspacePage>
    })
    ctx.register({
      id: 'creation-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/create', label: '创作', codicon: 'edit' } satisfies SidebarNavContribution
    })
    ctx.register({
      id: 'interruption',
      area: ROUTES_AREA,
      title: '原始执行记录',
      data: { path: '/operations-interruption' },
      render: () => <WorkspacePage ctx={ctx}>{scoped => <PauseDetailsPage ctx={scoped} />}</WorkspacePage>
    })
    ctx.register({ id: 'workspace-picker', area: SIDEBAR_TOP_AREA, render: () => <WorkspacePicker ctx={ctx} /> })
    ctx.register({
      id: 'overview',
      area: ROUTES_AREA,
      title: '首页',
      data: { path: '/overview' },
      render: () => <OverviewPage ctx={ctx} />
    })
    ctx.register({
      id: 'overview-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/overview', label: '首页', codicon: 'dashboard' } satisfies SidebarNavContribution
    })

    ctx.register({
      id: 'workspaces',
      area: ROUTES_AREA,
      title: '业务与主题',
      data: { path: WORKSPACES_PATH },
      render: () => <WorkspaceManagement ctx={ctx} />
    })

    for (const section of Object.keys(sections) as Section[]) {
      const { title, icon } = sections[section]
      ctx.register({
        id: section,
        area: ROUTES_AREA,
        title,
        data: { path: `/${section}` },
        render: () => (
          <WorkspacePage ctx={ctx}>{scoped => <SectionPage ctx={scoped} section={section} />}</WorkspacePage>
        )
      })
      ctx.register({
        id: `${section}-nav`,
        area: SIDEBAR_NAV_AREA,
        data: { path: `/${section}`, label: title, codicon: icon } satisfies SidebarNavContribution
      })
    }

    ctx.register({
      id: 'navigation-order',
      area: SIDEBAR_NAV_PREFS_AREA,
      data: {
        home: '/assistant-home',
        homeOnLaunch: true,
        hide: ['upcoming', 'activity', 'artifacts', 'operations:creation-nav'],
        order: [
          'operations:overview-nav',
          'operations:operator-nav',
          'operations:content-nav',
          'operations:interactions-nav',
          'operations:analysis-nav',
          'operations:materials-nav',
          'operations:assistant-nav',
          'operations:studio-nav',
          'cron',
          'kanban:nav',
          'new-session',
          'operations:accounts-nav',
          'operations:settings-nav',
          'operations:token-usage-nav',
          'capabilities',
          'operations:debug-nav'
        ],
        sessionListLabel: '会话历史与项目',
        footer: ['operations:accounts-nav', 'operations:settings-nav'],
        more: ['cron', 'operations:token-usage-nav', 'kanban:nav', 'new-session', 'capabilities', 'operations:debug-nav'],
        labels: {
          cron: '任务与执行记录',
          'operations:overview-nav': '首页',
          'new-session': '新建通用会话',
          capabilities: '扩展工具'
        }
      } satisfies SidebarNavPrefsContribution
    })
    ctx.register({
      id: 'settings-nav',
      area: SIDEBAR_NAV_AREA,
      data: {
        path: '/operations/preferences',
        label: '设置',
        codicon: 'settings-gear'
      } satisfies SidebarNavContribution
    })
    ctx.register({
      id: 'token-usage',
      area: ROUTES_AREA,
      title: 'Token 用量',
      data: { path: '/token-usage' },
      render: () => <TokenUsagePage ctx={ctx} />
    })
    ctx.register({
      id: 'token-usage-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/token-usage', label: 'Token 用量', codicon: 'pulse' } satisfies SidebarNavContribution
    })

    if (__OPERATIONS_DEBUG__) {
      let disposed = false
      ctx.onDispose(() => {
        disposed = true
      })
      void import('./debug/entry').then(({ registerDebug }) => {
        if (!disposed) {
          registerDebug(ctx, page => <WorkspacePage ctx={ctx}>{page}</WorkspacePage>)
        }
      })
    }

    ctx.register({
      id: 'accounts',
      area: ROUTES_AREA,
      title: '运营平台',
      data: { path: '/accounts' },
      render: () => <WorkspacePage ctx={ctx}>{scoped => <AccountsRoute ctx={scoped} />}</WorkspacePage>
    })
    ctx.register({
      id: 'accounts-nav',
      area: SIDEBAR_NAV_AREA,
      data: {
        path: '/accounts',
        label: '平台账号',
        codicon: 'account',
        activity: $loginActivity
      } satisfies SidebarNavContribution
    })
    ctx.register({
      id: 'blueprints',
      area: CRON_BLUEPRINTS_AREA,
      title: '运营计划',
      data: {
        managedJobLink: {
          managedBy: 'operations',
          label: '查看各主题运行状态',
          path: '/overview?section=workspace-summary'
        },
        planPath: workspaceLink('plan'),
        history: {
          id: 'operations.failed',
          render: () => (
            <WorkspacePage ctx={ctx}>
              {scoped => (
                <>
                  <TopicPlanLink />
                  <AttentionPage ctx={scoped} kind="failed_today" />
                </>
              )}
            </WorkspacePage>
          )
        },
        historyViews: [
          {
            id: 'operations.unverified',
            label: '结果待核对',
            render: () => (
              <WorkspacePage ctx={ctx}>{scoped => <AttentionPage ctx={scoped} kind="unverified" />}</WorkspacePage>
            )
          },
          {
            id: 'operations.ledger',
            label: '运营台账与临时任务',
            render: () => <WorkspacePage ctx={ctx}>{scoped => <TopicHistory ctx={scoped} />}</WorkspacePage>
          }
        ],
        renderExecution: props => <ExecutionPlanLink {...props} />,
        renderRecent: () => <WorkspacePage ctx={ctx}>{scoped => <RecentRunsPage ctx={scoped} />}</WorkspacePage>,
        renderToday: () => <WorkspacePage ctx={ctx}>{scoped => <TodayTasks ctx={scoped} />}</WorkspacePage>,
        renderUpcoming: ({ owner, focus }) => (
          <WorkspacePage ctx={ctx} owner={owner}>
            {scoped => (
              <>
                <TopicPlanLink />
                <UpcomingOperations ctx={scoped} focus={focus} key={JSON.stringify(owner)} owner={owner} />
              </>
            )}
          </WorkspacePage>
        )
      } satisfies CronBlueprintContribution
    })
    ctx.register({
      id: 'live-view',
      area: TITLEBAR_AREAS.right,
      render: () => <LiveViewButton />
    })
    ctx.registerSettingsPage({
      id: 'settings',
      title: '自动运营',
      render: () => <WorkspacePage ctx={ctx}>{scoped => <CollectionSettings ctx={scoped} />}</WorkspacePage>
    })
    const container = document.createElement('div')
    document.body.append(container)
    const root = createRoot(container)
    root.render(
      <>
        <OperationsWorker ctx={ctx} />
        <WorkspaceNavigationGuard />
      </>
    )
    ctx.onDispose(() => {
      root.unmount()
      container.remove()
    })
  }
} satisfies HermesPlugin
