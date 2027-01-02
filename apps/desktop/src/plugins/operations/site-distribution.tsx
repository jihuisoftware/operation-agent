import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  type PluginContext
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { AssetImage } from './asset-image'
import { PlatformAppIcon } from './platform-app-icon'
import { useApprovalReceipt } from './site-approval-receipt'
import { type Release, Releases } from './site-release-list'

interface Destination {
  site: string
  account_id: string
  origin: string
  name: string
  binding: string
}

interface Inspection {
  site: string
  video: boolean
  state: string
  requested: number
  detail: string
}

export interface DistributionCatalog {
  approval_protocol?: number
  inspections?: Inspection[]
  review: string
  title: string
  body: string
  problem?: string
  files: { id: string; name: string }[]
  sources: string[]
  options: Destination[]
  releases: Release[]
  limit: number
}

interface Props {
  ctx: PluginContext
  identity: string
}
interface Clip {
  name: string
  data: string
  sha256: string
  authorized: true
}

async function loadClip(file: File): Promise<Clip> {
  if (!/\.mp4$/i.test(file.name) || file.size > 20 * 1024 * 1024 || file.size === 0) {
    throw Error('请选择不超过 20 MB 的 MP4 视频')
  }

  const raw = await file.arrayBuffer()
  const digest = await crypto.subtle.digest('SHA-256', raw)
  const sha256 = Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, '0')).join('')

  const data = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(Error('视频读取失败'))
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.readAsDataURL(new Blob([raw], { type: 'video/mp4' }))
  })

  return { name: file.name, data, sha256, authorized: true }
}

interface FormProps {
  data: DistributionCatalog
  busy: boolean
  submit: (body: Record<string, unknown>) => Promise<void>
}

function readyToReview(
  busy: boolean,
  loading: boolean,
  error: string,
  chosen: string[],
  over: boolean,
  invalidTime: boolean | string,
  video: Clip | undefined,
  playable: boolean
) {
  return !busy && !loading && !error && chosen.length > 0 && !over && !invalidTime && (!video || playable)
}

function EditorChecks({
  data,
  targets,
  video,
  submit,
  busy
}: FormProps & { targets: Record<string, string>; video: boolean }) {
  if (!data.inspections || !Object.keys(targets).length) {
    return null
  }

  const checks = data.inspections.filter(row => row.video === video && Object.hasOwn(targets, row.site))

  return (
    <div className="space-y-1">
      <Button
        disabled={busy || checks.some(c => c.state === 'pending')}
        onClick={() => void submit({ action: 'inspect', review: data.review, targets, video_mode: video })}
        size="sm"
        type="button"
        variant="outline"
      >
        只读检查所选发布页
      </Button>
      <p className="text-xs text-muted-foreground">
        只检查当前页面，不跳转、不填稿、不上传、不占发布额度。结果保留 5 分钟。
      </p>
      <div role="status">
        {checks.map(row => (
          <p className="text-sm" key={row.site}>
            {data.options.find(o => o.site === row.site)?.name} · {row.detail}
          </p>
        ))}
      </div>
    </div>
  )
}

