import { Button } from '@hermes/plugin-sdk'

import { LostPreparation, type LostWindow } from './write-history'

export const reviewStates = {
  question:'等我确认',
  tracking:'待跟进',
  generate: '等待 AI 生成',
  review: '待审核',
  execute: '待执行',
  executing: '执行中',
  verify: '待核验',
  done: '已处理'
}
export type FlowState = keyof typeof reviewStates
const names = { like: '点赞评论', reply: '回复评论', follow: '回关' }

const progress = {
  queued: '等待领取', preparing: '准备中，尚未取得许可', executing: '执行中，等待回执',
  permitted: '已取得许可，等待回执', checking: '正在只读核对', pending: '结果待核对',
  confirmed: '已核验', absent: '已核实未生效', blocked: '已停止', cancelled: '已取消'
}

export type ReviewSteps = Partial<Record<keyof typeof names, keyof typeof progress>>

function StepProgress({ steps }: {steps: ReviewSteps}) {
  return <ul aria-label="本次审批的执行进度" className="flex flex-wrap gap-2 text-sm">
    {(Object.keys(names) as (keyof typeof names)[]).map(key => {
      const state = steps[key]

      if (!state || !Object.hasOwn(progress, state)) { return null }

      return <li className="rounded border px-2 py-1" key={key}>{names[key]} · {progress[state]}</li>
    })}
  </ul>
}

export interface Proposal {
  question?:string
  follow_up?:string
  actions: (keyof typeof names)[]
  reply: string
  reason: string
}
interface ReviewProps {
  steps?: ReviewSteps
  lost?: LostWindow
  handover?: boolean
  canRetry?: boolean
  stage: FlowState
  proposal?: Proposal
  busy: boolean
  readOnly?: boolean
  change: (operation: string, value?: string) => Promise<void>
}

export function MessageReview({ canRetry, stage, proposal, busy, readOnly, handover, change, steps, lost }: ReviewProps) {
  return (
    <section className="space-y-2">
      {proposal && (
        <>
          <p>
            AI 方案 ·{' '}
            {proposal.actions
              .map(action => names[action])
              .join('、') || '不做处理'}
          </p>
          {proposal.reply && <p className="whitespace-pre-wrap">拟回复：{proposal.reply}</p>}
          <p className="text-muted-foreground">{proposal.reason}</p>
        </>
      )}
      {!readOnly && steps && <StepProgress steps={steps} />}
      {!readOnly && (
        <div className="flex flex-wrap gap-2">
          {stage === 'generate' && (
            <Button disabled={busy} onClick={() => void change('generate')}>
              生成 AI 方案
            </Button>
          )}
          {stage === 'review' && (
            <>
              <Button disabled={busy} onClick={() => void change('approve')}>
                审核通过
              </Button>
              <Button disabled={busy} onClick={() => void change('reject')} variant="outline">
                退回方案
              </Button>
            </>
          )}
          {stage === 'execute' && (
            <Button disabled={busy} onClick={() => void change('execute')}>
              立刻执行
            </Button>
          )}
          {stage === 'executing' && (lost ?
            <LostPreparation busy={busy} key={lost.review} kind="notification" lost={lost}
              stop={review => void change('stop_preparation', review)} /> :
            <p className="text-muted-foreground">
              等待桌面执行器领取或正在操作平台，请勿重复提交。
            </p>
          )}
          {stage === 'verify' && proposal && (
            <>
              <Button disabled={busy} onClick={() => void change('verify_review')} variant="outline">
                {handover ? '只读核对接管结果' : '重新核验'}
              </Button>
              {canRetry && !handover && <Button disabled={busy} onClick={() => void change('retry_review')} variant="outline">
                重新执行
              </Button>}
            </>
          )}
        </div>
      )}
    </section>
  )
}
