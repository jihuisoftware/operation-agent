import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

export function LoginDiagnosticExport({ ids }: { ids: string[] }) {
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const api = window.hermesDesktop?.loginDiagnostics
  if (!api || !ids.length) { return null }

  const download = async () => {
    setBusy(true)
    try {
      const result = await api.export([...new Set(ids)])
      setStatus(result.count ? `已导出 ${result.count} 条记录到桌面：${result.filename}` : '本机没有找到这次任务的登录诊断记录。')
    } catch {
      setStatus('导出失败，请检查桌面文件夹的写入权限。')
    } finally {
      setBusy(false)
    }
  }

  return <span className="inline-flex flex-wrap items-center gap-2">
    <Button disabled={busy} onClick={() => void download()} size="sm" variant="outline">
      {busy ? '正在导出…' : '导出登录诊断'}
    </Button>
    {status && <span className="text-xs text-muted-foreground" role="status">{status}</span>}
  </span>
}
