import { describe, expect, it } from 'vitest'
import { formatElapsedTime } from './formatElapsedTime'

describe('formatElapsedTime', () => {
  it.each([
    [0, '00:00'],
    [999, '00:00'],
    [65_000, '01:05'],
    [3_599_999, '59:59'],
    [3_600_000, '1:00:00'],
    [10_799_000, '2:59:59'],
  ])('formats %i ms as %s', (milliseconds, expected) => {
    expect(formatElapsedTime(milliseconds)).toBe(expected)
  })

  it('shows zero when the start is in the future', () => {
    expect(formatElapsedTime(-5_000)).toBe('00:00')
  })
})
