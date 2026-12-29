import { Button, Codicon, Input, Textarea } from '@hermes/plugin-sdk'
import { type ReactNode, type SyntheticEvent, useEffect, useId, useState } from 'react'

import type { Annotation, Room, Session, Version } from './types'

interface Scratch {
  title: string
  body: string
  score: number
  tags: string[]
  note: string
  annotations: Annotation[]
  dimensions: Record<string, number>
  range: string
  explicit: boolean
  next: string
  pending?: Annotation
}
interface Props {
  room: Room
  row: Version
  item: Session
  dirty: (v: boolean) => void
  toolbar: ReactNode
  versions: ReactNode
  lesson?: string
}

function Stars({ score, change, label }: { score: number; change: (n: number) => void; label: string }) {
  return (
    <div aria-label={label} className="flex items-center" role="group">
      {[1, 2, 3, 4, 5].map(n => (
        <Button
          aria-label={label + n + ' 星'}
          aria-pressed={n === score}
          key={n}
          onClick={() => change(n === score ? 0 : n)}
          size="icon-sm"
          type="button"
          variant="ghost"
        >
          <span aria-hidden="true" className={n <= score ? 'tr-star tr-marked' : 'tr-star'}>
            {n <= score ? '★' : '☆'}
          </span>
        </Button>
      ))}
    </div>
  )
}

function initial(row: Version): Scratch {
  const r = row.review

  return {
    title: row.title,
    body: row.body,
    score: r?.score || 0,
    tags: r?.tags || [],
    note: r?.note || '',
    annotations: r?.annotations || [],
    dimensions: r?.dimensions || {},
    range: r?.scope || '当前平台',
    explicit: Boolean(r?.explicit),
    next: ''
  }
}

function withPending(draft: Scratch) {
  const n = draft.pending

  return n?.note.trim() ? [...draft.annotations, { ...n, note: n.note.trim() }] : draft.annotations
}

function AnnotationBox({
  selection,
  change,
  save
}: {
  selection: Annotation
  change: (n?: Annotation) => void
  save: () => void
}) {
  const list = useId()

  return (
    <div className="tr-annotation-box">
      <blockquote className="truncate text-xs text-muted-foreground" title={selection.quote}>
        「{selection.quote}」
      </blockquote>
      <div className="flex items-center gap-1">
        <Input
          aria-label="批注意见"
          list={list}
          maxLength={160}
          onChange={e => change({ ...selection, note: e.target.value })}
          onKeyDown={e => {
            if (e.nativeEvent.isComposing) {return}

            if (e.key === 'Enter' && selection.note.trim()) {
              e.preventDefault()
              save()
            }

            if (e.key === 'Escape') {change()}
          }}
          placeholder="这句怎么改？填好后可直接提交批改"
          value={selection.note}
        />
        <datalist id={list}>
          {['标记喜欢', '删除这段', '重写这段'].map(value => (
            <option key={value} value={value} />
          ))}
        </datalist>
        {selection.note.trim() && (
          <Button onClick={save} size="sm" variant="ghost">
            添加批注
          </Button>
        )}
        <Button aria-label="取消批注" onClick={() => change()} size="icon-xs" variant="ghost">
          <Codicon name="close" />
        </Button>
      </div>
    </div>
  )
}

