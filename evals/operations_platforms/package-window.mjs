/** Exercise the packaged renderer against its own local backend, in the upgrade sandbox. */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile, realpath } from 'node:fs/promises'
import path from 'node:path'
import { _electron as electron, expect } from '@playwright/test'

const [app, commit, stage] = process.argv.slice(2)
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
const stop = () => execFileSync(gateway, ['gateway', 'stop'], { cwd: home, env, timeout: 60000, stdio: 'pipe' })
const desktopLog = path.join(profile, 'logs/desktop.log')
async function bootLog() {
  try {
    return await readFile(desktopLog, 'utf8')
  } catch (error) {
    if (error.code === 'ENOENT') return ''
    throw error
  }
}

async function inspect(instance, previous) {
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
    const plan = window.locator('[data-tour="sidebar-nav-operations:operator-nav"]')
    // The nav renders underneath the connecting and first-run overlays.
    // Wait for an actionable target rather than forcing a click behind them.
    await expect(async () => {
      if (await later.isVisible()) await later.click({ timeout: 3000 })
      await plan.click({ trial: true, timeout: 750 })
    }).toPass({ timeout: 60000 })
    await plan.click({ timeout: 10000 })
    await expect(window.locator('header').getByText('我的业务 / 升级前的演练主题', { exact:true }).first())
      .toBeVisible({ timeout: 30000 })
    await expect(window.getByText('经营目标与每周复盘', { exact: true })).toBeVisible({ timeout: 30000 })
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
  }
}
