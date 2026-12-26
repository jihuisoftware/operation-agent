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
import { useContext, useState } from 'react'

import { $loginNavigation, $loginRequest,loginLabels } from './login-state'
import { changePlatform, checkPlatform, platformAddress, type PlatformOwner, resolvePlatform } from './manual-platforms'
import { PlatformAppIcon } from './platform-app-icon'
import { LOGIN_PAGES } from './platform-directory'
import { ManualLoginContext } from './platform-logins'
import { temporaryLink } from './shortcut-privacy'
import type { ManualPlatform } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: PlatformOwner
  pages: ManualPlatform[]
}

function platformDraft(input: string, extra: string | undefined, pages: ManualPlatform[]) {
  const suggestion = resolvePlatform(input)
  const { byUrl } = suggestion
  const name = byUrl ? (extra?.trim() ?? suggestion.name) : suggestion.name
  const url = byUrl ? suggestion.url : platformAddress(extra ?? suggestion.url)?.href
  const host = url && new URL(url).hostname.replace(/^www\./, '')

  const match = [...LOGIN_PAGES, ...pages].find(
    page =>
      page.name.replaceAll(' ', '').toLowerCase() === name.replaceAll(' ', '').toLowerCase() ||
      (host && URL.parse(page.url)?.hostname.replace(/^www\./, '') === host)
  )

  const invalid = temporaryLink(input) || (!byUrl && /[:/\\@]/.test(input))
  const privateExtra = Boolean(extra && temporaryLink(extra))
  const canSave = name && name.length <= 64 && url && !match && !invalid && !privateExtra

  return { suggestion, byUrl, name, url, match, invalid, privateExtra, canSave }
}

function AddForm({ ctx, owner, pages, close }: Props & { close: () => void }) {
  const [input, setInput] = useState('')
  const [extra, setExtra] = useState<string>()
  const [busy, setBusy] = useState<'save' | 'check'>()
  const [error, setError] = useState('')
  const { suggestion, byUrl, name, url, match, invalid, privateExtra, canSave } = platformDraft(input, extra, pages)

  async function submit(action: 'save' | 'check') {
    if (busy || !url || (action === 'save' ? !canSave : !error)) {
      return
    }

    setBusy(action)

    try {
      if (action === 'check') {
        await checkPlatform(ctx, owner, name, url)
      } else {
        await changePlatform(ctx, owner, { action: 'add_platform', name, url })
      }

      close()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
      setBusy(undefined)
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
            void submit('save')
          }}
        >
          <label className="block space-y-2 text-sm">
            <span>平台名称或网址</span>
            <Input
              autoComplete="off"
              autoFocus
              disabled={Boolean(busy)}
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
              请使用网站首页或公开页面的 HTTP 或 HTTPS 网址，勿粘贴含账号、密码或临时凭据的链接。
            </p>
          )}
          {!invalid && input.trim() && (
            <>
              <label className="block space-y-2 text-sm">
                <span>{byUrl ? '显示名称' : '平台网址'}</span>
                <Input
                  autoComplete="off"
                  disabled={Boolean(busy)}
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
              {extra && (!url || privateExtra) && (
                <p className="text-sm text-destructive" role="alert">
                  {privateExtra ? '请使用公开名称和网站首页，勿填写临时凭据。' : '请检查平台网址'}
                </p>
              )}
            </>
          )}
          {error && <div className="space-y-2">
            <p className="text-sm text-destructive" role="alert">{error}</p>
            <p className="text-xs text-muted-foreground">核对会刷新列表并检查此账号，不会再次添加。</p>
            <Button disabled={Boolean(busy)} onClick={() => void submit('check')} size="sm" type="button" variant="outline">
              {busy === 'check' ? '正在核对…' : '核对是否已添加'}
            </Button>
          </div>}
          <DialogFooter>
            <Button disabled={Boolean(busy)} onClick={close} type="button" variant="ghost">
              取消
            </Button>
            <Button disabled={!canSave || Boolean(busy)} type="submit">
              {busy === 'save' ? '正在添加…' : '确认添加'}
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
  const statuses=useContext(ManualLoginContext)
  const navigating = useValue($loginNavigation)
  const [removing, setRemoving] = useState<ManualPlatform>()
  const [repair, setRepair] = useState<ManualPlatform>()

  return (
    <>
      {pages.map(page => (
        <div className="flex flex-wrap items-center gap-2 py-1" key={page.id}>
          {!page.needs_home_confirmation && <PlatformAppIcon platform={page.id} url={page.url} />}
          <span className="break-all font-medium">{page.name}</span>
          {statuses?.filter(row=>row.id===page.id).map(row=><Badge key={row.id} variant={row.state==='logged_in'?'success':'muted'}>{row.observed_state==='verification'?'需要验证':loginLabels[row.state]}</Badge>)}
          <Badge variant="muted">{page.needs_home_confirmation ? '旧链接已隐藏' : page.url.startsWith('https://') ? '可示范搜索' : '仅手动操作'}</Badge>
          {page.needs_home_confirmation ? <Button aria-label={page.name + '改用首页'}
            disabled={!page.url || Boolean(navigating)} onClick={() => setRepair(page)} size="sm" variant="outline">
            改用首页
          </Button> : <Button
            aria-label={page.name + '打开／登录'}
            disabled={Boolean(navigating)}
            onClick={() => $loginRequest.set({ owner, platform: page.id, url: page.url, id: crypto.randomUUID() })}
            size="sm"
            variant="outline"
          >
            {page.url.startsWith('https://')?'检查／登录':'打开／登录'}
          </Button>}
          <Button aria-label={'移除' + page.name} onClick={() => setRemoving(page)} size="sm" variant="ghost">
            移除
          </Button>
          <p className="w-full break-all text-xs text-muted-foreground">{page.url}</p>
        </div>
      ))}
      {repair && <ConfirmDialog
        confirmLabel="确认改用首页"
        description={`旧链接可能包含临时凭据。确认后只保留「${repair.name}」和首页 ${repair.url}，保留已有教学记录。各主题正在进行的搜索和正文预览会失效。不会打开网页。`}
        dismissOnConfirm
        onClose={() => setRepair(undefined)}
        onConfirm={() => changePlatform(ctx, owner, { action: 'use_platform_home', id: repair.id, url: repair.url })}
        open
        title="改用网站首页？"
      />}
      {removing && (
        <ConfirmDialog
          confirmLabel="移除"
          description="将关闭页签，删除此账号所有主题下该网站的搜索、正文及草稿字段规则、历史版本、手机示范及手机文章线索。已入库的网页原文会保留。请先用原手机核对试跑和存卡结果，移除后无法继续核对。"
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
