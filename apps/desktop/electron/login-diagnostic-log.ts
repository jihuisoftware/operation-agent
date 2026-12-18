import { appendFile, lstat, mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import path from 'node:path'

import { diagnosticId, type LoginDiagnostic, safeLoginDiagnostic } from './login-diagnostic-data'

const basename = '营运智能体-登录诊断'
const maxBytes = 2 * 1024 * 1024

async function fileSize(file: string) {
  try {
    const stat = await lstat(file)
    if (!stat.isFile() || stat.nlink > 1) { throw new Error('登录诊断目标文件异常') }
    return stat.size
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') { return 0 }
    throw error
  }
}

// Writes and exports share a queue so exporting immediately after an abort includes it.
export function createLoginLog(logDir: string, build: string, limit = maxBytes) {
  let queue = Promise.resolve()
  function enqueue<T>(work: () => Promise<T>) {
    const result = queue.then(work)
    queue = result.then(() => undefined, () => undefined)
    return result
  }

  const current = path.join(logDir, 'login-diagnostics.txt')
  const previous = path.join(logDir, 'login-diagnostics.previous.txt')

  return {
    record(raw: LoginDiagnostic) {
      const line = JSON.stringify({ time: new Date().toISOString(), build, ...safeLoginDiagnostic(raw) }) + '\r\n'

      return enqueue(async () => {
        await mkdir(logDir, { recursive: true })
        const size = await fileSize(current)

        if (size && size + Buffer.byteLength(line) > limit) { await rename(current, previous) }
        await appendFile(current, line, { encoding: 'utf8', mode: 0o600 })
      })
    },
    export(ids: string[] | 'all', desktop: string) {
      const selected = ids === 'all' ? null : new Set(ids.map(diagnosticId).filter((id): id is string => Boolean(id)))

      if (selected && !selected.size) { throw new Error('没有有效的任务编号') }

      return enqueue(async () => {
        const rows: Array<{ time: string; line: string }> = []

        for (const file of [previous, current]) {
          const size = await fileSize(file)
          if (!size || size > limit) { continue }
          for (const line of (await readFile(file, 'utf8')).split('\n')) {
            if (!line.trim()) { continue }
            try {
              const raw = JSON.parse(line)
              const data = safeLoginDiagnostic(raw)
              if (selected && ![data.run_id, data.command_id, data.batch_id].some(id => id && selected.has(id))) { continue }
              const time = new Date(raw.time).toISOString()
              const version = typeof raw.build === 'string' && /^[\da-f.]{1,40}$/i.test(raw.build) ? raw.build : undefined
              rows.push({ time, line: JSON.stringify({ time, build: version, ...data }) })
            } catch {
              // An interrupted write can leave an incomplete last line.
              continue
            }
          }
        }
        if (!rows.length) { return { count: 0 } }
        const filename = basename + (selected ? '-任务-' : '-') + Date.now() + '.txt'
        // Events in the same millisecond must keep their original write order.
        rows.sort((a, b) => a.time.localeCompare(b.time))
        await writeFile(path.join(desktop, filename), rows.map(row => row.line).join('\r\n') + '\r\n',
          { encoding: 'utf8', flag: 'wx', mode: 0o600 })
        return { count: rows.length, filename }
      })
    }
  }
}