function Targets({ ctx, data, busy, submit }: FormProps & Pick<Props, 'ctx'>) {
  const [chosen, setChosen] = useState<string[]>([])
  const [track, setTrack] = useState(false)
  const [autoCheck, setAutoCheck] = useState(false)
  const [when, setWhen] = useState('')
  const [video, setVideo] = useState<Clip>()
  const [loading, setLoading] = useState(false)
  const [playable, setPlayable] = useState(false)
  const [error, setError] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const load = useRef(0)
  const targets = Object.fromEntries(data.options.filter(o => chosen.includes(o.site)).map(o => [o.site, o.binding]))
  const invalidTime = when && !(new Date(when).getTime() > Date.now())
  const over = chosen.length > data.limit
  const locked = !readyToReview(busy, loading, error, chosen, over, invalidTime, video, playable)
  const disabled = locked || !confirmed

  const chooseVideo = async (file?: File) => {
    const n = ++load.current
    setVideo(undefined)
    setPlayable(false)
    setConfirmed(false)
    setLoading(!!file)
    setError('')

    if (!file) {
      return
    }

    try {
      const clip = await loadClip(file)

      if (load.current === n) {
        setVideo(clip)
      }
    } catch (reason) {
      if (load.current === n) {
        setError(String(reason))
      }
    } finally {
      if (load.current === n) {
        setLoading(false)
      }
    }
  }

  if (data.problem) {
    return <p role="status">{data.problem}</p>
  }

  if (!data.options.length) {
    return <p role="status">请在运营平台登录并核实站内账号，再刷新。只显示已识别本人账号的其他网站。</p>
  }

  return (
    <>
      <fieldset className="space-y-3" disabled={busy}>
        <legend className="font-medium">选择发布账号</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {data.options.map(row => (
            <label className="flex cursor-pointer items-center gap-2 break-all" key={row.site}>
              <Checkbox
                checked={chosen.includes(row.site)}
                onCheckedChange={on => {
                  setConfirmed(false)
                  setChosen(old => (on === true ? [...old, row.site] : old.filter(s => s !== row.site)))
                }}
              />
              <PlatformAppIcon compact platform={row.site} url={row.origin} />
              <span>
                {row.name} · {row.account_id}
                <span className="block text-xs text-muted-foreground">{row.origin}</span>
              </span>
            </label>
          ))}
        </div>
        <EditorChecks
          busy={busy || loading || !!error}
          data={data}
          submit={submit}
          targets={targets}
          video={Boolean(video)}
        />
        <label className="grid gap-1">
          发布时间（本机时间，留空即刻排队）
          <Input
            onChange={event => {
              setWhen(event.target.value)
              setConfirmed(false)
            }}
            type="datetime-local"
            value={when}
          />
        </label>
        {invalidTime && <p role="alert">请选择未来时间</p>}
        <h3 className="font-semibold">{data.title}</h3>
        <p className="text-xs text-muted-foreground">本版引用 {data.sources.length} 份资料 · 请在原稿中核实来源</p>
        <p className="max-h-48 overflow-auto whitespace-pre-wrap break-words text-sm">{data.body}</p>
        {!video && (
          <div className="flex flex-wrap gap-2">
            {data.files.map(f => (
              <AssetImage className="h-24 max-w-full object-contain" ctx={ctx} id={f.id} key={f.id} thumbnail />
            ))}
          </div>
        )}
        <label className="grid gap-1">
          可选视频（MP4，最多 20 MB，替代本稿图片）
          <Input accept="video/mp4" onChange={e => void chooseVideo(e.target.files?.[0])} type="file" />
        </label>
        {loading && <p role="status">正在核对视频…</p>}
        {error && <p role="alert">{error}</p>}
        {video && (
          <video
            className="max-h-56 w-full"
            controls
            key={video.sha256}
            onError={() => setError('无法播放视频，请更换 MP4 文件')}
            onLoadedMetadata={event =>
              setPlayable(event.currentTarget.videoWidth > 0 && event.currentTarget.duration > 0)
            }
            preload="metadata"
            src={'data:video/mp4;base64,' + video.data}
          />
        )}
        <p className="text-xs text-muted-foreground">
          本次共 {chosen.length} 个账号 · {video ? video.name : data.files.length + ' 张图片'} · 共享主题每日{' '}
          {data.limit} 篇额度。稿件按标题和纯文本正文分发。站点可能自动保存草稿。
        </p>
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            checked={autoCheck}
            onCheckedChange={v => {
              setConfirmed(false)
              setAutoCheck(v === true)
            }}
          />
          提交结果不明时，约 1 分钟后在原站点只读核对一次，不会重发
        </label>
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            checked={track}
            onCheckedChange={v => {
              setConfirmed(false)
              setTrack(v === true)
            }}
          />
          首次核实发布后 1 小时和 24 小时，自动打开原作品读取公开计数
        </label>
        {over && <p role="alert">请选择更少的账号，或先调整每日额度。</p>}
        <label className="flex items-start gap-2 text-sm">
          <Checkbox checked={confirmed} disabled={locked} onCheckedChange={v => setConfirmed(v === true)} />
          已核对目标账号、时间、稿件和素材使用权，批准每个所选账号公开发布一次
        </label>
      </fieldset>
      <DialogFooter>
        <Button
          disabled={disabled}
          onClick={() =>
            void submit({
              action: 'approve',
              review: data.review,
              targets,
              confirmed: true,
              ...(track ? { track: true } : {}),
              ...(autoCheck ? { auto_check: true } : {}),
              ...(when ? { at: new Date(when).toISOString() } : {}),
              ...(video ? { video } : {})
            })
          }
        >
          {when ? '批准并排期' : '批准并立即分发'}
        </Button>
      </DialogFooter>
    </>
  )
}

