import type { ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { vi } from 'vitest'

// The little of the DOM that React needs to run components that draw nothing.
const target = { addEventListener() {}, removeEventListener() {} }
vi.stubGlobal('window', { ...target, HTMLIFrameElement: class {} })
const container = {
  ...target,
  nodeType: 1,
  tagName: 'DIV',
  ownerDocument: target,
}

export const mount = (node: ReactNode) => {
  const root = createRoot(container as unknown as Element)
  root.render(node)
  return root
}
