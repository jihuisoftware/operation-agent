import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { AssetImage } from '../asset-image'
import { OrderedPictures } from '../ordered-pictures'

import type { Room, Session, Version } from './types'

interface SubmitProps {
  room: Room
  item: Session
  row: Version
  close: () => void
}

interface CoverProps {
  room: Room
  item: Session
  cover: string
  update: (id: string) => void
}

function LegacyCover({ room, item, cover, update }: CoverProps) {
  const { data } = room

  return <>
    <label className="tr-input-label">
      授权封面
      <select
        className="tr-select"
        disabled={!!item.card?.asset_id}
        onChange={e => update(e.target.value)}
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
  </>
}

function useSelection(room: Room, item: Session) {
  const { data } = room
  const gallery = data.image_limit === 18
  const locked = item.card?.asset_id
  const choices = new Map(data.images.map(image => [image.id, image.edition]))

  const [images, setImages] = useState(() => {
    const ordered = Array.from(new Set([...(item.assets ?? []), ...(locked ? [locked] : [])]))
    const cover = locked || ordered.find(key => choices.has(key))
    const initial = gallery ? ordered : cover ? [cover] : []

    return initial.map(id => ({ id, edition: choices.get(id) }))
  })

  function update(ids: string[]) {
    const previous = new Map(images.map(image => [image.id, image]))
    setImages(ids.map(id => previous.get(id) ?? { id, edition: choices.get(id) }))
  }

  const stale = gallery && images.some(image => !image.edition || choices.get(image.id) !== image.edition)
  const ids = images.map(image => image.id)
  const valid = !stale && ids.length > 0 && ids.length <= (gallery ? 18 : 1) && (!locked || ids.includes(locked))

  return { gallery, stale, valid, ids, update, fields: gallery ? { images } : { cover: ids[0] } }
}

export function Submit({ room, item, row, close }: SubmitProps) {
  const { data, run } = room
  const [source, setSource] = useState('')
  const [confirmed, confirm] = useState(false)
  const links = Object.keys(item.links)
  const selection = useSelection(room, item)
  const ready = selection.valid && Boolean(source || links.length)

  function update(ids: string[]) {
    selection.update(ids)
    confirm(false)
  }

  async function submit() {
    const action = selection.gallery ? 'submit_images' : 'submit'
    const ok = await run(action, { version_id: row.id, ...selection.fields, source, confirmed })

    if (ok) { close() }
    else { confirm(false) }
  }

  return <fieldset aria-label="核对送审稿" className="tr-submit min-w-0 space-y-3" disabled={Boolean(room.busy)}>
    <h3 className="font-medium">提交第 {item.versions.indexOf(row) + 1} 版 · {row.title}</h3>
    <p className="whitespace-pre-wrap break-words text-sm">{row.body}</p>
    <p className="text-xs">只会创建一篇新的待审核稿件。不会修改原稿、排期或发布。</p>
    {links.map(id => (
      <p className="text-xs" key={id}>
        {item.card?.primary_id === id ? '仅作写法参考' : '依据'} · {data.sources.find(s => s.id === id)?.title || '原稿引用资料'}
      </p>
    ))}
    {!item.card && <label className="tr-input-label">
      引用来源
      <select className="tr-select" onChange={e => { setSource(e.target.value); confirm(false) }} value={source}>
        <option value="">{links.length ? '沿用原有来源' : '请选择相符的公开资料'}</option>
        {data.sources.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}
      </select>
    </label>}
    {selection.gallery ? <>
      <p className="text-sm">送审配图 · 最多 18 张，按序号逐张核对。</p>
      <OrderedPictures choices={data.images} ctx={room.ctx} ids={selection.ids} limit={data.image_limit} locked={item.card?.asset_id} onChange={update} />
    </> : <LegacyCover cover={selection.ids[0] || ''} item={item} room={room} update={id => update(id ? [id] : [])} />}
    {selection.stale && <p role="alert">图片或授权已变化，请移除失效图片或重新核对素材后再送审。</p>}
    {!ready && <p className="text-xs text-muted-foreground">缺少资料或图片时，先在「运营资料」中补齐，训练记录会保留。</p>}
    <label className="flex items-center gap-2">
      <input checked={confirmed && ready} disabled={!ready} onChange={e => confirm(e.target.checked)} type="checkbox" />
      {selection.gallery ? '我已核对事实、来源、全部图片授权和排列顺序' : '我已核对当前版本的事实、来源和封面'}
    </label>
    <div className="flex gap-2">
      <Button disabled={!confirmed || !ready} onClick={() => void submit()}>确认提交待审核</Button>
      <Button onClick={close} variant="ghost">取消</Button>
    </div>
  </fieldset>
}
