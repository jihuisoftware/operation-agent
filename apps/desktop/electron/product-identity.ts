// product-identity.ts — the typed build-time product identity.
//
// product-identity.cjs is the single derivation of every name-shaped
// value a variant owns (product name, appId, channel). Dev bundles and
// test runs import the .cjs itself so the derivation exists in exactly
// one place.

import { lstatSync, mkdirSync } from 'node:fs'
// without this rename it breaks due to some bundler injection of the same name
import { createRequire as nodeCreateRequire } from 'node:module'
import path from 'node:path'

import type devIdentity from '../product-identity.cjs'

/** Mirrors product-identity.cjs (see product-identity.d.cts). */
export type ProductIdentity = typeof devIdentity

declare const __HERMES_PRODUCT_IDENTITY__: ProductIdentity

/** The baked identity of this artifact (dev bundles derive it live). */
export const PRODUCT_IDENTITY: Readonly<ProductIdentity> =
  typeof __HERMES_PRODUCT_IDENTITY__ === 'undefined'
    ? Object.freeze(nodeCreateRequire(import.meta.url)('../product-identity.cjs') as ProductIdentity)
    : Object.freeze(__HERMES_PRODUCT_IDENTITY__)

// Only public preview builds are predecessors. Never adopt an arbitrary
// developer checkout, copy a live browser database or merge profiles.
const legacyPreviews = ['a58a9aa', 'edacbbf', '6f291a5']

function previewDirectory(root: string, current: string): string {
  for (const name of [current, ...legacyPreviews.map(sha => 'HermesBundledCommit' + sha)]) {
    const directory = path.join(root, name)
    const entry = lstatSync(directory, { throwIfNoEntry: false })

    if (entry?.isDirectory()) {
      return directory
    }
  }

  return path.join(root, current)
}

/** Pin before the first userData lookup and single-instance lock. Electron's
 * later display-name changes must not redirect an installed build's state.
 * Stable keeps its historical userData and runtime naming behavior.
 */
export function applyDesktopIdentity(
  app: {
    getPath(name: 'appData'): string
    setPath(name: 'userData', value: string): void
    setName(name: string): void
  },
  identity: Readonly<ProductIdentity> = PRODUCT_IDENTITY
): string | null {
  if (!identity.token && identity.appNamePascal === identity.artifactNamePascal) {
    return null
  }

  const root = app.getPath('appData')
  const isolated = process.env.HERMES_DESKTOP_USER_DATA_DIR || process.env.HERMES_DATA_DIR_SUFFIX

  if (isolated && identity.operationsPreview) {
    app.setName(identity.displayName)

    return identity.displayName
  }

  const userData = identity.operationsPreview
    ? previewDirectory(root, identity.appNamePascal)
    : path.join(root, identity.appNamePascal)

  mkdirSync(userData, { recursive: true })
  app.setPath('userData', userData)
  app.setName(identity.displayName)

  return identity.displayName
}
