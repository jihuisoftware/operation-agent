import {
  Button,
  Codicon,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Input,
  type PluginContext
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { ArticleScore } from './article-score'
import { type Rating, useWritingPreferences, type WritingArticle } from './use-writing-preferences'

type Model = ReturnType<typeof useWritingPreferences>
const labels: Record<Rating, string> = { like: '喜欢这种写法', dislike: '不像我', reference: '设为范文' }

function Actions({ model, item }: { model: Model; item: WritingArticle }) {
  const selected = model.data?.feedback[item.id]?.rating
  const disabled = !!model.busy || !model.data?.active || model.dirty

  if (item.unavailable) {
    const score = model.data?.scores?.[item.id]

    return (
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>{item.unavailable}</p>
        <div className="flex flex-wrap items-center gap-2">
          {selected && (
            <Button disabled={disabled} onClick={() => void model.rate(item, selected)} size="sm" variant="link">
              {selected === 'reference' ? '移除范文' : '撤销写法反馈'}
            </Button>
          )}
          {score && (
            <Button disabled={disabled} onClick={() => void model.score(item, null)} size="sm" variant="link">
              撤销评分（{score.score} 星）
            </Button>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-wrap gap-1">
      {(Object.keys(labels) as Rating[]).map(rating => (
        <Button
          aria-pressed={selected === rating}
          disabled={disabled}
          key={rating}
          onClick={() => void model.rate(item, rating)}
          size="sm"
          variant={selected === rating ? 'secondary' : 'ghost'}
        >
          {rating === 'reference' && selected === rating ? '移除范文' : labels[rating]}
        </Button>
      ))}
    </div>
  )
}

export function ReferenceWorks({ model }: { model: Model }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const feedback = model.data?.feedback ?? {}
  const works = model.data?.articles ?? []
  const selected = works.filter(item => feedback[item.id]?.rating === 'reference')
  const results = works.filter(item => item.title.includes(query.trim()))

  return (
    <section className="space-y-2 border-t border-foreground/10 pt-3">
      <div className="flex items-center gap-2">
        <h3 className="mr-auto text-sm font-medium">参考范文 · {selected.length}</h3>
        <Button disabled={model.dirty || !!model.busy} onClick={() => setOpen(true)} size="sm" variant="outline">
          <Codicon name="add" />
          从作品中选
        </Button>
      </div>
      {model.dirty && <p className="text-xs text-muted-foreground">保存偏好后可管理范文</p>}
      {selected.map(row => (
        <div className="flex items-center gap-2 text-sm" key={row.id}>
          <span className="min-w-0 flex-1 truncate">{row.title}</span>
          <span className="text-xs text-muted-foreground">{row.unavailable ? '暂停参考' : row.scene}</span>
          <Button
            aria-label={'移除范文 ' + row.title}
            disabled={!!model.busy || !model.data?.active || model.dirty}
            onClick={() => void model.rate(row, 'reference')}
            size="sm"
            variant="ghost"
          >
            <Codicon name="close" />
          </Button>
        </div>
      ))}
      <Dialog onOpenChange={setOpen} open={open}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>选择参考范文</DialogTitle>
            <DialogDescription>写稿时最多参考两篇的标题和开头，学习语气和结构。再次点击可取消。</DialogDescription>
          </DialogHeader>
          <Input
            aria-label="搜索作品"
            onChange={e => setQuery(e.target.value)}
            placeholder="搜索最近 50 篇作品"
            value={query}
          />
          {model.error && (
            <p className="text-sm text-destructive" role="alert">
              {model.error}
            </p>
          )}
          <div className="max-h-[50vh] divide-y overflow-auto">
            {results.map(item => (
              <div className="space-y-1 py-3" key={item.id}>
                <p className="break-words text-sm font-medium">{item.title}</p>
                <p className="text-xs text-muted-foreground">
                  {item.structure_only ? '含分析数据，仅参考篇幅和场景' : item.scene} · {item.length} 字
                </p>
                <Actions item={item} model={model} />
              </div>
            ))}
            {!results.length && (
              <p className="py-6 text-center text-sm text-muted-foreground">
                {query ? '没有找到匹配的作品' : '还没有可选作品，先完成一篇稿件吧。'}
              </p>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </section>
  )
}

interface FeedbackProps {
  ctx: PluginContext
  article: string
  revision: string
  platform?: string
  generated?: boolean
}

function ArticleFeedback({ ctx, article, revision, platform }: FeedbackProps) {
  const model = useWritingPreferences(ctx, article, platform)
  const item = model.data?.articles?.find(row => row.id === article && row.revision === revision)

  if (model.error && !model.data) {
    return (
      <p role="alert">
        {model.error}{' '}
        <Button onClick={model.retry} variant="link">
          重试
        </Button>
      </p>
    )
  }

  if (!model.data) {
    return <span role="status">正在读取…</span>
  }

  if (!item) {
    return <p>请在对应账号下打开最新稿件。</p>
  }

  return (
    <div className="space-y-2">
      {!item.unavailable && <ArticleScore item={item} model={model} />}
      {model.error && (
        <p className="text-sm text-destructive" role="alert">
          {model.error}{' '}
          <Button onClick={model.retry} variant="link">
            重新加载
          </Button>
        </p>
      )}
      <Actions item={item} model={model} />
      <span className="text-xs text-muted-foreground" role="status">
        {model.notice ||
          (!item.unavailable && (item.structure_only ? '含分析数据，仅参考篇幅和场景' : '设为范文后，写稿时可参考标题和开头。'))}
      </span>
    </div>
  )
}

export function WritingFeedback(props: FeedbackProps) {
  const [open, setOpen] = useState(false)

  if (props.generated) {return <ArticleFeedback {...props} />}

  return (
    <details className="space-y-2 text-sm" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-muted-foreground">文章评分、写法反馈与范文</summary>
      {open && <ArticleFeedback {...props} />}
    </details>
  )
}
