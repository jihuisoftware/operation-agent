import { Button, type CronBlueprintOwner, type PluginContext, Textarea, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import { AssistantAvatar, presets } from './assistant-avatar'
import { $workspaces, ownerKey, scopePath } from './workspace-state'

export interface PortraitChoice {
  avatar: string
  portrait: string
  image?: string
}
interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  business: string
  epoch: number
  revision: number
  choice: PortraitChoice
  pick: (value: PortraitChoice) => void
}
const emoji = ['☕', '🌿', '🐾', '🎨', '💡', '📚', '🌻', '🪴']
const formats = ['image/jpeg', 'image/png', 'image/webp']

export function cropBox(width: number, height: number, zoom: number, x: number, y: number) {
  const side = Math.min(width, height) / zoom
  return { left: (width - side) * x, top: (height - side) * y, side }
}

function Crop({ file, pick }: { file: Blob; pick: Props['pick'] }) {
  const [source, setSource] = useState<ImageBitmap>()
  const [warning, setWarning] = useState('')
  const [zoom, setZoom] = useState(1)
  const [x, setX] = useState(0.5)
  const [y, setY] = useState(0.5)
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    let active = true
    let bitmap: ImageBitmap | undefined
    void createImageBitmap(file, { imageOrientation: 'from-image' })
      .then(value => {
        if (!active) {
          value.close()
          return
        }
        bitmap = value
        if (value.width * value.height > 24000000 || Math.min(value.width, value.height) < 64) {
          setWarning('请使用短边至少 64 像素且总像素不超过 2400 万的图片')
          return
        }
        if (Math.min(value.width, value.height) < 512) setWarning('建议使用短边至少 512 像素的图片，避免头像模糊。')
        setSource(value)
      })
      .catch(() => {
        if (active) setWarning('无法读取图片，请换一张 JPG、PNG 或 WebP。')
      })
    return () => {
      active = false
      bitmap?.close()
    }
  }, [file])
  useEffect(() => {
    const painter = canvas.current?.getContext('2d')
    if (!painter || !source) return
    const { left, top, side } = cropBox(source.width, source.height, zoom, x, y)
    painter.clearRect(0, 0, 512, 512)
    painter.drawImage(source, left, top, side, side, 0, 0, 512, 512)
  }, [source, zoom, x, y])
  const useCrop = () => {
    const raw = canvas.current?.toDataURL('image/webp', 0.95).split(',')[1]
    if (raw) pick({ avatar: '', portrait: '', image: raw })
  }
  return (
    <div className="space-y-3">
      {warning && <p role="status">{warning}</p>}
      <canvas
        ref={canvas}
        width={512}
        height={512}
        aria-label="圆形头像裁切预览"
        className="mx-auto aspect-square w-full max-w-60 rounded-full bg-muted"
      />
      <label className="flex gap-2">
        缩放
        <input
          className="min-w-0 flex-1"
          type="range"
          min="1"
          max="3"
          step=".01"
          value={zoom}
          onChange={e => setZoom(+e.target.value)}
        />
      </label>
      <label className="flex gap-2">
        左右
        <input
          className="min-w-0 flex-1"
          type="range"
          min="0"
          max="1"
          step=".01"
          value={x}
          onChange={e => setX(+e.target.value)}
        />
      </label>
      <label className="flex gap-2">
        上下
        <input
          className="min-w-0 flex-1"
          type="range"
          min="0"
          max="1"
          step=".01"
          value={y}
          onChange={e => setY(+e.target.value)}
        />
      </label>
      <Button disabled={!source} onClick={useCrop}>
        选用裁切结果
      </Button>
    </div>
  )
}

