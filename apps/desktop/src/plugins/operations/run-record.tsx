import { Codicon } from '@hermes/plugin-sdk'
import type { ReactNode } from 'react'

import { reason } from './agenda-model'
import { stageLabels } from './blueprint-types'
import { RunState, Time } from './overview-ui'
import type { StageRun } from './types'

interface RunRecordProps {
  run: StageRun
  expanded?: boolean
  preview?: boolean
  children?: ReactNode
}

export function RunRecord({ run, expanded, preview, children }: RunRecordProps) {
  if(preview) {
    const detail=reason(run.detail)

    return <article className="space-y-1 border-b border-(--ui-stroke-tertiary) pb-2 last:border-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{stageLabels[run.stage] || run.stage}</span>
        <RunState state={run.state}/>
        <span className="ml-auto text-xs text-muted-foreground"><Time value={run.started}/></span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
        {detail && <span className="mr-auto">{detail}</span>}
        {children}
      </div>
    </article>
  }

  return (
    <details className="group space-y-2" open={expanded}>
      <summary className="flex cursor-pointer list-none items-start gap-2 [&::-webkit-details-marker]:hidden">
        <Codicon className="mt-0.5 text-muted-foreground group-open:rotate-90" name="chevron-right" />
        <span className="min-w-0 flex-1">
          <span className="block">{stageLabels[run.stage] || run.stage}</span>
          <span className="text-xs text-muted-foreground">
            <Time value={run.started} />
          </span>
        </span>
        <RunState state={run.state} />
      </summary>
      <p className="whitespace-pre-wrap break-words text-xs select-text">
        {run.detail || '暂无结果说明'}
      </p>
      {children}
    </details>
  )
}
