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
