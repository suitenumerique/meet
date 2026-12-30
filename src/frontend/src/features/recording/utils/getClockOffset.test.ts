import { describe, expect, it } from 'vitest'
import { getClockOffset } from './getClockOffset'

const joinedAt = new Date('2026-01-01T10:00:00Z')
const joinedAtMs = joinedAt.getTime()

describe('getClockOffset', () => {
  it('corrects a clock running ahead of the server', () => {
    expect(getClockOffset(joinedAt, joinedAtMs + 300_000)).toBe(-300_000)
  })

  it('corrects a clock running behind the server', () => {
    expect(getClockOffset(joinedAt, joinedAtMs - 300_000)).toBe(300_000)
  })

  it.each([-3000, 0, 1500, 3000])('ignores a gap of %i ms', (gap) => {
    expect(getClockOffset(joinedAt, joinedAtMs + gap)).toBe(0)
  })
})
