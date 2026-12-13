import { Button, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

export interface Candidate {
  id: string
  revision: number
  name: string
  reason: string
  status: string
  audience?: string
  metric?: string
  replaces?: string
  effort?: string
  trial_task: string
  researched?: string
  research_requested?: boolean
  findings?: { type: string; url: string; text: string; day: string }[]
  unknowns?: string[]
  conclusion?: string
  review_on?: string
  awaiting_renewal?: boolean
  renewable?: boolean
  url: string
  capabilities: string[]
  source_url: string
}
const status: Record<string, string> = {
  observing: '观察中',
  adopted: '已采用',
  candidate: '候选',
  account_changed: '已换号，请重新确认',
  awaiting_login: '等待登录授权',
  trial: '试运营',
  ended: '已结束',
  ignored: '已忽略'
}

interface Props {
  candidates: Candidate[]
  onAccountsPage?: boolean
  change: (row: Candidate, action: string) => Promise<void>
}
export function PlatformCandidates({ candidates, change, onAccountsPage }: Props) {
  return (
    <div className="space-y-3">
      {!candidates.length && <p>行业研读发现有依据的平台后，会在这里提出试运营建议。</p>}
      {candidates.map(row => (
        <article key={row.id}>
          <h3>
            {row.name} · {status[row.status]}
          </h3>
          <p>{row.reason}</p>
          <p>{row.url}</p>
          <p>
            目标受众 {row.audience} · 观察 {row.metric}
          </p>
          <p>
            预计投入 {row.effort} · {row.replaces}
          </p>
          {row.status === 'trial' && <p>每个主题七天内最多用一篇常规稿额度试稿，到期后需确认续期。</p>}
          {row.status === 'trial' && (row.awaiting_renewal || row.renewable) && (
            <Button onClick={() => void change(row, 'renew')}>继续试运营七天</Button>
          )}
          {row.review_on && (
            <p>
              复盘日期 {row.review_on} {row.conclusion}
            </p>
          )}
          <p>依据：{row.source_url}</p>
          {row.findings?.map((fact, index) => (
            <details key={index}>
              <summary>
                {fact.type} · {fact.text}
              </summary>
              <p className="break-all">
                {fact.day} · {fact.url}
              </p>
            </details>
          ))}
          {row.unknowns?.map((text, index) => (
            <p key={index}>待核实 · {text}</p>
          ))}
          {['candidate', 'awaiting_login', 'trial'].includes(row.status) && (
            <Button variant="outline" disabled={row.research_requested} onClick={() => void change(row, 'research')}>
              {row.research_requested ? '等待行业研读' : '继续研究'}
            </Button>
          )}
          {row.status === 'awaiting_login' && row.capabilities.includes('收件') && !onAccountsPage && (
            <Button variant="link" onClick={() => host.navigate('/accounts')}>
              检查平台登录
            </Button>
          )}
          <p>
            {row.trial_task} · {row.capabilities.join('、')}
          </p>
          {row.status === 'awaiting_login' && !row.capabilities.includes('收件') && (
            <Button onClick={() => void change(row, 'manual')}>已完成人工注册，开始准备样稿</Button>
          )}
          {row.status === 'account_changed' && (
            <Button onClick={() => void change(row, 'enroll')}>确认用当前账号试运营</Button>
          )}
          {row.status === 'candidate' ? (
            <>
              <Button onClick={() => void change(row, 'enroll')}>同意入驻</Button>
              <Button onClick={() => void change(row, 'ignore')}>忽略</Button>
            </>
          ) : (
            <Button onClick={() => void change(row, ['ignored', 'ended'].includes(row.status) ? 'restore' : 'stop')}>
              {['ignored', 'ended'].includes(row.status) ? '重新考虑' : '停止试运营'}
            </Button>
          )}
        </article>
      ))}
    </div>
  )
}

interface Listing {
  candidates: Candidate[]
  epoch: number
  active: boolean
}
export function AccountCandidates({ ctx }: { ctx: PluginContext }) {
  const [data, setData] = useState<Listing>()
  const [version, refresh] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    ctx
      .rest<Listing>('/operator/platforms')
      .then(value => {
        if (live) setData(value)
      })
      .catch(reason => {
        if (live) setError(String(reason))
      })
    return () => {
      live = false
    }
  }, [ctx, version])
  async function change(row: Candidate, action: string) {
    setBusy(true)
    setError('')
    try {
      await ctx.rest('/operator/platforms/' + row.id, {
        method: 'POST',
        body: { action, epoch: data?.epoch, revision: row.revision }
      })
      refresh(n => n + 1)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="mt-5 space-y-2">
      <h2 className="font-medium">平台候选与试运营</h2>
      <Button
        variant="link"
        onClick={() => {
          setError('')
          refresh(n => n + 1)
        }}
      >
        刷新候选
      </Button>
      {error && <p role="alert">{error}</p>}
      {data && (
        <fieldset disabled={busy || !data.active}>
          <PlatformCandidates candidates={data.candidates} onAccountsPage change={change} />
        </fieldset>
      )}
    </section>
  )
}
