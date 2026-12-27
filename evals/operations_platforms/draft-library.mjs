/** Retire an editor lesson on a safe ordinary page after the editor disappears. */
import assert from 'node:assert/strict'
import { expect } from '@playwright/test'

export async function retireDraft({ guest, panel, service, calls, click, clean }) {
  const here = guest.url()
  const manage = () => click('接管并管理草稿规则')
  const status = () => service.send({ draftLesson: 'trainingTarget' })
  const region = panel.getByRole('region', { name: '已学草稿规则' })
  await guest.evaluate(() => {
    document.querySelector('#new').remove()
    document.body.insertAdjacentHTML('beforeend', '<main><input type="password"></main>')
  })
  await manage()
  await expect(panel.getByRole('alert')).toContainText('敏感')
  assert.equal(calls.includes('library'), false)

  await guest.evaluate(() => document.querySelector('main').replaceChildren())
  await manage()
  await expect(region).toContainText('已验证 2/2 次')
  await expect(region).toContainText('demo-author')
  await click('停用草稿字段')
  await click('取消')
  assert.ok((await status()).verified)
  await click('停用草稿字段')
  await guest.evaluate(() => {
    document.querySelector('a').href = '/profile/someone-else'
  })
  await click('确认停用规则')
  await expect(panel.getByRole('alert')).toContainText('已变化')
  assert.ok(!calls.includes('pause_draft'))

  await guest.evaluate(() => {
    document.querySelector('a').href = '/profile/demo-author'
  })
  await manage()
  await click('停用草稿字段')
  await click('确认停用规则')
  await expect(region).toContainText('已停用')
  const paused = await status()
  assert.equal(paused.verified, false)
  assert.equal(paused.blocked, true)
  assert.deepEqual(paused.limits, { title: -1, body: -1 })

  await click('删除草稿字段')
  await click('确认删除规则')
  await expect(panel.getByRole('alert')).toContainText('变更结果未确认')
  await expect(region).toHaveCount(0)
  await manage()
  await expect(region).toContainText('没有已学')
  assert.equal((await status()).version, 0)
  assert.deepEqual(
    calls.filter(x => ['library', 'pause_draft', 'erase_draft'].includes(x)),
    ['library', 'library', 'pause_draft', 'erase_draft', 'library']
  )
  assert.equal(guest.url(), here)
  await clean()
  console.log(
    'Missing editor: sensitive screen, cancellation, account switch, pause and lost deletion response checked.'
  )
}

export async function readReceipts({ guest, panel, click, calls, training, outcome }, checked) {
  const here = guest.url()
  const begin = calls.length
  const history = panel.getByRole('region', { name: '本站填写记录' })
  const result = outcome === 'filled' ? '已读回文字' : '填写未确认'
  const source = training ? '训练稿' : '普通稿件'
  await click('查看填写记录')
  await expect(history).toContainText(source + ' · ' + result)
  if (checked) await expect(history).toContainText('公开署名与填写账号不一致')
  else await expect(history).not.toContainText('网页核对')
  await click('只看填写未确认')
  await expect(history).toContainText(outcome === 'filled' ? '没有填写未确认的记录' : source + ' · ' + result)
  await click('查看全部记录')
  await expect(history).toContainText(source + ' · ' + result)
  assert.deepEqual(
    calls.slice(begin).filter(action => !['/policy', '/worker/web-check'].includes(action)),
    ['history', 'history', 'history']
  )
  assert.equal(guest.url(), here)
}

export async function checkUncertain({ guest, panel, click, calls }) {
  const here = guest.url()
  const before = calls.length
  const history = panel.getByRole('region', { name: '本站填写记录' })
  await click('只看待核对')
  await expect(history).toContainText('待核对 1 条')
  await expect.poll(async () => {
    if (await history.getByText('登记人工核对').isVisible()) return true
    await click('刷新填写记录')
    await expect(history).toContainText('待核对 1 条')
    return false
  }, { timeout: 12000 }).toBe(true)
  await history.getByText('登记人工核对').click()
  await click('已在草稿箱找到')
  await click('取消')
  assert.ok(!calls.includes('review_fill'))
  await click('已在草稿箱找到')
  await click('确认登记核对')
  await expect(history).toContainText('没有待核对的填写记录')
  await click('查看全部记录')
  await expect(history).toContainText('人工核对 · 已在草稿箱找到')
  await expect(history).toContainText('填写未确认 1 条，待核对 0 条')
  await click('撤销核对')
  await click('确认撤销核对')
  await expect(history).toContainText('已恢复待核对')
  await expect(history).toContainText('填写未确认 1 条，待核对 1 条')
  assert.deepEqual(calls.slice(before).filter(action =>
    !['/policy', '/worker/web-check', 'history'].includes(action)), ['review_fill', 'review_fill'])
  assert.equal(guest.url(), here)
  console.log('Cancelled, confirmed and reopened. No repeat fill or submission and no navigation.')
}
