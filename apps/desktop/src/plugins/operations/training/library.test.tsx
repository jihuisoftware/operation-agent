import type { PluginContext, PluginStorage } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { strToU8, zipSync } from 'fflate'
import { afterEach, expect, it, vi } from 'vitest'

import { parseExample, readFiles } from './example-files'
import { WritingTraining } from './room'

afterEach(cleanup)

function file(name: string, content: string) {
  const raw = strToU8(content)

  return { name, size: raw.length, arrayBuffer: async () => raw.buffer } as File
}

function setup() {
  const storage: PluginStorage = { get: <T,>(key: string, fallback: T) => fallback, set: vi.fn(), remove: vi.fn() }

  const version = {
    id: 'ver',
    title: '训练范文',
    body: '小小日记',
    at: new Date().toISOString(),
    kind: 'AI',
    parent: '',
    reference: true
  }

  const data = {
    active: true,
    scope: 'test',
    stamp: 'start',
    platform: 'xiaohongshu',
    platforms: { xiaohongshu: '小红书' },
    topic: '宠物日记',
    scenes: ['自动判断', '日常记录'],
    works: [],
    sources: [],
    topics: [],
    sessions: [{ id: 's', scene: '日常记录', mode: '试写', versions: [version], links: {} }],
    tags: [],
    dimensions: [],
    library: [],
    rules: [],
    stats: { count: 0, first_count: 0, problems: [] }
  }

  const rest = vi.fn(async (path: string, opt?: { body?: Record<string, unknown> }) => {
    if (path.endsWith('/link')) {
      if (opt?.body?.url === 'https://post.example/login') {
        throw Error('{"detail":"登录后才能获取全文"}')
      }

      if (opt?.body?.url === 'https://xhslink.com/short' && !opt?.body?.embedded) {
        return { embedded: 'https://www.xiaohongshu.com/explore/' + 'a'.repeat(24) }
      }

      return { title: '一盆薄荷', body: '叶子长出来了。', site: 'post.example' }
    }

    if (path.endsWith('/example')) {
      return { title: '薄荷', body: '全文在这里' }
    }

    if (!opt?.body) {
      return data
    }

    if (opt.body.action === 'library_add') {
      return {
        ...data,
        stamp: 'changed',
        library: [{ kind: 'file', id: 'x', scene: '自动判断', title: '薄荷', size: 8, enabled: opt.body.enabled }],
        notice: '已加入 1 篇范文'
      }
    }

    if (opt.body.action === 'library_remove') {
      return { ...data, stamp: 'remove', notice: '已移除范文' }
    }

    if (opt.body.action === 'reference') {
      return {
        ...data,
        stamp: 'unmark',
        sessions: [{ ...data.sessions[0], versions: [{ ...version, reference: false }] }],
        notice: '已取消范文'
      }
    }

    throw Error('unexpected request')
  })

  render(
    <WritingTraining
      ctx={{ storage, rest } as unknown as PluginContext}
      initialArticle=""
      initialPlatform="xiaohongshu"
    />
  )

  return rest
}

it('拖入多个文件只在本地预览，保留有效文件和选材，确认后才保存', async () => {
  const rest = setup()
  const input = await screen.findByLabelText('试写要求')
  fireEvent.change(input, { target: { value: '不要丢掉我的选题' } })
  fireEvent.drop(screen.getByRole('region', { name: '写作训练室' }), {
    dataTransfer: {
      files: [file('厨房.txt', '第一份正文'), file('日记.md', '# 薄荷\n第二份正文'), file('视频.mp4', '无效内容')]
    }
  })
  expect(await screen.findByDisplayValue('第一份正文')).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toContain('视频.mp4')
  fireEvent.change(screen.getByLabelText('切换待导入文章'), { target: { value: '1' } })
  expect(screen.getByDisplayValue('薄荷')).toBeTruthy()
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '加入 2 篇范文' }))
  await screen.findByText('已加入 1 篇范文')
  expect(rest.mock.calls[1][1]?.body).toMatchObject({
    action: 'library_add',
    scope: 'test',
    enabled: true,
    entries: [
      { title: '厨房', body: '第一份正文' },
      { title: '薄荷', body: '第二份正文' }
    ]
  })
  fireEvent.click(screen.getByRole('button', { name: '返回训练' }))
  expect(screen.getByDisplayValue('不要丢掉我的选题')).toBeTruthy()
})

it('粘贴时支持仅保存，预览全文和移除需分别操作', async () => {
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '范文库' }))
  expect(screen.getByRole('button', { name: /训练范文.*用于参考/ })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '粘贴文章' }))
  fireEvent.change(screen.getByLabelText('范文正文'), { target: { value: '薄荷\n我在窗台种薄荷。' } })
  fireEvent.click(screen.getByRole('checkbox', { name: '写稿时参考' }))
  fireEvent.click(screen.getByText('加入范文库'))
  await screen.findByText('已加入 1 篇范文')
  expect(rest.mock.calls[1][1]?.body).toMatchObject({
    action: 'library_add',
    enabled: false,
    entries: [{ title: '薄荷' }]
  })
  fireEvent.click(screen.getByText('薄荷'))
  await screen.findByText('全文在这里')
  fireEvent.click(screen.getByText('移出范文库'))
  expect(rest).toHaveBeenCalledTimes(3)
  fireEvent.click(screen.getByText('确认移出'))
  await waitFor(() => expect(screen.queryByText('薄荷')).toBeNull())
  expect(rest.mock.calls[3][1]?.body).toMatchObject({ action: 'library_remove', example_id: 'x', stamp: 'changed' })
})

