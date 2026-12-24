import { Button, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react'

import { browserDockStyle } from './browser-dock'
import { BrowserToolbar } from './browser-toolbar'
import { loginPlatform } from './login-page'
import { $loginNavigation, $loginRequest, type LoginOwner, type LoginRequest } from './login-state'
import { platformAddress, weiboOrigin } from './manual-platforms'
import { PlatformAppIcon } from './platform-app-icon'
import { LOGIN_PAGES } from './platform-directory'
import { SearchLesson } from './search-lesson'
import { $showOperationsBrowser } from './state'
import type { Api, Guest } from './types'
import { requestLoginCheck, useLoginObservation } from './use-login-observation'
import { useOperationsGuest } from './use-operations-guest'
import { useWorkerDiagnostics } from './use-worker-diagnostics'
import { WebAssistant, type WebTools } from './web-automation/panel'
import { $workspaces, type ManualPlatform, ownerKey } from './workspace-state'

export function usePlatformPages(primary: Guest, owner: LoginOwner) {
  const [opened, setOpened] = useState(['xiaohongshu'])
  const [active, setActive] = useState('xiaohongshu')
  const guests = useRef(new Map<string, Guest>())
  const pendingChecks = useRef(new Map<string, number>())
  const catalog = useValue($workspaces)[ownerKey(owner)]?.catalog

  const savedPages = (catalog?.accounts.find(a => a.id === owner.account_id)?.manual_platforms ?? [])
    .filter(page => !page.needs_home_confirmation && page.id.startsWith('manual-') && platformAddress(page.url)?.href === page.url)

  const manualPages = savedPages.filter(page => !weiboOrigin(page))
  const weiboSite = savedPages.map(weiboOrigin).find(Boolean) ?? 'https://weibo.com'
  const [generations, setGenerations] = useState<Record<string, number>>({})

  const replacePlatform = useCallback((platform: string) => {
    setGenerations(previous => ({ ...previous, [platform]: (previous[platform] ?? 0) + 1 }))
  }, [])

  const forNotifications = useCallback(async (platform: string) => {
    if(!platform.startsWith('manual-')&&!LOGIN_PAGES.some(page=>page.id===platform)){throw Error('平台未登记')}
    setOpened(previous => previous.includes(platform) ? previous : [...previous, platform])

    for (let attempt = 0; attempt < 200; attempt++) {
      const guest = guests.current.get(platform)

      if (guest?.isConnected) { return guest }
      await new Promise(resolve => setTimeout(resolve, 100))
    }

    throw new Error(`${LOGIN_PAGES.find(page=>page.id===platform)?.name || '当前平台'}网页尚未就绪，请到「运营平台」检查登录后重试`)
  }, [])

  const register = useCallback((platform: string, guest: Guest) => {
    guests.current.set(platform, guest)
    const pending = pendingChecks.current.get(platform) ?? 0
    pendingChecks.current.delete(platform)

    for (let index = 0; index < pending; index++) { requestLoginCheck(guest) }

    return () => { guests.current.delete(platform) }
  }, [])

  const openManual = useCallback((id: string,openOnly?:boolean) => {
    if(!openOnly){
      const guest=guests.current.get(id)

      if(guest){requestLoginCheck(guest)}else{pendingChecks.current.set(id,1)}
    }

    setOpened(previous => previous.includes(id) ? previous : [...previous, id])
    setActive(id)
  }, [])

  const openPage = useCallback(async (request: LoginRequest) => {
    const page = LOGIN_PAGES.find(p => p.id === request.platform)

    if (!page || loginPlatform(request.url) !== page.id) { throw new Error('平台登录地址不匹配') }
    setOpened(previous => previous.includes(page.id) ? previous : [...previous, page.id])
    setActive(page.id)
    const guest = page.id === 'xiaohongshu' ? primary : guests.current.get(page.id)

    if (!request.openOnly) {
      if (guest) { requestLoginCheck(guest) }
      else { pendingChecks.current.set(page.id, (pendingChecks.current.get(page.id) ?? 0) + 1) }
    }

    // Reopening a platform must not reload an in-progress QR code or another logged-in page.
    if (guest?.isConnected && loginPlatform(guest.getURL()) !== page.id) {
      await guest.loadURL(page.url)
    }
  }, [primary])

  const selected = active.startsWith('manual-') && !manualPages.some(page => page.id === active) ? 'xiaohongshu' : active

  return { opened, active: selected, select: setActive, manualPages, openManual, openPage, register, forNotifications, generations, replacePlatform, weiboSite }
}

interface PlatformPageTabsProps {
  manualPages: ManualPlatform[]
  owner: LoginOwner
  active: string
  opened: string[]
  select: (platform: string) => void
}

export function PlatformPageTabs({ owner, active, opened, select, manualPages }: PlatformPageTabsProps) {
  const navigating = useValue($loginNavigation)

  return <nav aria-label="平台页面" className="flex max-h-32 shrink-0 flex-wrap gap-1 overflow-y-auto border-b p-2">
    {[...LOGIN_PAGES, ...manualPages].map(page => <Button
      aria-pressed={active === page.id}
      disabled={Boolean(navigating)}
      key={page.id}
      onClick={() => {
        if ($loginNavigation.get()) { return }

        if (opened.includes(page.id)) { select(page.id) } else {
          $loginRequest.set({ owner, platform: page.id, url: page.url, id: crypto.randomUUID(), openOnly: true })
        }
      }}
      size="sm"
      variant={active === page.id ? 'secondary' : 'ghost'}
    >
      <PlatformAppIcon compact platform={page.id} url={page.url} />
      <span className="max-w-48 truncate">{page.name}</span>
    </Button>)}
  </nav>
}

interface ManualPageProps {
  tools?: WebTools
  monitor?: { api: Api; connection:()=>symbol|null; register:(id:string, guest:Guest)=>()=>void }
  lessonKey?: string
  owner: LoginOwner
  page: ManualPlatform
  visible: boolean
  ctx: PluginContext
  worker: string
}

function MonitorManualPage({monitor,guest,worker,page,ready,onStatus}:{
 monitor:NonNullable<ManualPageProps['monitor']>;guest:Guest;worker:string;page:ManualPlatform;ready:boolean;onStatus:(status:string)=>void
}){
 const {api,connection,register}=monitor
 useLoginObservation({api,connection,guest,worker,platform:page.id,origin:new URL(page.url).origin,onStatus})
 useEffect(()=>{if(ready){return register(page.id,guest)}},[register,page.id,guest,ready])

 return null
}

export function ManualPlatformPage({ monitor, tools, owner, page, visible, ctx, worker, lessonKey }: ManualPageProps) {
  const container = useRef<HTMLDivElement>(null)
  const { guest, loading, error, reopen, back } = useOperationsGuest(owner, container, page.url, new URL(page.url).origin)

  const [status,setStatus]=useState('')

  return <PlatformPageFrame name={page.name} visible={visible}>
    {monitor && page.url.startsWith('https://') && <MonitorManualPage guest={guest} monitor={monitor} onStatus={setStatus} page={page} ready={!loading} worker={worker}/>}
    <BrowserToolbar back={back} error={error} hide={() => $showOperationsBrowser.set(false)}
      loading={loading} login={page.url.startsWith('https://')?()=>requestLoginCheck(guest):undefined} platformName={page.name}
      reopen={reopen} status={status || page.name + ' · 手动浏览'} />
    {tools && <WebAssistant {...tools} guest={guest} home={page.url} site={page.id} visible={visible} />}
    {visible && page.url.startsWith('https://') && (lessonKey
      ? <SearchLesson ctx={ctx} guest={guest} key={lessonKey} owner={owner} page={page} worker={worker} />
      : <p className="px-3 py-2 text-xs text-muted-foreground" role="status">等待运营窗口就绪，仍可手动浏览。若已接管，请结束接管后再学习搜索。</p>)}
    <div className="min-h-0 flex-1" ref={container} />
  </PlatformPageFrame>
}

interface PlatformPageFrameProps {
  name: string
  visible: boolean
  children: ReactNode
}

export function PlatformPageFrame({ name, visible, children }: PlatformPageFrameProps) {
  const surface = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const focused = document.activeElement

    if (!visible && focused instanceof HTMLElement && surface.current?.contains(focused)) { focused.blur() }
  }, [visible])

  return <div
    aria-hidden={!visible || undefined}
    aria-label={`${name}页面`}
    className="flex min-h-0 flex-1 flex-col"
    inert={!visible || undefined}
    ref={surface}
    role="region"
    style={visible ? undefined : browserDockStyle(false)}
  >{children}</div>
}

