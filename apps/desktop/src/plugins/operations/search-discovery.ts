import { type PublicContext, publicContextSource } from './lesson-privacy'
import {
  type AuthorizedPage, demonstrateSearch, homes, type LessonPage, locationOf, navigateSearch, parameters, paths,
  type SearchEntry, validKeyword
} from './search-lesson-reader'

export interface SearchScan {
  home: string
  entries: SearchEntry[]
}

// These functions run in the guest. Do not use a form's named properties or
// read field values. Navigation is a separate, explicitly confirmed host action.
function inputIsPublic(input: HTMLInputElement, form: HTMLFormElement) {
  const type = (input.getAttribute('type') ?? 'text').toLowerCase()

  const semantic = type === 'search' || (type === 'text' &&
    (form.getAttribute('role') === 'search' || input.getAttribute('role') === 'searchbox'))

  const rect = input.getClientRects()[0]

  if (!rect) { return false }
  const x = rect.left + rect.width / 2
  const y = rect.top + rect.height / 2

  if (!(x > 0 && x < innerWidth && y > 0 && y < innerHeight)) { return false }

  if (document.elementFromPoint && document.elementFromPoint(x, y) !== input) { return false }

  return semantic && !input.matches(':disabled,[readonly],[form],[onchange],[oninput]') &&
    !input.closest('[hidden],[inert],[aria-hidden="true"]') &&
    getComputedStyle(input).visibility === 'visible' &&
    (input.checkVisibility?.({ checkOpacity: true, checkVisibilityCSS: true }) ?? true)
}

function control(form: HTMLFormElement, eligible: typeof inputIsPublic) {
  if (form.matches('[target],[onsubmit],[enctype]') ||
    (form.getAttribute('method') ?? 'get').toLowerCase() !== 'get') { return }

  const inputs = form.querySelectorAll('input:not([type="submit" i])')
  const buttons = form.querySelectorAll('button,input[type="submit" i]')

  if (inputs.length !== 1 || buttons.length > 1 ||
    form.querySelector('select,textarea,[formaction],[formmethod],[formtarget],[formenctype],button[name],input[type="submit" i][name]')) { return }

  const input = inputs[0] as HTMLInputElement

  if (eligible(input, form)) { return input.getAttribute('name') }
}

function publicForms(origin: string, home: string, allowed: PublicContext, field: typeof control,
  eligible: typeof inputIsPublic, routes: string[], names: string[]) {
  if (!allowed(origin, home) || location.search || document.querySelector('[form]')) { return null }
  const forms = document.querySelectorAll('form')

  if (forms.length > 8) { return null }
  const entries: SearchEntry[] = []

  for (const form of forms) {
    const parameter = field(form, eligible)
    const action = form.getAttribute('action')
    const path = routes.find(route => action === route || action === origin + route)

    if (path && parameter && names.includes(parameter)) { entries.push({ path, parameter }) }
  }

  return entries
}

export function sameEntry(left: SearchEntry, right: SearchEntry) {
  return left.path === right.path && left.parameter === right.parameter
}

function validated(value: unknown): SearchEntry[] {
  if (!Array.isArray(value) || value.length < 1 || value.length > 3) {
    throw new Error('未找到可确认的公开搜索入口，请手动搜索后识别结果页')
  }

  const accepted: SearchEntry[] = []

  for (const entry of value) {
    if (!entry || Object.keys(entry).length !== 2 || !paths.includes(entry.path) ||
      !parameters.includes(entry.parameter) || accepted.some(item => sameEntry(item, entry))) {
      throw new Error('搜索入口重复或无法确认，请手动示范')
    }

    accepted.push({ path: entry.path, parameter: entry.parameter })
  }

  return accepted
}

export async function discoverEntries(page: LessonPage): Promise<SearchScan> {
  const url = locationOf(page, true)
  const home = url.pathname

  if (!homes.includes(home) || url.search || page.guest.isLoadingMainFrame?.()) {
    throw new Error('请返回网站公开首页，等待加载完成再查找入口')
  }

  const args = [JSON.stringify(page.origin), JSON.stringify(home), publicContextSource(), control.toString(),
    inputIsPublic.toString(), JSON.stringify(paths), JSON.stringify(parameters)]

  const value: unknown = await page.guest.executeJavaScript(`(${publicForms.toString()})(${args.join(',')})`).catch(() => {
    throw new Error('当前网页无法检查，请手动示范搜索')
  })

  if (locationOf(page, true).href !== url.href) { throw new Error('网页已变化，请重新查找') }

  return { home, entries: validated(value) }
}

export async function probeEntry(page: AuthorizedPage, scan: SearchScan, chosen: SearchEntry, word: string, checkHome?: () => void) {
  if (!validKeyword(word) || !scan.entries.some(entry => sameEntry(entry, chosen))) {
    throw new Error('请先选择已识别的搜索入口并输入公开关键词')
  }

  const check = async () => {
    checkHome?.()
    const current = await discoverEntries(page)
    checkHome?.()

    if (current.home !== scan.home || current.entries.length !== scan.entries.length ||
      current.entries.some((entry, index) => !sameEntry(entry, scan.entries[index]))) {
      throw new Error('网页入口已变化，请重新查找')
    }
  }

  await check()

  return navigateSearch(page, chosen, word, check, async () => {
    const destination = locationOf(page)

    if (destination.pathname !== chosen.path || destination.searchParams.get(chosen.parameter) !== word.trim()) {
      throw new Error('未到达预期结果页，已停止探索')
    }

    const sample = await demonstrateSearch(page)

    if (!sameEntry(sample.rule, chosen) || locationOf(page).href !== destination.href) {
      throw new Error('结果页已变化，请重新查找')
    }

    return sample
  })
}