it('Word 只取正文段落，忽略附件和脚注，拒绝损坏的包', () => {
  const doc = zipSync({
    'word/document.xml': strToU8(
      '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>早</w:t></w:r><w:r><w:t>上</w:t></w:r></w:p><w:p><w:r><w:t>下雨。</w:t></w:r></w:p></w:body></w:document>'
    ),
    'word/footnotes.xml': strToU8('不要读我')
  })

  expect(parseExample('早安.DOCX', doc, '日常记录')).toEqual({ title: '早安', body: '早上\n下雨。', scene: '日常记录' })
  expect(() => parseExample('坏.docx', strToU8('坏'), '自动判断')).toThrow()
})
it('空白、批量超限或未知格式不会入库', async () => {
  const result = await readFiles([file('空.txt', '  '), file('空.jpg', 'image')], '自动判断')
  expect(result.entries).toHaveLength(0)
  expect(result.errors).toHaveLength(2)
  expect((await readFiles(Array(21).fill(file('批量.txt', '正文')), '自动判断')).entries).toHaveLength(0)
})

function paste(node: HTMLElement, raw: string) {
  fireEvent.paste(node, { clipboardData: { getData: () => raw } })
}

it('识别分享文案里的链接，确认前不写入，保存编辑后的正文且不带分享参数', async () => {
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '范文库' }))
  paste(screen.getByLabelText('帖子或文章链接'), '一盆薄荷｜分享链接：https://post.example/n?a=1&b=2。复制后打开')
  await screen.findByDisplayValue('一盆薄荷')
  expect(rest.mock.calls[1][1]?.body).toMatchObject({
    platform: 'xiaohongshu',
    scope: 'test',
    stamp: 'start',
    url: 'https://post.example/n?a=1&b=2'
  })
  expect(rest).toHaveBeenCalledTimes(2)
  fireEvent.change(screen.getByLabelText('范文正文'), { target: { value: '又长了两片叶子。' } })
  fireEvent.click(screen.getByText('加入范文库'))
  await screen.findByText('已加入 1 篇范文')
  expect(rest.mock.calls[2][1]?.body?.entries).toEqual([
    { title: '一盆薄荷', body: '又长了两片叶子。', scene: '自动判断' }
  ])
  expect(JSON.stringify(rest.mock.calls[2])).not.toContain('post.example')
})

it('仅在主动选择时走内嵌笔记读取，拖放或直接粘贴链接都能预览', async () => {
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '范文库' }))
  fireEvent.drop(screen.getByText('把范文或链接拖到这里'), {
    dataTransfer: { files: [], getData: () => 'https://xhslink.com/short' }
  })
  const retry = await screen.findByText('用内嵌小红书读取')
  expect(rest).toHaveBeenCalledTimes(2)
  fireEvent.click(retry)
  await screen.findByDisplayValue('叶子长出来了。')
  expect(rest.mock.calls[2][1]?.body?.embedded).toContain('/explore/')
  fireEvent.click(screen.getByText('取消'))
  fireEvent.click(screen.getByRole('button', { name: '粘贴文章' }))
  paste(screen.getByLabelText('范文正文'), '正文里有引用 https://post.example/a 这一行需要保留')
  expect(rest).toHaveBeenCalledTimes(3)
  paste(screen.getByLabelText('范文正文'), 'https://post.example/a')
  await screen.findByDisplayValue('一盆薄荷')
  expect(rest).toHaveBeenCalledTimes(4)
})

it('多个链接或登录页不会误存，关闭后迟到的结果不会盖掉手工输入', async () => {
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '范文库' }))
  const field = screen.getByLabelText('帖子或文章链接')
  paste(field, 'https://post.example/1 https://post.example/2')
  expect(screen.getByRole('alert').textContent).toContain('一次')
  expect(rest).toHaveBeenCalledTimes(1)
  paste(field, 'https://post.example/login')
  await screen.findByText('登录后才能获取全文')
  expect(screen.queryByText('加入范文库')).toBeNull()
  paste(field, 'https://post.example/next')
  fireEvent.click(screen.getByText('关闭预览'))
  fireEvent.click(screen.getByRole('button', { name: '粘贴文章' }))
  fireEvent.change(screen.getByLabelText('范文正文'), { target: { value: '保留手动正文' } })
  await waitFor(() => expect(screen.getByDisplayValue('保留手动正文')).toBeTruthy())
  expect(screen.queryByDisplayValue('一盆薄荷')).toBeNull()
})
