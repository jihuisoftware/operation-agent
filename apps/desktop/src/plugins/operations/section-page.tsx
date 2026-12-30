import { Button, Codicon, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { lazy, Suspense } from 'react'
import { Navigate, useLocation, useSearchParams } from 'react-router'

import { ActivityPage } from './activity-trend'
import { FirstDraft } from './first-draft'
import { LibraryPage } from './library-page'
import { useOwnerContext } from './use-owner-context'
import { WorkTabs, WorkTools } from './work-navigation'
import { $workspaces, ownerKey } from './workspace-state'
import { WritingList } from './writing/list'
import { openWriter, scopedWritingLink } from './writing/navigation'

const OperatorPage = lazy(() => import('./operator-page').then(m => ({ default: m.OperatorPage })))
const DailyReportPage = lazy(() => import('./daily-report-page').then(m => ({ default: m.DailyReportPage })))
const WritingPreferences = lazy(() => import('./writing-preferences').then(m => ({ default: m.WritingPreferences })))
const DirectMessages = lazy(() => import('./direct-messages').then(m => ({ default: m.DirectMessages })))
const MessagePage = lazy(() => import('./message-page').then(m => ({ default: m.MessagePage })))
const WritingTraining = lazy(() => import('./training/room').then(m => ({ default: m.WritingTraining })))
const WorkGallery = lazy(() => import('./work-gallery').then(m => ({ default: m.WorkGallery })))
const SourceLibrary = lazy(() => import('./source-library').then(m => ({ default: m.SourceLibrary })))
const OrganizedLibrary = lazy(() => import('./organized-library').then(m => ({ default: m.OrganizedLibrary })))
const TopicsPanel = lazy(() => import('./topics-panel').then(m => ({ default: m.TopicsPanel })))
const AnalysisPage = lazy(() => import('./analysis-page').then(m => ({ default: m.AnalysisPage })))
const SiteHistory = lazy(() => import('./site-history').then(m => ({ default: m.SiteHistory })))
const ContentLibrary = lazy(() => import('./content-library').then(m => ({ default: m.ContentLibrary })))
const BusinessFiles = lazy(() => import('./business-files').then(m => ({ default: m.BusinessFiles })))
const BusinessPage = lazy(() => import('./business-page').then(m => ({ default: m.BusinessPage })))
export const sections = {
  studio: {
    title: '智能创作',
    icon: 'sparkle',
    tabs: [
      ['trial', 'AI 试写'],
      ['topics', '选题'],
      ['training', '写作训练室'],
      ['style', '创作偏好'],
      ['experience', '运营经验']
    ]
  },
  materials: {
    title: '素材库',
    icon: 'library',
    tabs: [
      ['sources', '采集来源'],
      ['organized', '整理分类'],
      ['peer-study', '运营研究'],
      ['assets', '图片素材'],
      ['business', '业务数据'],
      ['files', '业务文件']
    ]
  },
  analysis: {
    title: '数据',
    icon: 'graph',
    tabs: [
      ['activity', '近 7 天'],
      ['analytics', '数据分析'],
      ['industry', '行业分析'],
      ['reports', '日报'],
      ['weekly', '每周复盘']
    ]
  },
  content: {
    title: '内容',
    icon: 'file-media',
    tabs: [
      ['all', '全部作品'],
      ['topics', '选题'],
      ['writing', '草稿'],
      ['drafts', '待审核'],
      ['needs_work', '待完善'],
      ['pending', '发布排期'],
      ['published', '发布记录'],
      ['distribution', '跨平台分发'],
      ['training', '写作训练室'],
      ['trial', 'AI 试写']
    ]
  },
  interactions: {
    title: '互动',
    icon: 'comment-discussion',
    tabs: [
      ['messages', '互动通知'],
      ['direct', '私信'],
      ['comment', '主动评论']
    ]
  }
}
export type Section = keyof typeof sections

interface SectionProps {
  ctx: PluginContext
  section: Section
}

export function SectionPage(props: SectionProps) {
  const [params] = useSearchParams()
  const location = useLocation()
  const old = params.get('tab') || ''

  if (props.section === 'interactions' && ['reply', 'dm', 'inbox', 'follow'].includes(old)) {
    const next = new URLSearchParams(params)
    next.set('tab', 'messages')
    const record = params.get('record') || params.get('action') || params.get('selected')

    if (record) {
      next.set('record', record)
    }

    next.set(old === 'inbox' ? 'state' : 'source', old === 'inbox' ? 'attention' : old)

    return <Navigate replace to={location.pathname + '?' + next} />
  }

  if (props.section === 'interactions' && old === 'unverified') {
    const next = new URLSearchParams(params)
    next.set('tab', 'history')
    next.set('historyView', 'operations.unverified')

    if (!next.has('record') && next.has('action')) {
      next.set('record', next.get('action')!)
    }

    return <Navigate replace to={'/cron?' + next} />
  }

  return <SectionContent {...props} />
}

interface SectionHeaderProps {
  section: Section
  tab: string
  selectTab: (key: string) => void
}

const contentTools = [
  ['topics', '选题', 'bulb'],
  ['writing-style', '创作偏好', 'edit'],
  ['training', '写作训练室', 'book'],
  ['files', '成果文件', 'folder-opened']
] as const

function SectionHeader({ section, tab, selectTab }: SectionHeaderProps) {
  const config = sections[section]
  const mainTabs = config.tabs.filter(([id]) => section !== 'content' || !['training', 'trial', 'topics'].includes(id))

  const selectTool = (key: string) => {
    if (key === 'training' || key === 'topics') {
      selectTab(key)
    } else {
      host.navigate(key === 'files' ? '/artifacts' : scopedWritingLink('/operator?view=writing'))
    }
  }

  return (
    <header className="space-y-4 px-5 pt-5 pb-2">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-auto text-xl font-semibold tracking-tight">{config.title}</h1>
        {section === 'studio' && (
          <Button onClick={() => openWriter()}>
            <Codicon name="edit" />
            自己写稿
          </Button>
        )}
        {section === 'materials' && (
          <Button onClick={() => host.navigate(scopedWritingLink('/operator?view=platforms'))} variant="outline">
            <Codicon name="globe" />
            平台研究
          </Button>
        )}
        {section === 'content' && (
          <>
            <WorkTools compact current={tab} items={contentTools} select={selectTool} title="创作工具" />
            {['all', 'writing'].includes(tab) && (
              <Button onClick={() => selectTab('trial')} variant="outline">
                <Codicon name="sparkle" />
                AI 试写
              </Button>
            )}
            {tab !== 'drafts' && (
              <Button onClick={() => openWriter()}>
                <Codicon name="add" />
                新建作品
              </Button>
            )}
          </>
        )}
      </div>
      <WorkTabs current={tab} label={config.title + '分类'} select={selectTab} tabs={mainTabs} />
    </header>
  )
}

function selectedTab(section: Section, key: string | null) {
  const tabs = sections[section].tabs

  return tabs.find(([id]) => id === key)?.[0] ?? tabs[0][0]
}

function SectionContent({ ctx, section }: SectionProps) {
  const owner = useValue(host.state.requestOwner)

  const bound = useOwnerContext(ctx, owner)

  const [params, setParams] = useSearchParams()

  const tab = selectedTab(
    section,
    params.get('tab') ??
      (params.has('record')
        ? (({ content: 'drafts', analysis: 'analytics' } as Record<string, string>)[section] ?? null)
        : null)
  )

  const selectTab = (key: string) =>
    setParams(previous => {
      const next = new URLSearchParams(previous)
      next.set('tab', key)

      for (const field of [
        'record',
        'trainingPlatform',
        'materialSet',
        'selected',
        'action',
        'status',
        'before',
        'focus',
        'page',
        'source',
        'state',
        'q',
        'category',
        'import',
        'platform'
      ]) {
        next.delete(field)
      }

      return next
    })

  const selectPublicationStatus = (value: string) =>
    setParams(previous => {
      const next = new URLSearchParams(previous)

      for (const key of ['record', 'selected', 'action', 'before', 'focus', 'page', 'status']) {
        next.delete(key)
      }

      if (value !== 'all') {
        next.set('status', value)
      }

      return next
    })

  return (
    <main className="@container mx-auto flex h-full w-full min-w-0 max-w-6xl flex-col" key={JSON.stringify(owner)}>
      <SectionHeader section={section} selectTab={selectTab} tab={tab} />
      <div className="min-h-0 flex-1 overflow-auto">
        <Suspense
          fallback={
            <p className="p-4" role="status">
              正在加载…
            </p>
          }
        >
          {section === 'content' && tab === 'trial' ? (
            <ContentTrial close={() => selectTab('all')} ctx={bound} />
          ) : (
            <SectionPanel
              bound={bound}
              params={params}
              section={section}
              selectPublicationStatus={selectPublicationStatus}
              tab={tab}
            />
          )}
        </Suspense>
      </div>
    </main>
  )
}

interface PanelProps {
  section: Section
  tab: string
  bound: PluginContext
  params: URLSearchParams
  selectPublicationStatus: (value: string) => void
}

function SectionPanel({ section, tab, bound, params, selectPublicationStatus }: PanelProps) {
  if (section === 'analysis') {
    return <DataPanel bound={bound} params={params} tab={tab} />
  }

  return tab === 'direct' ? (
    <DirectMessages ctx={bound} />
  ) : tab === 'messages' ? (
    <MessagePage ctx={bound} />
  ) : tab === 'sources' ? (
    <SourceLibrary
      ctx={bound}
      initialQuery={params.get('q') || ''}
      initialSelected={params.get('record')}
      key={params.toString()}
    />
  ) : tab === 'organized' || tab === 'peer-study' ? (
    <OrganizedLibrary
      ctx={bound}
      initialCategory={params.get('category') || ''}
      initialQuery={params.get('q') || ''}
      key={params.toString()}
      peers={tab === 'peer-study'}
    />
  ) : section === 'content' || section === 'studio' ? (
    <ContentPanel bound={bound} params={params} selectPublicationStatus={selectPublicationStatus} tab={tab} />
  ) : tab === 'files' ? (
    <BusinessFiles ctx={bound} />
  ) : tab === 'business' ? (
    <BusinessPage ctx={bound} importMetrics={params.get('import') === 'metrics'} />
  ) : (
    <LibraryPage
      ctx={bound}
      filter={section === 'materials' ? '' : tab}
      key={params.toString()}
      record={params.get('record') || ''}
      section={section === 'materials' ? 'assets' : section}
    />
  )
}

function ContentPanel({ bound, params, selectPublicationStatus, tab }: Omit<PanelProps, 'section'>) {
  if (tab === 'experience') {
    return <OperatorPage ctx={bound} tab="experience" />
  }

  if (tab === 'style') {
    return <WritingPreferences ctx={bound} />
  }

  if (tab === 'trial') {
    return <ContentTrial close={() => host.navigate(scopedWritingLink('/content'))} ctx={bound} />
  }

  if (tab === 'distribution') {
    return <SiteHistory ctx={bound} key={params.toString()} />
  }

  return tab === 'topics' ? (
    <TopicsPanel ctx={bound} />
  ) : tab === 'training' ? (
    <WritingTraining
      ctx={bound}
      initialArticle={params.get('record') || ''}
      initialPlatform={params.get('trainingPlatform') || 'xiaohongshu'}
      materialSet={params.get('materialSet') || ''}
    />
  ) : tab === 'all' ? (
    <WorkGallery ctx={bound} />
  ) : tab === 'writing' ? (
    <WritingList ctx={bound} />
  ) : (
    <ContentLibrary
      ctx={bound}
      focusId={params.get('focus')}
      initialCursor={params.get('before')}
      initialStatus={params.get('status')}
      key={params.toString()}
      onStatusChange={selectPublicationStatus}
      record={params.get('record') || ''}
      tab={tab}
    />
  )
}

function ContentTrial({ ctx, close }: { ctx: PluginContext; close: () => void }) {
  const owner = useValue(host.state.requestOwner)
  const scope = useValue($workspaces)[ownerKey(owner)]?.selected

  if (!scope) {
    return (
      <p className="p-5" role="status">
        请选择要写稿的主题。
      </p>
    )
  }

  return (
    <div className="mx-auto max-w-xl p-5">
      <FirstDraft close={close} ctx={ctx} fromContent navigate={path => host.navigate(path)} scope={scope} />
    </div>
  )
}

function DataPanel({ bound, params, tab }: Pick<PanelProps, 'bound' | 'params' | 'tab'>) {
  if (tab === 'activity') {
    return <ActivityPage ctx={bound} />
  }

  if (tab === 'reports') {
    return <DailyReportPage ctx={bound} embedded initialRecord={params.get('record') || ''} key={params.toString()} />
  }

  if (tab === 'weekly') {
    return <OperatorPage ctx={bound} tab="reports" />
  }

  return (
    <AnalysisPage
      ctx={bound}
      initialReport={params.get('record') || ''}
      key={params.toString()}
      stage={tab as 'analytics' | 'industry'}
    />
  )
}
