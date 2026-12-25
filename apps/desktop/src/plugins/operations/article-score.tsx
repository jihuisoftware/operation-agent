import { Button, Codicon, Textarea } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { SavedScore, ScoreOption, useWritingPreferences, WritingArticle } from './use-writing-preferences'

type Model = ReturnType<typeof useWritingPreferences>
interface Props {
  model: Model
  item: WritingArticle
}

const descriptions = ['很不满意', '需要改进', '一般', '满意', '非常满意']

function Stars({ value, select }: { value: number; select: (n: number) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-sm font-medium">文章评分</span>
      <div aria-label="给文章打分" className="flex items-center" role="group">
        {descriptions.map((description, i) => (
          <Button
            aria-label={`${i + 1} 星，${description}`}
            aria-pressed={value === i + 1}
            key={description}
            onClick={() => select(i + 1)}
            size="icon-sm"
            title={description}
            type="button"
            variant="ghost"
          >
            <Codicon
              className={i < value ? 'text-primary' : 'text-muted-foreground'}
              name={i < value ? 'star-full' : 'star-empty'}
              size="1.1rem"
            />
          </Button>
        ))}
      </div>
      <span className="text-xs text-muted-foreground">{value ? descriptions[value - 1] : '点击星星评分'}</span>
    </div>
  )
}

interface ReasonProps {
  options: ScoreOption[]
  tags: string[]
  change: (tags: string[]) => void
  positive: boolean
}

function Reasons({ options, tags, change, positive }: ReasonProps) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="mr-1 text-xs text-muted-foreground">{positive ? '值得保留' : '希望改进'}</span>
      {options.map(option => {
        const key = positive ? option.keep : option.change
        const selected = tags.includes(key)

        const toggle = () => {
          const others = tags.filter(t => t !== option.keep && t !== option.change)
          change(selected ? others : [...others, key])
        }

        return (
          <button
            aria-pressed={selected}
            className="cursor-pointer rounded-full border border-foreground/10 px-2.5 py-1.5 text-xs hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-pressed:border-primary/25 aria-pressed:bg-primary/10 aria-pressed:text-primary"
            key={key}
            onClick={toggle}
            type="button"
          >
            {positive ? option.positive : option.negative}
          </button>
        )
      })}
    </div>
  )
}

function ScoreEditor({ model, item, saved, options }: Props & { saved?: SavedScore; options: ScoreOption[] }) {
  const [draft, setDraft] = useState<SavedScore>()
  const value = draft ?? saved
  const start = (score: number) => setDraft({ score, tags: value?.tags ?? [], note: value?.note ?? '' })

  const changed =
    draft && (draft.score !== saved?.score || draft.note !== saved.note || draft.tags.join() !== saved.tags.join())

  return (
    <fieldset className="min-w-0 space-y-2 text-sm" disabled={!!model.busy || model.dirty || !model.data?.active}>
      <Stars select={start} value={value?.score ?? 0} />
      {draft ? (
        <div className="space-y-3">
          <Reasons change={tags => setDraft({ ...draft, tags })} options={options} positive tags={draft.tags} />
          <Reasons change={tags => setDraft({ ...draft, tags })} options={options} positive={false} tags={draft.tags} />
          <Textarea
            aria-label="评分评语"
            maxLength={160}
            onChange={event => setDraft({ ...draft, note: event.target.value })}
            placeholder="可选，例如，开头的例子很具体，结尾不用再总结一遍。"
            rows={2}
            value={draft.note}
          />
          <p className="text-xs leading-5 text-muted-foreground">
            理由和评语可选。下次写稿时 AI 会参考评分和评语，请勿填写隐私信息。评分不影响审核和发布。
          </p>
          <div className="flex flex-wrap gap-2">
            <Button disabled={!changed} onClick={() => void model.score(item, draft)} size="sm" type="button">
              {model.busy === 'score' ? '正在保存…' : '保存评分'}
            </Button>
            <Button onClick={() => setDraft(undefined)} size="sm" type="button" variant="ghost">
              取消
            </Button>
            {saved && (
              <Button onClick={() => void model.score(item, null)} size="sm" type="button" variant="link">
                撤销评分
              </Button>
            )}
          </div>
        </div>
      ) : (
        saved && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="break-words">
              {options
                .flatMap(o =>
                  saved.tags.includes(o.keep) ? [o.positive] : saved.tags.includes(o.change) ? [o.negative] : []
                )
                .join(' · ')}
            </span>
            {saved.note && <span className="break-all">{saved.note}</span>}
            <Button onClick={() => start(saved.score)} size="sm" type="button" variant="link">
              修改评分
            </Button>
          </div>
        )
      )}
    </fieldset>
  )
}

export function ArticleScore({ model, item }: Props) {
  const saved = model.data?.scores?.[item.id]
  const options = model.data?.score_options

  if (!options) {return null}

  return (
    <ScoreEditor
      item={item}
      key={JSON.stringify([item.id, item.text_key, saved])}
      model={model}
      options={options}
      saved={saved}
    />
  )
}

export function ScoreOverview({ model }: { model: Model }) {
  const data = model.data

  if (!data?.score_summary) {return null}
  const summary = data.score_summary
  const rated = data.articles.filter(item => data.scores?.[item.id])

  return (
    <section aria-label="文章评分记录" className="space-y-2 border-t border-foreground/10 pt-3 text-sm">
      <div className="flex flex-wrap items-baseline gap-2">
        <h3 className="font-medium">文章评分</h3>
        <span className="text-muted-foreground">
          {summary.count ? `${summary.count} 篇 · 平均 ${summary.average?.toFixed(1)} / 5` : '还没有评分'}
        </span>
      </div>
      {(['keep', 'change'] as const).map(
        kind =>
          summary[kind].length > 0 && (
            <p className="text-xs" key={kind}>
              {kind === 'keep' ? '值得保留' : '希望改进'}{' '}
              {summary[kind].map(r => r.label + ' × ' + r.count).join(' · ')}
            </p>
          )
      )}
      <p className="text-xs leading-5 text-muted-foreground">
        在「内容作品」展开全文即可评分。AI 写稿时优先参考同类场景，最多选取 {summary.sample_size} 篇的评分。
      </p>
      {rated.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs text-primary">查看和修改评分</summary>
          {model.dirty && <p className="text-xs text-muted-foreground">请先保存或撤销偏好修改。</p>}
          <div className="max-h-72 divide-y overflow-y-auto">
            {rated.map(item => (
              <div className="py-2" key={item.id}>
                <p className="font-medium">{item.title}</p>
                <ArticleScore item={item} model={model} />
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  )
}
