/** Render actual lesson components with a small, offline SDK surface. */
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const resolveDir = fileURLToPath(new URL('../../apps/desktop/src/plugins/operations/web-automation/', import.meta.url))
export async function panelBundle(contents) {
  const bundle = await build({
    stdin: {
      loader: 'tsx',
      resolveDir,
      contents
    },
    bundle: true,
    write: false,
    minify: true,
    jsx: 'automatic',
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [
      {
        name: 'offline-buttons',
        setup(builder) {
          builder.onResolve({ filter: /^@hermes\/plugin-sdk$/ }, () => ({ path: 'host', namespace: 'local' }))
          builder.onLoad({ filter: /.*/, namespace: 'local' }, () => ({
            resolveDir,
            loader: 'tsx',
            contents: `
        export const Button='button'
        export const Input='input'
        export function CopyButton({text,disabled,children}) {
          return <button disabled={disabled} onClick={async()=>{
            const value = await text()
            if (value) window.copies.push(value)
          }}>{children}</button>
        }
        export const formatTimestamp=value=>new Date(value).toLocaleString('zh-CN')
        export const DialogContent='div', DialogDescription='p', DialogTitle='h2', DialogHeader='header', DialogFooter='footer'
        export const Dialog=({children})=><section role="dialog">{children}</section>
        export const Checkbox=({checked,onCheckedChange})=><input type="checkbox" checked={checked} onChange={e=>onCheckedChange(e.target.checked)}/>
        export function ConfirmDialog({onConfirm,confirmLabel,children,onClose}) {
          return <section role="dialog">{children}<button onClick={onConfirm}>{confirmLabel}</button><button onClick={onClose}>取消</button></section>
        }
      `
          }))
        }
      }
    ]
  })
  return bundle.outputFiles[0].text
}
