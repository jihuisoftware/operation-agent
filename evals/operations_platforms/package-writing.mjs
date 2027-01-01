/** Use only the local writing editor and the synthetic originals in the isolated workspace. */
import { readFile, writeFile } from 'node:fs/promises'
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

async function backup(window, name, localOnly) {
  await window.locator('[data-tour="sidebar-nav-operations:settings-nav"]').click()
  await window.getByRole('button', { name: /^存储与备份/ }).click()
  await window.getByText('备份整个业务', { exact: true }).click()
  await window.getByRole('button', { name: '创建并校验本地备份', exact: true }).click()
  const pending = window.getByRole('region', { name: '备份前核对草稿' })
  const result = window.getByText(/备份位于后台所在电脑/)
  if (localOnly) {
    await expect(pending).toContainText(name, { timeout: 15000 })
    await expect(result).toHaveCount(0)
    await pending.getByRole('button', { name: '仅备份后台已保存内容', exact: true }).click()
  }
  await expect(result).toBeVisible({ timeout: 30000 })
  const file = path.basename((await result.innerText()).trim())
  if (localOnly) {
    await expect(result).toContainText('未包含本机未同步的修改')
    await pending.getByRole('button', { name: /打开草稿/ }).click()
    await expect(window.getByLabel('稿件标题', { exact: true })).toHaveValue(name)
  } else {
    await expect(pending).toHaveCount(0)
  }
  return file
}

async function checkFirstInput(window, root, backupDrafts, peer) {
  const button = name => window.getByRole('button', { name, exact: true })
  const recent = window.getByRole('navigation', { name: '创作草稿' })
  const heading = window.getByLabel('稿件标题', { exact: true })
  const editor = window.getByLabel('正文编辑器', { exact: true })
  const name = '临时笔记'
  const body = '记得问店主店名的来历。'
  await recent.getByRole('button', { name: '新建文章' }).click()
  await expect(heading).toHaveValue('')
  await heading.fill(name)
  await editor.click()
  await window.keyboard.insertText(body)
  await expect(editor).toContainText(body)
  await recent.getByText(edited, { exact: true }).click()
  await expect(heading).toHaveValue(edited)
  const local = recent.getByRole('button').filter({ hasText: name })
  await expect(local).toContainText('本机暂存')

  // Drop all in-memory writers. The list now has to recover the unsaved
  // first edit from the private journal without an API receipt or its URL.
  await window.reload({ waitUntil: 'domcontentloaded' })
  const content = window.locator('[data-tour="sidebar-nav-operations:content-nav"]')
  const later = window.getByText('稍后再选择提供方', { exact: true })
  await expect(async () => {
    if (await later.isVisible()) await later.click({ timeout: 3000 })
    await content.click({ trial: true, timeout: 750 })
  }).toPass({ timeout: 60000 })
  const before = backupDrafts && await backup(window, name, true)
  await content.click()
  await window.getByRole('navigation', { name: /^内容(?:作品)?分类$/ }).getByRole('button', { name: '草稿', exact: true }).click()
  const list = window.getByRole('region', { name: '最近草稿' })
  const row = list.getByText(name, { exact: true })
  await expect(row).toBeVisible()
  await button('删除本机草稿：' + name).click()
  await expect(row).toHaveCount(0)
  await button('撤销删除').click()
  await row.click()
  await expect(heading).toHaveValue(name)
  await expect(editor).toContainText(body)
  await expect(window.getByText('本机暂存 · 请保存草稿', { exact: true })).toBeVisible()
  await button('保存草稿 ⌘S').click()
  await expect(window.getByText('已保存', { exact: true }).first()).toBeVisible()
  await expect(local).toHaveCount(1)
  await expect(local).not.toContainText('本机暂存')
  if (peer) {
    const { checkConflict } = await import('./package-writing-conflict.mjs')
    await checkConflict(window, root, peer)
  }
  if (backupDrafts) {
    const after = await backup(window, name, false)
    await writeFile(path.join(root, 'archive-order.json'), JSON.stringify([before, after]), { flag: 'wx' })
  }
  console.log('first local input, renderer reload, removal, restore and explicit save verified')
}

export async function exercise(window, stage, root, firstInput, backupDrafts, peer) {
  window.setDefaultTimeout(15000)
  try {
    await checkEditor(window, stage, root)
    if (firstInput) await checkFirstInput(window, root, backupDrafts, peer)
  } catch (error) {
    console.error('local editor', await window.locator('aside details[open]').allTextContents(),
      await window.getByRole('alert').allTextContents())
    throw error
  }
  console.log(stage, 'local manuscript window verified')
}
