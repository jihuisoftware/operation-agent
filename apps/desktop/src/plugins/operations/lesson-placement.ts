// Sent to the guest as source. A paid card can have a badge and multiple
// unmarked links. Reject the whole card before inspecting any href or text.
export function markedPlacement(card: Element) {
  const markers = '[rel~="sponsored" i],[data-sponsored],[data-promoted],[data-ad],[data-recommended],[data-recommendation],' +
    '[aria-label="广告"],[aria-label="廣告"],[aria-label="赞助"],[aria-label="贊助"],[aria-label="推荐"],' +
    '[aria-label="推荐阅读"],[aria-label="相关推荐"],[aria-label="推薦閱讀"],[aria-label="相關推薦"],' +
    '[aria-label="広告"],[aria-label="おすすめ"],[aria-label="スポンサー"],[aria-label="광고"],[aria-label="추천"],' +
    '[aria-label="ad" i],[aria-label="advertisement" i],[aria-label="sponsored" i],[aria-label="promoted" i],' +
    '[aria-label="recommended" i],[aria-label="recommended for you" i],[aria-label="related articles" i]'

  return Boolean(card.closest(markers) || card.querySelector(markers))
}
