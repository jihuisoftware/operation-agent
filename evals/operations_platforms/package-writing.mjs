/** Use only the local writing editor and the synthetic originals in the isolated workspace. */
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { expect } from '@playwright/test'

const title = '街角随记'
const edited = title + ' · 续写'
const addition = '门口放着两盆花。'

async function checkImages(editor, root) {
  const images = editor.locator('[data-writing-image]')
  await expect(images).toHaveCount(2)
  for (const [index, name] of ['blue.png', 'green.png'].entries()) {
    const frame = images.nth(index)
    await frame.scrollIntoViewIfNeeded()
    const image = frame.locator('img')
    const bytes = await readFile(path.join(root, name))
    await expect(image).toHaveAttribute('src', 'data:image/png;base64,' + bytes.toString('base64'))
    await expect.poll(() => image.evaluate(node => node.complete && node.naturalWidth > 0)).toBe(true)
  }
}

async function checkOriginal(window, root) {
  const file = window.getByLabel('选择第 1 张原图', { exact: true })
  const choose = window.getByRole('button', { name: '选择原图并核对', exact: true }).first()
  const select = async name => {
    const [picker] = await Promise.all([window.waitForEvent('filechooser'), choose.click()])
    await picker.setFiles(path.join(root, name))
  }
  const confirm = window.getByRole('button', { name: '确认授权这张图', exact: true })
  await select('green.png')
  await expect(window.getByRole('alert').filter({ hasText: '与草稿原图不一致' })).toBeVisible()
  await expect(confirm).toHaveCount(0)

  await select('blue.png')
  await expect(confirm).toBeVisible()
  await window.keyboard.press('Escape')
  await expect(confirm).toHaveCount(0)
  const previous = await file.elementHandle()
  await window.getByRole('button', { name: '刷新图片状态', exact: true }).click()
  await window.waitForFunction(element => !element.isConnected, previous)
  await previous.dispose()
  await expect(file).toHaveCount(1)
  await select('blue.png')
  await confirm.click()
  await expect(window.getByText('第 1 张 · 已授权', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(file).toHaveCount(0)
}

async function checkEditor(window, stage, root) {
  const button = name => window.getByRole('button', { name, exact: true })
  const original = stage === 'upgrade'
  const expected = original ? title : edited
  await window.getByRole('navigation', { name: /^内容(?:作品)?分类$/ }).getByRole('button', { name: '草稿', exact: true }).click()
  await window.getByRole('region', { name: '最近草稿' }).getByText(expected, { exact: true }).click()
  const heading = window.getByLabel('稿件标题', { exact: true })
  await expect(heading).toHaveValue(expected, { timeout: 20000 })
  const editor = window.getByLabel('正文编辑器', { exact: true })
  await expect(editor.locator('strong').first()).toContainText('这家店的门牌是蓝色的。')
  if (stage === 'return') await expect(editor).toContainText(addition)
  await checkImages(editor, root)
  await window.locator('summary').filter({ hasText: '正文图片与封面选择' }).click()
  const covers = button('设为封面')
  await expect(covers).toHaveCount(2)
  await expect(covers.first()).toHaveAttribute('aria-pressed', 'true')
  await expect(covers.last()).toHaveAttribute('aria-pressed', 'false')
  if (stage === 'rollback') {
    await editor.locator('p').first().click()
    await window.keyboard.press('Meta+ArrowRight')
    await window.keyboard.insertText(addition)
    await expect(editor).toContainText(addition)
    await expect(window.getByText('已保存', { exact: true }).first()).toBeVisible({ timeout: 15000 })
    return
  }
  if (original) {
    await expect(window.getByText('第 1 张 · 需要重新授权', { exact: true })).toBeVisible()
    await checkOriginal(window, root)
  }
  await expect(window.getByText('第 1 张 · 已授权', { exact: true })).toBeVisible()
  await expect(window.getByText('第 2 张 · 需要重新授权', { exact: true })).toBeVisible()
  await expect(window.getByLabel('选择第 2 张原图')).toHaveCount(1)
  if (original) {
    await heading.fill(edited)
    await button('保存草稿 ⌘S').click()
    await expect(window.getByText('已保存', { exact: true }).first()).toBeVisible({ timeout: 15000 })
  }
}

export async function exercise(window, stage, root) {
  window.setDefaultTimeout(15000)
  try {
    await checkEditor(window, stage, root)
  } catch (error) {
    console.error('local editor', await window.locator('aside details[open]').allTextContents(),
      await window.getByRole('alert').allTextContents())
    throw error
  }
  console.log(stage, 'local manuscript window verified')
}