interface PlatformLoginPageProps {
  tools?: WebTools
  connection: () => symbol | null
  partitionOrigin?: string
  owner: LoginOwner
  platform: string
  visible: boolean
  worker: string
  api: Api
  takeOver: () => Promise<void>
  release: () => Promise<void>
  register: (platform: string, guest: Guest) => () => void
}

export function PlatformLoginPage({ tools, connection, owner, platform, partitionOrigin, visible, worker, api, takeOver, release, register }: PlatformLoginPageProps) {
  const page = LOGIN_PAGES.find(p => p.id === platform)!
  const container = useRef<HTMLDivElement>(null)
  const { guest, loading, error, reopen, back } = useOperationsGuest(owner, container, page.url, partitionOrigin)
  const [status, setStatus] = useState('登录状态会自动检查；切换平台后仍保留此页面')
  useEffect(() => {
    if (!loading) { return register(platform, guest) }
  }, [register, platform, guest, loading])
  useWorkerDiagnostics(guest, worker, owner, false)
  useLoginObservation({ api, connection, guest, worker, platform, onStatus: setStatus })

  const run = (action: () => Promise<void>) => { void action().catch(reason => setStatus(String(reason))) }

  return <PlatformPageFrame name={page.name} visible={visible}>
    <BrowserToolbar
      back={() => run(async () => { await takeOver(); await back() })}
      error={error}
      hide={() => $showOperationsBrowser.set(false)}
      loading={loading}
      login={() => run(async () => {
        await takeOver()

        if (loading && !error) { return }

        if (error || loginPlatform(guest.getURL()) !== platform) {
          await reopen()

          return
        }

        guest.focus()
        setStatus(`已接管${page.name}页面，请在网页内完成登录`)
      })}
      platformName={page.name}
      release={() => run(async () => { await release(); setStatus('已结束接管，网页动作按后续排期执行') })}
      reopen={() => run(async () => { await takeOver(); await reopen() })}
      status={status}
      takeOver={() => run(async () => { await takeOver(); setStatus('网页已接管，开始网页任务时会自动结束接管') })}
    />
    {tools && <WebAssistant {...tools} guest={guest} home={page.url} site={page.id} visible={visible}/>}
    <div className="min-h-0 flex-1" ref={container} />
  </PlatformPageFrame>
}
