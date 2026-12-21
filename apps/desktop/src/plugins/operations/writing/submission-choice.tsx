import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { SubmissionTarget } from './types'

interface Props {
  target: SubmissionTarget
  busy: boolean
  submit: (mode: 'new' | 'update') => void
  cancel: () => void
}

function reason(target: SubmissionTarget) {
  if (target.state === 'missing') {return '原文章已删除。草稿已保留，可以作为新文章提交审核。'}

  if (target.state === 'changed') {
    return `原文章《${target.title}》已变化。更新会覆盖当前版本并取消旧排期，其他草稿不受影响。`
  }

  return '更新原文章将替换原稿文字并取消旧排期。另存为新文章可保留原稿和建议。'
}

export function SubmissionChoice({ target, busy, submit, cancel }: Props) {
  const [acknowledged, setAcknowledged] = useState(false)
  const feedback = target.feedback

  return (
    <section aria-label="选择提交方式" className="space-y-2 bg-muted px-4 py-3 text-sm">
      <p role="alert">{reason(target)}</p>
      {feedback && (
        <>
          <p className="font-medium">原稿有 {feedback.items.length} 条手机建议，请对照本次修改核对。更新后新文字需重新审核。</p>
          <ul className="max-h-48 divide-y overflow-y-auto">
            {feedback.items.map((item, index) => <li className="py-2" key={index}>
              <p>{item.line ? '正文第 ' + item.line + ' 行' : '标题'} · {item.reason}</p>
              <p className="whitespace-pre-wrap break-words text-muted-foreground">{item.original}</p>
            </li>)}
          </ul>
          <label className="flex items-center gap-2">
            <input checked={acknowledged} disabled={busy} onChange={event => setAcknowledged(event.target.checked)} type="checkbox" />
            已核对原稿上的手机建议
          </label>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => submit('new')}>作为新文章提交</Button>
        {target.state !== 'missing' && (
          <Button disabled={busy || (!!feedback && !acknowledged)} onClick={() => submit('update')} variant="outline">
            确认更新原文章
          </Button>
        )}
        <Button disabled={busy} onClick={cancel} variant="ghost">继续编辑</Button>
      </div>
    </section>
  )
}
