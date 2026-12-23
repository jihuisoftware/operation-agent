import { type BrowserExecution, BrowserExecutionError } from './browser-execution'
import { LOGIN_MS, SCRIPT_MS } from './browser-timeouts'
import { confirmLogin } from './login-evidence'
import { inspectLoginPage } from './login-page'
import type { LoginObservation } from './login-state'
import type { Api, Guest } from './types'

const home = 'https://www.xiaohongshu.com/explore'
const unavailable = () => new BrowserExecutionError('无法复核小红书发布账号，请检查登录后重试，尚未提交', 'BROWSER_UNAVAILABLE')

export function editorWithoutIdentity(url: string, observation: LoginObservation) {
  const page = new URL(url)

  return page.origin === 'https://creator.xiaohongshu.com' && page.pathname === '/publish/publish' &&
    observation.state === 'unknown' && observation.diagnostic?.rule === 'no_identity'
}

async function readLogin(guest: Guest, execution: BrowserExecution): Promise<LoginObservation> {
  return execution.wait(() => guest.executeJavaScript(`(${inspectLoginPage.toString()})("xiaohongshu", true)`),
    SCRIPT_MS, false, '发布前登录识别')
}

// A new page shares the editor's account partition, never the default browser session.
async function checkHome(editor: Guest, execution: BrowserExecution) {
  const partition = editor.getAttribute('partition')
  const parent = editor.parentElement

  if (!parent || !partition || !/^persist:operations-[a-f0-9]{64}$/.test(partition)) { throw unavailable() }
  const probe = document.createElement('webview') as Guest
  probe.setAttribute('partition', partition)
  probe.setAttribute('webpreferences', 'contextIsolation=yes,sandbox=yes,nodeIntegration=no,backgroundThrottling=no')
  probe.setAttribute('src', home)
  probe.style.cssText = 'position:fixed;left:-1600px;top:0;width:1280px;height:800px;pointer-events:none'
  probe.inert = true

  try {
    await execution.wait(() => new Promise<void>((resolve, reject) => {
      probe.addEventListener('dom-ready', () => resolve(), { once: true })
      probe.addEventListener('did-fail-load', event => {
        if ((event as Event & { isMainFrame: boolean }).isMainFrame) { reject(unavailable()) }
      })
      probe.addEventListener('render-process-gone', () => reject(unavailable()), { once: true })
      parent.append(probe)
    }), LOGIN_MS, false, '加载小红书账号复核页')

    const scope = () => {
      const url = new URL(probe.getURL())

      if (url.origin !== 'https://www.xiaohongshu.com' || url.pathname !== '/explore' ||
          !probe.isConnected || editor.getAttribute('partition') !== partition) { throw unavailable() }

      return url.href
    }

    return await confirmLogin(async () => probe.isLoadingMainFrame?.()
      ? { state: 'unknown', account_id: '', loading: true }
      : readLogin(probe, execution), scope, execution, true)
  } finally {
    probe.remove()
  }
}

export async function verifyPublishLogin(execution: BrowserExecution, api: Api, check: () => Promise<void>, worker?: string) {
  const { command, guest } = execution

  if (!worker) { throw unavailable() }
  const editor = guest.getURL()
  const page = new URL(editor)

  if (page.origin !== 'https://creator.xiaohongshu.com' || page.pathname !== '/publish/publish') { throw unavailable() }

  const inspectEditor = async () => {
    const observed = await readLogin(guest, execution)
    execution.observe(observed.state, observed.account_id)
    execution.assert()

    if (guest.getURL() !== editor || guest.isLoadingMainFrame?.() ||
        (observed.state !== 'logged_in' && !editorWithoutIdentity(editor, observed))) { throw unavailable() }

    return observed
  }

  const current = await inspectEditor()
  const login = current.state === 'logged_in' ? current : await checkHome(guest, execution)
  execution.observe(login.state, login.account_id)
  execution.assert()

  if (login.state !== 'logged_in' || !login.account_id || login.account_id !== command.payload.account_id) { throw unavailable() }

  if (current.state !== 'logged_in') { await inspectEditor() }

  const response = await api<{ ok: boolean }>('/platforms/observe', {
    worker, platform: 'xiaohongshu', state: login.state, account_id: login.account_id
  })

  if (!response?.ok) { throw unavailable() }
  await check()
  const final = await inspectEditor()

  if (current.state === 'logged_in' && final.state !== 'logged_in') { throw unavailable() }
}