function PortraitGenerator({ ctx, owner, business, epoch, revision, pick }: Props) {
  const topics = useValue($workspaces)[ownerKey(owner)]?.catalog?.topics ?? []
  const topic = topics.find(t => t.business_id === business && !t.archived)
  const [description, write] = useState('')
  const [consent, confirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState('')
  const [error, setError] = useState('')
  const lock = useRef(false)
  const generate = async () => {
    if (!topic || !consent || lock.current || !description.trim()) return
    lock.current = true
    setBusy(true)
    confirm(false)
    setError('')
    try {
      const path = scopePath('/assistant/portrait/generate', { business_id: business, topic_id: topic.id })
      const result = await ctx.rest<{ data: string }>(path, {
        method: 'POST',
        owner,
        timeoutMs: 390000,
        body: { epoch, revision, description, confirm: true, request_id: crypto.randomUUID() }
      })
      setPreview(result.data)
    } catch (e) {
      setError(String(e) + '。请先核对用量，不会自动重试。')
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  return (
    <div className="space-y-3">
      <Textarea
        aria-label="人物描述"
        maxLength={300}
        placeholder="例如 短发、绿色衬衫、笑容自然"
        value={description}
        disabled={busy}
        onChange={e => {
          write(e.target.value)
          confirm(false)
        }}
      />
      <p className="text-muted-foreground">
        使用已配置的生图服务。只发送人物描述和绘制要求，不附带业务资料或聊天。由「{topic?.name || '暂无可用主题'}
        」记录用量。
      </p>
      <label className="flex gap-2">
        <input type="checkbox" disabled={busy} checked={consent} onChange={e => confirm(e.target.checked)} />
        我确认本次生成可能收费
      </label>
      <Button disabled={!topic || !consent || busy || !description.trim()} onClick={() => void generate()}>
        {busy ? '生成中，请稍候…' : '生成一张预览'}
      </Button>
      {error && <p role="alert">{error}</p>}
      {preview && (
        <div className="flex flex-col items-center gap-3">
          <AssistantAvatar business={business} size={200} preview={'data:image/webp;base64,' + preview} />
          <Button disabled={busy} onClick={() => pick({ portrait: '', avatar: '', image: preview })}>
            选用生成的头像
          </Button>
        </div>
      )}
    </div>
  )
}
const sections = ['内置人物', '上传图片', 'AI 生成', '原有图标']
export function PortraitPicker(props: Props) {
  const { choice, pick, business } = props
  const [tab, choose] = useState(0)
  const [source, setSource] = useState<File>()
  const [problem, setProblem] = useState('')
  function change(file?: File) {
    setSource(undefined)
    setProblem('')
    if (!file) return
    if (file.size > 10485760 || !formats.includes(file.type)) {
      setProblem('请上传 10 MB 以内的 JPG、PNG 或 WebP 图片')
      return
    }
    setSource(file)
  }
  return (
    <div className="space-y-3">
      <div role="group" aria-label="头像来源" className="flex flex-wrap gap-1">
        {sections.map((text, i) => (
          <Button
            key={text}
            size="sm"
            variant={tab === i ? 'secondary' : 'ghost'}
            aria-pressed={tab === i}
            onClick={() => choose(i)}
          >
            {text}
          </Button>
        ))}
      </div>
      {tab === 0 && (
        <div
          role="group"
          aria-label="内置人物"
          className="grid max-h-64 grid-cols-[repeat(auto-fit,minmax(4.5rem,1fr))] gap-3 overflow-y-auto overscroll-contain p-1"
        >
          {presets.map(p => (
            <button
              type="button"
              key={p.portrait}
              aria-label={'选择头像 ' + p.name}
              aria-pressed={choice.portrait === p.portrait}
              onClick={() => pick({ portrait: p.portrait, avatar: '' })}
              className="relative grid cursor-pointer place-items-center gap-1 rounded-md py-1 text-xs outline-offset-2 hover:bg-muted aria-pressed:bg-accent aria-pressed:ring-2 aria-pressed:ring-primary"
            >
              <AssistantAvatar
                business={business}
                size={56}
                profile={{ revision: 0, portrait: p.portrait }}
                kind="gallery"
              />
              <span>
                {choice.portrait === p.portrait ? '✓ ' : ''}
                {p.name}
              </span>
            </button>
          ))}
        </div>
      )}
      {tab === 1 && (
        <>
          <input
            type="file"
            className="w-full"
            aria-label="上传头像"
            accept={formats.join(',')}
            onChange={e => change(e.currentTarget.files?.[0])}
          />
          {problem && <p role="alert">{problem}</p>}
          {source && <Crop key={source.name + source.lastModified + source.size} file={source} pick={pick} />}
        </>
      )}
      <div hidden={tab !== 2}>
        <PortraitGenerator {...props} />
      </div>
      {tab === 3 && (
        <div className="flex flex-wrap gap-2">
          {emoji.map(avatar => (
            <Button
              key={avatar}
              variant={choice.avatar === avatar ? 'secondary' : 'outline'}
              aria-pressed={choice.avatar === avatar}
              onClick={() => pick({ avatar, portrait: '' })}
            >
              {avatar}
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}
