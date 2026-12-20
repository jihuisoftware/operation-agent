import { Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, host, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { type CopyHistory, CopyList } from './android-asset'
import type { RecordRow } from './types'
import { $workspaces, ownerKey } from './workspace-state'

interface Props {
  row: RecordRow
  covers: boolean
}

export function AssetPhoneHistory({ row, covers }: Props) {
  const owner = useValue(host.state.requestOwner)
  const state = useValue($workspaces)[ownerKey(owner)]
  const connected = useValue(host.state.gateway) === 'open'
  const api = window.hermesDesktop?.androidUsb
  const { business_id: business, topic_id: topic } = row

  if (!api || !connected || owner.connectionId !== 'local' || !owner.profile || row.revoked ||
    typeof business !== 'string' || typeof topic !== 'string' || business !== state?.selected?.business_id ||
    topic !== state.selected.topic_id || business !== state.catalog?.current_business_id) { return null }

  const company = state.catalog.businesses.find(item => item.id === business)
  const account = state.catalog.accounts.find(item => item.id === company?.account)

  if (!company || company.paused || company.archived || !account ||
      !state.catalog.topics.some(item => item.id === topic && item.business_id === business && !item.archived)) {
    return null
  }

  return <HistoryButton api={api} asset={{ business, topic, digest: row.id, covers }}
    key={JSON.stringify([owner.profile, business, topic, state.catalog.run_epoch, account.id, account.identity,
      account.conflict, account.held, row.id, row.consent_revision, covers])}
    name={String(row.name)} profile={owner.profile} />
}

type Api = NonNullable<NonNullable<Window['hermesDesktop']>['androidUsb']>

interface HistoryProps {
  api: Api
  profile: string
  name: string
  asset: NonNullable<Parameters<Api['invoke']>[0]['asset']>
}

function HistoryButton(props: HistoryProps) {
  const [open, setOpen] = useState(false)

  return <>
    <Button aria-label={'查看手机记录 · ' + props.name} onClick={() => setOpen(true)} size="sm" variant="link">手机记录</Button>
    <Dialog onOpenChange={setOpen} open={open}>
      {open && <HistoryDialog {...props} />}
    </Dialog>
  </>
}

function HistoryDialog({ api, profile, name, asset }: HistoryProps) {
  const [history, setHistory] = useState<CopyHistory | 'error'>()
  const { business, topic, digest, covers } = asset

  useEffect(() => {
    let active = true
    void api.invoke({ action: 'copies', connectionId: 'local', profile, asset: { business, topic, digest, covers } }).then(result => {
      if (active) { setHistory(result.kind === 'copies' ? { ...result, digest } : 'error') }
    }).catch(() => { if (active) { setHistory('error') } })

    return () => { active = false }
  }, [api, profile, business, topic, digest, covers])

  return <DialogContent className="max-h-[80vh] overflow-y-auto text-sm">
    <DialogHeader>
      <DialogTitle>手机传输记录</DialogTitle>
      <DialogDescription className="break-all">{name} · 仅查询此配置在本机保留的记录。不会连接手机。</DialogDescription>
    </DialogHeader>
    {!history && <p role="status">正在核对图片授权…</p>}
    {history === 'error' && <p role="alert">未能读取记录，请核对当前业务、主题和图片授权后重新打开。</p>}
    {history && history !== 'error' && <>
      <CopyList {...history} />
      <p>需要确认原图时，请在「运营平台」连接对应编号的手机。撤回授权不会删除手机已有的图片。</p>
    </>}
  </DialogContent>
}
