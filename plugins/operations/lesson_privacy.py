"""Check public lesson inputs without keeping a second copy of private text."""
import re
import unicodedata


_LABEL = re.compile(
    r"验证码|驗證碼|校验码|校驗碼|动态口令|一次性密[码碼]|私信|私訊|私聊|密码|密碼|信用卡|银行卡|銀行卡|收款[码碼]|付款[码碼]|支付口令|"
    r"認証コード|確認コード|暗証番号|パスワード|ダイレクトメッセージ|カード番号|セキュリティコード|"
    r"인증번호|인증코드|비밀번호|개인메시지|카드번호|보안코드|"
    r"password|passcode|onetimecode|onetimepin|verificationcode|securitycode|otpcode|pincode|smscode|mfacode|"
    r"private(?:message|chat)|directmessage|cardnumber|creditcard|paymentcode|recoverycode"
)
_PRIVATE = re.compile(
    r"https?://|www\.|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\d(?:[\s-]*\d){6}|"
    r"(?:^|[^a-z])(?:otp|pin|cvv2?|cvc2?|2fa|mfa)(?:[^a-z]|$)|"
    r"bearer\s|(?:token|cookie|secret|api.?key)\s*[:=]|[<>\x00-\x09\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]"
)


def sensitive(value, *, keyword=False):
    # Use a normalized view for detection only. Fingerprints bind the exact approved text.
    text = unicodedata.normalize("NFKC", value).casefold()
    if keyword and re.fullmatch(r"\d(?: *\d){5,}", text):
        return True
    return bool(_PRIVATE.search(text) or _LABEL.search(re.sub(r"[\s._-]+", "", text)))
