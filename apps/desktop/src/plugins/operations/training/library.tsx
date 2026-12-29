import './library.css'

import { Button, Codicon, Input, Textarea } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { accept, type ExampleDraft, invalidEntry, maxBatch, readFiles, titleOf } from './example-files'
import { isShare, LinkInput, useExampleLink } from './example-link'
import type { Example, Room } from './types'

const labels = { file: '直接导入', training: '训练室', work: '创作偏好' }

interface Props {
  room: Room
  files?: File[]
  choose: (files?: File[]) => void
  visible: boolean
}

function sceneName(scene: string) {
  return scene === '自动判断' ? '通用' : scene
}

function Scene({
  room,
  value,
  change,
  all = false
}: {
  room: Room
  value: string
  change: (value: string) => void
  all?: boolean
}) {
  return (
    <select
      aria-label={all ? '筛选范文场景' : '范文场景'}
      className="tr-select"
      onChange={e => change(e.target.value)}
      value={value}
    >
      {all && <option value="">全部场景</option>}
      {room.data.scenes.map(s => (
        <option key={s} value={s}>
          {sceneName(s)}
        </option>
      ))}
    </select>
  )
}

function libraryItems(room: Room): Example[] {
  const marked = room.data.sessions.flatMap(s =>
    s.versions
      .filter(v => v.reference)
      .map(v => ({
        id: v.id,
        kind: 'training' as const,
        title: v.title,
        body: v.body,
        excerpt: v.body.slice(0, 72),
        scene: s.scene,
        size: Array.from(v.body).length,
        enabled: true,
        structure_only: !!s.article
      }))
  )

  return [...(room.data.library ?? []), ...marked]
}

function ExampleReader({ item, room, close }: { item: Example; room: Room; close: () => void }) {
  const [body, setBody] = useState(item.body)
  const [error, setError] = useState('')
  const [removing, remove] = useState(false)
  const { run, data, busy } = room
  const locked = !!busy || !data.active
  useEffect(() => {
    if (body !== undefined) {
      return
    }

    let live = true
    void room.readExample(item).then(
      result => {
        if (live) {
          setBody(result.body)
          setError('')
        }
      },
      () => {
        if (live) {
          setError('范文已变化或读取失败，请返回后刷新训练室。')
        }
      }
    )

    return () => {
      live = false
    }
  }, [item, room, body])

  async function discard() {
    const ok =
      item.kind === 'training'
        ? await run('reference', { version_id: item.id })
        : await run(item.kind === 'work' ? 'library_remove_work' : 'library_remove', {
            example_id: item.id,
            revision: item.revision
          })

    if (ok) {
      close()
    }
  }

  const start = () => {
    if (item.kind === 'training') {
      room.pick(item.id)
    } else if (item.kind === 'work') {
      void run('import', { article: item.id, content_revision: item.revision })
    } else {
      void run('library_train', { example_id: item.id })
    }
  }

  return (
    <article className="tr-example-reader">
      <div className="tr-library-row">
        <Button disabled={!!busy} onClick={close} size="sm" variant="ghost">
          <Codicon name="arrow-left" />
          返回范文库
        </Button>
        <Button disabled={locked || !body} onClick={start} size="sm">
          {item.kind === 'training' ? '打开训练' : '用这篇练习'}
        </Button>
      </div>
      <h2>{item.title}</h2>
      <p className="tr-hint">
        {labels[item.kind]} · {sceneName(item.scene)} · {item.size} 字{item.structure_only ? ' · 仅参考篇幅和场景' : ''}
      </p>
      <div className="tr-library-row">
        {item.kind === 'file' && (
          <label className="flex items-center gap-2 text-sm">
            <input
              checked={item.enabled}
              disabled={locked}
              onChange={() => void run('library_toggle', { example_id: item.id })}
              type="checkbox"
            />
            写稿时参考
          </label>
        )}
        <Button disabled={locked} onClick={() => remove(true)} size="sm" variant="ghost">
          移出范文库
        </Button>
      </div>
      {removing && (
        <div className="tr-banner">
          {item.kind === 'file' ? '确认删除这份导入的范文？已创建的训练副本会保留。' : '只取消范文标记，保留原文。'}
          <Button disabled={!!busy} onClick={() => remove(false)} size="sm" variant="ghost">
            取消
          </Button>
          <Button disabled={locked} onClick={() => void discard()} size="sm" variant="outline">
            确认移出
          </Button>
        </div>
      )}
      {error ? (
        <p role="alert">{error}</p>
      ) : (
        <p className="whitespace-pre-wrap break-words text-base leading-8">{body ?? '正在读取范文…'}</p>
      )}
    </article>
  )
}

