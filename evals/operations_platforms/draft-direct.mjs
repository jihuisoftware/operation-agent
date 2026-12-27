/** User opens their own public articles that never appeared in the search response. */
import assert from 'node:assert/strict'
import { expect } from '@playwright/test'

export async function verifyOpenedArticle({ guest, origin, panel, click, calls, outcome }) {
  const requests = []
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
  await expect(panel.getByRole('status')).toContainText('标题、正文、署名均一致')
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
  await click('结束接管')
  await expect.poll(() => panel.evaluate(() => window.finished)).toBe(true)
  assert.equal(calls.filter(task => task === 'public_finish').length, 2)
  assert.deepEqual(requests, ['/post/fresh-27','/post/copy-28','/post/public'].map(path => origin+path))
  console.log('Direct public comparison: no search, no pre-consent excerpt, wrong author rejected, two matches flagged.')
}
