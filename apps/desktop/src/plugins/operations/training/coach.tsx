import { Button, Codicon, ConfirmDialog, Textarea } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { PairForm } from '../creative-settings'

import { findVersion, type Room, type Rule, type Session, type Version } from './types'

function Notes({ room, row, item }: { room: Room; row: Version; item: Session }) {
  const parent = item.versions.find(v => v.id === row.parent) ?? findVersion(room.data, item.from_version ?? '')?.row
  const source = row.review ? row : parent
  const review = source?.review
  const hidden = item.mode === '独立考试' && !row.review

  if (hidden) {
    return <p className="tr-quiet">独立考试中。提交批改后再查看写作依据和 AI 自查。</p>
  }

  return (
    <section className="space-y-3">
      <h3 className="tr-label">
        <Codicon name="sparkle" />
        本轮反馈
      </h3>
      {review ? (
        <div className="space-y-2">
          <span className="tr-pill">
            {review.score} 星 · {review.scope}
          </span>
          {review.note && <p className="whitespace-pre-wrap">{review.note}</p>}
          {review.summary ? (
            <>
              <h4 className="text-xs text-muted-foreground">AI 学习总结</h4>
              <p>{review.summary}</p>
            </>
          ) : (
            <p>批改已保留，尚未完成总结。</p>
          )}
          {review.signals?.length ? (
            <p className="text-xs text-primary">提炼写法 · {review.signals.join('、')}</p>
          ) : null}
          {review.tokens != null && <p className="text-xs text-muted-foreground">本轮 {review.tokens} Token</p>}
          {source !== row && source && (
            <Button onClick={() => room.pick(source.id)} size="sm" variant="link">
              查看原批改
            </Button>
          )}
        </div>
      ) : (
        <p className="tr-quiet">批改后，将在这里看到 AI 理解了什么。</p>
      )}
      {row.check && (
        <p>
          <span className="text-xs text-muted-foreground">AI 自查</span>
          <br />
          {row.check}
        </p>
      )}
      {row.tests?.map((line, i) => (
        <p className="text-xs" key={i}>
          {line}
        </p>
      ))}
      {row.rules?.length ? (
        <details>
          <summary>本版参考的写法 · {row.rules.length}</summary>
          {row.rules.map((r, i) => (
            <p className="mt-1 text-xs" key={i}>
              {r.写法}
            </p>
          ))}
        </details>
      ) : null}
    </section>
  )
}

function UnavailableReviews({ room }: { room: Room }) {
  const unavailable = room.data.unavailable_reviews

  if (!unavailable?.length) {return null}

  const ids = new Set(unavailable)
  const rows = room.data.sessions.flatMap(session => session.versions.filter(row => ids.has(row.id)))

  return (
    <details className="space-y-2 text-xs leading-5">
      <summary className="cursor-pointer font-medium">{unavailable.length} 篇训练稿暂不参与写作</summary>
      <p className="text-muted-foreground">
        原稿、引用资料或配图已变化或不可用。批改记录仍保留，相关意见和范文暂不用于新稿。恢复原资料后可刷新核对。
      </p>
      <ul className="max-h-48 overflow-auto">
        {rows.map(row => (
          <li key={row.id}>
            <Button onClick={() => room.pick(row.id)} size="sm" variant="link">
              <span className="truncate">查看训练稿 · {row.title}</span>
            </Button>
          </li>
        ))}
      </ul>
    </details>
  )
}

function ReviewTransfer({ room, rule }: { room: Room; rule: Rule }) {
  const [open, setOpen] = useState(false)
  const scope = rule.scene === '自动判断' ? '当前平台' : rule.scene

  return (
    <>
      <Button onClick={() => setOpen(true)} size="sm" variant="link">核对并启用</Button>
      {open && (
        <ConfirmDialog
          confirmLabel="启用这条写法"
          description={`${scope} · ${rule.text}\n仅影响后续写作，不会恢复原批改、授权发布或修改已有稿件。`}
          onClose={() => setOpen(false)}
          onConfirm={async () => {
            const applied = await room.run('rule', { decision: 'on', rule: rule.id, basis: rule.basis })

            if (!applied) {throw new Error('未能确认启用，请刷新学习记录后再核对。')}
          }}
          open
          title="启用从备份迁入的写法？"
        />
      )}
    </>
  )
}

