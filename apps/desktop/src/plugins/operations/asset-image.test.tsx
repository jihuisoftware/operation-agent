import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { AssetImage } from './asset-image'
import { WorkGallery } from './work-gallery'
import { $workspaces, ownerKey } from './workspace-state'

beforeEach(() => {
  vi.stubGlobal(
    'IntersectionObserver',
    class {
      constructor(private callback: IntersectionObserverCallback) {}
      observe(target: Element) {
        this.callback(
          [{ target, isIntersecting: true } as IntersectionObserverEntry],
          this as unknown as IntersectionObserver
        )
      }
      disconnect() {}
    }
  )
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  $workspaces.set({})
  vi.restoreAllMocks()
})

it('opens the original from a gallery cover without navigating or opening duplicate dialogs', async () => {
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  $workspaces.set({ [ownerKey(host.state.requestOwner.get())]: { selected: { business_id: 'shop', topic_id: 'tea' } } })

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/library/content')) {
      return {
        content: ['春日', '秋日'].map(title => ({ id: title, title, created: '2026-12-15', asset_ids: ['one'] }))
      }
    }

    if (path.startsWith('/assets/')) {
      return { name: '封面.jpg', data: path.includes('thumbnail') ? 'c21hbGw=' : 'ZnVsbA==' }
    }

    return { items: [] }
  })

  render(<WorkGallery ctx={{ rest } as unknown as PluginContext} />)
  const [cover] = await screen.findAllByAltText('封面.jpg')
  expect(rest).not.toHaveBeenCalledWith('/assets/one')
  fireEvent.click(cover)
  const dialog = await screen.findByRole('dialog')
  await waitFor(() =>
    expect(within(dialog).getByRole('img').getAttribute('src')).toBe('data:image/jpeg;base64,ZnVsbA==')
  )
  expect(navigate).not.toHaveBeenCalled()
  fireEvent.keyDown(dialog, { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  fireEvent.click(screen.getByText('春日'))
  expect(navigate).toHaveBeenCalledOnce()
})

it('uses original image data directly in details and zooms without refetching', async () => {
  const rest = vi.fn(async () => ({ name: '正文.png', data: 'ZnVsbA==' }))
  render(<AssetImage ctx={{ rest } as unknown as PluginContext} id="a/b" />)
  fireEvent.click(await screen.findByAltText('正文.png'))
  const dialog = await screen.findByRole('dialog')
  fireEvent.click(within(dialog).getByRole('button', { name: '放大' }))
  expect(within(dialog).getByRole('img').style.transform).not.toContain('scale(1)')
  expect(rest).toHaveBeenCalledWith('/assets/a%2Fb')
  expect(rest).toHaveBeenCalledTimes(1)
})
