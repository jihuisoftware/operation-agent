import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  formatTimestamp,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { $loginStatusRevision } from './login-state'
import { siteComments } from './site-comment-actions'

interface Entry {
  revision: string
  question: string
  text: string
  expired: boolean
  valid_until: string
  saved: string
  uses: number
  edited: number
  withdraw: string
}
interface Page {
  account: string
  items: Entry[]
  page: number
  pages: number
  total: number
}
interface Props {
  ctx: PluginContext
  platform: string
  refresh: () => void
}

function Entries({ page, select }: { page: Page; select: (entry: Entry) => void }) {
  if (!page.items.length) {
    return <p>本站还没有记住的答复。</p>
  }

  return (
    <ul className="max-h-[52vh] divide-y overflow-auto text-sm">
      {page.items.map(row => (
        <li className="space-y-2 py-3" key={row.revision}>
          <div className="flex items-start justify-between gap-2">
            <strong className="min-w-0 whitespace-pre-wrap break-words">{row.question || '原评论不可用'}</strong>
            <Button onClick={() => select(row)} size="sm" variant="outline">
              撤回
            </Button>
          </div>
          <p className="whitespace-pre-wrap break-words">{row.text}</p>
          <p className="text-muted-foreground">
            {row.expired ? '已过期' : row.valid_until ? '有效至 ' + row.valid_until : '长期有效'} · 复用 {row.uses}{' '}
            次，其中改写 {row.edited} 次 · {formatTimestamp(row.saved)}
          </p>
        </li>
      ))}
    </ul>
  )
}

function useCatalog({ ctx, platform, refresh }: Props) {
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState('')
  const [open, setOpen] = useState(false)
  const [selected, setSelected] = useState<Entry>()
  const pending = useRef<AbortController | null>(null)
  const login = useValue($loginStatusRevision)

  function close() {
    pending.current?.abort()
    setOpen(false)
    setPage(undefined)
    setSelected(undefined)
  }

  useEffect(() => {
    close()

    return () => pending.current?.abort()
  }, [ctx, platform, login])

  async function read(number: number, remove?: Entry) {
    pending.current?.abort()
    const request = new AbortController()
    pending.current = request
    setPage(undefined)
    setSelected(undefined)
    setError('')
    setOpen(true)

    try {
      if (remove) {
        await ctx.rest('/messages/site-answers', {
          method: 'POST',
          body: { platform, revision: remove.revision, withdraw: remove.withdraw, confirmed: true }
        })

        if (request.signal.aborted) {
          return
        }

        refresh()
      }

      const data = await ctx.rest<Page>(
        '/messages/site-answers?' + new URLSearchParams({ platform, page: String(number) })
      )

      if (!request.signal.aborted) {
        setPage(data)
      }
    } catch {
      if (!request.signal.aborted) {
        setError(remove ? '撤回结果未确认，请重新查看本站答复。' : '暂时无法查看，请核对当前主题和本站登录账号。')

        if (remove) {
          refresh()
        }
      }
    }
  }

  return { open, page, error, read, close, selected, select: setSelected }
}

interface BookProps extends Props {
  source: string
  protocol?: number
}

export function SiteAnswerBook({ source, protocol, ...props }: BookProps) {
  if (protocol !== 1 || !siteComments(props.platform, source)) {
    return null
  }

  return <Catalog {...props} key={props.platform} />
}

function Catalog(props: Props) {
  const { open, page, error, read, close, selected, select } = useCatalog(props)

  return (
    <>
      <Button onClick={() => void read(1)} size="sm" variant="outline">
        本站答复
      </Button>
      {open && (
        <Dialog
          onOpenChange={visible => {
            if (!visible) {
              close()
            }
          }}
          open
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>本站答复{page ? '（' + page.total + '）' : ''}</DialogTitle>
              <DialogDescription>
                {page ? '账号 ' + page.account + ' · ' : ''}
                仅匹配本主题完全相同的评论。每条评论只统计首次复用本版答复时的选择，发送结果需到网站核对。
              </DialogDescription>
            </DialogHeader>
            {error && (
              <div className="space-y-2">
                <p role="alert">{error}</p>
                <Button onClick={() => void read(1)} size="sm" variant="outline">
                  重新查看本站答复
                </Button>
              </div>
            )}
            {!error && !page && <p role="status">正在读取本站答复…</p>}
            {page && <Entries page={page} select={select} />}
            <DialogFooter>
              {page && page.pages > 1 && (
                <>
                  <Button
                    disabled={page.page <= 1}
                    onClick={() => void read(page.page - 1)}
                    size="sm"
                    variant="outline"
                  >
                    上一页
                  </Button>
                  <span>
                    第 {page.page} 页，共 {page.pages} 页
                  </span>
                  <Button
                    disabled={page.page >= page.pages}
                    onClick={() => void read(page.page + 1)}
                    size="sm"
                    variant="outline"
                  >
                    下一页
                  </Button>
                </>
              )}
              <Button onClick={close} size="sm" variant="ghost">
                关闭答复列表
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
      {selected && page && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel="确认撤回"
          description="以后不再建议这条答复。已经逐条复核保存的回复草稿不受影响。"
          onClose={() => select(undefined)}
          onConfirm={() => read(page.page, selected)}
          open
          title="撤回这条本站答复？"
        >
          <p className="max-h-40 overflow-auto whitespace-pre-wrap break-words">{selected.text}</p>
        </ConfirmDialog>
      )}
    </>
  )
}
