import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { AssetImage } from './asset-image'

interface Grid {
  account: string
  candidate: string
  recent: { asset: string; title: string; similar: boolean }[]
}
export function CoverGrid({ ctx, id }: { ctx: PluginContext; id: string }) {
  const [grid, setGrid] = useState<Grid>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const load = async () => {
    setBusy(true)
    setGrid(undefined)
    setError('')
    try {
      setGrid(await ctx.rest<Grid>('/operator/cover-grid?content=' + encodeURIComponent(id)))
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-2">
      <Button variant="outline" disabled={busy} onClick={() => void load()}>
        {busy ? '正在比较…' : grid ? '重新核对账号并预览' : '预览主页九宫格'}
      </Button>
      {error && <p role="alert">{error}</p>}
      {grid && (
        <>
          <p>小红书 · {grid.account} · 当前主题。首格为模拟位置，其余为近期已发布封面。</p>
          <div className="grid max-w-lg grid-cols-3 gap-2">
            {[{ asset: grid.candidate, title: '当前候选', similar: false }, ...grid.recent].map((row, index) => (
              <figure key={index + row.asset}>
                <AssetImage className="aspect-[3/4] w-full rounded object-cover" ctx={ctx} id={row.asset} thumbnail />
                <figcaption className="truncate text-xs">
                  {row.similar ? '构图相近 · ' : ''}
                  {row.title}
                </figcaption>
              </figure>
            ))}
          </div>
          {grid.recent.some(r => r.similar) && (
            <p>可继续沿用系列风格，或在设计封面中复用底图重新排版。预览不会生成图片。</p>
          )}
          <Button variant="link" onClick={() => setGrid(undefined)}>
            收起预览
          </Button>
        </>
      )}
    </div>
  )
}
