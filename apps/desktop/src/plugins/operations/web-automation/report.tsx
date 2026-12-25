import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { Api } from '../types'

import { labels } from './engine'
interface Rule {
  id: string
  site: string
  task: string
  revision: number
  successes: number
  failures: number
  paused: boolean
  rollback: boolean
  method: string
}

const sites: Record<string, string> = {
  xiaohongshu: '小红书',
  weibo: '微博',
  zhihu: '知乎',
  douyin: '抖音',
  bilibili: 'B 站',
  wechat: '微信公众号后台'
}

const methods: Record<string, string> = {
  vision: '视觉模型',
  model: '结构模型',
  memory: '记忆',
  dom: 'DOM',
  ax: '无障碍树',
  manual: '示范',
  mouse: '浏览器鼠标'
}

interface Activity {
  runs: {
    at: string
    site: string
    intent: string
    method: string
    ms: number | null
    state: string
    recovery?: { method: string; outcome: 'pending' | 'verified' | 'unresolved' } | null
    calls: number
    tokens: number | null
  }[]
  calls: number
  tokens: number
  unknown: number
}

const outcomes = { pending: '尚未核实', verified: '已核实', unresolved: '未能恢复' }

const kinds: Record<string, string> = {
  'notifications.read': '收件',
  'account.check': '检查账号',
  'account.revalidate': '复核账号',
  'publish.post': '发布',
  'reply.create': '回复',
  'comment.create': '评论',
  'comment.candidates': '评论候选',
  'account.follow': '关注',
  'content.collect': '采集',
  'publication.metrics': '作品数据',
  'action.verify': '核验',
  'message.apply': '处理通知',
  'message.verify': '核对通知',
  'direct_messages.read': '读取私信',
  'direct_messages.send': '发送私信'
}

const status: Record<string, string> = {
  done: '已结束',
  running: '执行中',
  failed: '未完成',
  blocked: '已阻止',
  unknown: '待核验',
  confirmed: '已确认',
  submitted: '已提交待核验',
  published: '已发布',
  logged_in: '已登录',
  logged_out: '未登录',
  cancelled: '已取消',
  verification: '需验证',
  measured: '已读取'
}

export function Experience({ api }: { api: Api }) {
  const [log, setLog] = useState<Activity>()
  const [rows, setRows] = useState<Rule[]>([])
  const [error, message] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)

  async function refresh(row?: Rule, action?: string) {
    setBusy(true)

    try {
      if (row) {
        await api('/web-experience', { id: row.id, revision: row.revision, action })
      }

      setRows(await api<Rule[]>('/web-experience'))
      setLoaded(true)
      message('')
    } catch (e) {
      message(String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-1 text-xs">
      <Button disabled={busy} onClick={() => void refresh()} size="sm" variant="link">
        {loaded ? '刷新操作经验' : '查看操作经验'}
      </Button>
      <Button
        disabled={busy}
        onClick={() =>
          void api<Activity>('/web-activity')
            .then(setLog)
            .catch(e => message(String(e)))
        }
        size="sm"
        variant="link"
      >
        网页执行记录
      </Button>
      {log && (
        <details open>
          <summary>最近 {log.runs.length} 个后台任务</summary>
          <p>
            本主题近期网页模型调用（含手动，最多 1000 条）{log.calls} 次 · 已确认 {log.tokens} Token · {log.unknown}{' '}
            次用量待核
          </p>
          {log.runs.slice(0, 30).map((r, i) => (
            <div className="border-t py-1" key={i}>
              <p>
                {sites[r.site]} · {kinds[r.intent] || '网页任务'} ·{' '}
                {r.method === 'hybrid' ? '混合' : r.method === 'computer_use' ? '旧版视觉' : '普通'} ·{' '}
                {status[r.state] || '待核对'}
              </p>
              <p>
                {new Date(r.at).toLocaleString('zh-CN')} · {r.ms === null ? '耗时待核' : r.ms + ' ms'} · {r.calls}{' '}
                次模型分析 · {r.tokens ?? '未知'} Token
                {r.recovery && <> · 最近一次恢复（{methods[r.recovery.method]}）{outcomes[r.recovery.outcome]}</>}
              </p>
            </div>
          ))}
        </details>
      )}
      {error && <p role="alert">{error}</p>}
      {loaded && !rows.length && <p>当前主题还没有已核验的操作经验。</p>}
      {rows.map(r => (
        <div className="border-t py-1" key={r.id}>
          <p>
            {sites[r.site] || '自定义平台'} · {labels[r.task]?.[0] || '站内导航'} ·{' '}
            {r.paused ? '已停用' : methods[r.method] || '本地'} · 成功 {r.successes} / 失败 {r.failures}
          </p>
          {r.rollback && (
            <Button disabled={busy} onClick={() => void refresh(r, 'rollback')} size="sm" variant="link">
              回退
            </Button>
          )}
          <Button disabled={busy} onClick={() => void refresh(r, 'remove')} size="sm" variant="link">
            忘记
          </Button>
        </div>
      ))}
    </div>
  )
}
