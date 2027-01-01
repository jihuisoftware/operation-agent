/** Exercise the packaged renderer against its own local backend, in the upgrade sandbox. */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile, realpath, symlink } from 'node:fs/promises'
import path from 'node:path'
import { _electron as electron, expect } from '@playwright/test'

const [app, commit, stage] = process.argv.slice(2)
const localWriting = process.argv.includes('--local-writing')
const firstInput = process.argv.includes('--first-input')
const backupDrafts = process.argv.includes('--backup-drafts')
const draftConflict = process.argv.includes('--draft-conflict')
if (draftConflict) assert(backupDrafts)
if (backupDrafts) assert(firstInput)
if (firstInput) assert(localWriting && stage === 'return')
if (localWriting) assert.deepEqual(process.argv.slice(5), [
  '--local-writing', ...(firstInput ? ['--first-input'] : []), ...(backupDrafts ? ['--backup-drafts'] : []),
  ...(draftConflict ? ['--draft-conflict'] : [])
])
const root = await realpath(process.cwd())
assert(path.basename(root).startsWith('operations-upgrade-'))
assert(['seed', 'upgrade', 'rollback', 'return'].includes(stage))
const home = path.join(root, 'home')
const profile = path.join(home, 'profile')
assert.equal(await realpath(process.env.HOME), home)
assert.equal(await realpath(process.env.HERMES_HOME), profile)
const userData = path.join(home, 'desktop-data')
const tmp = path.join(home, 'tmp')
for (const dir of [userData, tmp]) {
  await mkdir(dir, { recursive: true })
  assert.equal(await realpath(dir), dir)
}

const contents = path.join(await realpath(app), 'Contents')
const payload = path.join(contents, 'Resources/agent-payload')
const manifest = JSON.parse(await readFile(path.join(payload, 'manifest.json'), 'utf8'))
assert.equal(manifest.ref, commit)
assert.equal(manifest.target, 'darwin-arm64')
const executablePath = path.join(contents, 'MacOS/营运智能体')
const gateway = await realpath(path.resolve(payload, manifest.runtime.commands.hermes))
const tools = await realpath(path.resolve(payload, manifest.runtime.toolsDir))
for (const target of [executablePath, gateway, tools]) {
  assert((await realpath(target)).startsWith(contents + path.sep))
}

const proxy = 'http://127.0.0.1:9'
const env = {
  PATH: '/usr/bin:/bin:/usr/sbin:/sbin', HOME: home, USERPROFILE: home, TMPDIR: tmp, CFFIXED_USER_HOME: home,
  HERMES_HOME: profile, HERMES_RUNTIME_DIR: tools,
  HERMES_DESKTOP_USER_DATA_DIR: userData, HERMES_DESKTOP_IGNORE_EXISTING: '1',
  HERMES_DESKTOP_ISOLATED_BACKEND: '1', HERMES_DESKTOP_APP_NAME: 'OperationsUpgrade',
  HERMES_DESKTOP_SKIP_QUIT_CONFIRM: '1', HERMES_DESKTOP_SKIP_PROTOCOL_REGISTRATION: '1',
  PYTHONDONTWRITEBYTECODE: '1', PYTHONNOUSERSITE: '1', PYTHONUTF8: '1',
  HERMES_DISABLE_LAZY_INSTALLS: '1', UV_OFFLINE: '1', npm_config_offline: 'true',
  HTTP_PROXY: proxy, HTTPS_PROXY: proxy, NO_PROXY: 'localhost,127.0.0.1,::1'
}
if (['--phone-transfer', '--phone-lesson', '--phone-trial','--phone-reply','--phone-article'].some(flag => process.argv.includes(flag))) {
  env.ANDROID_HOME = path.join(home, 'Library/Android/sdk')
  assert.equal(await realpath(path.join(env.ANDROID_HOME, 'platform-tools/adb')), path.join(env.ANDROID_HOME, 'platform-tools/adb'))
}
// A fresh, isolated HOME cannot resolve the development checkout's dependencies.
// Use the current package's activated launcher for both lifecycle calls.
const cliRoot = localWriting ? path.join(root, stage) : home
const cli = localWriting ? './.hermes/bin/hermes' : gateway
if (localWriting) {
  const bin = path.join(cliRoot, '.hermes/bin')
  await mkdir(bin, { recursive: true })
  assert.equal(await realpath(bin), bin)
  await symlink(gateway, path.join(cliRoot, cli))
}
const stop = () => execFileSync(cli, ['gateway', 'stop'], { cwd: cliRoot, env, timeout: 60000, stdio: 'pipe' })
const desktopLog = path.join(profile, 'logs/desktop.log')
async function bootLog() {
  try {
    return await readFile(desktopLog, 'utf8')
  } catch (error) {
    if (error.code === 'ENOENT') return ''
    throw error
  }
}

