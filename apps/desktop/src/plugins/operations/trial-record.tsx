import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

export interface TrialDraft {
  id: string
  topic_id: string
  day: string
  title: string
  body: string
  platform: string
  metric?: string
  review_on?: string
  content_id?: string
  trial_started?: string
  publication_url?: string
  revision: number
  measurements?: { day: string; id: string; name: string; value: number; unit: string; definition: string }[]
}
interface Props {
  row: TrialDraft
  change: (action: string, fields: Record<string, string>) => Promise<void>
}

export function TrialRecord({ row, change }: Props) {
  const [url, setUrl] = useState('')
  const [sample, setSample] = useState({ name: '', definition: '', unit: '', day: '', value: '' })
  return (
    <details className="space-y-2 border-t pt-2">
      <summary className="cursor-pointer">
        {row.day} · {row.platform} · {row.title}
      </summary>
      <p className="whitespace-pre-wrap">{row.body}</p>
      <p>
        {row.content_id ? '已进入稿件审核流程' : row.publication_url ? '人工登记发布' : '请人工核实稿件并在平台发布'} ·{' '}
        {row.metric}
        {row.review_on && ' · 复盘 ' + row.review_on}
      </p>
      {!row.content_id &&
        row.trial_started &&
        (row.publication_url ? (
          <div className="space-y-2">
            <p className="break-all text-sm">{row.publication_url}</p>
            {row.measurements?.map(m => (
              <p key={m.id}>
                {m.day} · {m.name} {m.value}
                {m.unit} · {m.definition}
              </p>
            ))}
            <form
              className="flex flex-wrap gap-2"
              onSubmit={e => {
                e.preventDefault()
                void change('measure', sample)
              }}
            >
              {(
                [
                  ['day', '观察日期', 'date'],
                  ['name', '指标名称', 'text'],
                  ['value', '数值', 'number'],
                  ['unit', '单位', 'text'],
                  ['definition', '统计口径', 'text']
                ] as const
              ).map(([key, label, type]) => (
                <label className="flex flex-col gap-1 text-sm" key={key}>
                  {label}
                  <input
                    className="rounded border bg-transparent p-2"
                    type={type}
                    step={type === 'number' ? 'any' : undefined}
                    value={sample[key]}
                    required={key !== 'unit'}
                    maxLength={200}
                    onChange={e => setSample({ ...sample, [key]: e.target.value })}
                  />
                </label>
              ))}
              <Button type="submit" className="self-end">
                登记指标
              </Button>
            </form>
          </div>
        ) : (
          <form
            className="flex flex-wrap gap-2"
            onSubmit={e => {
              e.preventDefault()
              void change('release', { url })
            }}
          >
            <input
              className="min-w-0 flex-1 rounded border bg-transparent p-2"
              aria-label="公开作品链接"
              placeholder="在平台发布后粘贴公开作品链接"
              required
              type="url"
              maxLength={1200}
              value={url}
              onChange={e => setUrl(e.target.value)}
            />
            <Button type="submit">登记已人工发布</Button>
          </form>
        ))}
    </details>
  )
}
