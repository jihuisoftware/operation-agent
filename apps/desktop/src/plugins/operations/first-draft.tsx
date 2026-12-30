import { Button, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { BlueprintCatalog } from './blueprint-types'
import { Problem } from './simple-problem'
import type { OperationScope } from './workspace-state'
import { WritingTrial } from './writing-trial'

interface FirstDraftProps {
  ctx: PluginContext
  scope: OperationScope
  navigate: (path: string) => void
  fromContent?: boolean
  close: () => void
}

export function FirstDraft({ ctx, scope, navigate, close, fromContent }: FirstDraftProps) {
  const [catalog, setCatalog] = useState<BlueprintCatalog>()
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const [topic, setTopic] = useState('')
  const [audience, setAudience] = useState('')

  useEffect(() => {
    let current = true
    setError('')
    setCatalog(undefined)
    void ctx.rest<BlueprintCatalog>('/blueprints').then(
      value => {
        if (current) {
          setCatalog(value)
        }
      },
      reason => {
        if (current) {
          setError(String(reason))
        }
      }
    )

    return () => {
      current = false
    }
  }, [ctx, attempt])

  return (
    <section aria-label="第一篇草稿" className="grid w-full gap-4 text-left">
      <h1 className="text-xl font-semibold">{fromContent ? '让 AI 写一篇草稿' : '写出第一篇草稿'}</h1>
      {!catalog && !error && <p role="status">正在检查文字模型配置…</p>}
      {error && <Problem error={error} navigate={navigate} />}
      {catalog && (
        <>
          <div className="space-y-1">
            <h2 className="font-medium">{catalog.model_ready ? 'AI 服务已配置' : '先连接文字模型'}</h2>
            {!catalog.model_ready && (
              <p className="text-sm text-muted-foreground">
                {catalog.model_ready === false
                  ? '在 AI 服务里选择提供方，登录或填写密钥，选好文字模型后返回试写。'
                  : '还无法确认模型是否可用，请核对 AI 服务。'}
              </p>
            )}
            <Button onClick={() => navigate('/settings?tab=providers')} variant="link">
              {catalog.model_ready ? '更换 AI 服务' : '连接 AI 服务'}
            </Button>
          </div>
          {catalog.model_ready !== false && (
            <>
              <label className="grid gap-2 font-medium">
                想写什么？
                <Input
                  maxLength={800}
                  onChange={event => setTopic(event.target.value)}
                  placeholder="例如，如何挑选第一包手冲咖啡豆"
                  value={topic}
                />
              </label>
              <label className="grid gap-2">
                写给谁看（可选）
                <Input
                  maxLength={800}
                  onChange={event => setAudience(event.target.value)}
                  placeholder="例如，刚开始在家冲咖啡的人"
                  value={audience}
                />
              </label>
              {catalog.policy.paused && <p role="status">当前主题已暂停，请先到工作计划检查状态。</p>}
              <WritingTrial
                ctx={ctx}
                navigate={navigate}
                policy={{ ...catalog.policy, topic: topic.trim(), audience: audience.trim() }}
                ready={catalog.model_ready}
                scope={scope}
                version={catalog.version}
              />
            </>
          )}
        </>
      )}
      <div className="flex flex-wrap gap-2">
        {(error || (catalog && !catalog.model_ready)) && (
          <Button onClick={() => retry(n => n + 1)} variant="outline">
            重新检查配置
          </Button>
        )}
        <Button onClick={close} variant="ghost">
          {fromContent ? '返回全部作品' : '返回欢迎页'}
        </Button>
      </div>
    </section>
  )
}
