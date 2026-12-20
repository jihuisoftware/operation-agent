import { Button } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { ManualPlatform } from './workspace-state'

type Api = NonNullable<NonNullable<Window['hermesDesktop']>['androidUsb']>
export type Lesson = NonNullable<Parameters<Api['invoke']>[0]['lesson']>
export type LessonResult = Extract<Awaited<ReturnType<Api['invoke']>>, { kind: 'lesson' }>

interface Props {
  pages: ManualPlatform[]
  pending?: Extract<Awaited<ReturnType<Api['invoke']>>, { kind: 'recoveries' }>['pending']
  findPending: (sites: string[]) => void
  result?: LessonResult
  busy: boolean
  send: (lesson: Lesson) => void
}

const labels = { none: '尚未关联', linked: '仅关联应用', one: '已收集一次示范', candidate: '待试跑',
  pending: '等待原试跑回执', verified: '离线试跑通过', drift: '结果不符，已停用' }

const modes = { search: '搜索', title: '搜索并把标题填入草稿', summary: '搜索并把摘要填入草稿' }
const topics = ['山野', '海岸', '书店']
const pendingLabels = { trial: '试跑', card: '存卡', reservation: '尚未授权' }
const cards = { q0: '山野漫步 · 沿小径寻找春色', q1: '海岸观潮 · 从栈桥眺望浪花', q2: '书店一日 · 在窗边读一本书' }

function LessonBoard({ board, busy, send }: {
  board: NonNullable<LessonResult['state']['board']>
  busy: boolean
  send: (operation: Lesson['operation']) => void
}) {
  return <section aria-label="离线练习板" className="space-y-2 border-t pt-2">
    <p className="font-medium">离线练习板 · {cards[board.card]}</p>
    {board.state === 'ready' && <>
      <p>在教学场保留试跑草稿，点「允许存卡一次或展示原回执」，再选保存位置。每个演示账号每组素材限存一次。只存本地，不向网站发布。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => send('boardWeb')} size="sm" variant="outline">存到网页练习板</Button>
        <Button disabled={busy} onClick={() => send('boardPhone')} size="sm" variant="outline">存到手机练习板</Button>
      </div>
    </>}
    {board.state === 'pending' && board.owner && board.can_cancel === true && <>
      <p>本机已领取这张卡，尚未发放存卡许可。取消领取后可重新选择保存位置，不会自动存卡。</p>
      <Button disabled={busy} onClick={() => send('boardCancel')} size="sm" variant="outline">取消本次领取</Button>
    </>}
    {board.state === 'pending' && board.owner && !board.can_cancel && <>
      <p>结果待核对。在原手机选择同一素材，点「允许存卡一次或展示原回执」。没有回执时请人工核对，不会重发。</p>
      <Button disabled={busy} onClick={() => send('boardReceipt')} size="sm">仅核对存卡回执</Button>
    </>}
    {board.state === 'pending' && !board.owner && <p>其他终端已领取，由原手机核对结果。</p>}
    {board.state === 'saved' && <p role="status">已存到{board.surface === 'web' ? '网页' : '手机'}练习板，无需再存。</p>}
  </section>
}

export function AndroidLesson({ pages, result, busy, send, pending, findPending }: Props) {
  const [site, setSite] = useState('')
  const available = pages.filter(page => page.url.startsWith('https://'))
  const state = result?.site === site ? result.state : undefined

  function request(operation: Lesson['operation']) {
    send({ site, operation, revision: state?.revision ?? 0 })
  }

  const third = topics.find((_, index) => !state?.queries?.includes('q' + index))

  return <details className="space-y-2">
    <summary className="cursor-pointer font-medium">关联应用与示范学习</summary>
    {!available.length ? <p>请先在运营平台添加使用 HTTPS 的网站。</p> : <>
      <p>普通应用仅登记安装信息，手机账号待核验。示范和试跑仅限离线「营运教学场」。不会录屏、发送给模型或授权发布。</p>
      <Button disabled={busy} onClick={() => findPending(available.map(page => page.id))} size="sm" variant="outline">
        查找这台手机待核对的回执
      </Button>
      {pending && <div aria-label="本主题待核对回执" className="space-y-1">
        <p role="status">{pending.length ? '选择一条查看进度。核对前不会读取教学场内容或重复执行。' : '此手机在当前主题没有待核对的教学回执。'}</p>
        {pending.map(row => <div key={row.site}>
          <Button disabled={busy} onClick={() => {
            setSite(row.site)
            send({ site: row.site, operation: 'status', revision: 0 })
          }} size="sm" variant="link">
            {available.find(page => page.id === row.site)?.name} · 演示账号{row.login === 'alpha' ? '甲' : '乙'} · {topics[Number(row.card[1])]} · {pendingLabels[row.kind]}
          </Button>
        </div>)}
      </div>}
      <select aria-label="手机应用对应的网站" className="w-full rounded border bg-background p-2" disabled={busy}
        onChange={event => setSite(event.target.value)} value={site}>
        <option value="">选择已添加的网站</option>
        {available.map(page => <option key={page.id} value={page.id}>{page.name}</option>)}
      </select>
      {site && <Button disabled={busy} onClick={() => request('status')} size="sm" variant="outline">查看关联记录</Button>}
    </>}
    {state && <>
      <p className="break-all" role="status">{state.origin} · {labels[state.stage]}</p>
      {state.packageName && <p className="break-all">{state.packageName} · 版本号 {state.version}
        {state.login && ' · 演示账号' + (state.login === 'alpha' ? '甲' : '乙')}</p>}
      {state.mode && <p>示范步骤为{modes[state.mode]}。使用「{topics.filter((_, i) => state.queries?.includes('q' + i)).join('、')}」示范。</p>}
      {state.stage === 'none' && <>
        <p>在手机上打开对应应用。若使用教学场，先选一组素材并搜索，可选填标题或摘要，再点「向电脑展示这次示范」。本次连接需选择可信的教学 APK 核验。</p>
        <Button disabled={busy} onClick={() => request('bind')} size="sm">关联前台应用</Button>
      </>}
      {state.stage === 'one' && <>
        <p>换一组素材，按相同步骤操作并再次展示。只记录样例编号和结果，手机上可随时停止并清空。</p>
        <Button disabled={busy} onClick={() => request('sample')} size="sm">采集第二次示范</Button>
      </>}
      {state.stage === 'candidate' && <>
        <p>在教学场选「{third}」，允许上方步骤执行一次。结果仅留在练习页面，停在提交前。</p>
        <Button disabled={busy} onClick={() => request('begin')} size="sm">试跑第三组素材</Button>
      </>}
      {state.stage === 'pending' && <>
        <p>请保留手机上的结果。只检查原回执，不会再次执行。若回执已消失，请先人工核对。</p>
        <Button disabled={busy} onClick={() => request('finish')} size="sm">仅核对试跑结果</Button>
      </>}
      {state.stage === 'verified' && state.board && <LessonBoard board={state.board} busy={busy} send={request} />}
      {state.stage !== 'none' && state.stage !== 'pending' &&
        <Button disabled={busy} onClick={() => request('recheck')} size="sm" variant="outline">复核应用身份</Button>}
      {state.stage !== 'none' && <Button disabled={busy} onClick={() => request('discard')} size="sm" variant="ghost">移除关联和示范</Button>}
    </>}
  </details>
}
