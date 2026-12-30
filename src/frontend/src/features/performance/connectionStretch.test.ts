import { ConnectionQuality } from 'livekit-client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createStretchWatcher,
  getStretch,
  STRETCH_DURATION_MS,
} from './connectionStretch'

const { Excellent, Good, Poor, Lost, Unknown } = ConnectionQuality

describe('getStretch', () => {
  it('reads a poor or lost connection as bad, a good or excellent one as good', () => {
    expect(getStretch(Poor)).toBe('bad')
    expect(getStretch(Lost)).toBe('bad')
    expect(getStretch(Good)).toBe('good')
    expect(getStretch(Excellent)).toBe('good')
    expect(getStretch(Unknown)).toBeNull()
  })
})

describe('createStretchWatcher', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('waits much longer to call a connection good than to call it bad', () => {
    expect(STRETCH_DURATION_MS.good).toBeGreaterThan(
      3 * STRETCH_DURATION_MS.bad
    )
  })

  it('reports a connection that stayed bad for the whole stretch, once', () => {
    const onStretch = vi.fn()
    const watcher = createStretchWatcher(onStretch)

    watcher.update(Poor)
    vi.advanceTimersByTime(STRETCH_DURATION_MS.bad - 1)
    expect(onStretch).not.toHaveBeenCalled()

    vi.advanceTimersByTime(1)
    expect(onStretch).toHaveBeenCalledExactlyOnceWith('bad', Poor)

    vi.advanceTimersByTime(10 * STRETCH_DURATION_MS.bad)
    expect(onStretch).toHaveBeenCalledTimes(1)
  })

  it('does not start over when a bad connection gets worse', () => {
    const onStretch = vi.fn()
    const watcher = createStretchWatcher(onStretch)

    watcher.update(Poor)
    vi.advanceTimersByTime(STRETCH_DURATION_MS.bad - 1)
    watcher.update(Lost)
    vi.advanceTimersByTime(1)

    expect(onStretch).toHaveBeenCalledTimes(1)
  })

  it('reports nothing for a connection that wavers', () => {
    const onStretch = vi.fn()
    const watcher = createStretchWatcher(onStretch)

    for (let i = 0; i < 20; i += 1) {
      watcher.update(Poor)
      vi.advanceTimersByTime(STRETCH_DURATION_MS.bad - 1)
      watcher.update(Good)
      vi.advanceTimersByTime(STRETCH_DURATION_MS.bad - 1)
    }

    expect(onStretch).not.toHaveBeenCalled()
  })

  it('reports a connection that stayed good for the whole stretch', () => {
    const onStretch = vi.fn()
    const watcher = createStretchWatcher(onStretch)

    watcher.update(Good)
    vi.advanceTimersByTime(STRETCH_DURATION_MS.good / 2)
    watcher.update(Excellent)
    vi.advanceTimersByTime(STRETCH_DURATION_MS.good / 2)

    expect(onStretch).toHaveBeenCalledExactlyOnceWith('good', Good)
  })

  it('starts over when the quality is not known anymore', () => {
    const onStretch = vi.fn()
    const watcher = createStretchWatcher(onStretch)

    watcher.update(Poor)
    vi.advanceTimersByTime(STRETCH_DURATION_MS.bad - 1)
    watcher.update(Unknown)
    watcher.update(Poor)
    vi.advanceTimersByTime(STRETCH_DURATION_MS.bad - 1)

    expect(onStretch).not.toHaveBeenCalled()
  })

  it('reports nothing once stopped', () => {
    const onStretch = vi.fn()
    const watcher = createStretchWatcher(onStretch)

    watcher.update(Poor)
    watcher.stop()
    vi.advanceTimersByTime(STRETCH_DURATION_MS.bad)

    expect(onStretch).not.toHaveBeenCalled()
  })
})
