import { Button, Codicon, RowButton } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { DailyWindowFields } from './blueprint-fields'
import { applyMode } from './plan-config'
import { modeFor, modes, type SimpleMode } from './simple-start'
import type { Policy } from './types'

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
    <fieldset className="grid min-w-0 gap-4" disabled={busy}>
      <div className="space-y-2">
        <h3 className="font-medium">希望助手做哪些事？</h3>
        <div className="grid gap-2 @md:grid-cols-3">
          {modes.map(m => (
            <RowButton
              aria-label={m.title}
              aria-pressed={mode === m.id}
              className="flex min-w-0 flex-col items-start gap-1 rounded-lg border border-(--ui-stroke-tertiary) p-3 text-left hover:bg-muted/60 focus-visible:outline-primary aria-pressed:border-primary/50 aria-pressed:bg-primary/[0.06]"
              key={m.id}
              onClick={() => setChoice(mode === m.id ? undefined : m.id)}
            >
              <span className="flex w-full items-center gap-2 font-medium">
                <Codicon className="text-primary" name={{ content:'edit', assisted:'checklist', automatic:'zap' }[m.id]} />
                {m.title}
                {mode === m.id && <Codicon className="ml-auto text-primary" name="check" />}
              </span>
              <span className="text-xs leading-5 text-(--ui-text-secondary)">
                {{ content:'只准备稿件，不发布', assisted:'你确认后才发布和回复', automatic:'按审核设置发布，可主动评论' }[m.id]}
              </span>
            </RowButton>
          ))}
        </div>
        {mode === 'custom' && <p className="text-xs text-muted-foreground">已自定义任务，可在「更多设置」中调整。</p>}
        {pending && (
          <section aria-label="确认工作方式" className="space-y-2 border-l-2 border-primary pl-3">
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
              <Button onClick={() => setChoice(undefined)} variant="ghost">
                取消选择
              </Button>
            </div>
          </section>
        )}
      </div>
      <div className="space-y-2">
        <h3 className="font-medium">每天的安排</h3>
        <DailyWindowFields onChange={change} policy={policy} />
      </div>
    </fieldset>
  )
}
