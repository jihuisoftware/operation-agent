import { Badge, Button, type CronBlueprintOwner, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { createContext,type ReactNode, useEffect, useState } from 'react'

import { LoginDiagnosticExport } from './login-diagnostic-export'
import { LoginHistory } from './login-history'
import {
  $loginNavigation,
  $loginRequest,
  $loginStatusRevision,
  $loginWorker,
  $loginWorkers,
  loginLabels,
  loginOwnerKey,
  type PlatformLogins,
  sameLoginOwner
} from './login-state'
import { PlatformAppIcon } from './platform-app-icon'

export const ManualLoginContext=createContext<PlatformLogins['manual_platforms']>([])

interface PlatformLoginsProps {
  children?: ReactNode
  ctx: PluginContext
  owner: CronBlueprintOwner
}

function PlatformName({ id, name }: { id: string; name: string }) {
  return (
    <span className="inline-flex items-center gap-2 font-medium">
      <PlatformAppIcon platform={id} />
      {name}
    </span>
  )
}

export function PlatformLoginsPanel({ ctx, owner, children }: PlatformLoginsProps) {
  const current = useValue($loginWorker)
  const workers = useValue($loginWorkers)
  const navigating = useValue($loginNavigation)
  const revision = useValue($loginStatusRevision)

  const worker =
    workers[loginOwnerKey(owner)] || (current && sameLoginOwner(current.owner, owner) ? current.worker : null)

  const [data, setData] = useState<PlatformLogins | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let disposed = false
    setData(null)

    const refresh = async () => {
      try {
        const next = await ctx.rest<PlatformLogins>(
          `/platforms${worker ? `?worker=${encodeURIComponent(worker)}` : ''}`,
          { owner }
        )

        if (!Array.isArray(next.platforms)) {
          throw new Error('请更新 Server 后重试')
        }

        if (!disposed) {
          setData(next)
          setError('')
        }
      } catch (error) {
        if (!disposed) {
          setData(null)
          setError(String(error))
        }
      }
    }

    void refresh()

    const wake = () => {
      if (!document.hidden) {
        void refresh()
      }
    }

    const timer = setInterval(wake, 5000)
    document.addEventListener('visibilitychange', wake)

    return () => {
      disposed = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', wake)
    }
  }, [ctx, owner, worker, retry, revision])

  const attention = data?.platforms.filter(
    p => p.state !== 'logged_in' || p.account_mismatch || p.observed_state === 'verification'
  ).length

  return (
    <section className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">平台登录状态{data ? ` · ${attention} 个待检查或处理` : ''}</h2>
        <LoginHistory ctx={ctx} key={loginOwnerKey(owner)} owner={owner} platforms={data?.platforms ?? []} />
      </div>

      {window.hermesDesktop?.loginDiagnostics && (
        <div className="flex flex-wrap items-center gap-2">
          <LoginDiagnosticExport ids="all" />
          <span className="text-xs text-muted-foreground">诊断记录保存在应用内。点击导出后，桌面会生成包含本机各账号近期记录的文本文件。</span>
        </div>
      )}
      {error && <p className="text-destructive">登录状态暂不可用：{error}</p>}
      {!data && !error && <p>正在读取登录状态…</p>}
      {data?.platforms.map(platform => (
        <div className="flex flex-wrap items-center gap-2 border-b border-(--ui-stroke-tertiary) pb-3" key={platform.id}>
          <PlatformName id={platform.id} name={platform.name} />
          <Badge variant={platform.state === 'logged_in' ? 'success' : 'muted'}>{loginLabels[platform.state]}</Badge>
          {platform.account_mismatch && <Badge variant="muted">账号与运营规则不匹配</Badge>}
          {platform.observed_state && platform.state !== platform.observed_state && (
            <span className="text-xs text-muted-foreground">最近检查结果：{loginLabels[platform.observed_state]}</span>
          )}
          <details className="order-last w-full space-y-1 text-xs text-muted-foreground">
            <summary className="w-fit cursor-pointer">登录详情</summary>
            {platform.confirmed_at && platform.state === 'logged_in' && (
              <span className="text-xs text-muted-foreground">
                登录确认：{new Date(platform.confirmed_at).toLocaleString('zh-CN')}
              </span>
            )}
            <p>
              {platform.checked_at
                ? `上次检查：${new Date(platform.checked_at).toLocaleString('zh-CN')}`
                : '尚无检查记录'}
            </p>
            {platform.account_id && <p className="break-all">上次识别账号：{platform.account_id}</p>}
            {platform.capabilities && <p>支持{platform.capabilities.join('、')}</p>}
            {platform.id === 'xiaohongshu' ? <p>审核后发布</p> : data.web_distribution !== undefined && (
              <p>{data.web_distribution ? '跨平台分发已开启，仍需逐稿批准。' : '可在工作计划开启跨平台分发，逐稿批准后执行。'}</p>
            )}
            {platform.state === 'logged_in' && <p>{platform.reason}</p>}
          </details>
          <Button
            aria-label={`${platform.name}检查／登录`}
            className="ml-auto"
            disabled={Boolean(navigating)}
            onClick={() => {
              $loginRequest.set({ owner, platform: platform.id, url: platform.url, id: crypto.randomUUID() })
            }}
            size="sm"
            variant="outline"
          >
            检查／登录
          </Button>
          {platform.state !== 'logged_in' && platform.state !== 'unchecked' && <p className="w-full text-xs text-muted-foreground">{platform.reason}</p>}
        </div>
      ))}
      <ManualLoginContext.Provider value={data?.manual_platforms}>{children}</ManualLoginContext.Provider>
      {data && !data.worker_online && (
        <p className="text-xs text-muted-foreground">
          当前 Profile 的桌面执行窗口未连接；授权请求会在窗口连接后打开，已保存的登录状态保留。
        </p>
      )}
      <div className="flex items-center gap-2">
        <Button onClick={() => setRetry(v => v + 1)} size="sm" variant="ghost">
          刷新状态
        </Button>
        <span className="text-xs text-muted-foreground">检查／登录会暂停自动动作；处理完成后到运营工作台恢复。</span>
      </div>
    </section>
  )
}
