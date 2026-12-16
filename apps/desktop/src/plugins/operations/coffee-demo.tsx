import { Button, PreviewImage, Textarea } from '@hermes/plugin-sdk'
import { useState } from 'react'
import photo from '../../../../../docs/assets/readme/cover.jpg'
import pen from '../../../../../docs/assets/readme/memo.png'
import sketch from '../../../../../docs/assets/readme/doodle.png'

const covers = [
  ['实拍', photo],
  ['手写', pen],
  ['涂鸦', sketch]
]
export function CoffeeDemo({ close }: { close: () => void }) {
  const [cover, setCover] = useState(0)
  const [approved, setApproved] = useState(false)
  const [copy, setCopy] = useState(
    '今天第三位客人在豆架前问我，怕酸是不是只能买深烘？\n\n我会先问，你平时爱喝什么？喜欢烤坚果还是黑巧？说说你喜欢的味道，比背产区名字更管用。'
  )
  return (
    <section className="mx-auto max-w-3xl space-y-5 p-5 text-sm" aria-label="咖啡店演示">
      <header className="flex flex-wrap items-center justify-between">
        <h1 className="text-xl font-semibold">社区咖啡店 · 离线演示</h1>
        <Button variant="outline" onClick={close}>
          退出演示
        </Button>
      </header>
      <p>以下是示例数据。可以改稿、换封面和模拟审核，不连接模型或平台。退出即重置。</p>
      <p className="text-muted-foreground">今日计划　整理客人提问 → 制作选豆指南 → 店主确认</p>
      <h2 className="text-lg font-semibold">怕酸，怎么选第一包咖啡豆？</h2>
      <div className="grid gap-5 sm:grid-cols-2">
        <PreviewImage alt={covers[cover][0] + '封面'} className="mx-auto w-full max-w-xs" src={covers[cover][1]} />
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {covers.map(([name], i) => (
              <Button
                key={name}
                aria-pressed={cover === i}
                variant={cover === i ? 'default' : 'outline'}
                onClick={() => {
                  setCover(i)
                  setApproved(false)
                }}
              >
                {name}
              </Button>
            ))}
          </div>
          <label className="grid gap-2">
            修改示例正文
            <Textarea
              rows={8}
              value={copy}
              onChange={e => {
                setCopy(e.target.value)
                setApproved(false)
              }}
            />
          </label>
          <Button disabled={!copy.trim() || approved} onClick={() => setApproved(true)}>
            模拟审核通过
          </Button>
          <p role="status">{approved ? '演示日报 · 已审核 1 篇，实际发布 0 篇' : '等我决定 · 1 篇待审核'}</p>
          <p>运营经验　用客人问得最多的一句话做标题。</p>
        </div>
      </div>
    </section>
  )
}
