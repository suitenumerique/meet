// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { ApiError } from '@/api/ApiError'
import { ErrorNote } from './ErrorNote'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

afterEach(cleanup)

const shown = (error: Error) => {
  render(<ErrorNote error={error} />)
  return screen.getByRole('alert').textContent
}

describe('ErrorNote', () => {
  it('shows the generic text for a body that is not an object', () => {
    expect(shown(new ApiError(500, 'boom'))).toBe('error')
  })

  it('shows a field error, which carries no detail', () => {
    const reason = 'A split holds at most 1000 participants.'
    expect(shown(new ApiError(400, { identity: [reason] }))).toBe(reason)
  })
})
