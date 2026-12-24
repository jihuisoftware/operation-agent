import { type PublicContext, publicContextSource } from './lesson-privacy'
import { type FormScan, searchDestination, searchFormsSource, searchHome } from './search-form'
import {
  type AuthorizedPage, demonstrateSearch, type LessonPage, locationOf, navigateSearch,
  type SearchEntry, validKeyword
} from './search-lesson-reader'

export interface SearchScan {
  home: string
  entries: SearchEntry[]
}

function publicForms(origin: string, home: string, allowed: PublicContext, scan: FormScan) {
  if (!allowed(origin, home) || location.search) { return null }

  return scan(origin, home)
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
    if (!entry || Object.keys(entry).length !== 2 || !searchDestination(entry.path, entry.parameter) ||
      accepted.some(item => sameEntry(item, entry))) {
      throw new Error('搜索入口重复或无法确认，请手动示范')
    }

    accepted.push({ path: entry.path, parameter: entry.parameter })
  }

  return accepted
}

export async function discoverEntries(page: LessonPage, allowEmpty = false): Promise<SearchScan> {
  const url = locationOf(page, true)
  const home = url.pathname

  if (!searchHome(home) || url.search || page.guest.isLoadingMainFrame?.()) {
    throw new Error('请返回网站首页或公开栏目，等待加载完成再查找入口')
  }

  const args = [JSON.stringify(page.origin), JSON.stringify(home), publicContextSource(), searchFormsSource()]

  const value: unknown = await page.guest.executeJavaScript(`(${publicForms.toString()})(${args.join(',')})`).catch(() => {
    throw new Error('当前网页无法检查，请手动示范搜索')
  })

  if (locationOf(page, true).href !== url.href) { throw new Error('网页已变化，请重新查找') }

  if (allowEmpty && Array.isArray(value) && !value.length) { return { home, entries: [] } }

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