async function checkShortcut(window) {
  const button = name => window.getByRole('button', { name, exact: true })
  const open = button('旧入口演练打开／登录')
  const repair = button('旧入口演练改用首页')
  const dialog = window.getByRole('dialog')
  const assertPrivate = async () => {
    assert(!(await window.content()).includes('FixtureOnlyValue'), '旧入口凭据进入了页面')
    await expect(window.locator('webview[src*="reader.invalid"]')).toHaveCount(0)
  }
  await window.locator('[data-tour="sidebar-nav-operations:accounts-nav"]').click({ timeout: 10000 })
  await expect(window.getByText('https://reader.invalid/', { exact: true })).toBeVisible({ timeout: 30000 })
  await assertPrivate()
  if (stage === 'upgrade') {
    await expect(open).toHaveCount(0)
    await repair.click()
    await expect(dialog).toContainText('https://reader.invalid/')
    await assertPrivate()
    await button('取消').click()
    await expect(dialog).toBeHidden()
    await expect(repair).toBeVisible()
    await expect(open).toHaveCount(0)
    await repair.click()
    await button('确认改用首页').click()
    await expect(dialog).toBeHidden()
  }
  await expect(open).toBeVisible()
  await expect(repair).toHaveCount(0)
  await expect(window.getByText('https://other.invalid/forum?lang=zh#notes', { exact: true })).toBeVisible()
  if (stage === 'return') {
    await button('添加平台').click()
    await dialog.getByLabel('平台名称或网址').fill('https://new.invalid/?code=DemoLoginOnly')
    await expect(dialog.getByRole('alert')).toContainText('网站首页')
    await expect(button('确认添加')).toBeDisabled()
    await button('取消').click()
    await expect(dialog).toBeHidden()
  }
  await assertPrivate()
  console.log(stage, 'packaged platform shortcuts verified')
}

async function checkRegionSkill(window) {
  const open = window.getByRole('button', { name: '搜索技能', exact: true })
  const dialog = window.getByRole('dialog').filter({ hasText: '旧入口演练 · 版本 1' })
  await open.click({ timeout: 15000 })
  await expect(dialog).toContainText('/ja/find · 参数 q · 「搜索结果」区的列表', { timeout: 15000 })
  await expect(dialog).toContainText('公开正文 · 版本 1 · 已验证，逐次确认')
  if (process.argv.includes('--trial-feedback')) {
    await expect(dialog).toContainText('试跑 · 成功 2/4 次（50%）')
    await expect(dialog).toContainText('失败中有 1 次没有结果，1 次结果与第一次相同')
  }
  await dialog.getByRole('button', { name: '停用此技能' }).click()
  await expect(dialog).toContainText('公开正文 · 版本 1 · 随搜索技能暂停')
  await window.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await open.click()
  await expect(dialog.getByRole('button', { name: '恢复此技能' })).toBeVisible()
  await expect(dialog).toContainText('已停用 · 保留步骤和验证记录')
  await window.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(window.locator('webview[src*="reader.invalid"]')).toHaveCount(0)
  console.log(stage, 'packaged search region, article status and stop after reopening verified')
}

