import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPushToTalkEngine } from './controller'

describe('createPushToTalkEngine', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('unmutes immediately on press and mutes after configured release delay', async () => {
    const calls: boolean[] = []
    const talkingEvents: boolean[] = []
    const engine = createPushToTalkEngine({
      setMicEnabled: (enabled) => {
        calls.push(enabled)
      },
      onTalkingChange: (talking) => {
        talkingEvents.push(talking)
      },
      getReleaseDelayMs: () => 200,
    })

    engine.press('keyboard')
    expect(engine.isTalking()).toBe(true)
    expect(calls).toEqual([true])
    expect(talkingEvents).toEqual([true])

    engine.release('keyboard')
    // Still talking during the 200ms grace tail
    expect(engine.isTalking()).toBe(true)
    expect(calls).toEqual([true])

    await vi.advanceTimersByTimeAsync(199)
    expect(engine.isTalking()).toBe(true)

    await vi.advanceTimersByTimeAsync(1)
    expect(engine.isTalking()).toBe(false)
    expect(calls).toEqual([true, false])
    expect(talkingEvents).toEqual([true, false])
  })

  it('cancels pending release delay if pressed again before timer expires', () => {
    const calls: boolean[] = []
    const engine = createPushToTalkEngine({
      setMicEnabled: (enabled) => {
        calls.push(enabled)
      },
      onTalkingChange: () => {},
      getReleaseDelayMs: () => 200,
    })

    engine.press('keyboard')
    engine.release('keyboard')
    vi.advanceTimersByTime(100)
    engine.press('keyboard')
    vi.advanceTimersByTime(500)

    expect(engine.isTalking()).toBe(true)
    expect(calls).toEqual([true])
  })

  it('keeps talking while any hold source (keyboard or pointer) remains active', async () => {
    const calls: boolean[] = []
    const engine = createPushToTalkEngine({
      setMicEnabled: (enabled) => {
        calls.push(enabled)
      },
      onTalkingChange: () => {},
      getReleaseDelayMs: () => 0,
    })

    engine.press('keyboard')
    engine.press('pointer')
    engine.release('keyboard')

    expect(engine.isTalking()).toBe(true)
    expect(calls).toEqual([true])

    engine.release('pointer')
    await Promise.resolve()
    expect(engine.isTalking()).toBe(false)
    expect(calls).toEqual([true, false])
  })

  it('forceRelease immediately mutes and bypasses release delay', async () => {
    const calls: boolean[] = []
    const engine = createPushToTalkEngine({
      setMicEnabled: (enabled) => {
        calls.push(enabled)
      },
      onTalkingChange: () => {},
      getReleaseDelayMs: () => 600,
    })

    engine.press('keyboard')
    engine.forceRelease()
    await Promise.resolve()

    expect(engine.isTalking()).toBe(false)
    expect(calls).toEqual([true, false])
  })

  it('serializes async mic toggles so a fast tap never leaves the mic stuck open', async () => {
    const calls: boolean[] = []
    let resolveUnmute!: () => void

    const engine = createPushToTalkEngine({
      setMicEnabled: (enabled) => {
        calls.push(enabled)
        if (enabled) {
          return new Promise<void>((resolve) => {
            resolveUnmute = resolve
          })
        }
        return Promise.resolve()
      },
      onTalkingChange: () => {},
      getReleaseDelayMs: () => 0,
    })

    engine.press('keyboard')
    // User releases before initial async unmute resolves
    engine.release('keyboard')
    expect(calls).toEqual([true])

    resolveUnmute()
    await Promise.resolve()
    await Promise.resolve()

    expect(engine.isTalking()).toBe(false)
    expect(calls).toEqual([true, false])
  })

  it('resets talking state if unmute fails', async () => {
    const talkingEvents: boolean[] = []
    const engine = createPushToTalkEngine({
      setMicEnabled: () => Promise.reject(new Error('device busy')),
      onTalkingChange: (talking) => {
        talkingEvents.push(talking)
      },
      getReleaseDelayMs: () => 200,
    })

    engine.press('keyboard')
    await Promise.resolve()
    await Promise.resolve()

    expect(engine.isTalking()).toBe(false)
    expect(talkingEvents).toEqual([true, false])
  })

  it('does not activate when canActivate returns false', () => {
    const calls: boolean[] = []
    const engine = createPushToTalkEngine({
      setMicEnabled: (enabled) => {
        calls.push(enabled)
      },
      onTalkingChange: () => {},
      getReleaseDelayMs: () => 0,
      canActivate: () => false,
    })

    engine.press('keyboard')
    expect(engine.isTalking()).toBe(false)
    expect(calls).toEqual([])
  })
})
