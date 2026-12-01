import { host, type PluginContext } from '@hermes/plugin-sdk'
import type * as SDK from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { BusinessFiles } from './business-files'
import { FolderForm } from './business-folder-controls'

vi.mock('@hermes/plugin-sdk', async original => ({
  ...(await original<typeof SDK>()),
  host: {
    connections: vi.fn(async () => []), pickProjectFolder: vi.fn(),
    state: { requestOwner: { get: () => ({ connectionId: 'remote', profile: 'work' }) } }
  }
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})
const owner = { connectionId: 'remote', profile: 'work' }

it('requires an explicit project match and submits the selected Gateway path once', async () => {
  const save = vi.fn(async () => {})

  const rest = vi.fn(async (url: string) => {
    const path = new URLSearchParams(url.split('?')[1]).get('path')

    return path ? { path, project: { id: 'existing', name: '已有项目' } } : { path: '/srv/Documents/运营/咖啡' }
  })

  vi.mocked(host.pickProjectFolder).mockResolvedValueOnce(null).mockResolvedValueOnce('/srv/门店')
  render(<FolderForm ctx={{ rest } as unknown as PluginContext} owner={owner} save={save} title="新建业务" />)
  fireEvent.click(screen.getByText('新建业务'))
  fireEvent.change(screen.getByLabelText('新建业务名称'), { target: { value: '咖啡' } })
  await screen.findByDisplayValue('/srv/Documents/运营/咖啡')
  fireEvent.click(screen.getByText('选择文件夹'))
  expect(save).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('选择文件夹'))
  const link = await screen.findByText('关联已有项目「已有项目」')
  fireEvent.click(screen.getByText('确认新建业务'))
  expect(save).not.toHaveBeenCalled()
  fireEvent.click(link)
  fireEvent.click(screen.getByText('确认新建业务'))
  await waitFor(() =>
    expect(save).toHaveBeenCalledWith({
      name: '咖啡',
      folder: '/srv/门店',
      project_id: 'existing',
      selected_existing: 'yes',
      request_id: expect.any(String)
    })
  )
})

it('retries pending file writes only when requested', async () => {
  const rest = vi.fn(async (path: string) => path === '/business-folder'
    ? { folder: '/srv/shop', pending_writes: 1 } : [])
  render(<BusinessFiles ctx={{ rest } as unknown as PluginContext} />)
  const retry = await screen.findByRole('button', { name: /重试文件写入/ })
  expect(rest).not.toHaveBeenCalledWith('/business-folder/retry-writes', { method: 'POST' })
  fireEvent.click(retry)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/business-folder/retry-writes', { method: 'POST' }))
})
