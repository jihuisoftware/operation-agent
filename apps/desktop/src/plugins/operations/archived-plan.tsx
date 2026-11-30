import { Button, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { type BlueprintCatalog, moduleLabels } from './blueprint-types'
import { workspaceLink } from './workspace-navigation'
import type { OperationScope } from './workspace-state'

export function ArchivedPlan({ ctx, scope }: { ctx: PluginContext; scope?: OperationScope }) {
  const [plan, setPlan] = useState<BlueprintCatalog | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    void ctx.rest<BlueprintCatalog>('/blueprints').then(
      result => {
        if (live) {setPlan(result)}
      },
      reason => {
        if (live) {setError(String(reason))}
      }
    )

    return () => {
      live = false
    }
  }, [ctx])

  return (
    <section className="space-y-3 p-4">
      <h2>已归档主题 · 只读</h2>
      {error && <p role="alert">{error}</p>}
      {plan && (
        <>
          <p>{plan.policy.goal || '尚未设置目标'}</p>
          <p>
            行业模板 ·{' '}
            {plan.templates.find(t => t.id === plan.policy.business_theme)?.title ||
              plan.policy.business_subtype ||
              '未选择'}
          </p>
          <ul>
            {Object.keys(plan.policy.modules)
              .filter(key => plan.policy.modules[key])
              .map(key => (
                <li key={key}>
                  {moduleLabels[key] || key}
                </li>
              ))}
          </ul>
        </>
      )}
      <Button onClick={() => host.navigate(workspaceLink('history', scope))}>查看运营历史</Button>
    </section>
  )
}
