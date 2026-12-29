import { Button, Codicon, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { lazy, Suspense } from 'react'
import { Navigate, useLocation, useSearchParams } from 'react-router'

import { useOwnerContext } from './use-owner-context'
import { openWriter } from './writing/navigation'

const DirectMessages = lazy(() => import('./direct-messages').then(m => ({ default: m.DirectMessages })))
const MessagePage = lazy(() => import('./message-page').then(m => ({ default: m.MessagePage })))
const WritingTraining = lazy(() => import('./training/room').then(m => ({ default: m.WritingTraining })))
const WorkGallery = lazy(() => import('./work-gallery').then(m => ({ default: m.WorkGallery })))
const WritingList = lazy(() => import('./writing/list').then(m => ({ default: m.WritingList })))
const SourceLibrary = lazy(() => import('./source-library').then(m => ({ default: m.SourceLibrary })))
const OrganizedLibrary = lazy(() => import('./organized-library').then(m => ({ default: m.OrganizedLibrary })))
const TopicsPanel = lazy(() => import('./topics-panel').then(m => ({ default: m.TopicsPanel })))
const AnalysisPage = lazy(() => import('./analysis-page').then(m => ({ default: m.AnalysisPage })))
const LibraryPage = lazy(() => import('./library-page').then(m => ({ default: m.LibraryPage })))
const ContentLibrary = lazy(() => import('./content-library').then(m => ({ default: m.ContentLibrary })))
const BusinessFiles = lazy(() => import('./business-files').then(m => ({ default: m.BusinessFiles })))
const BusinessPage = lazy(() => import('./business-page').then(m => ({ default: m.BusinessPage })))
export const sections = {
  materials: {
    title: '运营资料',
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
    title: '运营报告',
    icon: 'graph',
    tabs: [
      ['analytics', '数据分析'],
      ['industry', '行业分析']
    ]
  },
  content: {
    title: '内容作品',
    icon: 'file-media',
    tabs: [
      ['all', '全部'],
      ['training', '写作训练室'],
      ['writing', '草稿'],
      ['drafts', '待审核'],
      ['needs_work', '待完善'],
      ['pending', '发布排期'],
      ['published', '发布记录'],
      ['topics', '选题']
    ]
  },
  interactions: {
    title: '用户互动',
    icon: 'comment-discussion',
    tabs: [
      ['messages', '消息处理'],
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

    if (record) {next.set('record', record)}
    next.set(old === 'inbox' ? 'state' : 'source', old === 'inbox' ? 'attention' : old)

    return <Navigate replace to={location.pathname + '?' + next} />
  }

  if (props.section === 'interactions' && old === 'unverified') {
    const next = new URLSearchParams(params)
    next.set('tab', 'history')
    next.set('historyView', 'operations.unverified')

    if (!next.has('record') && next.has('action')) {next.set('record', next.get('action')!)}

    return <Navigate replace to={'/cron?' + next} />
  }

  return <SectionContent {...props} />
}

interface SectionHeaderProps {
  section: Section
  tab: string
  selectTab: (key: string) => void
}

function SectionHeader({ section, tab, selectTab }: SectionHeaderProps) {
  const config = sections[section]

  return (
    <header className="flex flex-wrap items-center gap-2 p-4">
      <Codicon name={config.icon} />
      <h1 className="mr-auto text-xl font-semibold">{config.title}</h1>
      {section === 'analysis' && (
        <Button onClick={() => host.navigate('/overview?tab=reports')} variant="outline">
          查看运营日报
        </Button>
      )}
      {section === 'interactions' && (
        <Button onClick={() => selectTab(tab === 'direct' ? 'messages' : 'direct')} size="sm" variant="ghost">
          {tab === 'direct' ? '返回消息列表' : '私信'}
        </Button>
      )}
      {section === 'interactions' && (
        <Button onClick={() => selectTab(tab === 'comment' ? 'messages' : 'comment')} size="sm" variant="ghost">
          {tab === 'comment' ? '返回消息列表' : '主动评论'}
        </Button>
      )}
      {section === 'content' && (
        <>
          <Button onClick={() => host.navigate('/artifacts')} variant="ghost">
            成果文件
          </Button>
          <Button onClick={() => openWriter()}>新建作品</Button>
        </>
      )}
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
  const config = sections[section]

  const tab = selectedTab(
    section,
    params.get('tab') ?? (section === 'content' && params.has('record') ? 'drafts' : null)
  )

  const selectTab = (key: string) =>
    setParams(previous => {
      const next = new URLSearchParams(previous)
      next.set('tab', key)

      for (const field of ['record', 'trainingPlatform', 'materialSet', 'selected', 'action', 'status', 'before', 'focus', 'page', 'source', 'state']) {
        next.delete(field)
      }

      return next
    })

  const selectPublicationStatus = (value: string) =>
    setParams(previous => {
      const next = new URLSearchParams(previous)

      for (const key of ['record', 'selected', 'action', 'before', 'focus', 'page', 'status']) {next.delete(key)}

      if (value !== 'all') {next.set('status', value)}

      return next
    })

  return (
    <main className="flex h-full min-w-0 flex-col" key={JSON.stringify(owner)}>
      <SectionHeader section={section} selectTab={selectTab} tab={tab} />
      {section !== 'interactions' && (
        <nav aria-label={`${config.title}分类`} className="flex flex-wrap gap-2 px-4 pb-3">
          {config.tabs.map(([key, label]) => (
            <Button
              aria-pressed={tab === key}
              key={key}
              onClick={() => selectTab(key)}
              size="sm"
              variant={tab === key ? 'secondary' : 'ghost'}
            >
              {label}
            </Button>
          ))}
        </nav>
      )}
      <div className="min-h-0 flex-1 overflow-auto">
        <Suspense
          fallback={
            <p className="p-4" role="status">
              正在加载…
            </p>
          }
        >
          <SectionPanel
            bound={bound}
            params={params}
            section={section}
            selectPublicationStatus={selectPublicationStatus}
            tab={tab}
          />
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
  return section === 'analysis' ? (
    <AnalysisPage
      ctx={bound}
      initialReport={params.get('record') || ''}
      key={params.toString()}
      stage={tab as 'analytics' | 'industry'}
    />
  ) : tab === 'direct' ? (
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
  ) : section === 'content' ? (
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

function ContentPanel({bound,params,selectPublicationStatus,tab}:Omit<PanelProps,'section'>) {
  return tab === 'topics' ? (
    <TopicsPanel ctx={bound} />
  ) : tab === 'training' ? (
    <WritingTraining ctx={bound} initialArticle={params.get('record') || ''} initialPlatform={params.get('trainingPlatform') || 'xiaohongshu'}
      materialSet={params.get('materialSet') || ''} />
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