async function checkPlan(window) {
  const previous = window.getByText('经营目标与每周复盘', { exact: true })
  const tabs = window.getByRole('navigation', { name: '工作计划分类', exact: true })
  const today = tabs.getByRole('button', { name: '今日日程', exact: true })
  await expect(previous.or(today).first()).toBeVisible({ timeout: 30000 })
  if (await previous.isVisible()) return

  // The new work plan separates daily scheduling, business settings and weekly review.
  await expect(today).toHaveAttribute('aria-pressed', 'true')
  await expect(window.getByRole('button', { name: '刷新日程', exact: true })).toBeVisible({ timeout: 30000 })
  await tabs.getByRole('button', { name: '每日计划', exact: true }).click()
  await window.getByText('业务目标与采集设置', { exact: true }).click()
  await expect(window.getByRole('heading', { name: '本业务的全部主题', exact: true })).toBeVisible({ timeout: 30000 })
  await window.locator('[data-tour="sidebar-nav-operations:analysis-nav"]').click({ timeout: 10000 })
  await window.getByRole('navigation', { name: '数据分类', exact: true })
    .getByRole('button', { name: '每周复盘', exact: true }).click()
  await expect(window.getByRole('region', { name: '各主题复盘', exact: true })).toBeVisible({ timeout: 30000 })
}

async function checkDraft(window) {
  await window.locator('[data-tour="sidebar-nav-operations:content-nav"]').click({ timeout: 10000 })
  await window.getByRole('navigation', { name: /^内容(?:作品)?分类$/ }).getByRole('button', { name: '草稿', exact: true }).click()
  const title = '引用复核演练'
  await window.getByRole('region', { name: '最近草稿' }).getByText(title, { exact: true }).click({ timeout: 30000 })
  await expect(window.getByLabel('稿件标题')).toHaveValue(title, { timeout: 30000 })
  await expect(window.getByLabel('正文编辑器')).toContainText('核对这份稿件的引用并保留正文。')
  await window.getByText('原创与来源', { exact: true }).click()
  const valid = window.getByRole('checkbox', { name: '保留资料', exact: true })
  await expect(valid).toBeChecked({ timeout: 15000 })
  await expect(window.getByText('已回收的演练资料', { exact: true })).toHaveCount(0)
  const remove = window.getByRole('button', { name: '移除 1 条失效引用', exact: true })
  if (stage === 'upgrade') {
    await remove.click({ timeout: 10000 })
    await window.getByRole('button', { name: '保存草稿 ⌘S', exact: true }).click()
    await expect(window.getByText('已保存', { exact: true }).first()).toBeVisible({ timeout: 15000 })
  }
  await expect(remove).toHaveCount(0)
  await expect(valid).toBeChecked()
  console.log(stage, 'packaged working draft and active citation verified')
}

async function checkPendingTopic(window) {
  const name = '待核对试跑演练'
  await window.getByRole('button', { name: /^当前业务与主题，/ }).click({ timeout: 15000 })
  await window.getByRole('menuitem', { name: '管理业务与主题', exact: true }).click()
  const page = window.getByRole('main', { name: '业务与主题' })
  const topic = page.getByText(name, { exact: true })
  await topic.locator('..').getByText('主题管理', { exact: true }).click({ timeout: 30000 })
  const remove = page.getByRole('button', { name: '删除主题：' + name, exact: true })
  const dialog = window.getByRole('dialog', { name: '确认删除「' + name + '」？' })
  await remove.click()
  await expect(dialog).toContainText('1 条手机教学记录')
  await expect(dialog).toContainText('1 项手机试跑或存卡待核对')
  await expect(dialog.getByRole('alert')).toContainText('原手机')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect(topic).toBeVisible()
  await remove.click()
  await dialog.getByRole('button', { name: '确认删除', exact: true }).click()
  await expect(topic).toHaveCount(0, { timeout: 15000 })
  await page.getByRole('button', { name: '回收站', exact: true }).click()
  const heading = window.getByRole('heading', { name: '主题 · ' + name, exact: true })
  await expect(heading).toBeVisible()
  await window.getByRole('article').filter({ has: heading }).getByRole('button', { name: '恢复', exact: true }).click()
  await expect(window.getByText(/已恢复，运营保持暂停/)).toBeVisible({ timeout: 15000 })
  await window.getByRole('button', { name: '管理业务', exact: true }).click()
  await expect(topic).toBeVisible({ timeout: 15000 })
  console.log(stage, 'packaged pending lesson warning, cancel, recycle and restore verified')
}

