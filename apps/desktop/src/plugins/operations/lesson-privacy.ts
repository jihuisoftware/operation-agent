// Serialized into the guest too. Do not capture renderer globals or field values.
export function sensitiveLessonText(value: string, purpose: 'keyword' | 'field' | 'article' = 'article') {
  const text = value.normalize('NFKC').toLowerCase()

  if (purpose === 'keyword' && /^\d(?: *\d){5,}$/u.test(text)) { return true }

  // Framework-generated field IDs often include long numbers.
  if (purpose !== 'field' && /https?:\/\/|www\.|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\p{Nd}(?:[\s-]*\p{Nd}){6}/u.test(text)) { return true }

  if (
      /(?:^|[^a-z])(?:otp|pin|cvv2?|cvc2?|2fa|mfa)(?:[^a-z]|$)|bearer\s|(?:token|cookie|secret|api.?key)\s*[:=]/u.test(text) ||
      /[<>\p{Cc}\u200b-\u200f\u202a-\u202e\u2066-\u2069]/u.test(text.replaceAll('\n', ' '))) { return true }

  const label = text.replace(/[\s._-]+/gu, '')

  if (purpose === 'field' && /captcha|access(?:code|token)|authtoken|sessiontoken|卡号|卡號/u.test(label)) { return true }

  return /验证码|驗證碼|校验码|校驗碼|动态口令|一次性密[码碼]|私信|私訊|私聊|密码|密碼|信用卡|银行卡|銀行卡|收款[码碼]|付款[码碼]|支付口令/u.test(label) ||
    /認証コード|確認コード|暗証番号|パスワード|ダイレクトメッセージ|カード番号|セキュリティコード/u.test(label) ||
    /인증번호|인증코드|비밀번호|개인메시지|카드번호|보안코드/u.test(label) ||
    /password|passcode|onetimecode|onetimepin|verificationcode|securitycode|otpcode|pincode|smscode|mfacode/u.test(label) ||
    /private(?:message|chat)|directmessage|cardnumber|creditcard|paymentcode|recoverycode/u.test(label)
}

export type PublicContext = (origin: string, path: string, checkForms?: boolean) => boolean

function privateField(field: Element, privateText: typeof sensitiveLessonText) {
  const unsafe = (hint: string | null) => hint && (hint.length > 256 || privateText(hint, 'field'))

  for (const key of ['name', 'id', 'autocomplete', 'aria-label', 'placeholder']) {
    if (unsafe(field.getAttribute(key))) { return true }
  }

  const refs = field.getAttribute('aria-labelledby')?.trim().split(/\s+/u) ?? []
  const labels = field instanceof HTMLInputElement ? field.labels : null

  if (refs.length > 4 || (labels?.length ?? 0) > 4) { return true }

  for (const ref of refs) {
    const label = document.getElementById(ref)

    if (!label || unsafe(label.textContent)) { return true }
  }

  return Array.from(labels ?? []).some(label => unsafe(label.textContent))
}

function publicContext(privateText: typeof sensitiveLessonText, checkField: typeof privateField,
  origin: string, path: string, checkForms = true) {
  if (location.origin !== origin || location.pathname !== path || location.hash ||
    (checkForms && document.querySelector('form[method="post" i],[formmethod="post" i]')) ||
    document.querySelector('base,iframe,dialog[open],[role="dialog"],[contenteditable]:not([contenteditable="false" i]),' +
      'textarea,[role="log"],[data-private],[data-sensitive],[data-captcha],input[type="password"],' +
      'input[type="email"],input[type="tel"],input[autocomplete~="username" i],input[autocomplete~="current-password" i],' +
      'input[autocomplete~="new-password" i],input[autocomplete~="one-time-code" i],input[autocomplete*="cc-" i]')) {
    return false
  }

  const fields = document.querySelectorAll('input,[role="textbox"],[role="searchbox"],[role="spinbutton"]')

  if (fields.length > 32) { return false }

  return !Array.from(fields).some(field => checkField(field, privateText))
}

export function publicContextSource() {
  return '(' + publicContext.toString() + ').bind(null,' + sensitiveLessonText.toString() + ',' + privateField.toString() + ')'
}
