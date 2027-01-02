import { type ArticleApi, type ArticleResponse, type Candidate, inspectArticle, type SearchResults } from './article-reader'
import { routeOfArticle } from './article-route'
import { type LessonPage, SearchInterrupted } from './search-lesson-reader'

const stale = '正文版式、页面或许可已变化，未保存新步骤。请重新识别当前文章。'

export function inspectLayout(page: LessonPage, recent: SearchResults, current: ArticleResponse,
  api: ArticleApi, prior?: Candidate) {
  // Repeat the structural observation even with a legacy server. Newer servers
  // also bind the second observation to the first proposal.
  const guarded: ArticleApi = (action, fields) => {
    if (action !== 'article_begin' || !current.article?.supports_layout_recheck) {
      return api(action, fields)
    }

    const { revision, search, path } = fields

    if (!current.article.wait_for_body || (prior && prior.path !== path)) {throw new SearchInterrupted(stale)}

    return prior
      ? api('article_recheck', { revision, search, ...prior })
      : api('article_propose', { revision, search, path })
  }

  return inspectArticle(page, recent, 'teach', current, guarded)
}

export async function adoptLayout(page: LessonPage, recent: SearchResults, current: ArticleResponse,
  api: ArticleApi, proposal: Candidate, check: () => void) {
  check()
  const { candidate, result } = await inspectLayout(page, recent, current, api, proposal)
  check()

  if (result.revision !== current.revision || !candidate || candidate.path !== proposal.path ||
    candidate.layout !== proposal.layout || candidate.candidate === proposal.candidate) {
    throw new SearchInterrupted(stale)
  }

  const saved = await api('article_adopt', { revision: current.revision, search: recent.search, ...candidate })
  check()

  if (saved.session !== current.session || saved.revision !== current.revision + 1 ||
    saved.article?.passes !== 0 || saved.article.blocked ||
    saved.article.rule?.layout !== proposal.layout || saved.article.rule.route !== routeOfArticle(proposal.path)) {
    throw new SearchInterrupted('正文步骤保存结果未确认，请重新打开学习搜索核对。')
  }

  return saved
}
