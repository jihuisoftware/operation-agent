import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { Writer } from './controller'
import type { PhoneFeedback } from './review-navigation'

interface Props {
  feedback: PhoneFeedback
  controller: Writer
  refresh: () => void
}

export function PhoneSuggestions({ controller, feedback, refresh }: Props) {
  const [message, setMessage] = useState('')
  const lines = feedback.body.split('\n')

  function jump(number: number) {
    const { draft } = controller.state.get()

    if (draft.archived || draft.origin.content_revision !== feedback.revision || draft.origin.content_id !== feedback.id) {
      setMessage('原稿版本已变化，请重新打开稿件。')

      return
    }

    const found = controller.navigation.go(feedback, number)
    setMessage(found ? '' : '原文已修改或有重复，无法唯一定位。请对照原文手动核对。')
  }

  return <section aria-label="原稿的手机修改建议" className="space-y-2 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-1">
      <h3 className="font-medium">手机修改建议 · {feedback.items.length}</h3>
      <Button onClick={refresh} size="sm" variant="ghost">刷新手机建议</Button>
    </div>
    <p className="text-xs text-muted-foreground">位置对应手机预览时的原稿。定位不会改动文字。</p>
    <ul className="divide-y">
      {feedback.items.map(({ line, reason }, index) => {
        const label = line ? '正文第 ' + line + ' 行' : '标题'
        const original = line ? lines[line - 1] : feedback.title

        return <li className="space-y-1 py-2" key={index}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{reason}</span>
            <Button onClick={() => jump(line)} size="sm" variant="link">定位{label}</Button>
          </div>
          <p className="max-h-32 overflow-auto whitespace-pre-wrap break-words text-muted-foreground">{original}</p>
        </li>
      })}
    </ul>
    {message && <p role="status">{message}</p>}
  </section>
}
