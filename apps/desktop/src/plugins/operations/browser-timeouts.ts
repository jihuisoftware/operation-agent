/** Fast pages continue immediately; these are ceilings for slow proxy connections. */
export const PAGE_LOAD_MS = 120_000
export const SCRIPT_MS = 10_000
// Queue admission plus one slow Desktop account check before a manual retry.
export const PUBLICATION_RETRY_MS = 800_000
export const BACKEND_MS = 30_000
export const READINESS_MS = 90_000
export const LOGIN_MS = 45_000

/** Bound a read without scheduling further work when the guest replies late. */
export async function boundedRead<T>(operation: () => Promise<T>, timeoutMs: number, timeout: () => Error): Promise<T> {
  if (timeoutMs <= 0) { throw timeout() }
  let timer: ReturnType<typeof setTimeout> | undefined

  try {
    return await Promise.race([Promise.resolve().then(operation), new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(timeout()), timeoutMs)
    })])
  } finally { clearTimeout(timer) }
}

export function workerRequestTimeout(path: string) {
  if (path === '/worker/publish-decision' || path === '/worker/web-resolve' || path === '/worker/web-plan') { return 360_000 }

  return path === '/worker/verify-images' ? 60_000 : BACKEND_MS
}
