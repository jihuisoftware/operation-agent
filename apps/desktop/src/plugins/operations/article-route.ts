/** Keep the complete public route when moving from search to article teaching. */
const languages = ['zh', 'zh-CN', 'zh-TW', 'zh-Hans', 'zh-Hant', 'ja', 'ja-JP', 'ko', 'ko-KR',
  'en', 'en-US', 'en-GB', 'fr', 'de', 'es', 'pt', 'pt-BR', 'it']

export const sitePrefixes = ['', ...languages.map(language => '/' + language)]
export const articleRoutes = sitePrefixes.flatMap(prefix =>
  ['article', 'post', 'item', 'note', 'story', 'docs', 'p'].map(type => (prefix + '/' + type).slice(1)))

export function routeOfArticle(path: string) {
  return path.split('/').filter(Boolean).slice(0, -1).join('/')
}

// Also serialized into an isolated webview. Keep this function self-contained.
export function articleKey(routes: readonly string[], path: string) {
  const match = /^\/([A-Za-z-]+(?:\/[a-z]+)?)\/([a-zA-Z0-9_-]{1,80})\/?$/.exec(path)

  if (match && routes.includes(match[1])) { return match[1].replace('/', '-') + '_' + match[2] }
}
