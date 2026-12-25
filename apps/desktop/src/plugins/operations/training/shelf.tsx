import { Button, Codicon, Input } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { dateLabel, latest, type Room } from './types'

export function Shelf({ room }: { room: Room }) {
  const { data, run, pick, selected, busy } = room
  const [tab, setTab] = useState('训练记录')
  const [search, setSearch] = useState('')
  const searchable = tab === '已有文章' ? data.works.length > 5 : data.sessions.length > 5 || tab === '收藏'
  const works = data.works.filter(work => work.title.includes(search.trim()))
  const sessions = data.sessions.filter(s => s.versions.some(v => v.title.includes(search.trim())))

  const list = sessions.flatMap(s => {
    const versions = tab === '收藏' ? s.versions.filter(v => v.favorite || v.reference) : [latest(s)]

    return versions.map(row => ({ s, row }))
  })

  return (
    <aside className="tr-shelf tr-pane">
      <Button disabled={!!busy} onClick={() => pick('')} variant="outline">
        <Codicon name="add" />
        新建训练
      </Button>
      <div className="tr-tabs">
        {['训练记录', '已有文章', '收藏'].map(name => (
          <button
            aria-pressed={name === tab}
            key={name}
            onClick={() => {
              setTab(name)
              setSearch('')
            }}
            type="button"
          >
            {name}
          </button>
        ))}
      </div>
      {(searchable || search) && (
        <Input aria-label="搜索文章" onChange={e => setSearch(e.target.value)} placeholder="搜索标题" value={search} />
      )}
      <div className="tr-list">
        {tab === '已有文章'
          ? works.map(work => (
              <button
                className="tr-item"
                disabled={!!busy || !data.active}
                key={work.id}
                onClick={() => void run('import', { article: work.id, content_revision: work.revision })}
                type="button"
              >
                <b>{work.title}</b>
                <span className="line-clamp-2">{work.excerpt}</span>
                <small>{work.scene} · 导入副本</small>
              </button>
            ))
          : list.map(({ s, row }) => (
              <button
                aria-pressed={tab === '收藏' ? row.id === selected : s.versions.some(v => v.id === selected)}
                className="tr-item"
                disabled={!!busy}
                key={row.id}
                onClick={() => pick(row.id)}
                type="button"
              >
                <b>
                  {row.favorite && '★ '}
                  {row.title}
                </b>
                <small>
                  {dateLabel(row.at)}
                  {s.versions.length > 1 ? ' · ' + s.versions.length + ' 版' : ''}
                  {row.review ? ' · ' + row.review.score + ' 星' : ''}
                  {row.handoff ? ' · 已送审' : row.reference ? ' · 范文' : ''}
                </small>
              </button>
            ))}
        {!(tab === '已有文章' ? works : list).length && (
          <div className="tr-quiet">
            {search
              ? '没有匹配的文章'
              : tab === '已有文章'
                ? '当前平台暂无可导入的文章'
                : tab === '收藏'
                  ? '收藏的版本和范文会出现在这里'
                  : '试写和批改记录会保存在这里'}
          </div>
        )}
      </div>
      <p className="tr-footnote">试写仅保存在训练室</p>
    </aside>
  )
}
