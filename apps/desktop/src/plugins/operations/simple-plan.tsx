import { Button, Input } from '@hermes/plugin-sdk'
import { useState } from 'react'
import type { Policy } from './types'
import { applyMode } from './plan-config'
import { modeFor, modes, type SimpleMode } from './simple-start'

interface Props {
  policy: Policy
  change: (value: Policy) => void
  busy: boolean
  onPending?: (pending: boolean) => void
}

export function SimplePlan({ policy, change, busy, onPending }: Props) {
  const [choice, select] = useState<SimpleMode>()
  function setChoice(id?: SimpleMode) {
    select(id)
    onPending?.(!!id)
  }
  const mode = modeFor(policy)
  const pending = modes.find(m => m.id === choice)
  return (
    <fieldset disabled={busy} className="grid min-w-0 gap-4">
      <label className="grid gap-1 font-medium">
        想做什么内容？
        <Input
          placeholder="给第一次买手冲豆的人写一篇选豆指南"
          value={policy.topic}
          onChange={e => change({ ...policy, topic: e.target.value })}
        />
      </label>
      <details className="space-y-2">
        <summary className="cursor-pointer text-muted-foreground">读者和目标 · 可选</summary>
        <label className="grid gap-1">
          主要读者
          <Input value={policy.audience} onChange={e => change({ ...policy, audience: e.target.value })} />
        </label>
        <label className="grid gap-1">
          想达成什么目标
          <Input value={policy.goal} onChange={e => change({ ...policy, goal: e.target.value })} />
        </label>
      </details>
      <div className="space-y-2">
        <h3 className="font-medium">希望助手做哪些事？</h3>
        <div className="flex flex-wrap gap-2">
          {modes.map(m => (
            <Button
              key={m.id}
              variant={mode === m.id ? 'secondary' : 'outline'}
              aria-pressed={mode === m.id}
              onClick={() => setChoice(mode === m.id ? undefined : m.id)}
            >
              {m.title}
            </Button>
          ))}
        </div>
        <p>{modes.find(m => m.id === mode)?.hint ?? '保留你的自定义设置。切换到专业模式可以查看每一项权限。'}</p>
        {pending && (
          <section className="space-y-2 border-l-2 border-primary pl-3" aria-label="确认工作方式">
            <strong>切换为{pending.title}</strong>
            <p>{pending.hint}</p>
            {pending.id !== 'content' && (
              <p>
                会启用发稿、接收评论和手动处理私信。实际执行仍需登录账号。不会更改每日上限、已保存的审核策略或开启回关。
              </p>
            )}
            {pending.id === 'automatic' && <p>若原来已授权自动审核或固定答复，保存计划后可按这些授权执行。</p>}
            <div className="flex gap-2">
              <Button
                onClick={() => {
                  change(applyMode(policy, pending.id))
                  setChoice(undefined)
                }}
              >
                确认选择，待保存
              </Button>
              <Button variant="ghost" onClick={() => setChoice(undefined)}>
                取消选择
              </Button>
            </div>
          </section>
        )}
      </div>
    </fieldset>
  )
}
