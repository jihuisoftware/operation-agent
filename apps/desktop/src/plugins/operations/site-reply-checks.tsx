import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  formatTimestamp
} from '@hermes/plugin-sdk'
import { type ReactNode, useState } from 'react'

import { sensitiveLessonText } from './lesson-privacy'
import { canReopen, observationText, type SiteObservation } from './site-observation'

export type CheckOperation = 'site_attempt' | 'site_conclude'
type Submit = (operation: CheckOperation, fields: Record<string, unknown>) => Promise<void>

interface Props {
  busy: boolean
  comment: string
  text: string
  submit: Submit
}

export function ReportAttempt({ busy, comment, text, submit }: Props) {
  const [open, setOpen] = useState(false)

  return (
    <>
      <Button disabled={busy} onClick={() => setOpen(true)} size="sm" variant="outline">
        已尝试回复，转待核对
      </Button>
      {open && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel="确认登记"
          description="只在你已经手动点击发送，且使用了下面的文字时登记。登记后暂停拟稿和复制，等待核对。本次操作不会向网站发送内容。"
          dismissOnConfirm
          onClose={() => setOpen(false)}
          onConfirm={() => submit('site_attempt', { confirmed: true })}
          open
          title="已在网站尝试发送这份回复？"
        >
          <div className="max-h-60 space-y-2 overflow-auto whitespace-pre-wrap break-words">
            <p>原评论 · {comment}</p>
            <p>已复核的回复 · {text}</p>
          </div>
        </ConfirmDialog>
      )}
    </>
  )
}

const outcomes = { replied: '人工核对已回复', not_sent: '人工确认未发出', stop: '未确认，停止处理' }

export interface SiteResult {
  observation?: SiteObservation | null
  at: string
  result: keyof typeof outcomes
  note: string
  reported_at: string
}

interface DecisionProps extends Props {
  at?: string
  observation?: SiteObservation | null
  link?: ReactNode
}

function Observation({ value }: { value?: SiteObservation | null }) {
  if (!value) {
    return null
  }

  return (
    <p className="text-sm">
      网页核对 · {formatTimestamp(value.at)} · {observationText(value)} 请人工核实，勿重复提交。
    </p>
  )
}

export function CheckAttempt({ busy, comment, text, submit, link, at, observation }: DecisionProps) {
  const [open, setOpen] = useState(false)
  const [result, setResult] = useState('')
  const [note, setNote] = useState('')
  const invalid = sensitiveLessonText(note, 'keyword')

  function show() {
    setResult('')
    setNote('')
    setOpen(true)
  }

  return (
    <section aria-label="回复待核对" className="space-y-2">
      <p className="text-sm text-muted-foreground">
        已登记手动尝试{at ? ' · ' + formatTimestamp(at) : ''}。请在网站核对原评论和自己的回复，勿重复提交。
      </p>
      <p className="whitespace-pre-wrap break-words">登记时的回复 · {text}</p>
      <Observation value={observation} />
      <div className="flex flex-wrap gap-2">
        {link}
        <Button disabled={busy} onClick={show} size="sm">
          记录核对结论
        </Button>
      </div>
      {open && (
        <Dialog onOpenChange={setOpen} open>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>核对网站回复</DialogTitle>
              <DialogDescription>只能记录已查证的结果。仍不确定时可以取消并保留待核对，或停止处理。</DialogDescription>
            </DialogHeader>
            <div className="max-h-44 space-y-2 overflow-auto whitespace-pre-wrap break-words">
              <p>原评论 · {comment}</p>
              <p>登记时的回复 · {text}</p>
            </div>
            <label className="grid gap-1">
              <span>核对结果</span>
              <select
                aria-label="核对结果"
                className="rounded border bg-background p-2"
                onChange={event => setResult(event.target.value)}
                value={result}
              >
                <option value="">请选择实际结果</option>
                <option value="replied">我已核对本人回复，办结</option>
                {canReopen(observation) && <option value="not_sent">我已确认未发出，退回草稿复核</option>}
                <option value="stop">无法确认，停止处理且不再回复</option>
              </select>
            </label>
            {result && (
              <p className="text-sm text-muted-foreground">
                {result === 'not_sent'
                  ? '草稿须重新复核，不会自动发送。'
                  : '办结后不能撤销，应用不会把此结论计为平台发送回执。'}
              </p>
            )}
            <label className="grid gap-1">
              <span>核对依据</span>
              <textarea
                aria-label="核对依据"
                className="rounded border bg-background p-2"
                maxLength={300}
                onChange={e => setNote(e.target.value)}
                placeholder="说明在哪里看到什么结果，不要填入个人信息或凭证。"
                value={note}
              />
            </label>
            {invalid && <p role="alert">请移除敏感内容或链接。</p>}
            <DialogFooter>
              <Button onClick={() => setOpen(false)} variant="ghost">
                取消
              </Button>
              <Button
                disabled={busy || !result || !note.trim() || invalid}
                onClick={() => {
                  setOpen(false)
                  void submit('site_conclude', { result, confirmed: true, note: note.trim() })
                }}
              >
                确认结论
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </section>
  )
}

export function SiteResults({ items }: { items?: SiteResult[] }) {
  if (!items?.length) {
    return null
  }

  return (
    <details>
      <summary className="cursor-pointer">网站回复核对记录（{items.length}）</summary>
      <ol className="space-y-2">
        {items.map((item, index) => (
          <li key={item.at + index}>
            <p>
              {outcomes[item.result]} · {formatTimestamp(item.at)}
            </p>
            <Observation value={item.observation} />
            <p className="whitespace-pre-wrap break-words">{item.note}</p>
            <p className="text-sm text-muted-foreground">登记时间 · {formatTimestamp(item.reported_at)}</p>
          </li>
        ))}
      </ol>
    </details>
  )
}
