/** A search adapter may retain private navigation state. Only stable resource
 * identifiers are projected into cross-device observations. */
export interface SearchRequest {
  readonly keyword: string
  readonly limit: number
}

export interface SearchEndpoint {
  readonly platform: string
  assertCurrent: () => void
  search: (request: SearchRequest) => Promise<readonly string[]>
}

export interface SearchObservation {
  platform: string
  intent: 'content.search'
  ids: string[]
}

export function searchRequest(input: Record<string, unknown>): SearchRequest {
  const { keyword, limit } = input

  if (Object.keys(input).some(key => key !== 'keyword' && key !== 'limit') ||
      typeof keyword !== 'string' || !keyword.trim() || Array.from(keyword.trim()).length > 120 ||
      typeof limit !== 'number' || !Number.isInteger(limit) || limit < 1 || limit > 5) {
    throw new Error('搜索仅接受 1 至 120 字的关键词及 1 至 5 条的结果上限')
  }

  return Object.freeze({ keyword: keyword.trim(), limit })
}

export async function runReadSearch(input: Record<string, unknown>, endpoint: SearchEndpoint): Promise<SearchObservation> {
  const request = searchRequest(input)
  endpoint.assertCurrent()
  const ids = await endpoint.search(request)
  endpoint.assertCurrent()

  if (!Array.isArray(ids) || ids.length > request.limit ||
      ids.some(id => typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,160}$/.test(id))) {
    throw new Error('搜索结果缺少可靠的来源标识或超过任务上限')
  }

  return { platform: endpoint.platform, intent: 'content.search', ids: [...new Set(ids)] }
}