async function checkCommentInbox(window) {
  await window.locator('[data-tour="sidebar-nav-operations:interactions-nav"]').click({ timeout: 15000 })
  const inbox = window.getByRole('region', { name: '消息处理', exact: true })
  await inbox.getByText('手机线索 · 小红书公开评论', { exact: true }).click({ timeout: 20000 })
  const withdraw = (phone, n) => inbox.getByRole('button', { name: `撤回线索 · 手机 ${phone} · 线索 ${n}`, exact: true })
  await expect(withdraw(1, 1)).toBeVisible({ timeout: 15000 })
  await expect(withdraw(2, 2)).toBeVisible()
  await expect(withdraw(2, 4)).toBeVisible()
  await expect(inbox.getByText(/手机 cccccccc/)).toHaveCount(0)
  await inbox.getByRole('button', { name: '查看原消息' }).first().click()
  const detail = inbox.getByRole('article', { name: '消息详情' })
  await expect(detail).toContainText('来源记录 · 3 个来源')
  await expect(detail).toContainText('手机 1 · 线索 1')
  await expect(detail).toContainText('手机 2 · 线索 2')
  const confirm = window.getByRole('dialog', { name: '撤回手机评论线索？' })
  await withdraw(1, 1).click()
  await expect(confirm).toContainText('手机 1 · 线索 1')
  await confirm.getByRole('button', { name: '取消', exact: true }).click()
  await expect(confirm).toBeHidden()
  await expect(withdraw(1, 1)).toBeVisible()
  await withdraw(2, 2).click()
  await expect(confirm).toContainText('手机 2 · 线索 2 · 笔记 fixturepost · 评论 fixturecomment')
  await confirm.getByRole('button', { name: '确认撤回', exact: true }).click()
  await expect(detail).toContainText('来源记录 · 2 个来源', { timeout: 15000 })
  await expect(detail).toContainText('手机 1 · 线索 1')
  await expect(detail).not.toContainText('手机 2 · 线索 2')
  await expect(withdraw(1, 1)).toBeVisible()
  await expect(withdraw(2, 4)).toBeVisible()
  await expect(withdraw(2, 2)).toHaveCount(0)
  console.log('packaged comment labels matched, cancelled first withdrawal, removed only phone 2 lead 2')
}

