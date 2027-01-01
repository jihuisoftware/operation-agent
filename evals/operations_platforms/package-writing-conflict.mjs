/** Two local writers, one synthetic draft. Never start a second backend. */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { realpath } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect } from '@playwright/test'

async function peerEdit(root, { payload, manifest, env }, stage) {
  const paths = await Promise.all(['storePython', 'repoDir', 'sitePackages'].map(key =>
    realpath(path.resolve(payload, manifest.runtime[key]))))
  for (const file of paths) assert(file.startsWith(payload + path.sep))
  const [python, repo, packages] = paths
  const script = fileURLToPath(new URL('./local_writing_window.py', import.meta.url))
  execFileSync(python, ['-S', '-B', script, '--probe', stage, repo], {
    cwd: root, input: '{}', timeout: 60000,
    env: { ...env, PYTHONPATH: [repo, packages].join(path.delimiter) }
  })
}

export async function checkConflict(window, root, peer) {
  const button = name => window.getByRole('button', { name, exact: true })
  const title = window.getByLabel('稿件标题', { exact: true })
  const editor = window.getByLabel('正文编辑器', { exact: true })
  const panel = window.getByRole('region', { name: '草稿版本冲突' })
  const local = '保留现场记录'
  await peerEdit(root, peer, 'peer-first')
  await title.fill(local)
  await button('保存草稿 ⌘S').click()
  await button('对照两版').click()
  await expect(panel).toContainText('另一个窗口的初稿。')
  await expect(panel).toContainText('记得问店主店名的来历。')
  await peerEdit(root, peer, 'peer-next')
  await button('保留两版').click()
  await expect(window.getByRole('alert').filter({ hasText: '后台草稿已变化' })).toBeVisible()
  await expect(title).toHaveValue(local)
  await button('重新对照').click()
  await expect(panel).toContainText('另一个窗口的修订。')
  await button('使用后台版本').click()
  await expect(button('放弃本机修改')).toBeVisible()
  await window.keyboard.press('Escape')
  await expect(button('放弃本机修改')).toHaveCount(0)
  await button('保留两版').click()
  await expect(title).toHaveValue('临时笔记')
  await expect(editor).toContainText('另一个窗口的修订。')
  await button('打开本机副本').click()
  await expect(title).toHaveValue(local)
  await expect(editor).toContainText('记得问店主店名的来历。')
  console.log('concurrent edit, stale comparison, cancel and independently recovered copy verified')
}
