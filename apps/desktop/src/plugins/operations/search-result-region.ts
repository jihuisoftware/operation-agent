type Visible = (node: Element) => boolean

// Serialized into the webview. Never follow an arbitrary accessible-name
// chain, sample an input or pass a heading, an ID or a selector back.
function regionName(node: Element, visible: Visible) {
  const ref = node.getAttribute('aria-labelledby')
  const direct = node.getAttribute('aria-label')

  if (ref === null) { return direct }

  if (direct !== null || !/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(ref)) { return null }
  const headings = document.querySelectorAll('#' + ref)
  const heading = headings[0]

  if (headings.length !== 1 || heading.parentElement !== node || !heading.matches('h1,h2,h3,h4,h5,h6') ||
      heading.matches('[aria-label],[aria-labelledby],[role]') || !visible(heading)) { return null }

  const text = heading.firstChild

  if (!(text instanceof Text) || text.nextSibling || text.length > 48) { return null }

  return text.data
}

function resultRegion(name: typeof regionName, main: Element, visible: Visible) {
  const regions = main.querySelectorAll(':is(section,[role="region"]):is([aria-label],[aria-labelledby])')

  if (regions.length > 16) { return null }
  const labels = ['搜索结果', '搜尋結果', '搜索結果', '検索結果', '검색 결과', 'search results']
  let match: Element | undefined

  for (const node of regions) {
    const label = name(node, visible)

    if (!label || label.length > 48) { return null }

    if (!labels.includes(label.trim().toLowerCase())) { continue }

    if (match || !visible(node) || node.closest('aside,nav,[role="navigation"],[role="complementary"]')) { return null }
    match = node
  }

  // Don't treat a nested list with a different heading as ordinary results,
  // or widen the search to the whole page when only a related section remains.
  const root = match ?? main

  for (const region of regions) {
    if (region !== root && root.contains(region) && region.querySelector('a[href],[data-search-empty]')) { return null }
  }

  return root
}

export function resultRegionSource() {
  return `(${resultRegion.toString()}).bind(null,${regionName.toString()})`
}