function ImportForm({
  room,
  entries,
  reading,
  pasteLink,
  change,
  close
}: {
  room: Room
  entries: ExampleDraft[]
  reading: boolean
  pasteLink: (text: string) => void
  change: (items: ExampleDraft[]) => void
  close: () => void
}) {
  const [index, select] = useState(0)
  const [enabled, enable] = useState(true)
  const i = Math.min(index, entries.length - 1)
  const row = entries[i]
  const invalid = entries.findIndex(v => !!invalidEntry(v))

  function patch(fields: Partial<ExampleDraft>) {
    change(entries.map((v, n) => (n === i ? { ...v, ...fields } : v)))
  }

  async function save() {
    const ok = await room.run('library_add', {
      enabled,
      entries: entries.map(v => ({ ...v, title: titleOf(v), body: v.body.trim() }))
    })

    if (ok) {
      close()
    }
  }

  return (
    <fieldset className="tr-library-form min-w-0" disabled={reading || !!room.busy || !room.data.active}>
      {entries.length > 1 && (
        <div className="tr-library-row">
          <select
            aria-label="切换待导入文章"
            className="tr-select min-w-0 flex-1"
            onChange={e => select(Number(e.target.value))}
            value={i}
          >
            {entries.map((v, n) => (
              <option key={n} value={n}>
                {n + 1} / {entries.length} · {titleOf(v) || '未命名'}
                {invalidEntry(v) ? '（待检查）' : ''}
              </option>
            ))}
          </select>
          <Button onClick={() => change(entries.filter((_, n) => n !== i))} size="sm" variant="ghost">
            移除此篇
          </Button>
        </div>
      )}
      <div className="tr-library-row">
        <Input
          aria-label="范文标题"
          className="min-w-0 flex-1"
          maxLength={200}
          onChange={e => patch({ title: e.target.value })}
          placeholder="标题（留空取正文首行）"
          value={row.title}
        />
        <Scene change={scene => patch({ scene })} room={room} value={row.scene} />
      </div>
      <Textarea
        aria-label="范文正文"
        onChange={e => patch({ body: e.target.value })}
        onPaste={e => {
          const raw = e.clipboardData.getData('text/plain')

          if (entries.length === 1 && !row.body.trim() && isShare(raw)) {
            e.preventDefault()
            pasteLink(raw)
          }
        }}
        placeholder="在这里粘贴文章或文章链接…"
        rows={8}
        value={row.body}
      />
      <div className="tr-library-row">
        <label className="flex items-center gap-2 text-sm">
          <input checked={enabled} onChange={e => enable(e.target.checked)} type="checkbox" />
          写稿时参考{entries.length > 1 ? '这批范文' : ''}
        </label>
        <span className="tr-hint">{Array.from(row.body).length} / 10,000 字</span>
      </div>
      <p className="tr-hint">
        {enabled
          ? '保存时不调用模型。以后写稿时，模型可能收到标题和开头 220 字，只用于参考写法。'
          : '仅保存到当前平台的范文库，之后可以随时开启参考。'}
      </p>
      {entries.length > maxBatch && <p role="alert">一次最多添加 {maxBatch} 篇，请移除多余文章后分批添加。</p>}
      {invalid >= 0 && (entries.length > 1 || entries[invalid].body.length > 0) && (
        <p className="text-destructive" role="alert">
          第 {invalid + 1} 篇 · {invalidEntry(entries[invalid])}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button onClick={close} size="sm" variant="ghost">
          取消
        </Button>
        <Button disabled={invalid >= 0 || entries.length > maxBatch} onClick={() => void save()}>
          {entries.length > 1 ? '加入 ' + entries.length + ' 篇范文' : '加入范文库'}
        </Button>
      </div>
    </fieldset>
  )
}

export function ExampleLibrary({ room, files, choose, visible }: Props) {
  const { data, busy } = room
  const [selected, open] = useState('')
  const [query, search] = useState('')
  const [scene, filter] = useState('')
  const [entries, setEntries] = useState<ExampleDraft[]>([])
  const [errors, setErrors] = useState<string[]>([])
  const [reading, read] = useState(false)
  const upload = useRef<HTMLInputElement>(null)

  const link = useExampleLink(room, visible && !files?.length && !selected, (title, body) => {
    setErrors([])
    setEntries([{ title: entries[0]?.title.trim() || title, body, scene: entries[0]?.scene || scene || '自动判断' }])
  })

  const locked = !!busy || reading || !data.active
  const all = visible ? libraryItems(room) : []
  const item = all.find(v => v.id === selected)

  const matches = all.filter(
    v => (!scene || scene === v.scene) && v.title.toLowerCase().includes(query.trim().toLowerCase())
  )

  useEffect(() => {
    if (!files?.length) {
      return
    }

    let stopped = false
    read(true)
    open('')
    void readFiles(files, '自动判断').then(result => {
      if (stopped) {
        return
      }

      setErrors(result.errors)

      if (result.entries.length) {
        setEntries(old => [...old.filter(v => v.title.trim() || v.body.trim()), ...result.entries])
      }

      read(false)
      choose(undefined)
    })

    return () => {
      stopped = true
    }
  }, [files, choose])

  function reset() {
    link.change('')
    setEntries([])
    setErrors([])
    open('')
    search('')
    filter('')
  }

  if (!visible) {
    return null
  }

  return (
    <div className="tr-center tr-library">
      <div className="tr-library-inner">
        {item ? (
          <ExampleReader close={() => open('')} item={item} key={item.id + item.revision} room={room} />
        ) : (
          <>
            <div className="tr-library-row">
              <h2>
                范文库 <small>{all.length} 篇</small>
              </h2>
              <div className="flex gap-2">
                {!entries.length && (
                  <Button
                    disabled={locked || !!link.pending}
                    onClick={() => {
                      link.change('')
                      setEntries([{ title: '', body: '', scene: scene || '自动判断' }])
                    }}
                    variant="outline"
                  >
                    粘贴文章
                  </Button>
                )}
                <Button disabled={locked || !!link.pending} onClick={() => upload.current?.click()}>
                  <Codicon name="add" />
                  选择文件
                </Button>
              </div>
              <input
                accept={accept}
                aria-label="导入范文文件"
                hidden
                multiple
                onChange={e => {
                  choose(Array.from(e.currentTarget.files ?? []))
                  e.currentTarget.value = ''
                }}
                ref={upload}
                type="file"
              />
            </div>
            <LinkInput disabled={locked} editing={!!entries.length} link={link} />
            {reading ? <p role="status">正在本地读取文件…</p> : null}
            {errors.length > 0 && (
              <div className="tr-banner" role="alert">
                {errors.map((e, i) => (
                  <p key={i}>{e}</p>
                ))}
              </div>
            )}
            {entries.length > 0 ? (
              <ImportForm
                change={items => {
                  if (link.error || link.offer) {
                    link.change('')
                  }

                  setEntries(items)
                }}
                close={reset}
                entries={entries}
                pasteLink={text => void link.read(text)}
                reading={reading || !!link.pending}
                room={room}
              />
            ) : (
              <>
                <div
                  className="tr-file-area"
                  onDragOver={e => {
                    if (e.dataTransfer.types.some(type => type === 'text/plain' || type === 'text/uri-list')) {
                      e.preventDefault()
                    }
                  }}
                  onDrop={e => {
                    if (e.dataTransfer.files.length) {
                      return
                    }

                    e.preventDefault()

                    if (locked || link.pending) {
                      return
                    }

                    const uri = e.dataTransfer.getData('text/uri-list')
                    const body = e.dataTransfer.getData('text/plain')

                    if (uri || isShare(body)) {
                      void link.read(uri || body)
                    } else if (body.trim()) {
                      link.change('')
                      setEntries([{ title: '', body, scene: scene || '自动判断' }])
                    }
                  }}
                >
                  <Codicon name="folder-library" size="1.35rem" />
                  <strong>把范文或链接拖到这里</strong>
                  <span>支持 TXT、Markdown、Word（.docx） · 每次最多 20 篇</span>
                </div>
                <p className="tr-hint">
                  当前平台的试写和正式写稿会优先参考同类场景，每次最多两篇。独立考试不使用范文。
                </p>
                {all.length > 0 && (
                  <div className="tr-library-row">
                    <Input
                      aria-label="搜索范文"
                      className="min-w-0 flex-1"
                      onChange={e => search(e.target.value)}
                      placeholder="搜索标题"
                      value={query}
                    />
                    <Scene all change={filter} room={room} value={scene} />
                  </div>
                )}
                {matches.map(v => (
                  <button className="tr-example-row" key={v.kind + v.id} onClick={() => open(v.id)} type="button">
                    <strong>{v.title}</strong>
                    <small>
                      {labels[v.kind]} · {sceneName(v.scene)} · {v.size} 字 · {v.enabled ? '用于参考' : '仅保存'}
                    </small>
                    {v.excerpt && <span className="line-clamp-2">{v.excerpt}</span>}
                  </button>
                ))}
                {!matches.length && (
                  <p className="tr-quiet">
                    {all.length ? '没有符合条件的范文' : '还没有范文。也可以在训练稿的「更多」中选择「设为范文」。'}
                  </p>
                )}
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}
