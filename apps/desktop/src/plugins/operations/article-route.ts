/** Keep the complete public route when moving from search to article teaching. */
const languages = ['zh', 'zh-CN', 'zh-TW', 'zh-Hans', 'zh-Hant', 'ja', 'ja-JP', 'ko', 'ko-KR',
  'en', 'en-US', 'en-GB', 'fr', 'de', 'es', 'pt', 'pt-BR', 'it']

export const directories = {
  languages,
  sites: ['community', 'forum', 'blog', 'library', 'resources', 'help-center', 'knowledge-base'],
  collections: ['articles', 'posts', 'notes', 'stories', 'docs', 'guides', 'topics', 'questions', 'discussions', 'tutorials']
}

export const articleRoutes = { ...directories, types: ['article', 'post', 'item', 'note', 'story', 'docs', 'p'] }

export function routeOfArticle(path: string) {
  return path.split('/').filter(Boolean).slice(0, -1).join('/')
}

// Also serialized into an isolated webview. Keep this function self-contained.
export function articleKey(routes: typeof articleRoutes, path: string) {
  const match = /^\/([A-Za-z-]+(?:\/[a-z-]+){0,2})\/([a-zA-Z0-9_-]{1,80})\/?$/.exec(path)

  if (!match || /^(?:search|find|results|new|create|edit|delete|publish|submit|reply|login|logout|register|pay|checkout|settings|messages)$/i.test(match[2])) { return }
  const parts = match[1].split('/')

  if (routes.languages.includes(parts[0])) { parts.shift() }

  if (routes.sites.includes(parts[0])) { parts.shift() }

  if (parts.length !== 1 || !(routes.types.includes(parts[0]) || routes.collections.includes(parts[0]))) { return }

  return match[1].replaceAll('/', '-') + '_' + match[2]
}
