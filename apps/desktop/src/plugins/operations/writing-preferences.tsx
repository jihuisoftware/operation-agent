import {
  Button,
  Codicon,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  formatTimestampMinute,
  Input,
  type PluginContext,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Textarea
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { ScoreOverview } from './article-score'
import { CreativeSettings } from './creative-settings'
import { EditDecisions } from './edit-decisions'
import { PlatformAppIcon } from './platform-app-icon'
import { AdoptedPreferences, RecommendationBasis } from './preference-adoption'
import { dimensions, type StyleValues, type StyleVersion, useWritingPreferences } from './use-writing-preferences'
import { WritingOutcomes } from './writing-outcomes'
import { ReferenceWorks } from './writing-references'

type Model = ReturnType<typeof useWritingPreferences>
const icons = { voice: 'comment', length: 'text-size', headline: 'edit', visual: 'symbol-color' } as const

function History({ model }: { model: Model }) {
  const [chosen, choose] = useState<StyleVersion>()
  const [open, show] = useState(false)
  const history = model.data!.history

  return (
    <>
      <Button disabled={!!model.busy} onClick={() => show(true)} size="sm" variant="ghost">
        <Codicon name="history" /> 历史版本
      </Button>
      <Dialog
        onOpenChange={value => {
          show(value)
          choose(undefined)
        }}
        open={open}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>历史版本</DialogTitle>
            <DialogDescription>恢复时保留当前版本，已写好的文章不变。</DialogDescription>
          </DialogHeader>
          {model.data!.current_reason &&
            <p className="text-sm">当前版本 V{model.data!.revision} · {model.data!.current_reason}</p>}
          <div className="max-h-80 divide-y overflow-y-auto">
            {!history.length && (
              <p className="py-6 text-center text-sm text-muted-foreground">首次保存后可查看历史版本</p>
            )}
            {history.map(item => (
              <button
                aria-pressed={chosen === item}
                className="block w-full cursor-pointer space-y-1 rounded-md p-3 text-left text-sm hover:bg-muted aria-pressed:bg-primary/10"
                key={item.revision}
                onClick={() => choose(item)}
              >
                <span className="flex items-center justify-between gap-3">
                  <strong>
                    {item.revision ? 'V' + item.revision : '初始偏好'} · {item.reason}
                  </strong>
                  {item.time && (
                    <time className="text-xs text-muted-foreground">{formatTimestampMinute(item.time)}</time>
                  )}
                </span>
                <span className="block text-muted-foreground">
                  {item.values.scene ?? '自动判断'} ·{' '}
                  {Object.keys(dimensions)
                    .map(k => item.values[k as keyof StyleValues])
                    .join(' · ')}
                </span>
                {chosen === item && (
                  <span className="block break-words">
                    {[item.values.notes, item.values.avoid && '避开 ' + item.values.avoid].filter(Boolean).join(' · ')}
                  </span>
                )}
              </button>
            ))}
          </div>
          <div className="flex justify-end gap-2">
            <Button
              onClick={() => {
                choose(undefined)
                show(false)
              }}
              variant="ghost"
            >
              关闭
            </Button>
            <Button
              disabled={!chosen || model.dirty || !model.data!.active}
              onClick={() => {
                show(false)
                choose(undefined)
                void model.run('restore', { revision: chosen?.revision })
              }}
            >
              恢复所选版本
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Choices({ model }: { model: Model }) {
  const values = model.values!
  const data = model.data!

  return (
    <div className="space-y-5">
      {data.scenes && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <span className="mr-auto text-sm font-medium">写作场景</span>
            <div className="w-36">
              <Select
                disabled={!!model.busy || !data.active}
                onValueChange={scene => model.edit({ ...values, scene })}
                value={values.scene}
              >
                <SelectTrigger aria-label="写作场景">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {['自动判断', ...Object.keys(data.scenes)].map(scene => (
                    <SelectItem key={scene} value={scene}>
                      {scene}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <p className="text-xs leading-5 text-muted-foreground">
            {data.scenes[values.scene] || '按每篇选题选择写法，日常简短，讲解写清步骤。'}
          </p>
        </div>
      )}
      {(Object.keys(dimensions) as (keyof typeof dimensions)[]).map(key => (
        <fieldset
          aria-label={dimensions[key]}
          className="grid min-w-0 gap-2 @3xl:grid-cols-[4.25rem_1fr] @3xl:items-start"
          key={key}
        >
          <span className="flex items-center gap-2 text-sm font-medium @3xl:pt-1.5">
            <Codicon className="text-muted-foreground" name={icons[key]} />
            {dimensions[key]}
          </span>
          <div className="flex flex-wrap gap-2">
            {data.choices[key].map(option => (
              <button
                aria-pressed={values[key] === option}
                className="cursor-pointer rounded-full border border-foreground/10 px-3 py-1.5 text-xs text-foreground/80 hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring aria-pressed:border-primary/25 aria-pressed:bg-primary/10 aria-pressed:font-medium aria-pressed:text-primary"
                key={option}
                onClick={() => model.edit({ ...values, [key]: option })}
              >
                {option}
              </button>
            ))}
          </div>
        </fieldset>
      ))}
      <ScoreOverview model={model} />
      <ReferenceWorks model={model} />
      <div className="grid gap-4 border-t border-foreground/10 pt-4">
        <label className="grid gap-2 text-sm font-medium">
          我的写作习惯
          <Textarea
            maxLength={240}
            onChange={e => model.edit({ ...values, notes: e.target.value })}
            placeholder="例如，先写一个小细节，像和朋友聊天"
            rows={2}
            value={values.notes}
          />
        </label>
        <label className="grid gap-2 text-sm font-medium">
          避免使用
          <Input
            maxLength={120}
            onChange={e => model.edit({ ...values, avoid: e.target.value })}
            placeholder="例如，家人们、必看、强行提问"
            value={values.avoid}
          />
        </label>
      </div>
    </div>
  )
}

function TryStyle({ model }: { model: Model }) {
  const { sample, data, values } = model

  return (
    <section aria-label="试写预览" className="space-y-4 rounded-xl bg-linear-to-b from-primary/[0.06] to-muted/40 p-5">
      <h3 className="flex items-center gap-2 font-semibold">
        <Codicon className="text-primary" name="edit" />
        试写一段
      </h3>
      <Textarea
        aria-label="试写素材"
        maxLength={300}
        onChange={e => model.type(e.target.value)}
        placeholder={'写一件小事，或留空使用「' + data!.topic + '」'}
        rows={3}
        value={model.seed}
      />
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted-foreground">不存稿 · 不发布</span>
        <Button disabled={model.sceneConflict} onClick={() => void model.run('preview')} size="sm" variant="outline">
          <Codicon name="sparkle" />
          {model.busy === 'preview' ? '试写中…' : sample ? '再写一段' : '试写'}
        </Button>
      </div>
      <div aria-live="polite" className="space-y-3 border-t border-foreground/10 pt-4">
        {sample ? (
          <>
            <h4 className="break-words font-semibold">{sample.title}</h4>
            <p className="whitespace-pre-wrap break-words text-sm leading-7">{sample.body}</p>
          </>
        ) : (
          <>
            <h4 className="text-xs text-muted-foreground">本次写作要求</h4>
            <p className="break-words text-sm leading-6">
              {values!.voice === '跟随计划' ? data!.plan_style || '自然表达' : values!.voice} · {values!.length} ·{' '}
              {values!.headline}
            </p>
            {data!.audience && <p className="break-words text-xs text-muted-foreground">写给 {data!.audience}</p>}
          </>
        )}
      </div>
    </section>
  )
}

function Learning({ model }: { model: Model }) {
  const proposal = model.proposal
  const report = model.data?.outcomes
  const labels = { ...dimensions, notes: '写作习惯', avoid: '避免使用' }

  const changes = (Object.keys(labels) as (keyof typeof labels)[]).filter(
    key => proposal && proposal.values[key] !== model.values![key]
  )

  return (
    <div className="space-y-4">
      {report && <WritingOutcomes disabled={model.dirty || !!model.busy || !model.data?.active || model.creationDirty}
        focus={(sample, focus) => void model.run('edit_focus', { sample, focus })} report={report}
        select={(sample, included) => void model.run('outcome', { sample, included })} />}
      <EditDecisions disabled={model.dirty || !!model.busy || model.creationDirty || !!model.error || !model.data?.active}
        items={model.data?.edit_decisions} key={model.data?.stamp}
        undo={decision => model.run('undo_edit_decision', { decision })} />
      {model.adoption && <AdoptedPreferences adoption={model.adoption} edit={model.edit} labels={labels}
        showBasis={!proposal} values={model.values!} />}
      {proposal && (
        <section className="space-y-2 border-l-2 border-primary/50 pl-3 text-sm" role="status">
          <p className="font-medium">{changes.length ? '建议调整' : '推荐与当前偏好一致'}</p>
          {changes.map(key => (
            <div className="flex items-start gap-2" key={key}>
              <div className="min-w-0 flex-1 break-words">
                <span className="text-xs text-muted-foreground">{labels[key]}</span>
                <p>
                  {model.values![key] || '未设置'} → {proposal.values[key] || '清空'}
                </p>
              </div>
              <Button
                aria-label={'采纳' + labels[key]}
                onClick={() => model.edit({ ...model.values!, [key]: proposal.values[key] }, true)}
                size="sm"
                variant="outline"
              >
                采纳
              </Button>
            </div>
          ))}
          <p className="break-words text-muted-foreground">{proposal.reason}</p>
          <RecommendationBasis basis={proposal.basis} />
        </section>
      )}
      {!model.dirty &&
        model.data!.suggestions.map(idea => (
          <section className="space-y-2 text-sm" key={idea.id}>
            <h3 className="flex items-center gap-2 font-medium">
              <Codicon className="text-primary" name="lightbulb" />
              从改稿中发现
            </h3>
            <p>{idea.evidence}</p>
            {Boolean(idea.sources?.length) && <details className="text-xs text-muted-foreground">
              <summary className="cursor-pointer">查看支持这条建议的作品</summary>
              <ul>{idea.sources?.map((title, i) => <li className="break-words" key={i}>{title}</li>)}</ul>
            </details>}
            <p className="break-words text-muted-foreground">建议调整为「{Object.values(idea.changes).join('、')}」</p>
            <div className="flex gap-2">
              <Button
                disabled={model.dirty}
                onClick={() => void model.run('accept', { suggestion: idea.id })}
                size="sm"
                variant="secondary"
              >
                采纳并保存
              </Button>
              <Button
                disabled={model.dirty}
                onClick={() => void model.run('ignore', { suggestion: idea.id })}
                size="sm"
                variant="ghost"
              >
                忽略
              </Button>
            </div>
          </section>
        ))}
    </div>
  )
}

function StyleHeader({ model }: { model: Model }) {
  const { busy, dirty } = model
  const data = model.data!

  return (
    <header className="flex flex-wrap items-center gap-2 border-b border-foreground/10 px-5 py-3">
      <PlatformAppIcon platform={data.platform} />
      <div className="w-32">
        <Select disabled={!!busy} onValueChange={model.select} value={data.platform}>
          <SelectTrigger aria-label="创作平台">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(data.platforms).map(([id, label]) => (
              <SelectItem key={id} value={id}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <strong className="hidden min-w-0 flex-1 truncate pl-2 text-sm @md:block">{data.topic}</strong>
      <span className="hidden text-xs text-muted-foreground @xl:inline">{data.account_hint}</span>
      <span className="ml-auto text-xs text-muted-foreground">
        {dirty ? '未保存' : data.inherited ? '沿用账号默认' : data.revision ? 'V' + data.revision : '初始偏好'}
      </span>
      {data.can_share && !model.creationDirty && (
        <details className="relative text-xs">
          <summary className="cursor-pointer">账号默认</summary>
          <div className="absolute right-0 z-10 mt-2 w-56 space-y-2 rounded-lg bg-popover p-3 shadow-nous">
            <p className="leading-5">
              共用当前口吻、篇幅、标题、配图和用词。仅影响这个业务下同平台、同账号且未单独设置的主题。
            </p>
            <Button disabled={dirty || !!busy || !data.active} onClick={() => void model.run('share')} size="sm">
              设为账号默认
            </Button>
            {data.has_shared && (
              <Button
                disabled={dirty || !!busy || !data.active}
                onClick={() => void model.run('unshare')}
                size="sm"
                variant="ghost"
              >
                取消共用
              </Button>
            )}
          </div>
        </details>
      )}
      {!model.creationDirty && <History key={data.stamp} model={model} />}
    </header>
  )
}

export function WritingPreferences({ ctx }: { ctx: PluginContext }) {
  const model = useWritingPreferences(ctx)
  const { data, values, busy, dirty, error, notice } = model

  if (!data || !values) {
    return (
      <div className="p-6 text-sm" role="status">
        {error || '读取创作偏好…'}{' '}
        {error && (
          <Button onClick={model.retry} variant="link">
            重试
          </Button>
        )}
      </div>
    )
  }

  const locked = !!busy || !data.active
  const canApply = !locked && !model.sceneConflict

  return (
    <section aria-label="创作偏好" className="@container mx-5 my-5 rounded-xl border border-foreground/10 bg-card">
      <StyleHeader model={model} />
      {data.creation && data.platform === 'xiaohongshu' &&
        <CreativeSettings initial={data.creation} key={data.stamp} model={model} />}
      {error && (
        <p className="px-5 pt-3 text-sm text-destructive" role="alert">
          {error}{' '}
          <Button onClick={model.retry} variant="link">
            重新加载
          </Button>
        </p>
      )}
      <fieldset
        className="grid min-w-0 gap-6 p-5 @2xl:grid-cols-[minmax(0,1.55fr)_minmax(15rem,1fr)]"
        disabled={locked || model.creationDirty}
      >
        <Choices model={model} />
        <div className="min-w-0 space-y-5">
          <TryStyle model={model} />
          <Learning model={model} />
        </div>
      </fieldset>
      <footer className="sticky bottom-0 flex flex-wrap items-center gap-2 rounded-b-xl border-t border-foreground/10 bg-card px-5 py-3">
        <span className="mr-auto text-xs text-muted-foreground basis-full @md:basis-auto" role="status">
          {!data.active ? '当前业务只读' : model.creationDirty ? '请先保存或还原创作策略' : notice || '推荐和试写使用模型额度'}
        </span>
        {dirty && (
          <Button disabled={!!busy} onClick={() => model.edit(data.values)} variant="ghost">
            撤销修改
          </Button>
        )}
        <Button disabled={!canApply || model.creationDirty} onClick={() => void model.run('suggest')} variant="outline">
          <Codicon name="sparkle" />
          {busy === 'suggest' ? '推荐中…' : 'AI 推荐'}
        </Button>
        <Button disabled={!dirty || !canApply} onClick={() => void model.run('save')}>
          {busy === 'save' ? '保存中…' : '保存偏好'}
        </Button>
      </footer>
    </section>
  )
}