async function inspect(instance, previous) {
  const distribution = process.argv.includes('--distribution') ? await import('./package-distribution.mjs') : null
  const pages = distribution && await distribution.install(instance)
  const reply = process.argv.includes('--phone-reply') ? await import('./package-reply.mjs') : null
  const site = reply && await reply.installSite(instance)
  const paths = await instance.evaluate(({ app }) => ({
    packaged: app.isPackaged, exe: app.getPath('exe'), data: app.getPath('userData')
  }))
  assert(paths.packaged)
  assert.equal(await realpath(paths.exe), executablePath)
  assert.equal(await realpath(paths.data), userData)
  const window = await instance.firstWindow({ timeout: 40000 })
  try {
    await expect.poll(async () => {
      const startup = (await bootLog()).slice(previous)
      return startup.includes(payload) && startup.includes('Hermes gateway is ready')
    }, { timeout: 100000 }).toBe(true)
    const later = window.getByText('稍后再选择提供方', { exact:true })
    const plan = window.locator(localWriting
      ? '[data-tour="sidebar-nav-operations:content-nav"]'
      : '[data-tour="sidebar-nav-operations:operator-nav"]')
    // The nav renders underneath the connecting and first-run overlays.
    // Wait for an actionable target rather than forcing a click behind them.
    await expect(async () => {
      if (await later.isVisible()) await later.click({ timeout: 3000 })
      await plan.click({ trial: true, timeout: 750 })
    }).toPass({ timeout: 60000 })
    await plan.click({ timeout: 10000 })
    if (localWriting) {
      const { exercise } = await import('./package-writing.mjs')
      await exercise(window, stage, root, firstInput, backupDrafts, draftConflict ? { payload, manifest, env } : null)
      return
    }
    if (distribution) {
      await distribution.exercise(window, pages, process.argv[process.argv.indexOf('--distribution') + 1])
      return
    }
    if (process.argv.includes('--phone-article')) {
      const { exercise } = await import('./package-article.mjs')
      await exercise(instance, window, home)
      return
    }
    if (reply) {
      await reply.exercise(instance, window, home, site)
      return
    }
    if (process.argv.includes('--phone-trial')) {
      const { exerciseTrial } = await import('./package-trial.mjs')
      await exerciseTrial(instance, window, home)
      return
    }
    if (process.argv.includes('--phone-lesson')) {
      const { exerciseLesson } = await import('./package-lesson.mjs')
      await exerciseLesson(instance, window, home)
      return
    }
    if (process.argv.includes('--phone-transfer')) {
      const { exerciseTransfer } = await import('./package-transfer.mjs')
      await exerciseTransfer(instance, window, stage, home)
      return
    }
    if (process.argv.includes('--lesson-site')) {
      const { exercise } = await import('./package-website.mjs')
      await exercise(instance, window)
      return
    }
    if (process.argv.includes('--comment-inbox')) {
      await checkCommentInbox(window)
      return
    }
    await expect(window.locator('header').getByText('我的业务 / 升级前的演练主题', { exact:true }).first())
      .toBeVisible({ timeout: 30000 })
    await checkPlan(window)
    if (stage !== 'seed' && process.argv.includes('--shortcut-privacy')) await checkShortcut(window)
    if (stage === 'return' && process.argv.includes('--shortcut-privacy') && process.argv.includes('--region-articles')) {
      await checkRegionSkill(window)
    }
    if (stage !== 'seed' && process.argv.includes('--draft-sources')) await checkDraft(window)
    if (stage === 'return' && process.argv.includes('--teaching-retention')) await checkPendingTopic(window)
    if (['seed', 'upgrade'].includes(stage) && process.argv.includes('--shortcut-privacy') &&
        process.argv.includes('--region-articles')) {
      const {waitForRelease} = await import('./package-website.mjs')
      await waitForRelease(stage)
    }
  } catch (error) {
    console.error(stage, 'packaged operations screen unavailable')
    throw error
  }
  console.log(stage, commit.slice(0, 10), 'packaged renderer connected and loaded the original topic and work plan')
}

let instance
stop()
try {
  const previous = (await bootLog()).length
  instance = await electron.launch({
    executablePath, cwd: home, env, timeout: 60000,
    args: ['--disable-background-networking', '--disable-component-update', '--use-mock-keychain',
      '--proxy-server=' + proxy, '--proxy-bypass-list=localhost;127.0.0.1;[::1]', '--disable-gpu']
  })
  await inspect(instance, previous)
} finally {
  try {
    if (instance) await instance.close()
  } finally {
    stop()
    if (process.argv.includes('--shortcut-privacy')) {
      const log = await bootLog()
      assert(!log.includes('FixtureOnlyValue') && !log.includes('DemoLoginOnly'), '合成凭据进入了桌面日志')
    }
  }
}
