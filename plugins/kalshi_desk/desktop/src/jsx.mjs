// jsx children live in props (Holocron #5056). Never pass children as jsx()'s third argument.
// React 19 reads key only as that third argument, so pull it out of props.
import { jsx, jsxs } from 'react/jsx-runtime'

export function h(type, props, ...kids) {
  const p = { ...(props || {}) }
  const key = p.key
  delete p.key
  if (kids.length === 1) p.children = kids[0]
  else if (kids.length > 1) p.children = kids
  return kids.length > 1 ? jsxs(type, p, key) : jsx(type, p, key)
}
