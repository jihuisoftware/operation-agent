import { BrowserExecutionError } from './browser-execution'

export function requirePublishLayout(value: unknown): string {
  if (!value || typeof value !== 'object' || !('publish_layout' in value) ||
    typeof value.publish_layout !== 'string' || !value.publish_layout ||
    ('publish_drift' in value && value.publish_drift)) {
    throw new BrowserExecutionError('图文发布控件已变化，已暂停。请在原动作中核对页面和结果后恢复。', 'PUBLISH_LAYOUT_CHANGED')
  }

  return value.publish_layout
}

export function checkPublishResult(result: { publish_drift?: boolean }) {
  if (result.publish_drift) {
    throw new BrowserExecutionError('发布控件与核对时不一致，已暂停图文发布。请先核对原稿件。', 'PUBLISH_LAYOUT_CHANGED')
  }
}
