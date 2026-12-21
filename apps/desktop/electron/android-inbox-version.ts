import type { PhoneApp } from './android-lesson-adb'

// Newer protocols must opt in after a compatibility run. Package versions
// are decimal Android versionCodes, not a versionName or a best-effort parse.
export function supportsInbox(app: PhoneApp, minimum: number) {
  return app.package === 'org.operations.inbox' && /^(?:[1-9]|10)$/.test(app.version) && Number(app.version) >= minimum
}
