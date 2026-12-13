import { Button, type CronBlueprintOwner, host, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { suggestBusiness } from './simple-start'
import { RecommendedAssistant, type Recommended } from './recommended-assistant'
import { type OperationScope, ownerKey, scopePath, type WorkspaceBusiness } from './workspace-state'

interface Choice {
  path: string
  project?: { id: string; name: string }
}
interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
}

export function FolderForm({
  ctx,
  owner,
  title,
  existingName,
  initiallyOpen = false,
  cancel,
  save
}: Props & {
  title: string
  existingName?: string
  initiallyOpen?: boolean
  cancel?: () => void
  save: (body: Record<string, string | string[]>) => Promise<void>
}) {
  const [open, setOpen] = useState(initiallyOpen)
  const [name, setName] = useState(existingName || '')
  const simple = initiallyOpen && !existingName
  const [intro, setIntro] = useState('')
  const [assistant, setAssistant] = useState<Recommended>()
  const [custom, setCustom] = useState('')
  const [picked, setPicked] = useState(false)
  const [choice, setChoice] = useState<Choice>()
  const [connectionName, setConnectionName] = useState('')
  const [linked, setLinked] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const token = useRef(crypto.randomUUID())
  const query = new URLSearchParams({ name: name.trim(), path: custom }).toString()
  useEffect(() => {
    let active = true
    setChoice(undefined)
    setLinked(false)

    if (open && name.trim()) {
      ctx
        .rest<Choice>('/workspaces/folder-choice?' + query, { owner })
        .then(value => {
          if (active) {
            setChoice(value)
            setError('')
          }
        })
        .catch(reason => {
          if (active) {
            setError(String(reason))
          }
        })
    }

    return () => {
      active = false
    }
  }, [ctx, owner, query, open, name])

  useEffect(() => {
    if (!open) {
      return
    }
    let active = true
    void host
      .connections()
      .then(connections => {
        const connection = connections.find(item =>
          owner.connectionId ? item.id === owner.connectionId : item.primary
        )

        if (active) {
          setConnectionName(connection?.label || '')
        }
      })
      .catch(() => {
        if (active) {
          setConnectionName('')
        }
      })

    return () => {
      active = false
    }
  }, [open, owner.connectionId])

  async function submit() {
    if (!choice || lock.current) {
      return
    }
    lock.current = true
    setBusy(true)
    setError('')

    try {
      await save({
        name: name.trim(),
        ...(simple && intro.trim()
          ? {
              introduction: intro.trim(),
              audience: suggestBusiness(intro).audience,
              keywords: suggestBusiness(intro).keywords
            }
          : {}),
        folder: choice.path,
        ...(assistant && !existingName
          ? { portrait: assistant.portrait, assistant_name: assistant.name, assistant_style: assistant.style }
          : {}),
        request_id: token.current,
        ...(picked ? { selected_existing: 'yes' } : {}),
        ...(linked && choice.project ? { project_id: choice.project.id } : {})
      })
      setOpen(false)
    } catch (reason) {
      setError(String(reason))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  async function pick() {
    try {
      const selected = await host.pickProjectFolder()

      if (selected && ownerKey(host.state.requestOwner.get()) === ownerKey(owner)) {
        setChoice(undefined)
        setPicked(true)
        setCustom(selected)
      }
    } catch (reason) {
      setError(String(reason))
    }
  }

  if (!open) {
    return (
      <Button
        onClick={() => {
          token.current = crypto.randomUUID()
          setIntro('')
          setAssistant(undefined)
          setName(existingName || '')
          setCustom('')
          setPicked(false)
          setOpen(true)
        }}
        size="sm"
        variant="outline"
      >
        {title}
      </Button>
    )
  }

  return (
    <fieldset className="space-y-2" disabled={busy}>
      <BusinessBasics
        simple={simple}
        title={title}
        existingName={existingName}
        intro={intro}
        name={name}
        setName={value => {
          if (value !== name) {
            setChoice(undefined)
            setAssistant(undefined)
            setName(value)
          }
        }}
        setIntro={setIntro}
      />
      <details className="space-y-2" open={showFolder(simple, choice, picked, custom)}>
        <summary className="cursor-pointer text-sm">
          {simple ? '工作文件夹 · 自动选择，可展开修改' : '工作文件夹设置'}
        </summary>
        <p>
          工作文件夹 · {connectionName || owner.connectionId || '当前连接'} / {owner.profile || 'default'}
        </p>
        <Input
          aria-label="工作文件夹路径"
          onChange={e => {
            setChoice(undefined)
            setPicked(false)
            setCustom(e.target.value)
          }}
          placeholder="输入名称后显示建议目录"
          value={custom || choice?.path || ''}
        />
        <Button onClick={() => void pick()} size="sm" variant="outline">
          选择文件夹
        </Button>
        {choice?.project && (
          <label>
            <input checked={linked} onChange={e => setLinked(e.target.checked)} type="checkbox" />
            关联已有项目「{choice.project.name}」
          </label>
        )}
      </details>
      {!existingName && name.trim() && (
        <RecommendedAssistant key={name} name={name} selected={assistant} change={setAssistant} />
      )}
      <p className="text-xs text-muted-foreground">助手可以读取工作文件夹内的普通文件。</p>
      <Button
        disabled={!choice || !name.trim() || (!!choice.project && !linked)}
        onClick={() => void submit()}
        size="sm"
      >
        确认{title}
      </Button>
      <Button onClick={cancel ?? (() => setOpen(false))} size="sm" variant="ghost">
        取消
      </Button>
      {error && <p role="alert">{error}</p>}
    </fieldset>
  )
}

export function FolderControls({
  ctx,
  owner,
  business,
  scope,
  refresh
}: Props & {
  business: WorkspaceBusiness
  scope: OperationScope
  refresh: () => Promise<unknown>
}) {
  const [error, setError] = useState('')
  const files = () => host.navigate(scopePath('/materials?tab=files', scope))

  const openProject = async () => {
    try {
      if (business.project_id) {
        await host.openProject(business.project_id, owner)
      }
    } catch (reason) {
      setError(String(reason))
    }
  }

  const openFolder = async () => {
    try {
      const status = await ctx.rest<{ folder: string; problem?: string }>(scopePath('/business-folder', scope), {
        owner
      })

      if (status.problem) {
        throw new Error(status.problem)
      }
      const routes = await host.profileRoutes()

      if (ownerKey(owner) !== ownerKey(host.state.requestOwner.get())) {
        return
      }

      const route = routes.find(
        r =>
          (owner.connectionId ? r.connectionId === owner.connectionId : r.primary) &&
          r.profile === (owner.profile || 'default')
      )

      if (route?.mode === 'local' && status.folder && (await ctx.os.revealPath(status.folder))) {
        return
      }
      files()
    } catch (reason) {
      setError(String(reason))
    }
  }

  return (
    <div className="space-y-2">
      {business.folder && (
        <>
          <p className="select-text text-xs">{business.folder}</p>
          <Button onClick={() => void openFolder()} size="sm" variant="outline">
            打开工作文件夹
          </Button>
          <Button onClick={() => void openProject()} size="sm" variant="outline">
            打开关联项目
          </Button>
          <Button onClick={files} size="sm" variant="link">
            查看业务文件
          </Button>
        </>
      )}
      {!business.archived && (
        <FolderForm
          ctx={ctx}
          existingName={business.name}
          owner={owner}
          save={async body => {
            await ctx.rest(scopePath('/business-folder', scope), { method: 'POST', body, owner })
            await refresh()
          }}
          title={business.folder ? '重新定位文件夹' : '设置工作文件夹'}
        />
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

function showFolder(simple: boolean, choice: Choice | undefined, picked: boolean, custom: string) {
  return !simple || Boolean(choice?.project || picked || custom)
}

interface BasicsProps {
  simple: boolean
  title: string
  existingName?: string
  intro: string
  name: string
  setName: (value: string) => void
  setIntro: (value: string) => void
}

function BusinessBasics({ simple, title, existingName, intro, name, setName, setIntro }: BasicsProps) {
  if (existingName) return null
  const suggested = suggestBusiness(intro)
  return (
    <div className="grid gap-3">
      {simple && (
        <label className="grid gap-2">
          <strong>你想让我帮你运营什么？</strong>
          <Input
            maxLength={500}
            placeholder="我在杭州开了一家社区咖啡店，希望吸引附近的上班族"
            value={intro}
            onChange={e => {
              const value = e.target.value
              setIntro(value)
              if (!name || name === suggested.name || !value.trim())
                setName(value.trim() ? suggestBusiness(value).name : '')
            }}
          />
        </label>
      )}
      {(!simple || intro.trim()) && (
        <label className="grid gap-2">
          {title}名称
          <Input maxLength={120} value={name} onChange={e => setName(e.target.value)} />
        </label>
      )}
      {simple && intro.trim() && (
        <p className="text-sm text-muted-foreground">
          只准备草稿，暂不开启每日运营或发布。{suggested.audience && `读者 · ${suggested.audience}。`}建议关键词 ·{' '}
          {suggested.keywords.join('、')}
        </p>
      )}
    </div>
  )
}
