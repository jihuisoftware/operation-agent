import {
  Badge, Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
  EmptyState, ErrorState, Loader, type PluginContext,
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue
} from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { loginLabels, type LoginOwner, type PlatformLogin } from './login-state'
import { PlatformAppIcon } from './platform-app-icon'

interface LoginChange {
  id: number
  platform: string
  name: string
  at: string
  previous: PlatformLogin['state']
  state: PlatformLogin['state']
  source: string
  reason?: string
}

interface HistoryPage {
  items: LoginChange[]
  before: number | null
}

interface HistoryProps {
  ctx: PluginContext
  owner: LoginOwner
  platforms: PlatformLogin[]
}

export function LoginHistory(props: HistoryProps) {
  return (
    <Dialog>
      <DialogTrigger asChild><Button size="sm" variant="outline">查看登录日志</Button></DialogTrigger>
      <DialogContent bodyClassName="flex max-h-[85vh] flex-col gap-4 overflow-hidden p-5" className="w-[94vw] max-w-5xl">
        <DialogHeader>
          <DialogTitle>登录日志</DialogTitle>
          <DialogDescription>自动检查只记录首次结果、状态变化和换号。手动检查和任务核验逐次记录。时间为本机时间。</DialogDescription>
        </DialogHeader>
        <LoginChecks {...props} />
      </DialogContent>
    </Dialog>
  )
}

function LoginChecks({ ctx, owner, platforms }: HistoryProps) {
  const [platform, setPlatform] = useState('all')
  const [cursors, setCursors] = useState<number[]>([])
  const [page, setPage] = useState<HistoryPage | null>(null)
  const [error, setError] = useState('')
  const before = cursors.at(-1)

  useEffect(() => {
    let disposed = false
    const params = new URLSearchParams()
    if (platform !== 'all') { params.set('platform', platform) }
    if (cursors.length) { params.set('before', String(cursors.at(-1))) }
    setPage(null)
    setError('')
    const path = '/platforms/login-history' + (params.size ? '?' + params.toString() : '')
    let timer: ReturnType<typeof setTimeout>
    const read = async () => {
      try {
        const result = await ctx.rest<HistoryPage>(path, { owner })
        if (!Array.isArray(result.items)) { throw new Error('请更新运营服务后重试') }
        if (!disposed) { setPage(result); setError('') }
      } catch (reason) {
        if (!disposed) { setError(String(reason)) }
      }
      if (!disposed && !cursors.length) { timer = setTimeout(read, 2000) }
    }
    void read()
    return () => { disposed = true; clearTimeout(timer) }
  }, [ctx, owner, platform, cursors])

  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <Select onValueChange={value => { setPlatform(value); setCursors([]) }} value={platform}>
          <SelectTrigger aria-label="筛选日志平台" className="w-40" size="sm"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部平台</SelectItem>
            {platforms.map(item => <SelectItem key={item.id} value={item.id}>{item.name}</SelectItem>)}
          </SelectContent>
        </Select>
        <Button onClick={() => setCursors([])} size="sm" variant="ghost">刷新日志</Button>
        <span className="ml-auto text-xs text-muted-foreground">{before ? '正在查看历史记录' : '自动刷新日志，不触发登录检查'}</span>
      </div>
      {error && <ErrorState description={error} title="登录日志读取失败" />}
      {!page && !error && <Loader label="正在读取登录日志" />}
      {page?.items.length === 0 && <EmptyState description="在运营平台或任务中检查账号后，记录会显示在这里。" title="暂无登录日志" />}
      {!!page?.items.length && (
        <div className="min-h-0 overflow-auto" key={before ?? 'latest'}>
          <table aria-label="登录检查记录" className="w-full text-left text-xs whitespace-nowrap">
            <thead className="sticky top-0 z-10 bg-muted text-muted-foreground">
              <tr>{['检查时间', '平台', '登录状态', '检查来源', '原因'].map(label => (
                <th className="px-3 py-2 font-medium" key={label} scope="col">{label}</th>
              ))}</tr>
            </thead>
            <tbody className="divide-y divide-border">
              {page.items.map(item => (
                <tr className="hover:bg-muted/50" key={item.id}>
                  <td className="px-3 py-2 tabular-nums"><time dateTime={item.at}>{new Date(item.at).toLocaleString('zh-CN', { hour12: false })}</time></td>
                  <td className="px-3 py-2"><span className="flex items-center gap-2"><PlatformAppIcon compact platform={item.platform} />{item.name}</span></td>
                  <td className="px-3 py-2">
                    {item.previous !== 'unchecked' && item.previous !== item.state && <span className="text-muted-foreground">{loginLabels[item.previous]} → </span>}
                    <Badge variant={item.state === 'logged_in' ? 'success' : 'muted'}>{loginLabels[item.state]}</Badge>
                  </td>
                  <td className="px-3 py-2">{item.source}</td>
                  <td className="px-3 py-2">{item.reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(before || page?.before) && (
        <div className="flex items-center gap-2">
          <Button disabled={!before} onClick={() => setCursors(items => items.slice(0, -1))} size="sm" variant="outline">上一页</Button>
          <span>第 {cursors.length + 1} 页</span>
          <Button disabled={!page?.before} onClick={() => { if (page?.before) { setCursors([...cursors, page.before]) } }}
            size="sm" variant="outline">下一页</Button>
        </div>
      )}
    </>
  )
}
