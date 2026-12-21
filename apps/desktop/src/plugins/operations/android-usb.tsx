import { Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { AndroidAsset, type CopyHistory } from './android-asset'
import { AndroidDraft, AndroidReplyDraft, type DraftChoice, ReceiveMark } from './android-draft'
import { AndroidLesson, type Lesson, type LessonResult } from './android-lesson'
import { AndroidTrial } from './android-trial'
import { AndroidWifi, cleanupMessage, type PairFields } from './android-wifi'
import { ArticlePicker } from './phone-article-links'
import type { ManualPlatform, OperationScope } from './workspace-state'

type AndroidUsbApi = NonNullable<NonNullable<Window['hermesDesktop']>['androidUsb']>
type UsbAction = Parameters<AndroidUsbApi['invoke']>[0]['action']
type Asset = NonNullable<Parameters<AndroidUsbApi['invoke']>[0]['asset']>
type ControlScope = NonNullable<Parameters<AndroidUsbApi['invoke']>[0]['scope']>
type PhoneFields = PairFields | { asset: Asset } | { scope: ControlScope; lesson?: Lesson; sites?: string[]; site?: string; draft?: DraftChoice }
type UsbReply = Awaited<ReturnType<AndroidUsbApi['invoke']>>
type Recoveries = Extract<UsbReply, { kind: 'recoveries' }>['pending']
type UsbChoice = Extract<UsbReply, { kind: 'devices' }>['devices'][number]
type UsbPhone = Extract<UsbReply, { kind: 'connected' }>['phone']

interface Props {
  pages: ManualPlatform[]
  account: string
  epoch?: number
  ctx: PluginContext
  scope?: OperationScope
  api: AndroidUsbApi
  profile: string
}

const states = { device: '可连接', unauthorized: '请在手机上允许 USB 调试', offline: '设备离线', occupied: '已连接或被占用' }

const controls = {
  held: '已接管。当前手机停止采样和传图，同账号的自动操作已暂停。请直接在手机上操作。',
  waiting: '已暂停新任务，正在等待原操作结束。请先核对已提交的内容，避免重复操作。',
  occupied: '手机已停止采样。账号由其他窗口或设备接管，请先核对原接管状态。',
  unconfirmed: '手机已停止采样，但账号暂停状态尚未确认。请先检查网页任务，暂勿重复操作。'
}

export function AndroidUsb(props: Props) {
  const [open, setOpen] = useState(false)
  const gateway = useValue(host.state.gateway)

  if (gateway !== 'open') { return null }

  return <>
    <Button onClick={() => setOpen(true)} size="sm" variant="outline">连接手机</Button>
    <Dialog onOpenChange={setOpen} open={open}>
      {open && <DialogContent className="max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Android · 画面与稿件预览、接管和图片导出</DialogTitle>
          <DialogDescription>每部手机单独确认。关闭面板将断开本窗口的全部手机，已接管的账号仍保持暂停。系统调试授权需在手机上撤销。</DialogDescription>
        </DialogHeader>
        <PhoneConnections {...props} />
      </DialogContent>}
    </Dialog>
  </>
}

interface Panel {
  id: number
  name?: string
}

interface PanelProps extends Props {
  panel: Panel
  changed: (id: number, name?: string, notice?: string) => void
}

function PhoneConnections(props: Props) {
  const next = useRef(1)
  const [group, setGroup] = useState<{ panels: Panel[]; notice?: string }>({ panels: [{ id: 0 }] })
  const picking = group.panels.find(panel => !panel.name)

  const changed = useCallback((id: number, name?: string, notice?: string) => {
    setGroup(current => {
      const panel = current.panels.find(item => item.id === id)

      if (!panel || panel.name === name) { return current }

      if (name || current.panels.length === 1) {
        return { panels: current.panels.map(item => item.id === id ? { id, name } : item) }
      }

      return { panels: current.panels.filter(item => item.id !== id),
        notice: notice ? panel.name + ' · ' + notice : current.notice }
    })
  }, [])

  const add = () => {
    const id = next.current++

    setGroup(current => current.panels.some(item => !item.name) ? current : { panels: [...current.panels, { id }] })
  }

  return (
    <div className="space-y-4">
      {group.notice && <p role="status">{group.notice}</p>}
      {group.panels.map(panel => <UsbPanel {...props} changed={changed} key={panel.id} panel={panel} />)}
      {!picking && <Button onClick={add} size="sm" variant="outline">再连接一部手机</Button>}
      {picking && group.panels.length > 1 && (
        <Button onClick={() => setGroup(current => current.panels.length === 1 ? current : {
          panels: current.panels.filter(item => item.id !== picking.id || item.name)
        })}
          size="sm" variant="ghost">取消添加</Button>
      )}
    </div>
  )
}

function displayedDraft(fields?: PhoneFields) {
  if (fields && 'draft' in fields && fields.draft) {return { version: fields.draft.revision.slice(0, 8) }}
}

function UsbPanel({ api, profile, ctx, scope, account, epoch, pages, panel, changed }: PanelProps) {
  const [lesson, setLesson] = useState<LessonResult>()
  const [pending, setPending] = useState<Recoveries>()
  const [history, setHistory] = useState<CopyHistory>()
  const [displayed, setDisplayed] = useState<{ version: string }>()
  useEffect(() => {
    if (!displayed) {return}
    const timer = setTimeout(() => setDisplayed(undefined), 90000)

    return () => clearTimeout(timer)
  }, [displayed])
  const [wifi, setWifi] = useState(false)
  const [message, setMessage] = useState('')
  const [devices, setDevices] = useState<UsbChoice[]>()
  const [phone, setPhone] = useState<UsbPhone>()
  const [snapshot, setSnapshot] = useState<Extract<UsbReply, { kind: 'frame' }>>()
  const [busy, setBusy] = useState<UsbAction>()
  const [error, setError] = useState('')
  const current = useRef<{ ticket?: string; operation?: symbol }>({})

  const release = useCallback(() => {
    const { ticket } = current.current
    current.current = {}

    if (ticket) {
      void api.invoke({ action: 'close', connectionId: 'local', profile, ticket }).catch(() => {
        // Window teardown can close IPC first. The host independently expires the lease.
      })
    }
  }, [api, profile])

  const disconnect = useCallback(() => {
    release()
    setMessage('')
    setSnapshot(undefined)
    setPhone(undefined)
    setLesson(undefined)
    setDisplayed(undefined)
    setPending(undefined)
    setHistory(undefined)
    setDevices(undefined)
    setBusy(undefined)
    setError('')
  }, [release])

  useEffect(() => {
    const hide = () => {
      if (document.hidden) {
        disconnect()
        setWifi(false)
      }
    }

    const blur = () => setSnapshot(undefined)
    document.addEventListener('visibilitychange', hide)
    window.addEventListener('blur', blur)

    return () => {
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('blur', blur)
      release()
    }
  }, [disconnect, release])

  useEffect(() => api.onRevoked?.(ticket => {
    if (current.current.ticket !== ticket) { return }
    disconnect()
    setError('连接已过期或授权已撤销，请重新选择手机。')
  }), [api, disconnect])

  const accept = useCallback((action: UsbAction, result: UsbReply, fields?: PhoneFields) => {
    switch (result.kind) {
      case 'copies':
        if (fields && 'asset' in fields) { setHistory({ ...result, digest: fields.asset.digest }) }

        break

      case 'reference':
        setMessage(result.message)

        if (result.feedback === 'ready') { setDisplayed(displayedDraft(fields)) }

        else if (result.feedback === 'saved' || action === 'draft') {setDisplayed(undefined)}

        break

      case 'lesson':
        setLesson(result)
        setPending(undefined)
        setMessage(result.message)

        break

      case 'recoveries':
        setLesson(undefined)
        setPending(result.pending)

        break

      case 'transfer':
        setPhone(result.phone)
        setHistory(undefined)
        setMessage({
          saved: '已核对原图，保存在 ' + result.location,
          reused: '原副本核对一致，未再次传输。位置为 ' + result.location,
          changed: '原副本内容与素材不符，未覆盖或重发。请在手机上检查 ' + result.location,
          writing: '上次写入结果还不能确认。请稍后仅核对传输结果，不要重新发送。',
          partial: '导出目录中只有临时文件，未找到完整图片。请在手机上检查 ' + result.location,
          incomplete: '导出目录仍在，但未找到目标图片。请检查文件是否已移动。原位置为 ' + result.location,
          cancelled: '已取消，本次没有写入手机。',
          missing: '未找到上次导出的目录，图片可能已被移动或删除。未重新发送。'
        }[result.status])

        break

      case 'error':
        if (!result.retryAfterMs) { disconnect() }
        setError(result.message)

        break

      case 'devices':
        setDevices(result.devices)

        if (action === 'pair') { setMessage('配对成功。请选择手机，确认只读连接。') }

        if (action !== 'pair') { setMessage(cleanupMessage(action === 'forget', result.cleanup)) }

        break

      case 'connected':
        setPhone(result.phone)
        setDevices(undefined)

        break

      case 'frame':
        setSnapshot(result)

        break

      case 'closed':
        disconnect()

        if (action === 'resume') { setMessage('已结束本次手机接管并断开。请在运营平台重新检查登录账号，再安排发布或互动。') }

        break
    }
  }, [disconnect])

  const perform = useCallback(async (action: UsbAction, ticket?: string, fields?: PhoneFields) => {
    if (current.current.operation && action !== 'pause') { return }
    const operation = Symbol()
    current.current = { ticket, operation }
    setBusy(action)
    setError('')

    if (action !== 'check') {
      setSnapshot(undefined)
      setMessage('')
    }

    try {
      const result = await api.invoke({ action, connectionId: 'local', profile, ...(ticket ? { ticket } : {}), ...fields })

      if (current.current.operation !== operation) { return }

      accept(action, result, fields)
    } catch {
      if (current.current.operation === operation) {
        disconnect()
        setError('本机设备服务不可用，请重新打开运营平台。')
      }
    } finally {
      if (current.current.operation === operation) {
        current.current.operation = undefined
        setBusy(undefined)
      }
    }
  }, [accept, api, disconnect, profile])

  const ticket = phone?.ticket

  useEffect(() => {
    if (phone?.name !== panel.name) { changed(panel.id, phone?.name, error || message) }
  }, [changed, panel.id, panel.name, phone?.name, error, message])

  useEffect(() => {
    if (!ticket) { return }

    const timer = setInterval(() => {
      // A native confirmation for another phone can temporarily take window focus.
      if (document.hasFocus()) { void perform('check', ticket) }
    }, 5000)

    return () => clearInterval(timer)
  }, [ticket, perform])

  useEffect(() => {
    if (!snapshot) { return }
    const timer = setTimeout(() => setSnapshot(undefined), 15000)

    return () => clearTimeout(timer)
  }, [snapshot])

  return <section aria-label={phone ? '手机连接 · ' + phone.name : '手机连接'} className="space-y-3 text-sm [&:not(:first-child)]:border-t [&:not(:first-child)]:pt-3">
    {!phone && <PhonePicker busy={busy} devices={devices} perform={perform} select={wireless => {
      disconnect()
      setWifi(wireless)
    }} wifi={wifi} />}
    {message && <p className="break-all" role="status">{message}</p>}
    {phone?.control && <>
      <p role="status">{phone.name} · {controls[phone.control]}</p>
      <p>断开后仍保留接管。结束前请先核对人工操作结果，解锁手机并回到普通应用。验证时不截屏。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={!!busy || phone.control === 'waiting'} onClick={() => void perform('resume', phone.ticket)} size="sm">
          {busy === 'resume' ? '正在核验手机…' : '核验并结束接管'}
        </Button>
        <Button onClick={() => {
          disconnect()
          setMessage('已断开手机，未解除接管。请使用同一配置重新连接原手机后核验。')
        }} size="sm" variant="outline">断开手机</Button>
      </div>
    </>}
    {phone && !phone.control && <>
      <p role="status">{phone.name}{phone.label && ' · 本机编号 ' + phone.label} · Android API {phone.apiLevel} · 已只读连接</p>
      <p>请先在手机上打开要查看的普通应用并隐藏敏感信息。每次确认只读取一帧，画面在本机显示最多 15 秒，不发送给模型。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={Boolean(busy)} onClick={() => void perform('frame', phone.ticket)} size="sm">
          {busy === 'frame' ? '正在核对前台应用…' : '查看一帧画面'}
        </Button>
        {scope && epoch !== undefined && <Button disabled={busy === 'pause'} onClick={() => void perform('pause', phone.ticket, {
          scope: { business: scope.business_id, topic: scope.topic_id, account, epoch }
        })} size="sm" variant="secondary">{busy === 'pause' ? '正在停止操作…' : '接管手机并暂停账号'}</Button>}
        <Button onClick={disconnect} size="sm" variant="outline">断开手机</Button>
      </div>
      <PhoneActions account={account} busy={busy} ctx={ctx} displayed={displayed?.version} epoch={epoch} history={history} lesson={lesson} pages={pages}
        pending={pending} perform={perform} phone={phone} preview={!!snapshot} scope={scope} />
    </>}
    {snapshot && <div className="space-y-1">
      <p className="break-all text-xs text-muted-foreground">{snapshot.packageName} · 静态画面</p>
      <img alt="手机当前画面" className="mx-auto max-h-[45vh] max-w-full object-contain" draggable={false} src={snapshot.image} />
      <Button onClick={() => setSnapshot(undefined)} size="sm" variant="ghost">隐藏画面</Button>
    </div>}
    {error && <p role="alert">{error}</p>}
  </section>
}

interface ActionProps extends Omit<Props, 'api' | 'profile'> {
  displayed?: string
  history?: CopyHistory
  busy?: UsbAction
  phone: UsbPhone
  preview: boolean
  lesson?: LessonResult
  pending?: Recoveries
  perform: (action: UsbAction, ticket?: string, fields?: PhoneFields) => Promise<void>
}

function PhoneActions({ account, busy, ctx, displayed, epoch, history, lesson, pages, pending, perform, phone, preview, scope }: ActionProps) {
  const owner = scope && epoch !== undefined && phone.apiLevel >= 30 && !preview && !phone.pending
    ? { business: scope.business_id, topic: scope.topic_id, account, epoch } : undefined

  return <>
    {phone.pending ? <div className="space-y-1">
      <p className="break-all">上次传输结果待核对。请检查 {phone.pending}。核对只检查原位置，不会覆盖、删除或重发图片。</p>
      <Button disabled={!!busy} onClick={() => void perform('verify', phone.ticket)} size="sm">仅核对传输结果</Button>
    </div> : scope && phone.apiLevel >= 30 && !preview && <AndroidAsset busy={!!busy} ctx={ctx} history={history}
      send={(action, digest, covers) => void perform(action, phone.ticket, { asset: {
        business: scope.business_id, topic: scope.topic_id, digest, covers
      } })} />}
    {busy === 'export' && <p role="status">正在核对素材与手机，请保持手机解锁…</p>}
    {busy === 'recheckCopy' && <p role="status">正在检查原副本，不会发送图片…</p>}
    {busy === 'lesson' && <p role="status">正在核对应用和教学进度…</p>}
    {owner && <>
      {displayed && <ReceiveMark busy={!!busy} receive={() => void perform('draftFeedback', phone.ticket, { scope: owner })}
        version={displayed} />}
      <AndroidDraft busy={!!busy} ctx={ctx} key={owner.topic + ':' + owner.epoch}
        send={draft => void perform('draft', phone.ticket, { scope: owner, draft })} />
      <AndroidReplyDraft account={account} busy={!!busy} ctx={ctx} epoch={owner.epoch}
        key={'reply:' + [phone.ticket, owner.business, owner.topic, owner.epoch, account].join(':')}
        send={draft => perform('draft', phone.ticket, { scope: owner, draft })} />
      <AndroidTrial account={account} busy={!!busy} ctx={ctx} epoch={owner.epoch}
        key={[phone.ticket, owner.business, owner.topic, owner.epoch, account].join(':')}
        send={draft => perform('draft', phone.ticket, { scope: owner, draft })} topic={owner.topic} />
      <ArticlePicker busy={!!busy} pages={pages} receive={site => void perform('article', phone.ticket, { scope: owner, site })} />
      <details className="space-y-2">
        <summary className="cursor-pointer font-medium">接收手机作品计数</summary>
        <p>把含小红书原帖长链接和精确计数的纯文本分享给第 3 至 10 版「营运收件」。链接单独一行，计数另起一行，例如「点赞 0 收藏 12 评论 9」。</p>
        <p>在手机上点「允许电脑核对作品计数」。仅关联当前主题已核对的原帖，分享值单独展示，不计入网页统计。</p>
        <Button disabled={!!busy} onClick={() => void perform('metrics', phone.ticket, { scope: owner })} size="sm">
          {busy === 'metrics' ? '正在核对作品计数…' : '核对本条计数'}
        </Button>
      </details>
      <details className="space-y-2">
        <summary className="cursor-pointer font-medium">接收手机评论线索</summary>
        <p>在手机上把小红书公开笔记长链接分享给「营运收件」，核对收件账号、笔记及评论编号，点「允许电脑读取本条线索」。首次使用需选择本地收件 APK 核验。</p>
        <p>没有评论编号的线索只供人工核对。请在「消息处理」接收网页原通知，手机线索不会自动触发回复。</p>
        <p>在接手手机上使用第 9 或 10 版「营运收件」的「核对我已发出的回复」时，只会读取编号及实际回复摘要。在电脑确认后才打开网页核对。</p>
        <Button disabled={!!busy} onClick={() => void perform('reference', phone.ticket, { scope: owner })} size="sm">
          {busy === 'reference' ? '正在核对收件线索…' : '读取本条线索'}
        </Button>
      </details>
      <AndroidLesson busy={!!busy} findPending={sites => void perform('recoveries', phone.ticket, { scope: owner, sites })}
        pages={pages} pending={pending} result={lesson}
        send={input => void perform('lesson', phone.ticket, { scope: owner, lesson: input })} />
    </>}
  </>
}

interface PickerProps {
  busy?: UsbAction
  devices?: UsbChoice[]
  wifi: boolean
  select: (value: boolean) => void
  perform: (action: UsbAction, ticket?: string, fields?: PairFields) => Promise<void>
}

function PhonePicker({ busy, devices, wifi, select, perform }: PickerProps) {
  return <>
    <div aria-label="手机连接方式" className="flex gap-2" role="group">
      <Button aria-pressed={!wifi} disabled={!!busy} onClick={() => select(false)} size="sm" variant={wifi ? 'ghost' : 'secondary'}>USB</Button>
      <Button aria-pressed={wifi} disabled={!!busy} onClick={() => select(true)} size="sm" variant={wifi ? 'secondary' : 'ghost'}>Wi-Fi</Button>
    </div>
    {wifi
      ? <AndroidWifi busy={!!busy} list={() => void perform('wifi')} pair={fields => void perform('pair', crypto.randomUUID(), fields)} />
      : <>
        <p>用数据线连接手机并开启 USB 调试。检查时会调用本机 Android SDK 的 ADB 服务。只在可信电脑上确认调试授权。</p>
        <Button disabled={!!busy} onClick={() => void perform('list')}>{busy === 'list' ? '正在检查…' : '检查 USB 设备'}</Button>
      </>}
    {devices?.length === 0 && <p role="status">{wifi ? '此配置暂无已配对手机。' : '未识别到 USB 手机。请检查数据线和调试授权，或仅保留一台 USB 设备后重试。'}</p>}
    {devices?.map(item => <div className="flex flex-wrap items-center justify-between gap-2" key={item.ticket}>
      <span>{item.name} · {item.wireless && item.state === 'device' ? '待核验' : states[item.state]}</span>
      {item.state === 'device' && <Button disabled={!!busy} onClick={() => void perform('open', item.ticket)} size="sm">
        只读连接
      </Button>}
      {item.wireless && <Button disabled={!!busy} onClick={() => void perform('forget', item.ticket)} size="sm" variant="ghost">解除绑定</Button>}
    </div>)}
  </>
}
