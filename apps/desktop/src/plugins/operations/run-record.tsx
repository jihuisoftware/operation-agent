import { Codicon } from '@hermes/plugin-sdk'
import type { ReactNode } from 'react'

import { moduleLabels } from './blueprint-types'
import { RunState, Time } from './overview-ui'
import type { StageRun } from './types'

interface RunRecordProps {
  run: StageRun
  expanded?: boolean
  preview?: boolean
  children?: ReactNode
}

export function RunRecord({ run, expanded, preview, children }: RunRecordProps) {
  return (
    <details className="group space-y-2" open={expanded}>
      <summary className="flex cursor-pointer list-none items-start gap-2 [&::-webkit-details-marker]:hidden">
        <Codicon className="mt-0.5 text-muted-foreground group-open:rotate-90" name="chevron-right" />
        <span className="min-w-0 flex-1">
          <span className="block">{moduleLabels[run.stage] || run.stage}</span>
          <span className="text-xs text-muted-foreground">
            <Time value={run.started} />
          </span>
        </span>
        <RunState state={run.state} />
      </summary>
      <p className="whitespace-pre-wrap break-words text-xs select-text">
        {run.detail || '暂无结果说明'}
        {preview && run.detail.length >= 600 && '…'}
      </p>
      {children}
    </details>
  )
}
