/** Packaged Android file-flow UI, backed only by the dedicated synthetic transport. */
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { expect } from '@playwright/test'
import { initialObservation } from './package-website.mjs'

export async function installPrompts(instance, home, digest, apk = null) {
  return instance.evaluateHandle(({ app, dialog, BrowserWindow }, { home, digest, simulateFocus, apk, trial, reply, article }) => {
    const win = BrowserWindow.getAllWindows()[0]
    // Match the Node homedir() lookup in the main-process transport. On macOS
    // Chromium's app.getPath('home') may report the login directory instead.
    const sdk = home + '/Library/Android/sdk'
    const adb = sdk + '/platform-tools/adb'
    if (process.env.HOME !== home || process.getBuiltinModule('node:os').homedir() !== home) {
      throw new Error('Unexpected transport home')
    }
    if (process.env.ANDROID_HOME !== sdk || process.getBuiltinModule('node:fs').realpathSync(adb) !== adb ||
        app.getPath('userData') !== home + '/desktop-data') throw new Error('Unexpected test transport')
    const prompts = []
    win.show()
    win.focus()
    if (simulateFocus) win.isFocused = () => true
    dialog.showMessageBox = async (parent, options) => {
      const choice = options.buttons?.[1]
      const asset = !apk && options.title === '核对手机原图' && ['保存到手机', '仅核对副本'].includes(choice) &&
        options.detail.includes(digest.slice(0, 12)) && options.detail.includes('演练原图.png')
      const lesson = !trial && !reply && !article && apk && options.title === '手机应用教学' &&
        ['关联当前应用', '采集第二次示范', '试跑一次', '存入手机练习板'].includes(choice) &&
        options.detail.includes('https://lesson.invalid') && options.detail.includes(digest.slice(0, 12)) &&
        options.detail.includes('org.operations.lessonlab')
      const connect = options.title === '连接 Android 手机' && choice === '只读连接'
      const handoff = trial && apk && options.title === '人工试运营' && choice === '交给手机一次' &&
        options.detail.includes('reading.example.org') && options.detail.includes('街角书店') &&
        !/仅供离线核对|周日见面/.test(options.detail)
      const comment = reply && apk && options.title === '小红书公开评论' && options.detail.includes('收件账号 fixture') &&
        (choice === '读取一次' || (['登记线索','确认只读核对'].includes(choice) &&
          options.detail.includes('笔记编号 post1') && options.detail.includes('评论编号 comment1')))
      const preview = reply && apk && options.title === '手机预览评论回复' && choice === '仅预览一次' &&
        options.detail.includes('账号 fixture · 评论 comment1') && !options.detail.includes('演示答复')
      const share = article && apk && options.title === '手机公开文章' && ['核对一次', '确认登记'].includes(choice) &&
        options.detail.includes('https://classroom.invalid/ja/community/posts/作品编号') &&
        !options.detail.includes('/public')
      if (parent !== win || options.defaultId !== 0 || options.cancelId !== 0 ||
          !options.detail?.includes('TestPhone') || !(asset || lesson || connect || handoff || comment || preview || share)) {
        prompts.push('denied')
        return { response: 0 }
      }
      if (handoff && !prompts.includes('取消交接')) {
        prompts.push('取消交接')
        return { response: 0 }
      }
      prompts.push(choice)
      return { response: 1 }
    }
    if (apk) dialog.showOpenDialog = async (parent, options) => {
      const title = trial || reply || article ? '选择本次自行构建的营运收件 APK' : '选择本次自行构建的营运教学场 APK'
      if (parent !== win || options.title !== title) return { canceled: true, filePaths: [] }
      prompts.push(trial || reply || article ? '选择收件 APK' : '选择教学 APK')
      return { canceled: false, filePaths: [apk] }
    }
    return prompts
  }, { home, digest, apk, simulateFocus: process.argv.includes('--simulate-focus'),
    trial: process.argv.includes('--phone-trial'), reply: process.argv.includes('--phone-reply'),
    article: process.argv.includes('--phone-article') })
}

export async function act(panel, name) {
  await panel.getByRole('button', { name, exact: true }).click({ timeout: 15000 })
}

export async function connect(window) {
  await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({timeout:15000})
  await act(window,'连接手机')
  const panel = window.getByRole('dialog')
  await act(panel,'检查 USB 设备')
  await expect(panel).toContainText('TestPhone')
  await act(panel,'只读连接')
  await expect(panel).toContainText('已只读连接',{timeout:15000})
  return panel
}

async function original(panel, digest) {
  await act(panel, '从素材库导出图片')
  await panel.getByLabel('选择已授权图片').selectOption(digest, { timeout: 15000 })
}

async function checkPending(panel, stage) {
  await expect(panel).toContainText('上次传输结果待核对')
  const observations = stage === 'upgrade' ? ['只有临时文件', '目录仍在', '内容与素材不符'] : ['已核对原图']
  for (const message of observations) {
    await expect(panel.getByText('从素材库导出图片')).toHaveCount(0)
    await act(panel, '仅核对传输结果')
    await expect(panel).toContainText(message, { timeout: 15000 })
  }
}

export async function exerciseTransfer(instance, window, stage, home) {
  const digest = await readFile('asset-id', 'utf8')
  assert.match(digest, /^[a-f0-9]{64}$/)
  const prompts = await installPrompts(instance, home, digest)
  if (process.argv.includes('--simulate-focus')) console.log(stage, 'focus simulated in the isolated test window')
  const expected = ['只读连接']
  await window.bringToFront()
  await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({ timeout: 15000 })
  await act(window, '连接手机')
  const panel = window.getByRole('dialog')
  try {
    if (stage === 'seed') await initialObservation()
    await act(panel, '检查 USB 设备')
    await expect(panel).toContainText('TestPhone', { timeout: 10000 })
    await act(panel, '只读连接')
    await expect(panel).toContainText('已只读连接', { timeout: 10000 })
    if (stage === 'seed') {
      await original(panel, digest)
      await act(panel, '核对并导出原图')
      await expect(panel).toContainText('传输结果待核对', { timeout: 15000 })
      expected.push('保存到手机')
    } else if (stage === 'return') {
      await original(panel, digest)
      await act(panel, '查看各手机记录')
      await expect(panel).toContainText('上次核对一致')
      for (const [message, history] of [['目录仍在', '上次未找到目标图片'], ['原副本核对一致', '上次核对一致']]) {
        await act(panel, '仅核对原副本')
        await expect(panel).toContainText(message, { timeout: 15000 })
        await act(panel, '查看各手机记录')
        await expect(panel).toContainText(history)
        expected.push('仅核对副本')
      }
    } else {
      await checkPending(panel, stage)
    }
    assert.deepEqual(await prompts.jsonValue(), expected)
    assert.ok(!(await panel.innerText()).includes('OfflineFixture71'))
    console.log(stage, 'packaged phone transfer controls and confirmation scope verified')
  } catch (error) {
    console.error(stage, await prompts.jsonValue(), (await panel.getByRole('alert').allTextContents()).join(' ').slice(0, 150))
    throw error
  }
}
