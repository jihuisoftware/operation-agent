type Visible = (node: Element) => boolean

// Serialized into the webview. Never follow an arbitrary accessible-name
// chain, sample an input or pass a heading, an ID or a selector back.
function regionName(node: Element, visible: Visible) {
  const ref = node.getAttribute('aria-labelledby')
  const direct = node.getAttribute('aria-label')
  const headings = node.querySelectorAll(':scope > :is(h1,h2,h3,h4,h5,h6)')
  const heading = headings[0]

  function meaning(label: string) {
    const value = label.trim().toLowerCase().replace(/\s*(?:\([0-9]{1,7}\)|（[0-9]{1,7}）)$/, '')

    if (['搜索结果', '搜尋結果', '搜索結果', '検索結果', '검색 결과', 'search results'].includes(value)) { return 'results' }

    if (['文章', '文章列表', '記事', 'articles', '기사'].includes(value)) { return 'articles' }

    if (['帖子', '貼文', '帖子列表', '投稿', 'posts', '게시물'].includes(value)) { return 'posts' }

    if (['笔记', '筆記', 'ノート', 'notes', '노트'].includes(value)) { return 'notes' }

    return ''
  }

  if (!heading && ref === null && direct === null) { return }

  if (node.matches('[role]:not([role="region"])') || headings.length > 1) { return null }

  if (direct !== null && (!direct.trim() || direct.length > 48)) { return null }

  if (!heading) {
    return direct !== null && ref === null ? { prefix: 'region-', result: meaning(direct), titled: false } : null
  }

  function readHeading() {
    if (ref !== null) {
      if (direct !== null || !/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(ref)) { return null }
      const targets = document.querySelectorAll('#' + ref)

      if (targets.length !== 1 || targets[0] !== heading) { return null }
    }

    if (heading.matches('[aria-label],[aria-labelledby],[role]') || !visible(heading)) { return null }
    const text = heading.firstChild

    if (!(text instanceof Text) || text.nextSibling || text.length > 48 || !text.data.trim()) { return null }

    return meaning(text.data)
  }

  const result = readHeading()

  if (result === null || (direct !== null && meaning(direct) !== result)) { return null }
  const implicit = ref === null && direct === null

  if (implicit && node.firstElementChild !== heading) { return null }

  return { prefix: implicit ? 'heading-' : 'region-', result, titled: true }
}

function resultRegion(name: typeof regionName, requireLabel: boolean, main: Element, visible: Visible) {
  const sections = main.querySelectorAll('section,[role="region"]')

  if (sections.length > 64) { return null }
  const regions = new Map<Element, { result: string; titled: boolean }>()
  let match: { root: Element; prefix: string } | undefined

  for (const node of sections) {
    const label = name(node, visible)

    if (label === undefined) { continue }

    if (!label || regions.size >= 16) { return null }
    regions.set(node, label)

    if (label.result !== 'results') { continue }

    if (match || !visible(node) || node.closest('aside,nav,[role="navigation"],[role="complementary"]')) { return null }
    match = { root: node, prefix: label.prefix }
  }

  // A homepage may simply ignore the query and show its ordinary feed.
  if (requireLabel && !match) { return null }
  const scope = match ?? { root: main, prefix: '' }

  function namedSections() {
    const sectionsByName = new Map<string, Element>()

    for (const [region, label] of regions) {
      if (region === scope.root) { continue }

      if (region.contains(scope.root)) { return null }

      if (!scope.root.contains(region)) { continue }

      if (!label.result && !region.querySelector('a[href],[data-search-empty]')) { continue }

      // Only direct, visibly titled children of an explicit results region can be taught.
      if (!match || region.parentElement !== match.root || !label.titled || !label.result ||
          sectionsByName.has(label.result) || !visible(region)) { return null }

      sectionsByName.set(label.result, region)
    }

    return sectionsByName
  }

  const sectionsByName = namedSections()

  return sectionsByName ? { ...scope, sectionsByName } : null
}

export function resultRegionSource(requireLabel: boolean) {
  return `(${resultRegion.toString()}).bind(null,${regionName.toString()},${requireLabel})`
}
