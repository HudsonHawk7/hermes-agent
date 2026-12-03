// jsx children live in props (Holocron #5056). Never pass children as jsx()'s third argument.
import { jsx, jsxs } from 'react/jsx-runtime'

export function h(type, props, ...kids) {
  const p = props ? { ...props } : {}
  if (kids.length === 1) {
    p.children = kids[0]
  } else if (kids.length > 1) {
    p.children = kids
  }
  return (Array.isArray(p.children) ? jsxs : jsx)(type, p)
}
