import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

interface Message {
  id: string
  revision: string
  thread: string
  text: string
  state: string
  action_id: string
  delivery: string | null
  reply: string
  reason: string
}

interface Inbox {
  account: string
  account_revision: string
  items: Message[]
  version: number
  epoch: number
  knowledge: string[]
  send: boolean
  receive: boolean
}

const labels: Record<string, string> = {
  manual: '等待处理',
  working: '人工已接手',
  handled: '已办结',
  sending: '等待平台回执',
  verify: '请在原会话核对，勿重复发送',
  replied: '已回复',
  archived: '已归档'
}

function DeliverySummary({ row }: { row: Message }) {
  return (
    <>
      <p className="whitespace-pre-wrap break-words">{row.text}</p>
      <p className="text-sm">
        {row.action_id && row.state === 'manual' ? '请核对处理记录' : (labels[row.state] ?? row.reason)}
      </p>
      {row.reply && <p>答复记录　{row.reply}</p>}
      {row.delivery === 'confirmed_not_published' && <p>人工确认未发送，已结束处理</p>}
      {row.delivery === 'cancelled' && <p>任务已取消</p>}
    </>
  )
}

export function DirectMessages({ ctx }: { ctx: PluginContext }) {
  const [data, setData] = useState<Inbox>()
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [reload, setReload] = useState(0)
  const [proof, setProof] = useState({ id: '', text: '' })
  const [choice, setChoice] = useState({ id: '', index: -1 })
  useEffect(() => {
    let live = true
    setBusy(true)
    setChoice({ id: '', index: -1 })
    ctx
      .rest<Inbox>('/direct-messages')
      .then(value => {
        if (live) setData(value)
      })
      .catch(error => {
        if (live) {
          setData(undefined)
          setNotice(String(error))
        }
      })
      .finally(() => {
        if (live) setBusy(false)
      })
    return () => {
      live = false
    }
  }, [ctx, reload])
  async function apply(operation: string, row?: Message) {
    if (!data || busy) return
    const { account, epoch, version } = data
    setBusy(true)
    setNotice('')
    try {
      const result = await ctx.rest<{ count?: number }>('/direct-messages/' + (row ? 'decision' : 'sync'), {
        method: 'POST',
        timeoutMs: row ? 15000 : 300000,
        body: {
          operation,
          id: row?.id,
          action_id: row?.action_id,
          evidence: proof.id === row?.id ? proof.text : undefined,
          revision: row?.revision,
          epoch,
          account,
          account_revision: data.account_revision,
          version,
          ...(operation === 'send' ? { knowledge: choice.index, text: data.knowledge[choice.index] } : {})
        }
      })
      setNotice(
        row
          ? operation === 'send' || operation === 'verify'
            ? '已排队，请刷新查看平台回执'
            : '已更新处理状态'
          : '本次识别来信 ' + result.count + ' 条'
      )
    } catch (error) {
      setNotice(String(error))
    } finally {
      setReload(value => value + 1)
    }
  }
  const threads = new Map<string, Message[]>()
  for (const row of data?.items ?? []) {
    const group = threads.get(row.thread) ?? []
    group.push(row)
    threads.set(row.thread, group)
  }
  return (
    <section className="space-y-4 p-4">
      <h2 className="font-semibold">小红书私信 · {data?.account || '尚未确认登录账号'}</h2>
      <p className="text-sm">
        手动接收当前网页可核对的来信。逐条选择已确认的答复，检查原消息后再发送。网页无法识别会话时，请在平台处理。
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy || !data?.receive} onClick={() => void apply('sync')}>
          接收来信
        </Button>
        <Button
          disabled={busy}
          variant="ghost"
          onClick={() => {
            setNotice('')
            setReload(value => value + 1)
          }}
        >
          刷新记录
        </Button>
        {data && !data.receive && <span>请先启用计划并在通知处理中授权接收私信</span>}
        {data?.receive && (!data.send || !data.knowledge.length) && <span>回复需要发送授权和已确认的回复知识</span>}
      </div>
      <p role="status">{busy ? '正在处理…' : notice}</p>
      {data && !data.items.length && <p>当前主题暂无可以核对的来信</p>}
      {Array.from(threads, ([thread, rows]) => (
        <article key={thread} className="space-y-3 rounded-lg border p-3">
          <h3 className="break-all font-medium">会话 {thread}</h3>
          {rows.map(row => (
            <div className="space-y-2 border-t pt-2" key={row.id}>
              <DeliverySummary row={row} />
              {row.action_id && ['unknown', 'submitted', 'failed', 'blocked'].includes(row.delivery || '') && (
                <div className="space-y-2">
                  {row.state === 'verify' && (
                    <Button size="sm" disabled={busy || !data?.receive} onClick={() => void apply('verify', row)}>
                      只读核对原会话
                    </Button>
                  )}
                  <details>
                    <summary>登记人工核对结果</summary>
                    <p>请先在原会话确认。仅记录结果，不会重新发送。</p>
                    <input
                      className="w-full rounded border p-2"
                      placeholder="核对依据，请勿填写私信原文"
                      aria-label="核对依据"
                      maxLength={300}
                      value={proof.id === row.id ? proof.text : ''}
                      onChange={event => setProof({ id: row.id, text: event.target.value })}
                    />
                    {(['sent', 'unsent'] as const).map(op => (
                      <Button
                        key={op}
                        size="sm"
                        disabled={busy || proof.id !== row.id || !proof.text.trim()}
                        onClick={() => void apply(op, row)}
                      >
                        {op === 'sent' ? '确认已发送' : '确认未发送'}
                      </Button>
                    ))}
                  </details>
                </div>
              )}
              {['manual', 'working'].includes(row.state) && !row.action_id && (
                <>
                  <div className="flex flex-wrap gap-2">
                    {row.state === 'manual' && (
                      <Button size="sm" disabled={busy} onClick={() => void apply('take', row)}>
                        人工接手
                      </Button>
                    )}
                    <Button size="sm" variant="ghost" disabled={busy} onClick={() => void apply('handle', row)}>
                      标记已办结
                    </Button>
                    {data?.send && data.receive && data.knowledge.length > 0 && (
                      <select
                        className="max-w-full"
                        aria-label="已确认的答复"
                        disabled={busy}
                        value={choice.id === row.id ? choice.index : -1}
                        onChange={event => setChoice({ id: row.id, index: Number(event.target.value) })}
                      >
                        <option value={-1}>选择已确认的答复</option>
                        {data.knowledge.map((line, i) => (
                          <option key={i} value={i} disabled={!line.trim() || line.length > 500}>
                            {line}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                  {choice.id === row.id && choice.index >= 0 && (
                    <div className="space-y-2">
                      <p className="whitespace-pre-wrap break-words">将发送　{data?.knowledge[choice.index]}</p>
                      <Button disabled={busy} onClick={() => void apply('send', row)}>
                        确认发送
                      </Button>
                    </div>
                  )}
                </>
              )}
            </div>
          ))}
        </article>
      ))}
    </section>
  )
}
