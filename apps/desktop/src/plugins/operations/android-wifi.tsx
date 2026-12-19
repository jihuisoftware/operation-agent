import { Button, Input } from '@hermes/plugin-sdk'
import { useRef } from 'react'

type AndroidUsbApi = NonNullable<NonNullable<Window['hermesDesktop']>['androidUsb']>
type PhoneCleanup = Extract<Awaited<ReturnType<AndroidUsbApi['invoke']>>, { kind: 'devices' }>['cleanup']

export function cleanupMessage(forgotten: boolean, cleanup?: PhoneCleanup) {
  const message = forgotten ? ['已解除应用内绑定。'] : []

  if (cleanup) {
    const at = new Date(cleanup.at).toLocaleString('zh-CN')

    message.push(`上次解绑时（${at}）已移除 ${cleanup.copies} 条素材核对记录。`)

    if (cleanup.teaching) { message.push('本机教学关联已移除，重新连接需要重新示范。') }

    if (cleanup.pending) { message.push('解绑时保留了待核对传输，请用原手机核对，勿重复发送。') }

    if (cleanup.held) { message.push('解绑时人工接管仍保留，需用原手机确认结束。') }
    message.push('手机文件未删除。')
  }

  if (message.length) { message.push('如需撤销系统授权，请在手机的无线调试设置中忘记此电脑。') }

  return message.join('')
}

export interface PairFields {
  address: string
  code: string
}

interface WifiProps {
  busy: boolean
  pair: (fields: PairFields) => void
  list: () => void
}

export function AndroidWifi({ busy, pair, list }: WifiProps) {
  const address = useRef<HTMLInputElement>(null)
  const code = useRef<HTMLInputElement>(null)

  return <div className="space-y-2">
    <p>Android 11 及以上版本。请在同一可信局域网内打开手机「开发者选项 → 无线调试 → 使用配对码配对设备」。</p>
    <p>配对会授予电脑系统级调试权限。仅在自己的设备上操作。已配对的手机可以直接打开本机列表。</p>
    <Button disabled={busy} onClick={list} size="sm" variant="outline">已配对手机</Button>
    <form autoComplete="off" className="space-y-2" onSubmit={event => {
      event.preventDefault()

      if (busy || !address.current || !code.current) { return }
      const fields = { address: address.current.value.trim(), code: code.current.value }
      address.current.value = ''
      code.current.value = ''
      pair(fields)
    }}>
      <label className="block space-y-1">
        <span>配对地址和端口</span>
        <Input autoComplete="off" disabled={busy} maxLength={21} placeholder="192.168.1.12:37001" ref={address} required />
      </label>
      <label className="block space-y-1">
        <span>六位配对码</span>
        <Input autoComplete="off" disabled={busy} inputMode="numeric" maxLength={6} pattern="[0-9]{6}" ref={code} required type="password" />
      </label>
      <Button disabled={busy} size="sm" type="submit">配对新手机</Button>
    </form>
    <p className="text-xs text-muted-foreground">使用配对弹窗里的端口。应用不保存配对码，连接时会核对手机身份。</p>
  </div>
}
