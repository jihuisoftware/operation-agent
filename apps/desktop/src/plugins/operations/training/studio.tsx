import {
  Button,
  Codicon,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Input,
  Textarea
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { AssetImage } from '../asset-image'

import { Marking } from './marking'
import { CardSummary, SelectionPreview, sourceRequest, TrainingEvidence } from './selection-preview'
import { findVersion, type Room, type Session, type Version } from './types'
import { useExerciseInput } from './use-exercise-input'
import { WebCandidate } from './web-candidate'

function startLabel(paste: boolean, seed: string) {
  return paste ? '保存到训练室' : seed.trim() ? '开始试写' : 'AI 自主出题'
}

export function NewExercise({ room }: { room: Room }) {
  const { data, run, storage, journal } = room
  const { mode, seed, sources, setSources, selectMode, update, chooseTopic, clear } = useExerciseInput(room)
  const [title, setTitle] = useState<string>(() => storage.get(journal + ':title', ''))
  const card = data.proposal?.card
  const [scene, setScene] = useState(card?.scene ?? data.scenes[0])
  const [focus, setFocus] = useState('开头')
  const [count, setCount] = useState(1)
  const paste = mode === '粘贴文章'

  const create = async () => {
    const ok = await (paste
      ? run('paste', { title, body: seed, scene })
      : run(data.proposal ? 'topic_trial' : 'generate', {
        mode, seed, scene, focus, count, ...sourceRequest(data, sources),
        ...(data.proposal && { proposal: data.proposal.reference })
      }))

    if (ok) {
      clear()

      if (paste) {
        storage.remove(journal + ':title')
      }
    }
  }

  return (
    <div className="tr-start">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2>{paste ? '粘贴要批改的文章' : '想写点什么？'}</h2>
        <select aria-label="训练方式" className="tr-select" onChange={e => selectMode(e.target.value)} value={mode}>
          {['自由试写', '专项训练', ...(card ? [] : ['独立考试']), ...(data.selection ? [] : ['粘贴文章'])].map(name => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </div>
      {data.selection && <SelectionPreview card={card} ids={sources} proposal={data.proposal?.title}
        remove={id => setSources(sources.filter(key => key !== id))} selection={data.selection} />}
      {mode === '独立考试' && (
        <p className="tr-banner">AI 使用已确认的写作记忆和当前偏好。批改前隐藏总结，不提供以前的批改原文。</p>
      )}
      {paste && (
        <Input
          aria-label="文章标题"
          maxLength={200}
          onChange={e => {
            setTitle(e.target.value)
            storage.set(journal + ':title', e.target.value)
          }}
          placeholder="文章标题"
          value={title}
        />
      )}
      <div className="tr-paper">
        <Textarea
          aria-label={paste ? '文章正文' : '试写要求'}
          maxLength={paste ? 10000 : 800}
          onChange={e => update(e.target.value)}
          placeholder={
            paste ? '粘贴需要批改或收藏的内容…' : '例如，写一篇下班后给自己做晚饭的帖子。从一个具体动作写起，少讲道理。'
          }
          rows={paste ? 12 : 7}
          value={seed}
        />
        <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
          <span>{paste ? '仅保存训练副本' : '不填写要求时，AI 会根据主题自主出题'}</span>
          {seed.length} 字
        </div>
      </div>
      <details className="tr-options" key={mode} open={mode === '专项训练'}>
        <summary>{paste ? '写作场景' : '选题、资料与写作设置'}</summary>
        <div className="tr-options-body">
          {!paste && !card && <SourceChoices chooseTopic={chooseTopic} data={data} setSources={setSources} sources={sources} />}
          <div className="flex flex-wrap items-center gap-3">
            <label className="tr-input-label">
              写作场景
              <select className="tr-select" disabled={!!card} onChange={e => setScene(e.target.value)} value={scene}>
                {data.scenes.map(s => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            {mode === '专项训练' && (
              <label className="tr-input-label">
                专项
                <select className="tr-select" onChange={e => setFocus(e.target.value)} value={focus}>
                  {data.dimensions.map(s => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
            )}
            {!paste && (
              <label className="tr-input-label">
                创作版本
                <select className="tr-select" onChange={e => setCount(Number(e.target.value))} value={count}>
                  {[1, 2, 3].map(n => (
                    <option key={n} value={n}>
                      {n} 版
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        </div>
      </details>
      <StartExercise count={sources.length} create={create} fromLibrary={Boolean(data.selection)} paste={paste}
        seed={seed} title={title} />
    </div>
  )
}

interface StartProps {
  count: number
  create: () => Promise<void>
  fromLibrary: boolean
  paste: boolean
  seed: string
  title: string
}

function StartExercise({ count, create, fromLibrary, paste, seed, title }: StartProps) {
  const disabled = paste ? !title.trim() || !seed.trim() : fromLibrary && !count

  return (
    <div className="tr-footer">
      <p className="max-w-sm text-xs leading-5 text-muted-foreground">
        {!paste && count > 0 && <span>本轮引用 {count} 条资料。</span>}
        {paste ? '可直接手改、评分或设为范文。' : '生成和批改会使用已配置的模型额度，请勿填写隐私或凭据。'}
      </p>
      <Button disabled={disabled} onClick={() => void create()}>
        <Codicon name={paste ? 'save' : 'sparkle'} />
        {startLabel(paste, seed)}
      </Button>
    </div>
  )
}

function Submit({ room, item, row, close }: { room: Room; item: Session; row: Version; close: () => void }) {
  const { data, run } = room
  const [source, setSource] = useState('')
  const [cover, setCover] = useState(item.card?.asset_id || item.assets?.find(id => data.images.some(img => img.id === id)) || '')
  const [confirmed, confirm] = useState(false)
  const links = Object.keys(item.links)

  return (
    <section className="tr-submit space-y-3">
      <h3 className="font-medium">
        提交第 {item.versions.indexOf(row) + 1} 版 · {row.title}
      </h3>
      <p className="text-xs">只会创建一篇新的正式稿件。不会修改原稿、排期或发布。</p>
      {links.map(id => (
        <p className="text-xs" key={id}>
          {item.card?.primary_id === id ? '仅作写法参考' : '依据'} · {data.sources.find(s => s.id === id)?.title || '原稿引用资料'}
        </p>
      ))}
      {!item.card && <label className="tr-input-label">
        引用来源
        <select
          className="tr-select"
          onChange={e => {
            setSource(e.target.value)
            confirm(false)
          }}
          value={source}
        >
          <option value="">{links.length ? '沿用原有来源' : '请选择相符的公开资料'}</option>
          {data.sources.map(s => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </select>
      </label>}
      <label className="tr-input-label">
        授权封面
        <select
          className="tr-select"
          disabled={!!item.card?.asset_id}
          onChange={e => {
            setCover(e.target.value)
            confirm(false)
          }}
          value={cover}
        >
          <option value="">选择授权图片</option>
          {item.card?.asset_id && !data.images.some(image => image.id === cover) && <option value={cover}>本篇确认的实拍图</option>}
          {data.images.map(i => (
            <option key={i.id} value={i.id}>
              {i.name}
            </option>
          ))}
        </select>
      </label>
      {cover && (
        <div className="max-w-32">
          <AssetImage ctx={room.ctx} id={cover} />
        </div>
      )}
      {(!cover || (!source && !links.length)) && (
        <p className="text-xs text-muted-foreground">缺少资料或图片时，先在「运营资料」中补齐，训练记录会保留。</p>
      )}
      <label className="flex items-center gap-2">
        <input checked={confirmed} onChange={e => confirm(e.target.checked)} type="checkbox" />
        我已核对当前版本的事实、来源和封面
      </label>
      <div className="flex gap-2">
        <Button
          disabled={!confirmed || !cover || (!source && !links.length)}
          onClick={() =>
            void run('submit', { version_id: row.id, cover, source, confirmed }).then(ok => {
              if (ok) {
                close()
              }
            })
          }
        >
          确认提交待审核
        </Button>
        <Button onClick={close} variant="ghost">
          取消
        </Button>
      </div>
    </section>
  )
}

function Compare({ item, row }: { item: Session; row: Version }) {
  const [other, setOther] = useState(row.parent || item.versions.find(v => v.id !== row.id)!.id)
  const before = item.versions.find(v => v.id === other)!

  function lines(a: Version, b: Version, style: string) {
    const common = new Set(b.body.split('\n'))

    return (
      <div className="space-y-2">
        <h4 className="font-medium">{a.title}</h4>
        {a.body.split('\n').map((line, i) => (
          <p className={common.has(line) ? '' : style} key={i}>
            {line}
          </p>
        ))}
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <label>
        对照版本{' '}
        <select className="tr-select" onChange={e => setOther(e.target.value)} value={other}>
          {item.versions.map(
            (v, i) =>
              v.id !== row.id && (
                <option key={v.id} value={v.id}>
                  {item.best === v.id ? '✓ ' : ''}第 {i + 1} 版 · {v.kind}
                </option>
              )
          )}
        </select>
      </label>
      <div className="tr-compare">
        <div>
          <small>对照稿 · 原段落</small>
          {lines(before, row, 'tr-minus')}
        </div>
        <div>
          <small>当前稿 · 新段落</small>
          {lines(row, before, 'tr-plus')}
        </div>
      </div>
    </div>
  )
}

interface ExerciseProps {
  room: Room
  item: Session
  row: Version
}

function MoreActions({ room, item, row, changed, remove }: ExerciseProps & { changed: boolean; remove: () => void }) {
  const { run } = room

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button aria-label="更多操作" size="sm" variant="ghost">
          更多
          <Codicon name="chevron-down" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {room.data.platform !== 'xiaohongshu' && !room.data.website && <DropdownMenuItem disabled>此平台仅支持训练</DropdownMenuItem>}
        <DropdownMenuItem disabled={changed} onSelect={() => void run('retry')}>
          按原要求重新生成
        </DropdownMenuItem>
        <DropdownMenuItem disabled={changed} onSelect={() => void run('generate', { mode: '同题重写' })}>
          同题换个角度写
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        {item.versions.length > 1 && (
          <DropdownMenuItem onSelect={() => void run('best')}>
            {item.best === row.id ? '取消偏好版本' : '我更喜欢这一版'}
          </DropdownMenuItem>
        )}
        <DropdownMenuItem onSelect={() => void run('favorite')}>
          {row.favorite ? '取消收藏' : '收藏本版'}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void run('reference')}>
          {row.reference ? '取消范文' : '设为范文'}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={remove}>删除这次训练</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function VersionPicker({
  room,
  item,
  row,
  compare,
  show
}: ExerciseProps & { compare: boolean; show: (open: boolean) => void }) {
  if (item.versions.length === 1)
    {return (
      <span className="mr-auto text-xs text-muted-foreground">
        {item.mode}
        {item.focus ? ' · ' + item.focus : ''}
      </span>
    )}

  return (
    <div className="mr-auto flex items-center gap-1">
      <select aria-label="切换文章版本" className="tr-select" onChange={e => room.pick(e.target.value)} value={row.id}>
        {item.versions.map((v, i) => (
          <option key={v.id} value={v.id}>
            第 {i + 1} 版 · {v.kind}
            {item.best === v.id ? ' · 偏好' : ''}
            {v.review ? ' · ' + v.review.score + ' 星' : ''}
          </option>
        ))}
      </select>
      <Button onClick={() => show(!compare)} size="sm" variant="link">
        {compare ? '收起对比' : '版本对比'}
      </Button>
    </div>
  )
}

export function Exercise({ room, item, row }: ExerciseProps) {
  const { run, data } = room
  const [compare, show] = useState(false)
  const [submit, setSubmit] = useState(false)
  const [remove, ask] = useState(false)
  const [changed, dirty] = useState(false)
  const origin = findVersion(data, row.parent || item.from_version || '')
  const review = row.review ?? origin?.row.review
  const lesson = item.mode === '独立考试' && !row.review ? undefined : review?.summary

  const toolbar = (
    <>
      {row.handoff ? (
        <Button onClick={() => room.openReview(row.handoff!)} size="sm" variant="outline">
          查看待审核稿
        </Button>
      ) : (
        data.platform === 'xiaohongshu' && (
          <Button disabled={changed} onClick={() => setSubmit(true)} size="sm" variant="outline">
            送去审核
          </Button>
        )
      )}
      <MoreActions changed={changed} item={item} remove={() => ask(true)} room={room} row={row} />
    </>
  )

  return (
    <div className="space-y-4">
      {remove && (
        <div className="tr-banner">
          删除这次训练的所有版本、批注和学习依据？已送审稿件不受影响。
          <Button onClick={() => ask(false)} size="sm" variant="ghost">
            取消
          </Button>
          <Button onClick={() => void run('delete', { confirm: true })} size="sm" variant="outline">
            确认删除
          </Button>
        </div>
      )}
      {item.card && <CardSummary card={item.card} />}
      <TrainingEvidence id={row.id} key={data.stamp} links={item.links} room={room} />
      <WebCandidate changed={changed} item={item} key={'web:' + data.stamp} room={room} row={row} />
      {submit && !changed && !row.handoff && (
        <Submit close={() => setSubmit(false)} item={item} room={room} row={row} />
      )}
      {compare && <Compare item={item} row={row} />}
      <fieldset className="min-w-0" disabled={remove || submit}>
        <Marking
          dirty={dirty}
          item={item}
          key={JSON.stringify([row.id, row.review?.summary, row.review?.learned, row.review?.score])}
          lesson={lesson}
          room={room}
          row={row}
          toolbar={toolbar}
          versions={<VersionPicker compare={compare} item={item} room={room} row={row} show={show} />}
        />
      </fieldset>
      {changed && <p className="tr-hint">请先保存手改或提交批改，再把文章送审。</p>}
    </div>
  )
}

interface ChoicesProps {
  data: Room['data']
  sources: string[]
  setSources: (sources:string[]) => void
  chooseTopic: (seed:string, sources:string[]) => void
}

function SourceChoices({data, sources, setSources, chooseTopic}: ChoicesProps) {
  return <>
    <div className="tr-source-options">
      <Topics choose={chooseTopic} data={data} />
      <label className="tr-input-label">
        采集资料
        <select
          aria-label="采集资料"
          className="tr-select"
          onChange={e => {
            if (e.target.value && sources.length < 10) {
              setSources([...new Set([...sources, e.target.value])])
            }
          }}
          value=""
        >
          <option value="">{data.sources.length ? '添加引用资料' : '暂无可用资料'}</option>
          {data.sources.map(s => (
            <option disabled={sources.includes(s.id) || sources.length >= 10} key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </select>
      </label>
    </div>
    {sources.length > 0 && (
      <div className="flex flex-wrap gap-1">
        {sources.map(id => (
          <button className="tr-pill" key={id} onClick={() => setSources(sources.filter(s => s !== id))}>
            {data.sources.find(s => s.id === id)?.title} ×
          </button>
        ))}
      </div>
    )}
  </>
}

function Topics({ data, choose }: { data: Room['data']; choose: (title:string, sources:string[]) => void }) {
  return (
    <label className="tr-input-label">
      已有选题
      <select
        aria-label="已有选题"
        className="tr-select"
        onChange={e => {
          const t = e.target.value && data.topics[Number(e.target.value)]

          if (t) {
            choose(t.title, t.sources)
          }
        }}
        value=""
      >
        <option value="">{data.topics.length ? '选择今天的选题' : '暂无今日选题'}</option>
        {data.topics.map((t, i) => (
          <option key={i} value={i}>
            {t.title}
          </option>
        ))}
      </select>
    </label>
  )
}
