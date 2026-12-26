// HTML maxlength counts UTF-16 code units. The webpage receives normalized newlines.
export function fieldCount(units: number, limit: number) {
  if (limit < 0) {
    return units + '（上限未知）'
  }

  return units + '/' + limit + (units > limit ? '（超出 ' + (units - limit) + '）' : '')
}

export function fieldLimit(limit: number) {
  return limit < 0 ? '上限未知' : '上限 ' + limit
}
