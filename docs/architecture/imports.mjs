// Read the tracked paths supplied by git. Parse import syntax without executing project code.
import { readFileSync } from 'node:fs'
import { posix as path } from 'node:path'
import ts from 'typescript'

const files = readFileSync(0, 'utf8').split('\0').filter(Boolean)
const available = new Set(files)
const root = 'apps/desktop/src/plugins/operations/'
const edges = []
const outside = new Set()

function resolve(file, spec) {
  if (!spec.startsWith('.') && !spec.startsWith('@/')) return spec
  const name = spec.startsWith('@/') ? 'apps/desktop/src/' + spec.slice(2) : path.join(path.dirname(file), spec)
  const base = name.replace(/\.js$/, '')
  return [name, base + '.ts', base + '.tsx', base + '/index.ts', base + '/index.tsx'].find(x => available.has(x)) ?? name
}

for (const file of files) {
  if (!file.startsWith('apps/desktop/src/') || !/\.tsx?$/.test(file) || /\.(test|spec)\./.test(file)) continue
  const source = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, false)
  function visit(node) {
    const dynamic = ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node) || dynamic) {
      const arg = dynamic ? node.arguments[0] : node.moduleSpecifier
      if (arg && ts.isStringLiteral(arg)) {
        const target = resolve(file, arg.text)
        const bindings = node.importClause?.namedBindings ?? node.exportClause
        const typed = node.isTypeOnly || node.importClause?.isTypeOnly ||
          (!node.importClause?.name && bindings?.elements?.length && bindings.elements.every(e => e.isTypeOnly))
        if (file.startsWith(root)) edges.push([file, target, typed ? 'type' : dynamic ? 'dynamic' : 'static'])
        else if (target.startsWith(root)) outside.add(file)
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
}
process.stdout.write(JSON.stringify({files, edges, outside: [...outside].sort()}))