function Memories({ room }: { room: Room }) {
  const { data, run } = room
  const [text, setText] = useState('')
  const [scene, setScene] = useState('自动判断')
  const [adding, show] = useState(false)
  const [confirm, ask] = useState('')
  const [filter, setFilter] = useState('')
  const decide = (decision: string, more?: Record<string, unknown>) => run('rule', { decision, ...more })
  const rules = data.rules.filter(row => row.text.includes(filter.trim()) || row.state.includes(filter.trim()))

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="tr-label">
          <Codicon name="book" />
          写作记忆 · {data.rules.length}
        </h3>
        <Button onClick={() => show(!adding)} size="sm" variant="link">
          {adding ? '取消' : '新增'}
        </Button>
      </div>
      {data.can_undo && (
        <Button onClick={() => void decide('undo')} size="sm" variant="link">
          撤销上次记忆调整
        </Button>
      )}
      {adding && (
        <div className="space-y-2">
          <Textarea
            aria-label="明确写作要求"
            maxLength={160}
            onChange={e => setText(e.target.value)}
            placeholder="例如，先说结论，不使用夸张标题"
            rows={3}
            value={text}
          />
          <select
            aria-label="记忆适用场景"
            className="tr-select"
            onChange={e => setScene(e.target.value)}
            value={scene}
          >
            {data.scenes.map(s => (
              <option key={s} value={s}>
                {s === '自动判断' ? '当前平台全部场景' : s}
              </option>
            ))}
          </select>
          <Button
            disabled={!text.trim()}
            onClick={() =>
              void decide('add', { text, scene }).then(ok => {
                if (ok) {
                  setText('')
                  show(false)
                }
              })
            }
            size="sm"
          >
            保存要求
          </Button>
        </div>
      )}
      <label className="flex items-center gap-2 text-xs">
        <input
          checked={!data.paused}
          onChange={e => void decide('pause', { paused: !e.target.checked })}
          type="checkbox"
        />
        自动积累偏好
      </label>
      <p className="text-xs leading-5 text-muted-foreground">
        同一篇多次批改只计一票。粘贴或导入同一正文时，换标题、改空格或换行都不增加票数。明确要求和已确认写法优先。关闭自动积累后，试写和写稿都不再使用候选写法，已生效写法和指定范文仍需通过资料核对。
      </p>
      <UnavailableReviews room={room} />
      {data.rules.length > 4 && (
        <input
          className="tr-select w-full"
          onChange={e => setFilter(e.target.value)}
          placeholder="搜索记忆"
          value={filter}
        />
      )}
      {rules.map(rule => (
        <details className="tr-rule" key={rule.id}>
          <summary>
            <span className="tr-pill">{rule.pending_review ? '迁入待核对' : rule.state}</span> {rule.text}
            {data.paused && rule.state === '候选' && <span className="ml-2 text-xs text-muted-foreground">已暂停参考</span>}
          </summary>
          <p className="mt-2 text-xs text-muted-foreground">
            {rule.scene === '自动判断' ? '当前平台' : rule.scene}
            {rule.total ? ` · ${rule.count}/${rule.total} 篇支持` : ''}
          </p>
          {rule.sources.map(id => (
            <button className="block text-left text-xs text-primary" key={id} onClick={() => room.pick(id)}>
              查看批改 · {findVersion(data, id)?.row.title}
            </button>
          ))}
          {!!rule.earlier?.length && (
            <details className="my-2 text-xs text-muted-foreground">
              <summary>另有 {rule.earlier.length} 次较早批改未计票</summary>
              <p>同一篇在相同范围内，对同一方面只计最近一次有效意见。撤销后会重新核对较早的批改。</p>
              {rule.earlier.map(id => (
                <button className="block text-left text-primary" key={id} onClick={() => room.pick(id)} type="button">
                  查看较早批改 · {findVersion(data, id)?.row.title}
                </button>
              ))}
            </details>
          )}
          <div className="flex flex-wrap gap-1">
            {rule.pending_review ? (
              <ReviewTransfer key={JSON.stringify([data.scope, data.stamp, rule.basis])} room={room} rule={rule} />
            ) : rule.state !== '明确要求' && rule.state !== '已确认' && (
              <Button onClick={() => void decide('on', { rule: rule.id, basis: rule.basis })} size="sm" variant="link">
                {rule.state === '已停用' ? '启用' : '确认'}
              </Button>
            )}
            {rule.state !== '已停用' && (
              <Button onClick={() => void decide('off', { rule: rule.id })} size="sm" variant="link">
                停用
              </Button>
            )}
            <Button
              onClick={() => {
                show(true)
                setText(rule.text)
                setScene(rule.scene)
              }}
              size="sm"
              variant="link"
            >
              复制调整
            </Button>
            <Button onClick={() => void decide('removed', { rule: rule.id })} size="sm" variant="ghost">
              移除
            </Button>
          </div>
        </details>
      ))}
      {(data.rules.length > 0 || Boolean(data.unavailable_reviews?.length)) &&
        (confirm ? (
          <div className="space-y-2">
            清空当前平台记忆，保留批改记录？
            <div>
              <Button onClick={() => ask('')} size="sm" variant="outline">
                取消
              </Button>
              <Button
                onClick={() => void decide('clear', { confirm: true }).then(() => ask(''))}
                size="sm"
                variant="ghost"
              >
                确认清空
              </Button>
            </div>
          </div>
        ) : (
          <Button onClick={() => ask('clear')} size="sm" variant="ghost">
            清空本平台记忆
          </Button>
        ))}
    </section>
  )
}

