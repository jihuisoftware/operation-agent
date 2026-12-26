import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { observationText } from '../draft-observation'

import type { Room, Session, Version, Website } from './types'

interface Props {
  room: Room
  item: Session
  row: Version
  changed: boolean
}

function Confirmation({ room, item, row, site, close }: Omit<Props, 'changed'> & {
  site: Website
  close: () => void
}) {
  const [source, choose] = useState('')
  const [confirmed, confirm] = useState(false)
  const linked = Object.keys(item.links).length
  const extra = room.data.sources.find(s => s.id === source)

  function prepare() {
    const fields = linked ? {} : { source, source_signature:extra?.signature }
    void room.run('prepare_web', { ...fields, version_id:row.id, confirmed }).then(accepted => {
      if (accepted) {close()}
    })
  }

  return <section aria-label="核对网页候选" className="tr-submit space-y-3">
    <h3 className="font-medium">第 {item.versions.indexOf(row) + 1} 版 · {row.title}</h3>
    <p>{site.origin} · {site.account_hint} · {site.purpose}</p>
    <p className="max-h-44 overflow-auto whitespace-pre-wrap break-words">{row.body}</p>
    {linked ? <p>沿用本版已关联的 {linked} 条依据，可点「核对本版资料」查看。</p> :
      <label className="tr-input-label">
        网页候选的公开依据
        <select className="tr-select" onChange={e => {choose(e.target.value); confirm(false)}} value={source}>
          <option value="">请选择与稿件相符的资料</option>
          {room.data.sources.map(value => (
            <option disabled={!value.signature} key={value.id} value={value.id}>{value.title}</option>
          ))}
        </select>
      </label>}
    <p>只在本地标记这一版。网页不会收到文字。实际填写前还需核对网页账号、编辑区和自动保存风险。</p>
    <label className="flex items-center gap-2">
      <input checked={confirmed} onChange={event => confirm(event.target.checked)} type="checkbox" />
      我已核对本版文字和公开依据，允许将本版列为本站网页草稿候选
    </label>
    <div className="flex flex-wrap gap-2">
      <Button disabled={!confirmed || (!linked && !extra?.signature)} onClick={prepare}>仅列为本站候选</Button>
      <Button onClick={close} variant="ghost">取消</Button>
    </div>
  </section>
}

export function WebCandidate({room, item, row, changed}: Props) {
  const [show, setShow] = useState(false)
  const site = room.data.website

  if (!site) {return null}

  const pick = site.picks?.[row.id]
  const state = pick?.state

  if (state === 'filled' || state === 'uncertain') {
    return <p className="tr-banner">
      {state === 'filled' ? '已在编辑区读回本版文字，尚未确认网站是否保存。' : '填写结果未确认。'}
      {pick?.public_check
        ? '最近核对 · ' + new Date(pick.public_check.observed_at).toLocaleString('zh-CN') + ' · ' + observationText(pick.public_check)
        : '请到原网站核对，避免重复填写。公开作品可在「学习搜索」中单独核对。'}
    </p>
  }

  if (state) {
    return <div className="tr-banner flex flex-wrap items-center gap-2">
      <p>{state === 'ready'
        ? '本版已列为网页候选。请打开本站空白编辑页，在「学习草稿字段」识别页面，再点「核对本地草稿长度」。'
        : state === 'duplicate' ? '另一份同文稿件已有填写记录。本版不再提供填写，撤回不会解除同文防重。'
          : '原候选已失效，请核对账号、网站版式、运营计划与引用依据。'}</p>
      <Button onClick={() => void room.run('withdraw_web', {version_id:row.id})} size="sm" variant="outline">撤回网页候选</Button>
    </div>
  }

  if (!site.can_prepare) {
    return site.verified ? <p className="tr-hint">启用当前计划和写稿模块后可选择网页草稿。</p> : null
  }

  if (!show || changed) {
    return <Button disabled={changed} onClick={() => setShow(true)} size="sm" variant="outline">选作网页草稿</Button>
  }

  return <Confirmation close={() => setShow(false)} item={item} room={room} row={row} site={site} />
}
