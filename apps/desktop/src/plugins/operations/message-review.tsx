import { Button } from '@hermes/plugin-sdk'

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
export interface Proposal {
  question?:string
  follow_up?:string
  actions: (keyof typeof names)[]
  reply: string
  reason: string
}
interface ReviewProps {
  phoneRecheck?: boolean
  canRetry?: boolean
  stage: FlowState
  proposal?: Proposal
  busy: boolean
  readOnly?: boolean
  change: (operation: string) => Promise<void>
}

export function MessageReview({ canRetry, stage, proposal, busy, readOnly, phoneRecheck, change }: ReviewProps) {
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
          {stage === 'executing' && (
            <p className="text-muted-foreground">
              等待桌面执行器领取或正在操作平台，请勿重复提交。
            </p>
          )}
          {stage === 'verify' && proposal && (
            <>
              <Button disabled={busy} onClick={() => void change('verify_review')} variant="outline">
                {phoneRecheck ? '只读核对接管结果' : '重新核验'}
              </Button>
              {canRetry && !phoneRecheck && <Button disabled={busy} onClick={() => void change('retry_review')} variant="outline">
                重新执行
              </Button>}
            </>
          )}
        </div>
      )}
    </section>
  )
}
