import { Button, type PluginContext, host } from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'
import type { Policy } from './types'
import { scopePath, type OperationScope } from './workspace-state'
import { Problem } from './simple-problem'
import { writingPath } from './writing/navigation'

interface Result {
  state?: string
  draft?: string
}
interface Props {
  ctx: PluginContext
  policy: Policy
  version: number
  ready?: boolean | null
  scope?: OperationScope
  navigate?: (path: string) => void
}
export function WritingTrial({ ctx, policy, version, ready, scope, navigate = host.navigate }: Props) {
  const intent = useRef<{ id: string; key: string } | null>(null)
  const [pending, setPending] = useState(false)
  const [result, setResult] = useState<Result>({})
  const [error, setError] = useState('')
  const { topic, audience, goal, style } = policy
  const fields = { topic, audience, goal, style, version }
  const key = JSON.stringify(fields)
  const submit = async (action: 'write' | 'cancel' | 'check') => {
    if (action === 'write' && intent.current?.key !== key) intent.current = { id: crypto.randomUUID(), key }
    const request = intent.current
    if (!request) return
    setError('')
    setPending(true)
    try {
      const response =
        action === 'write'
          ? await ctx.rest<Result>('/operator/try-writing', {
              method: 'POST',
              body: { ...fields, request_id: request.id },
              timeoutMs: 390000
            })
          : await ctx.rest<Result>('/operator/try-writing/' + request.id + (action === 'cancel' ? '/cancel' : ''), {
              method: action === 'cancel' ? 'POST' : 'GET'
            })
      if (request === intent.current) setResult(response)
    } catch (reason) {
      if (request === intent.current) setError(String(reason))
    } finally {
      if (request === intent.current) setPending(false)
    }
  }
  const openDraft = () => {
    const query = 'draft=' + encodeURIComponent(result.draft!)
    navigate(scope ? scopePath('/create?' + query, scope) : writingPath(query))
  }
  const busy = pending || result.state === 'running'
  return (
    <section className="space-y-2 rounded-lg bg-muted/50 p-4" aria-label="单次试写">
      <h3 className="font-medium">先看看效果</h3>
      <p className="text-muted-foreground">只写一篇文字草稿，不会开启每日运营或联系用户。使用 AI 服务可能产生费用。</p>
      <div className="flex flex-wrap items-center gap-2">
        {!busy && !result.draft && !result.state && !error && (
          <Button disabled={!topic.trim() || ready === false || policy.paused} onClick={() => void submit('write')}>
            试写一篇
          </Button>
        )}
        {busy && (
          <Button variant="outline" onClick={() => void submit('cancel')}>
            停止保存试写
          </Button>
        )}
        {(error || result.state === 'running') && (
          <Button variant="outline" onClick={() => void submit('check')}>
            核对试写结果
          </Button>
        )}
        {result.draft && <Button onClick={openDraft}>打开试写草稿</Button>}
        {!busy && (result.state || error) && (
          <Button
            variant="link"
            onClick={() => {
              intent.current = null
              setResult({})
              setError('')
            }}
          >
            准备新的试写
          </Button>
        )}
      </div>
      {busy && <p role="status">正在试写，离开后可在「创作」查看已保存的草稿。</p>}
      {result.draft && <p>已保存到「创作」，提交前请核实内容并添加引用来源。</p>}
      {result.state === 'cancelled' && <p>已取消，已发出的模型请求可能计费。</p>}
      {result.state === 'unknown' && <p role="alert">未确认模型结果，请先查看用量和草稿，系统不会自动重试。</p>}
      {error && <Problem error={error} navigate={navigate} />}
    </section>
  )
}
