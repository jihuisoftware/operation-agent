import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

interface Inventory {
  folders?: Record<string, number | null>
  token: string
  steps: number
  screenshots: number
  bytes: number
  free_bytes?: number | null
  low_space?: boolean
  asset_count: number
  asset_bytes: number
  missing: number
}
interface Storage {
  settings: { days: number; automatic: boolean }
  database_bytes: number
  reusable_bytes: number
  categories: { kind: string; count: number; bytes: number }[]
}

const labels: Record<string, string> = {
  content: '稿件',
  writing_draft: '写作草稿',
  source: '资料',
  metric: '指标',
  report: '报告',
  designer_cover_job: '封面记录',
  visual_set: '组图记录',
  browser_step: '网页步骤',
  browser_evidence: '截图',
  publication_snapshot: '最终稿快照',
  manual_conclusion: '人工结论'
}

const size = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(2)} MB`

export function EvidenceStorage({ ctx,expanded }: { ctx: PluginContext;expanded?:boolean }) {
  const [scan, setScan] = useState<Inventory>()
  const [data, setData] = useState<Storage | null>(null)
  const [days, setDays] = useState(30)
  const [automatic, setAutomatic] = useState(false)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    setScan(undefined)
    let active = true
    void ctx
      .rest<Storage>('/evidence-storage')
      .then(next => {
        if (active) {
          setData(next)
          setDays(next.settings.days)
          setAutomatic(next.settings.automatic)
        }
      })
      .catch(error => {
        if (active) {
          setMessage(String(error))
        }
      })

    return () => {
      active = false
    }
  }, [ctx])

  const backup = async () => {
    setBusy(true)
    setMessage('正在保存并校验备份…')

    try {
      const result = await ctx.rest<{ location: string; topics: number; bytes: number; pending?: number }>('/evidence-storage/backup', {
        method: 'POST',
        timeoutMs: 300000
      })

      setMessage(
        '已校验 ' + result.topics + ' 个主题，' + size(result.bytes) + '。' +
          (result.pending ? result.pending + ' 项迁移记录待核对，请检查原动作结果和页面暂停状态。' : '') +
          '备份位于后台所在电脑 ' + result.location
      )
    } catch (e) {
      setMessage(String(e))
    } finally {
      setBusy(false)
    }
  }

  const run = async (cleanup: boolean) => {
    setBusy(true)

    try {
      if (cleanup && !scan) {
        setScan(await ctx.rest<Inventory>('/evidence-storage/estimate'))
        setMessage('仅预览，确认后才会清理。')

        return
      }

      setScan(undefined)

      if (cleanup) {
        const result = await ctx.rest<Storage & { steps_deleted: number; screenshots_deleted: number }>(
          '/evidence-storage/cleanup',
          { method: 'POST', body: { token: scan?.token } }
        )

        setData(result)
        setMessage(
          `已清理 ${result.steps_deleted} 条过期步骤和 ${result.screenshots_deleted} 张截图；未解决异常证据继续保留。`
        )
      } else {
        await ctx.rest('/evidence-storage', { method: 'PUT', body: { days, automatic } })
        setData(await ctx.rest<Storage>('/evidence-storage'))
        setMessage('保留设置已保存')
      }
    } catch (error) {
      setMessage(String(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="space-y-3" open={expanded}>
      <summary className="cursor-pointer">日志与截图存储管理</summary>
      {data && (
        <>
          <p>
            数据库占用 {size(data.database_bytes)} · 可复用空间 {size(data.reusable_bytes)}
          </p>
          <div className="flex flex-wrap gap-4">
            {data.categories.map(row => (
              <p key={row.kind}>
                {labels[row.kind]}：{row.count} 条 · {size(row.bytes)}
              </p>
            ))}
          </div>
        </>
      )}
      {scan && (
        <div className="space-y-1">
          <p>
            当前主题素材 {scan.asset_count} 个 · {size(scan.asset_bytes)} · {scan.missing} 个未统计
          </p>
          {scan.folders && (
            <p>
              当前配置空间 ·{' '}
              {Object.entries(scan.folders)
                .map(([k, v]) => (k === 'backups' ? '备份 ' : '参考图 ') + (v == null ? '未统计' : size(v)))
                .join(' · ')}
            </p>
          )}
          <p>
            磁盘可用 {scan.free_bytes == null ? '未知' : size(scan.free_bytes)}{' '}
            {scan.low_space ? ' · 空间不足，请先释放空间' : ''}
          </p>
          <p>
            可清理 {scan.steps} 条步骤、{scan.screenshots} 张截图，约 {size(scan.bytes)} 可供数据库复用。每次每类最多
            500 条。
          </p>
          <Button
            onClick={() => {
              setScan(undefined)
              setMessage('')
            }}
            variant="link"
          >
            取消清理
          </Button>
        </div>
      )}
      <label>
        保留期限{' '}
        <select aria-label="证据保留期限" onChange={event => setDays(Number(event.target.value))} value={days}>
          {[7, 30, 90, 180, 365].map(value => (
            <option key={value} value={value}>
              {value} 天
            </option>
          ))}
        </select>
      </label>
      <label className="block">
        <input checked={automatic} onChange={event => setAutomatic(event.target.checked)} type="checkbox" />
        每天自动清理到期记录
      </label>
      <p className="text-sm text-muted-foreground">
        仅清理已处理任务的到期网页步骤与无引用截图。未解决异常、最终稿和人工结论继续保留；清理后的数据库空间可复用。
      </p>
      <div className="flex gap-2">
        <Button disabled={busy} onClick={() => void run(false)}>
          保存保留设置
        </Button>
        <Button
          disabled={busy || !data || days !== data.settings.days || automatic !== data.settings.automatic}
          onClick={() => void run(true)}
        >
          {scan ? '确认清理到期记录' : '查看空间与清理预览'}
        </Button>
      </div>
      <details className="space-y-2">
        <summary>备份整个业务</summary>
        <p>
          把本业务各主题的设置、稿件、素材、经验和历史回执打包到后台所在电脑，不包含平台登录会话。请妥善保管，迁移前先停止任务。
        </p>
        <Button disabled={busy} onClick={() => void backup()} variant="outline">
          创建并校验本地备份
        </Button>
      </details>
      {message && <p role="status">{message}</p>}
    </details>
  )
}
