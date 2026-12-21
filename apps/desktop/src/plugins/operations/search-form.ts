import { sitePrefixes } from './article-route'
import type { SearchEntry } from './search-lesson-reader'

export const parameters = ['q', 'query', 'keyword', 'search', 'kw', 's']

// Keep the segments literal, including case and trailing slashes. An opaque
// directory, account name or encoded separator is never a search namespace.
function classify(prefixes: string[], path: string) {
  if (typeof path !== 'string' || !path.startsWith('/') || path.length > 100 || path.includes('//')) { return }
  const parts = path.slice(1).split('/')

  if (prefixes.includes('/' + parts[0])) { parts.shift() }

  const base = parts.join('/')

  if (['search', 'search/', 'find', 'search/results', 's', 'results'].includes(base)) { return 'standard' }

  if (parts.length && (!base || base === 'home')) { return 'home' }

  const sites = ['community', 'forum', 'blog', 'library', 'resources', 'help-center', 'knowledge-base']
  const collections = ['articles', 'posts', 'notes', 'stories', 'docs', 'guides', 'topics', 'questions', 'discussions', 'tutorials']
  const start = parts.length

  if (sites.includes(parts[0])) { parts.shift() }

  if (collections.includes(parts[0])) { parts.shift() }

  if (parts.length === start) { return }
  const tail = parts.join('/')

  if (!tail) { return 'home' }

  if (['search', 'search/', 'find', 'search/results'].includes(tail)) { return 'collection' }
}

export const searchRoute = classify.bind(null, sitePrefixes)

export function searchHome(path: string) {
  return Boolean(searchRoute(path))
}

export function searchDestination(path: string) {
  const kind = searchRoute(path)

  return kind === 'standard' || kind === 'collection'
}

// Resolve only literal actions. URL parsing would collapse dot segments and strip
// control characters before the host could check what was actually demonstrated.
export function formTarget(origin: string, current: string, action: string | null) {
  if (!action) { return current }
  const path = action.startsWith(origin + '/') ? action.slice(origin.length) : action

  if (/[^A-Za-z/-]/.test(path) || path.includes('//')) { return '' }

  return path.startsWith('/') ? path : current.slice(0, current.lastIndexOf('/') + 1) + path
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

function searchForms(field: typeof control, eligible: typeof inputIsPublic, resolve: typeof formTarget,
  route: typeof searchRoute, names: string[], origin: string, current: string) {
  const forms = document.querySelectorAll('form')

  if (forms.length > 8 || document.querySelector('[form]')) { return null }
  const entries: SearchEntry[] = []
  const collections = new Set<string>()

  for (const form of forms) {
    const path = resolve(origin, current, form.getAttribute('action'))
    const kind = route(path)

    if (kind !== 'standard' && kind !== 'collection') { continue }

    // A second form with hidden fields or an override must not vanish from
    // the evidence when checking the same destination after permission.
    if (collections.has(path)) { return null }

    if (kind === 'collection') { collections.add(path) }
    const parameter = field(form, eligible)

    if (parameter && names.includes(parameter)) { entries.push({ path, parameter }) }
  }

  return entries
}

export type FormScan = (origin: string, current: string) => SearchEntry[] | null

export function searchFormsSource() {
  const route = '(' + classify.toString() + ').bind(null,' + JSON.stringify(sitePrefixes) + ')'
  const args = [control.toString(), inputIsPublic.toString(), formTarget.toString(), route, JSON.stringify(parameters)]

  return '(' + searchForms.toString() + ').bind(null,' + args.join(',') + ')'
}

function confirmEntry(scan: FormScan, expected: SearchEntry, origin: string, path: string) {
  const entries = scan(origin, path)

  return entries?.filter(entry => entry.path === expected.path && entry.parameter === expected.parameter).length === 1
}

export function formConfirmationSource(entry: SearchEntry) {
  if (searchRoute(entry.path) !== 'collection') { return 'null' }
  const target = { path: entry.path, parameter: entry.parameter }

  return '(' + confirmEntry.toString() + ').bind(null,' + searchFormsSource() + ',' + JSON.stringify(target) + ')'
}
