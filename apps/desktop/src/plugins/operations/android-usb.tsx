import { Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useRef, useState } from 'react'

import { AndroidAsset } from './android-asset'
import { AndroidWifi, type PairFields } from './android-wifi'
import type { OperationScope } from './workspace-state'

type AndroidUsbApi = NonNullable<NonNullable<Window['hermesDesktop']>['androidUsb']>
type UsbAction = Parameters<AndroidUsbApi['invoke']>[0]['action']
type Asset = NonNullable<Parameters<AndroidUsbApi['invoke']>[0]['asset']>
type UsbReply = Awaited<ReturnType<AndroidUsbApi['invoke']>>
type UsbChoice = Extract<UsbReply, { kind: 'devices' }>['devices'][number]
type UsbPhone = Extract<UsbReply, { kind: 'connected' }>['phone']

interface Props {
  ctx: PluginContext
  scope?: OperationScope
  api: AndroidUsbApi
  profile: string
}

const states = { device: '可连接', unauthorized: '请在手机上允许 USB 调试', offline: '设备离线', occupied: '其他窗口正在使用' }

export function AndroidUsb(props: Props) {
  const [open, setOpen] = useState(false)
  const gateway = useValue(host.state.gateway)

  if (gateway !== 'open') { return null }

  return <>
    <Button onClick={() => setOpen(true)} size="sm" variant="outline">连接手机</Button>
    <Dialog onOpenChange={setOpen} open={open}>
      {open && <DialogContent className="max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Android · 预览与图片导出</DialogTitle>
          <DialogDescription>仅连接你授权的手机。退出此面板会结束本次连接，不会撤销手机对这台电脑的系统调试授权。</DialogDescription>
        </DialogHeader>
        <UsbPanel {...props} />
      </DialogContent>}
    </Dialog>
  </>
}

function UsbPanel({ api, profile, ctx, scope }: Props) {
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

  const perform = useCallback(async (action: UsbAction, ticket?: string, fields?: PairFields | { asset: Asset }) => {
    if (current.current.operation) { return }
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

      switch (result.kind) {
        case 'transfer':
          setPhone(result.phone)
          setMessage({
            saved: '已核对原图，保存在 ' + result.location,
            cancelled: '已取消，本次没有写入手机。',
            missing: '未找到上次导出的目录，图片可能已被移动或删除。未重新发送。'
          }[result.status])

          break

        case 'error':
          disconnect()
          setError(result.message)

          break

        case 'devices':
          setDevices(result.devices)

          if (action === 'pair') { setMessage('配对成功。请选择手机，确认只读连接。') }

          if (action === 'forget') { setMessage('已解除应用内绑定。如需撤销系统授权，请在手机的无线调试设置中忘记此电脑。') }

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

          break
      }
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
  }, [api, disconnect, profile])

  const ticket = phone?.ticket

  useEffect(() => {
    if (!ticket) { return }
    const timer = setInterval(() => void perform('check', ticket), 5000)

    return () => clearInterval(timer)
  }, [ticket, perform])

  useEffect(() => {
    if (!snapshot) { return }
    const timer = setTimeout(() => setSnapshot(undefined), 15000)

    return () => clearTimeout(timer)
  }, [snapshot])

  return <section aria-label="手机连接" className="space-y-3 text-sm">
    {!phone && <PhonePicker busy={busy} devices={devices} perform={perform} select={wireless => {
      disconnect()
      setWifi(wireless)
    }} wifi={wifi} />}
    {message && <p className="break-all" role="status">{message}</p>}
    {phone && <>
      <p role="status">{phone.name} · Android API {phone.apiLevel} · 已只读连接</p>
      <p>请先在手机上打开要查看的普通应用并隐藏敏感信息。每次确认只读取一帧，画面在本机显示最多 15 秒，不发送给模型。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={Boolean(busy)} onClick={() => void perform('frame', phone.ticket)} size="sm">
          {busy === 'frame' ? '正在核对前台应用…' : '查看一帧画面'}
        </Button>
        <Button onClick={disconnect} size="sm" variant="outline">断开手机</Button>
      </div>
      {phone.pending ? <div className="space-y-1">
        <p className="break-all">上次传输结果待核对。请检查 {phone.pending}。若文件损坏，请在手机上移除该次导出的独立目录再核对。</p>
        <Button disabled={!!busy} onClick={() => void perform('verify', phone.ticket)} size="sm">仅核对传输结果</Button>
      </div> : scope && phone.apiLevel >= 30 && !snapshot && <AndroidAsset busy={!!busy} ctx={ctx}
        send={(digest, covers) => void perform('export', phone.ticket, { asset: {
          business: scope.business_id, topic: scope.topic_id, digest, covers
        } })} />}
      {busy === 'export' && <p role="status">正在核对素材与手机，请保持手机解锁…</p>}
    </>}
    {snapshot && <div className="space-y-1">
      <p className="break-all text-xs text-muted-foreground">{snapshot.packageName} · 静态画面</p>
      <img alt="手机当前画面" className="mx-auto max-h-[45vh] max-w-full object-contain" draggable={false} src={snapshot.image} />
      <Button onClick={() => setSnapshot(undefined)} size="sm" variant="ghost">隐藏画面</Button>
    </div>}
    {error && <p role="alert">{error}</p>}
  </section>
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
