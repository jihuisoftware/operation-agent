import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { sensitiveLessonText } from './lesson-privacy'

export interface AnswerOffer {
  review: string
  day: string
  text?: string
  expired?: boolean
  valid_until?: string
}

export type AnswerOperation = 'site_author' | 'site_remember' | 'site_reuse'
export type SaveAnswer = (action: AnswerOperation, fields: Record<string, unknown>) => Promise<void>

interface Props {
  answer: AnswerOffer
  comment: string
  busy: boolean
  save: SaveAnswer
}

interface FormProps extends Props {
  reuse: boolean
  close: () => void
}

function LocalForm({ answer, comment, reuse, save, busy, close }: FormProps) {
  const [value, setValue] = useState(reuse ? answer.text || '' : '')
  const invalid = sensitiveLessonText(value, 'keyword')

  const submit = () => {
    const fields = { text: value.trim(), confirmed: true }
    close()

    if (reuse) {
      void save('site_reuse', { ...fields, answer_review: answer.review })
    } else {
      void save('site_author', fields)
    }
  }

  return (
    <Dialog
      onOpenChange={open => {
        if (!open) {
          close()
        }
      }}
      open
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{reuse ? '复核本站答复' : '手写回复'}</DialogTitle>
          <DialogDescription>
            只保存到当前评论，不调用模型或发送。请核对事实和适用对象。{reuse ? '修改不会覆盖记住的答复。' : ''}
          </DialogDescription>
        </DialogHeader>
        <blockquote className="max-h-36 overflow-auto whitespace-pre-wrap break-words">{comment}</blockquote>
        {reuse && (
          <p className="text-sm">
            原问题完全一致 · {answer.valid_until ? '有效至 ' + answer.valid_until : '未设到期日'}
          </p>
        )}
        <label className="grid gap-1">
          <span>本条回复</span>
          <textarea
            aria-label="本条回复"
            className="rounded border bg-background p-2"
            maxLength={500}
            onChange={e => setValue(e.target.value)}
            rows={4}
            value={value}
          />
        </label>
        {invalid && <p role="alert">请先移除个人信息、敏感内容和链接。</p>}
        <DialogFooter>
          <Button onClick={close} variant="ghost">
            取消
          </Button>
          <Button disabled={busy || invalid || !value.trim()} onClick={submit}>
            复核并保存到本条
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function LocalReplies(props: Props) {
  const [mode, setMode] = useState<'write' | 'reuse'>()
  const { answer, busy } = props

  return (
    <>
      {answer.expired && <span className="text-sm text-muted-foreground">之前记住的答复已过期。</span>}
      {answer.text && !answer.expired && (
        <Button disabled={busy} onClick={() => setMode('reuse')} size="sm">
          使用本站答复
        </Button>
      )}
      <Button disabled={busy} onClick={() => setMode('write')} size="sm" variant="outline">
        手写回复
      </Button>
      {mode && <LocalForm {...props} close={() => setMode(undefined)} reuse={mode === 'reuse'} />}
    </>
  )
}

interface RememberProps extends Props {
  text: string
}

export function RememberAnswer({ answer, comment, text, save, busy }: RememberProps) {
  const [open, setOpen] = useState(false)
  const [until, setUntil] = useState('')
  const same = answer.text === text
  const changed = !!answer.text && !same
  const current = same && !answer.expired
  const invalid = !!until && until < answer.day

  const submit = () => {
    setOpen(false)
    void save('site_remember', { confirmed: true, answer_review: answer.review, valid_until: until })
  }

  return (
    <>
      <Button
        disabled={busy}
        onClick={() => {
          setUntil(answer.expired ? '' : answer.valid_until || '')
          setOpen(true)
        }}
        size="sm"
        variant="outline"
      >
        {current ? '已记住 · 调整有效期' : answer.text ? '更新本站答复' : '记住本站答复'}
      </Button>
      {open && (
        <Dialog onOpenChange={setOpen} open>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{changed ? '更新本站答复' : '记住本站答复'}</DialogTitle>
              <DialogDescription>
                仅供当前主题、网站和登录账号在收到完全相同的评论时选用。每条仍需人工复核，不授权自动回复。请勿保存个人信息。
              </DialogDescription>
            </DialogHeader>
            <div className="max-h-[45vh] space-y-2 overflow-auto whitespace-pre-wrap break-words text-sm">
              <p>原评论 · {comment}</p>
              {changed && <p>原答复 · {answer.text}</p>}
              <p>已复核 · {text}</p>
            </div>
            <label className="flex flex-wrap items-center gap-2">
              <span>有效至</span>
              <input
                aria-label="有效至"
                className="rounded border bg-background p-2"
                min={answer.day}
                onChange={e => setUntil(e.target.value)}
                type="date"
                value={until}
              />
            </label>
            <p className="text-sm text-muted-foreground">按主题时区计算，留空表示长期有效。可在「本站答复」撤回。</p>
            {invalid && <p role="alert">有效期不能早于本主题今天。</p>}
            <DialogFooter>
              <Button onClick={() => setOpen(false)} variant="ghost">
                取消
              </Button>
              <Button disabled={busy || invalid || (current && until === (answer.valid_until || ''))} onClick={submit}>
                {answer.text ? '确认更新' : '确认记住'}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}