function nextRefresh(data?: DistributionCatalog) {
  if (!data) {return 0}

  if (
    data.inspections?.some(i => i.state === 'pending') ||
    data.releases.some(r => ['running', 'queued', 'checking'].includes(r.state))
  )
    {return 5000}

  if (data.inspections?.length || data.releases.some(r => r.reconcile_at || r.next_check || r.state === 'scheduled'))
    {return 30000}

  return 0
}

function DistributionDialog({ ctx, identity, close }: Props & { close: () => void }) {
  const [data, setData] = useState<DistributionCatalog>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const [form, setForm] = useState(0)
  const pending = useRef(false)
  const path = '/content/' + encodeURIComponent(identity) + '/distribution'
  const receipt = useApprovalReceipt(ctx, path)

  const delay = nextRefresh(data)
  useEffect(() => {
    let live = true

    if (!busy && !error) {
      void ctx.rest<DistributionCatalog>(path).then(
        value => {
          if (live && !pending.current) {
            setData(value)
            setError('')
          }
        },
        () => {
          if (live) {
            setError('无法读取分发状态，请刷新或更新配套后台。')
          }
        }
      )
    }

    return () => {
      live = false
    }
  }, [ctx, path, revision, busy, error])
  useEffect(() => {
    if (!delay || busy || error) {return}

    const refresh = () => {
      if (!document.hidden) {setRevision(n => n + 1)}
    }

    const timer = window.setTimeout(refresh, delay)
    document.addEventListener('visibilitychange', refresh)

    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [data, delay, busy, error])

  const run = async (request: () => Promise<DistributionCatalog>, reset = true) => {
    if (pending.current) {
      return
    }

    pending.current = true
    setBusy(true)
    setError('')

    try {
      const result = await request()
      setData(result)

      if (reset) {
        setForm(n => n + 1)
      }
    } catch (reason) {
      setForm(n => n + 1)
      setError('操作结果未确认，请先刷新记录，勿重复提交。' + String(reason))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  const submit = (body: Record<string, unknown>) =>
    run(() => receipt.send(body, data?.approval_protocol), body.action !== 'inspect')

  const recheck = receipt.recheck
  const key = JSON.stringify([data?.review, data?.options, form])

  return (
    <Dialog
      onOpenChange={open => {
        if (!open && !busy) {
          close()
        }
      }}
      open
    >
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>跨平台分发</DialogTitle>
          <DialogDescription>
            请先打开各站的空白新建作品页并结束接管。仅在账号、正文、素材和发布按钮可核实时执行。结果不明时请勿重发。
          </DialogDescription>
        </DialogHeader>
        <div>
          <Button
            disabled={busy}
            onClick={() => {
              setError('')
              setRevision(n => n + 1)
            }}
            size="sm"
            variant="outline"
          >
            刷新记录
          </Button>
          {recheck && <Button disabled={busy} onClick={() => void run(recheck)} size="sm" variant="link">
            只核对本次批准
          </Button>}
        </div>
        {!!receipt.matched.length && <p className="text-sm" role="status">
          已找回本次批准的 {receipt.matched.length} 条本机记录。是否已发布，请查看各站核对状态。
        </p>}
        {recheck && !busy && !error && <p className="text-sm" role="status">
          尚未找回本次批准的回执。请核对原记录，勿重复批准。
        </p>}
        {error && (
          <p className="break-words text-sm text-destructive" role="alert">
            {error}
          </p>
        )}
        {!data && !error && <p role="status">正在核对稿件与账号…</p>}
        {data && (
          <>
            <Releases
              busy={busy || !!error}
              items={data.releases}
              matched={receipt.matched}
              submit={(row, action) => void submit({ action, release: row.id, revision: row.revision })}
            />
            <Targets busy={busy || !!error || !!recheck} ctx={ctx} data={data} key={key} submit={submit} />
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

export function SiteDistribution({ ctx, identity }: Props) {
  const [open, setOpen] = useState(false)

  return (
    <>
      <Button onClick={() => setOpen(true)} size="sm" variant="outline">
        跨平台分发
      </Button>
      {open && <DistributionDialog close={() => setOpen(false)} ctx={ctx} identity={identity} key={identity} />}
    </>
  )
}
