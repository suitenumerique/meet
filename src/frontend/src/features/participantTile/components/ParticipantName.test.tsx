import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it, vi } from 'vitest'
import { ParticipantName } from './ParticipantName'

vi.mock('@/primitives', async () => {
  const { Text } = await import('@/primitives/Text')
  return { Text }
})

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (_key: string, { name }: { name: string }) =>
      `Screen share from ${name}`,
  }),
}))

it.each([
  { isScreenShare: false, label: 'Alex' },
  { isScreenShare: true, label: 'Screen share from Alex' },
])(
  'keeps "$label" exposed to assistive technology',
  ({ isScreenShare, label }) => {
    const markup = renderToStaticMarkup(
      <ParticipantName displayedName="Alex" isScreenShare={isScreenShare} />
    )

    expect(markup).toContain(label)
    expect(markup).not.toContain('aria-hidden="true"')
  }
)
