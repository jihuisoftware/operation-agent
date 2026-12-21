type Visible = (node: Element) => boolean

// Serialized into the webview. Never follow an arbitrary accessible-name
// chain, sample an input or pass a heading, an ID or a selector back.
function regionName(node: Element, visible: Visible) {
  const ref = node.getAttribute('aria-labelledby')
  const direct = node.getAttribute('aria-label')
  const headings = node.querySelectorAll(':scope > :is(h1,h2,h3,h4,h5,h6)')
  const heading = headings[0]

  const isResults = (label: string) => ['搜索结果', '搜尋結果', '搜索結果', '検索結果', '검색 결과', 'search results']
    .includes(label.trim().toLowerCase().replace(/\s*(?:\([0-9]{1,7}\)|（[0-9]{1,7}）)$/, ''))

  if (!heading && ref === null && direct === null) { return }

  if (node.matches('[role]:not([role="region"])') || headings.length > 1) { return null }

  if (direct !== null && (!direct.trim() || direct.length > 48)) { return null }

  if (!heading) {
    return direct !== null && ref === null ? { prefix: 'region-', result: isResults(direct) } : null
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

    return isResults(text.data)
  }

  const result = readHeading()

  if (result === null || (direct !== null && isResults(direct) !== result)) { return null }
  const implicit = ref === null && direct === null

  if (implicit && node.firstElementChild !== heading) { return null }

  return { prefix: implicit ? 'heading-' : 'region-', result }
}

function resultRegion(name: typeof regionName, main: Element, visible: Visible) {
  const sections = main.querySelectorAll('section,[role="region"]')

  if (sections.length > 64) { return null }
  const regions: Element[] = []
  let match: { root: Element; prefix: string } | undefined

  for (const node of sections) {
    const label = name(node, visible)

    if (label === undefined) { continue }

    if (!label || regions.length >= 16) { return null }
    regions.push(node)

    if (!label.result) { continue }

    if (match || !visible(node) || node.closest('aside,nav,[role="navigation"],[role="complementary"]')) { return null }
    match = { root: node, prefix: label.prefix }
  }

  // Don't treat a nested list with a different heading as ordinary results,
  // or widen the search to the whole page when only a related section remains.
  const scope = match ?? { root: main, prefix: '' }

  for (const region of regions) {
    if (region === scope.root) { continue }

    if (region.contains(scope.root) || (scope.root.contains(region) && region.querySelector('a[href],[data-search-empty]'))) { return null }
  }

  return scope
}

export function resultRegionSource() {
  return `(${resultRegion.toString()}).bind(null,${regionName.toString()})`
}
