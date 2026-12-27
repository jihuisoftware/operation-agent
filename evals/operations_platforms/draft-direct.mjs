/** User opens their own public articles that never appeared in the search response. */
import assert from 'node:assert/strict'
import { expect } from '@playwright/test'

export async function verifyOpenedArticle({ guest, origin, panel, click, calls, outcome }) {
  const requests = []
  const start = calls.length
  guest.on('request', request => requests.push(request.url()))
  const open = async pathname => {
    await guest.goto(origin + pathname)
    await panel.evaluate(url => {
      window.finished = false
      window.navigate(url)
    }, guest.url())
    await guest.evaluate(() => {
      window.reads = []
      for (const node of document.querySelectorAll('article h1,article p')) {
        const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'innerText')
        Object.defineProperty(node, 'innerText', {
          get() {
            window.reads.push(node.tagName)
            return original.get.call(node)
          }
        })
      }
    })
  }
  const consent = panel.getByRole('region', {name:'核对公开作品'})
  const identify = async () => {
    await click('接管并识别公开作品页')
    await expect(consent).toContainText('demo-author')
    await expect(consent).toContainText(guest.url())
  }
  const confirm = () => click('只核对这篇作品')
  const checkReads = async expected => assert.deepEqual(await guest.evaluate(() => window.reads), expected)
  await open('/post/fresh-27')
  await identify()
  await click('取消核对')
  await expect(consent).toHaveCount(0)
  assert.equal(calls.at(-1), 'public_inspect')
  await checkReads([])

  await identify()
  await guest.evaluate(() => {document.querySelector('[rel=author]').href='/profile/another'})
  await confirm()
  await expect(panel.getByRole('alert')).toContainText('作者链接')
  assert.equal(calls.at(-1), 'public_read')
  await checkReads([])
  await guest.evaluate(() => {document.querySelector('[rel=author]').href='/profile/demo-author'})
  await identify()
  await confirm()
  // The preceding search found the original article before its byline changed.
  // A second matching address already requires review.
  await expect(panel.getByRole('status')).toContainText('多个公开地址')
  await checkReads(['H1','P'])
  await open('/post/copy-28')
  await identify()
  await confirm()
  await expect(panel.getByRole('status')).toContainText('多个公开地址')
  await checkReads(['H1','P'])

  await open('/post/public')
  await click('接管并管理草稿规则')
  await click('查看填写记录')
  const history = panel.getByRole('region', {name:'本站填写记录'})
  await expect(history).toContainText('多个公开地址')
  await expect(history).toContainText(outcome === 'uncertain' ? '填写未确认 1 条' : '填写未确认 0 条')
  await guest.evaluate(() => {
    document.querySelector('article p').textContent = '同一地址上的公开文章有了新的内容。冲泡前先温壶，水温和研磨粗细要分开记录。'
  })
  await identify()
  await confirm()
  await expect(panel.getByRole('status')).toContainText('原公开地址的标题或正文已变化')
  await checkReads(['H1', 'P'])
  await identify()
  await confirm()
  await expect(panel.getByRole('status')).toContainText('原公开地址的标题或正文已变化')
  await checkReads(['H1', 'P', 'H1', 'P'])
  await click('接管并管理草稿规则')
  await click('查看公开页差异')
  const differences = panel.getByRole('region', { name: '本站公开页差异' })
  await expect(differences).toContainText('公开页差异 4 条，待核对 4 条')
  await expect(differences).not.toContainText(/茶🍵|冲泡前先温壶|post\/|draft\.invalid/)
  const first = differences.getByRole('listitem').first()
  await expect(first).toContainText('地址 1')
  await expect(first).toContainText('标题或正文已变化')
  await first.getByRole('button', { name: '标记差异已核对' }).click()
  await click('取消')
  assert.ok(!calls.slice(start).includes('review_discrepancy'))
  await first.getByRole('button', { name: '标记差异已核对' }).click()
  await click('确认已核对差异')
  await expect(differences).toContainText('待核对 3 条')
  await click('查看全部差异')
  await click('撤销差异核对')
  await click('确认撤销差异核对')
  await expect(differences).toContainText('已恢复差异待核对')
  await expect(differences).toContainText('待核对 4 条')
  await checkReads(['H1', 'P', 'H1', 'P'])
  await click('查看填写记录')
  await expect(history).toContainText(outcome === 'uncertain' ? '填写未确认 1 条' : '填写未确认 0 条')
  await click('结束接管')
  await expect.poll(() => panel.evaluate(() => window.finished)).toBe(true)
  const checks = calls.slice(start)
  assert.equal(checks.filter(task => task === 'public_finish').length, 4)
  assert.equal(checks.filter(task => task === 'review_discrepancy').length, 2)
  assert.ok(!checks.some(task => ['preview','fill','record','review_fill'].includes(task)))
  assert.deepEqual(requests, ['/post/fresh-27','/post/copy-28','/post/public'].map(path => origin+path))
  console.log('Three public addresses retained. One changed original, no duplicate difference, separate review and undo.')
}