export function Marking({ room, item, row, dirty, toolbar, versions, lesson }: Props) {
  const { storage, journal, run, data } = room
  const key = journal + ':edit:' + row.id
  const [draft, update] = useState(() => storage.get<Scratch>(key, initial(row)))
  const [editing, edit] = useState(draft.title !== row.title || draft.body !== row.body)
  const selection = draft.pending
  const [action, setAction] = useState('rewrite')
  const changed = draft.title !== row.title || draft.body !== row.body
  useEffect(() => {
    dirty(changed)
  }, [changed, dirty])

  function patch(value: Partial<Scratch>) {
    const next = { ...draft, ...value }
    update(next)
    storage.set(key, next)
  }

  function highlight(event: SyntheticEvent<HTMLTextAreaElement | HTMLInputElement>, field: 'title' | 'body') {
    if (editing) {
      return
    }

    const { selectionStart: start, selectionEnd: end, value } = event.currentTarget

    if (start == null || end == null || start === end) {
      return
    }

    const from = Array.from(value.slice(0, start)).length
    const to = Array.from(value.slice(0, end)).length

    if (selection?.field === field && selection.start === from && selection.end === to) {return}
    patch({
      annotations: withPending(draft),
      pending: { field, start: from, end: to, quote: value.slice(start, end), note: '' }
    })
  }

  function commitSelection() {
    if (selection) {patch({ annotations: withPending(draft), pending: undefined })}
  }

  function markTag(value: string, opposite: string) {
    patch({
      tags: draft.tags.includes(value)
        ? draft.tags.filter(t => t !== value)
        : [...draft.tags.filter(t => t !== opposite), value]
    })
  }

  async function send(action: string) {
    const { title, body, score, tags, note, range, dimensions, next } = draft

    const feedback = {
      score,
      tags,
      note,
      annotations: withPending(draft),
      range,
      dimensions,
      seed: action === 'next' ? next : '',
      explicit: Boolean(draft.explicit && range !== '本篇' && note.trim()),
      scene: item.scene,
      ...(changed ? { edited: { title, body } } : {})
    }

    const ok = await run(action, action === 'edit' ? { title, body } : feedback)

    if (ok) {
      storage.remove(key)

      if (action === 'learn') {
        setAction('rewrite')
        update({ ...draft, annotations: withPending(draft), pending: undefined })
      }

      if (action === 'withdraw') {
        update(initial({ ...row, review: undefined }))
      }
    }
  }

  const invalid = !draft.score || !draft.title.trim() || !draft.body.trim()

  return (
    <>
      <div className="tr-article space-y-3">
        <div className="tr-docbar">
          {versions}
          <Button
            onClick={() => {
              const toggle = !editing
              patch({
                annotations: withPending(draft),
                pending: undefined,
                ...(editing ? { title: row.title, body: row.body } : {})
              })
              edit(toggle)
            }}
            size="sm"
            variant="ghost"
          >
            {editing ? '放弃手改' : '直接编辑'}
          </Button>
          {editing && (
            <Button
              disabled={!changed || !draft.title.trim() || !draft.body.trim()}
              onClick={() => void send('edit')}
              size="sm"
              variant="outline"
            >
              保存新版本
            </Button>
          )}
          {!editing && toolbar}
        </div>
        {lesson && (
          <div className="tr-lesson">
            <span>AI 学习总结</span>
            <p>{lesson}</p>
          </div>
        )}
        <input
          aria-label="训练稿标题"
          className="tr-headline"
          maxLength={200}
          onChange={e => patch({ title: e.target.value })}
          onSelect={e => highlight(e, 'title')}
          readOnly={!editing}
          value={draft.title}
        />
        <textarea
          aria-label="训练稿正文"
          className="tr-body"
          maxLength={10000}
          onChange={e => patch({ body: e.target.value })}
          onSelect={e => highlight(e, 'body')}
          readOnly={!editing}
          rows={editing ? 7 : 1}
          value={draft.body}
        />
        {selection ? (
          <AnnotationBox change={pending => patch({ pending })} save={commitSelection} selection={selection} />
        ) : (
          <div className="tr-hint">
            {draft.body.length} 字 · {editing ? '手改会保留原版' : '选中文字可批注'}
          </div>
        )}
        {draft.annotations.map((n, i) => (
          <div className="tr-annotation" key={i}>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs text-muted-foreground">
                {n.field === 'title' ? '标题' : '正文'} · {n.quote}
              </p>
              {n.note}
            </div>
            <Button
              aria-label={'移除批注' + (i + 1)}
              onClick={() => patch({ annotations: draft.annotations.filter((_, j) => i !== j) })}
              size="icon-xs"
              variant="ghost"
            >
              <Codicon name="close" />
            </Button>
          </div>
        ))}
      </div>
      <div className="tr-feedback">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="tr-label">给这篇打分</h3>
          <Stars change={score => patch({ score })} label="整体评分" score={draft.score} />
          <span className="text-xs text-muted-foreground">
            {['请先选星级', '很不满意', '需要大改', '基本可用', '满意', '非常满意'][draft.score]}
          </span>
        </div>
        <Textarea
          aria-label="批改意见"
          maxLength={160}
          onChange={e => patch({ note: e.target.value })}
          onFocus={() => {
            if (!selection?.note.trim()) {commitSelection()}
          }}
          placeholder="想让 AI 怎么改？例如，开头再短一点，语气自然些。（选填）"
          rows={3}
          value={draft.note}
        />
        {draft.range !== '本篇' && draft.note.trim() && (
          <label className="flex items-center gap-2 text-xs">
            <input checked={draft.explicit} onChange={e => patch({ explicit: e.target.checked })} type="checkbox" />
            将这条整体意见记为明确要求，以后都按它写
          </label>
        )}
        <details className="tr-options">
          <summary>分项评分、标签和适用范围</summary>
          <div className="tr-options-body">
            <div className="flex flex-wrap items-center gap-2">
              <label className="text-xs">
                适用范围{' '}
                <select
                  aria-label="批改适用范围"
                  className="tr-select"
                  onChange={e => patch({ range: e.target.value })}
                  value={draft.range}
                >
                  <option>本篇</option>
                  {item.scene !== '自动判断' && <option>当前场景</option>}
                  <option>当前平台</option>
                </select>
              </label>
              <span className="text-xs text-muted-foreground">修改事实时建议选「本篇」</span>
            </div>
            <div className="mt-2 grid grid-cols-1 gap-x-4 xl:grid-cols-2">
              {data.dimensions.map(label => (
                <div className="flex items-center justify-between text-xs" key={label}>
                  {label}
                  <Stars
                    change={n => {
                      const dimensions = { ...draft.dimensions }

                      if (n) {
                        dimensions[label] = n
                      } else {
                        delete dimensions[label]
                      }

                      patch({ dimensions })
                    }}
                    label={label}
                    score={draft.dimensions[label] || 0}
                  />
                </div>
              ))}
            </div>
            {[true, false].map(positive => (
              <div className="mt-2 flex flex-wrap gap-1" key={String(positive)}>
                {data.tags.map(t => {
                  const code = positive ? t.keep : t.change

                  return (
                    <button
                      aria-pressed={draft.tags.includes(code)}
                      className="tr-version"
                      key={code}
                      onClick={() => markTag(code, positive ? t.change : t.keep)}
                    >
                      {positive ? t.positive : t.negative}
                    </button>
                  )
                })}
              </div>
            ))}
            {row.review && (
              <Button onClick={() => void send('withdraw')} size="sm" variant="ghost">
                撤销批改
              </Button>
            )}
          </div>
        </details>
        {action === 'next' && (
          <Input
            aria-label="下一篇选题"
            maxLength={300}
            onChange={e => patch({ next: e.target.value })}
            placeholder="下一篇写什么？留空由 AI 出题"
            value={draft.next}
          />
        )}
        <div className="tr-submit-row">
          <label className="flex items-center gap-2 text-sm">
            提交后
            <select
              aria-label="提交后的操作"
              className="tr-select"
              onChange={e => setAction(e.target.value)}
              value={action}
            >
              <option value="rewrite">AI 改写这篇</option>
              <option value="next">AI 写下一篇</option>
              <option value="learn">仅总结意见</option>
            </select>
          </label>
          <Button disabled={invalid} onClick={() => void send(action)}>
            提交批改
          </Button>
        </div>
        <p className="tr-hint">文章和批改会发给已配置的模型。后续写稿可参考本次意见和高分试写稿；不想跨篇使用时，请将适用范围选为「本篇」。</p>
      </div>
    </>
  )
}