function exampleEdit(item: Session, row: Version) {
  const changed = row.kind === '手改' ? row : item.versions.find(v => v.id === row.review?.edit)
  const original = changed && item.versions.find(v => v.id === changed.parent)

  if (!original || !changed || changed.kind !== '手改') { return }

  for (const key of ['body', 'title'] as const) {
    const before = original[key].trim()
    const after = changed[key].trim()

    if (before && after && before !== after && before.length <= 160 && after.length <= 160) {
      return { before, after }
    }
  }
}

export function Coach({ room, target }: { room: Room; target?: { item: Session; row: Version } }) {
  const { data, run, busy } = room
  const stats = data.stats

  return (
    <aside className="tr-coach tr-pane">
      <fieldset className="mx-auto min-w-0 max-w-2xl space-y-6" disabled={!!room.busy || !room.data.active}>
        {target && <Notes {...target} room={room} />}
        <section>
          <h3 className="tr-label">
            <Codicon name="graph" />
            训练统计
          </h3>
          <div className="tr-stats">
            {[
              ['已评分', stats.count],
              ['首稿均分', stats.first ?? '—'],
              ['首稿满意', stats.satisfied == null ? '—' : stats.satisfied + '%']
            ].map(([k, v]) => (
              <div key={k}>
                <strong>{v}</strong>
                <span>{k}</span>
              </div>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">已评 AI 首稿 {stats.first_count} 篇 · 4 星起满意</p>
          <details className="mt-2 text-xs leading-6">
            <summary>更多统计与用量</summary>
            <p>最近 10 次均分 {stats.recent ?? '—'}</p>
            <p>每篇平均修改 {stats.changes ?? '—'} 次</p>
            <p>
              模型用量 {stats.tokens ?? 0} Token{stats.unknown ? ' · ' + stats.unknown + ' 次待核对' : ''}
            </p>
          </details>
          {stats.problems.length > 0 && <p className="mt-2 text-xs">常见问题 · {stats.problems.join('，')}</p>}
        </section>
        {data.creative_edits && !(target?.item.mode === '独立考试' && !target.row.review) &&
          <PairForm initialScene={target?.item.scene} key={target?.row.id} pairs={data.creative_edits}
            revision={target && exampleEdit(target.item, target.row)} save={entry => run('creative_edit', { ...entry })} />}
        <Memories room={room} />
        <section className="space-y-2">
          <h3 className="tr-label">记录保留时间</h3>
          <label className="text-xs text-muted-foreground">
            普通试写保留
            <select
              aria-label="训练记录保留时间"
              className="tr-select ml-1"
              disabled={!!busy || !data.active}
              onChange={e => void run('retain', { days: Number(e.target.value) })}
              value={data.days}
            >
              {[7, 30, 90, 0].map(n => (
                <option key={n} value={n}>
                  {n ? n + ' 天' : '长期'}
                </option>
              ))}
            </select>
          </label>
          <p className="text-xs leading-5 text-muted-foreground">已批改、收藏或送审的训练保留，直到手动删除。</p>
        </section>
      </fieldset>
    </aside>
  )
}
