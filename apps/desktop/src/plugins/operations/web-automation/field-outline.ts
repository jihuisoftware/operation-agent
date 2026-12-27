// Only draw transient outlines. No mouse events, scrolling, focus or DOM insertion.
export function outlineRegion(
  root: HTMLElement | null, fields: HTMLElement[], marker: string, mode: 'show' | 'check' | 'comment' = 'show'
) {
  function exposed(node: HTMLElement) {
    const box = node.getBoundingClientRect()
    const x = box.left + box.width / 2
    const y = box.top + box.height / 2

    if (box.width <= 0 || box.height <= 0 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) {
      return false
    }

    const hit = document.elementFromPoint(x, y)

    return hit === node
  }

  const field = fields.find(exposed)

  if (!field || (root && !root.contains(field))) {
    return false
  }

  if (mode === 'check') {return true}

  for (const animation of document.getAnimations()) {
    if (animation.id === marker) {
      animation.cancel()
    }
  }

  for (const [node, color] of [
    [root, '#008576'],
    [field, '#bd5900']
  ] as const) {
    if (!node) {continue}

    const outline = '3px solid ' + color

    const highlight = node.animate(
      [
        { outline, outlineOffset: '-2px' },
        { outline, outlineOffset: '-2px' }
      ],
      { id: marker, duration: 4000 }
    )

    // A virtual list can reuse a highlighted node for another comment. Watch
    // only that row and its position, without inspecting replacement content.
    const row = mode === 'comment' && node.closest('li,[role=listitem]')

    if (row) {
      const watch = new MutationObserver(() => {
        watch.disconnect()
        highlight.cancel()
      })

      watch.observe(row, { attributes: true, childList: true, characterData: true, subtree: true })

      if (row.parentElement) {watch.observe(row.parentElement, { childList: true, attributes: true })}
      highlight.onfinish = highlight.oncancel = () => watch.disconnect()
    }
  }

  return true
}
