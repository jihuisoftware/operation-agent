/** Exercise the signed-in source list against an isolated topic, never the OS clipboard. */
import assert from 'node:assert/strict'
import { expect } from '@playwright/test'

export async function locateOriginal({ guest, panel, target, calls, click }) {
  await guest.evaluate(() => {
    for (const a of document.getAnimations()) a.cancel()
    const duplicate = document.querySelector('[data-comment-id="c-105"]')
    duplicate.querySelector('p').firstChild.nodeValue = '请介绍春茶 🍃'
    duplicate.parentElement.prepend(duplicate)
    window.readIds = []
    const blocker = document.createElement('div')
    blocker.id = 'cover-blocker'
    blocker.style.cssText = 'position:fixed;inset:0;z-index:9999'
    document.body.append(blocker)
  })
  await panel.evaluate(selected => window.focusOriginal(selected), target)
  const locate = () => click('接管并标出原评论')
  const copy = () => click('重新核对并复制回复')
  const ids = () => guest.evaluate(() => window.readIds)
  const copies = () => panel.evaluate(() => window.copies)
  const marked = () =>
    guest.evaluate(() => document.getAnimations().map(item => item.effect.target.closest('li')?.dataset.commentId))
  const change = word =>
    guest.evaluate(text => {
      document.querySelector('[data-comment-id="c-104"] p').firstChild.nodeValue = text
    }, word)

  await locate()
  await expect(panel.getByRole('alert')).toContainText('遮挡')
  assert.deepEqual(await ids(), [])
  await guest.evaluate(() => document.querySelector('#cover-blocker').remove())

  await locate()
  await expect(panel.getByRole('status')).toContainText('编号和原文一致')
  assert.deepEqual(await marked(), ['c-104'])
  assert.deepEqual(await copies(), [])
  await change('同编号已改文')
  assert.deepEqual(await marked(), [])
  await copy()
  await expect(panel.getByRole('alert')).toContainText('无法确认原评论')
  assert.deepEqual(await copies(), [])
  await change('请介绍春茶 🍃')
  await locate()
  await expect(panel.getByRole('status')).toContainText('编号和原文一致')
  await copy()
  await expect.poll(copies).toEqual(['可以，周末整理一份春茶笔记。'])
  assert.deepEqual([...new Set(await ids())], ['c-104'])
  assert.deepEqual(await marked(), ['c-104'])
  assert.equal(calls.filter(step => step === 'comment_finish').length, 4)
  assert.deepEqual(await guest.evaluate(() => [window.clicks, scrollY]), [0, 0])
  await click('结束接管并返回原评论')
  await expect.poll(() => panel.evaluate(() => window.returned)).toBe(target.message)
  await guest.evaluate(() => {
    document.querySelector('[data-comment-id="c-105"] p').firstChild.nodeValue = '秋天采的呢？'
  })
  console.log(
    'Original ID located after reordering. Occlusion and changed text rejected. No reads of identical peers, clicks or real clipboard writes.'
  )
}
