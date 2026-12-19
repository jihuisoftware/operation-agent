import {
  Badge,
  Button,
  Codicon,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Input,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { $loginNavigation, $loginRequest } from './login-state'
import { changePlatform, platformAddress, type PlatformOwner, resolvePlatform } from './manual-platforms'
import { PlatformAppIcon } from './platform-app-icon'
import { LOGIN_PAGES } from './platform-pages'
import type { ManualPlatform } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: PlatformOwner
  pages: ManualPlatform[]
}

function AddForm({ ctx, owner, pages, close }: Props & { close: () => void }) {
  const [input, setInput] = useState('')
  const [extra, setExtra] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const suggestion = resolvePlatform(input)
  const { byUrl } = suggestion
  const name = byUrl ? (extra?.trim() ?? suggestion.name) : suggestion.name
  const url = byUrl ? suggestion.url : platformAddress(extra ?? suggestion.url)?.href

  const match = [...LOGIN_PAGES, ...pages].find(
    page =>
      page.name.replaceAll(' ', '').toLowerCase() === name.replaceAll(' ', '').toLowerCase() ||
      (url && new URL(page.url).hostname.replace(/^www\./, '') === new URL(url).hostname.replace(/^www\./, ''))
  )

  const invalid = !byUrl && /[:/\\@]/.test(input)
  const canSave = name && name.length <= 64 && url && !match && !invalid

  async function save() {
    if (busy || !canSave || !url) {
      return
    }

    setBusy(true)

    try {
      await changePlatform(ctx, owner, { action: 'add_platform', name, url })
      close()
    } catch (reason) {
      setError(String(reason))
      setBusy(false)
    }
  }

  return (
    <Dialog
      onOpenChange={open => {
        if (!open && !busy) {
          close()
        }
      }}
      open
    >
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>添加平台</DialogTitle>
          <DialogDescription>添加后可在运营画面中手动浏览和登录。HTTPS 网站还可以尝试「学习搜索」。</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={event => {
            event.preventDefault()
            void save()
          }}
        >
          <label className="block space-y-2 text-sm">
            <span>平台名称或网址</span>
            <Input
              autoFocus
              disabled={busy}
              maxLength={2048}
              onChange={event => {
                setInput(event.target.value)
                setExtra(undefined)
                setError('')
              }}
              placeholder="例如 豆瓣 或 douban.com"
              value={input}
            />
          </label>
          {invalid && (
            <p className="text-sm text-destructive" role="alert">
              请输入有效的 HTTP 或 HTTPS 网址，网址中不能包含账号或密码。
            </p>
          )}
          {!invalid && input.trim() && (
            <>
              <label className="block space-y-2 text-sm">
                <span>{byUrl ? '显示名称' : '平台网址'}</span>
                <Input
                  disabled={busy}
                  maxLength={byUrl ? 64 : 2048}
                  onChange={event => {
                    setExtra(event.target.value)
                    setError('')
                  }}
                  placeholder={byUrl ? '输入平台名称' : '未识别此名称，请补充网址'}
                  value={extra ?? (byUrl ? suggestion.name : suggestion.url)}
                />
              </label>
              {match && <p role="status">「{match.name}」已在运营平台中</p>}
              {name.length > 64 && <p role="alert">平台名称最多 64 个字符</p>}
              {extra && !url && (
                <p className="text-sm text-destructive" role="alert">
                  请检查平台网址
                </p>
              )}
            </>
          )}
          {error && (
            <p className="text-sm text-destructive" role="alert">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button disabled={busy} onClick={close} type="button" variant="ghost">
              取消
            </Button>
            <Button disabled={!canSave || busy} type="submit">
              {busy ? '正在添加…' : '确认添加'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function AddPlatform(props: Props) {
  const [open, setOpen] = useState(false)

  return (
    <>
      <Button onClick={() => setOpen(true)} size="sm" variant="outline">
        <Codicon name="add" />
        添加平台
      </Button>
      {open && <AddForm {...props} close={() => setOpen(false)} />}
    </>
  )
}

export function ManualPlatforms({ ctx, owner, pages }: Props) {
  const navigating = useValue($loginNavigation)
  const [removing, setRemoving] = useState<ManualPlatform>()

  return (
    <>
      {pages.map(page => (
        <div className="flex flex-wrap items-center gap-2 py-1" key={page.id}>
          <PlatformAppIcon platform={page.id} url={page.url} />
          <span className="break-all font-medium">{page.name}</span>
          <Badge variant="muted">{page.url.startsWith('https://') ? '可示范搜索' : '仅手动操作'}</Badge>
          <Button
            aria-label={page.name + '打开／登录'}
            disabled={Boolean(navigating)}
            onClick={() => $loginRequest.set({ owner, platform: page.id, url: page.url, id: crypto.randomUUID() })}
            size="sm"
            variant="outline"
          >
            打开／登录
          </Button>
          <Button aria-label={'移除' + page.name} onClick={() => setRemoving(page)} size="sm" variant="ghost">
            移除
          </Button>
          <p className="w-full break-all text-xs text-muted-foreground">{page.url}</p>
        </div>
      ))}
      {removing && (
        <ConfirmDialog
          confirmLabel="移除"
          description="将关闭此页签，移除平台入口，并删除该账号下所有主题为此网站保存的搜索规则。"
          dismissOnConfirm
          onClose={() => setRemoving(undefined)}
          onConfirm={() => changePlatform(ctx, owner, { action: 'remove_platform', id: removing.id })}
          open
          title={'移除「' + removing.name + '」？'}
        />
      )}
    </>
  )
}
