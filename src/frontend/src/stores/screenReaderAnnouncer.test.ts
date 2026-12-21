import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  announceToScreenReader,
  clearScreenReaderAnnouncement,
  screenReaderAnnouncerStore,
} from './screenReaderAnnouncer'

const shown = () => screenReaderAnnouncerStore.announcements.global.message

describe('clearScreenReaderAnnouncement', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.runAllTimers()
    clearScreenReaderAnnouncement(shown())
    vi.useRealTimers()
  })

  it('empties the region when it still holds the message', () => {
    announceToScreenReader('waiting')
    vi.runAllTimers()
    expect(shown()).toBe('waiting')

    clearScreenReaderAnnouncement('waiting')
    expect(shown()).toBe('')
  })

  it('cancels a message that is not in the region yet', () => {
    announceToScreenReader('waiting')
    clearScreenReaderAnnouncement('waiting')
    vi.runAllTimers()
    expect(shown()).toBe('')
  })

  it('keeps a message announced by someone else', () => {
    announceToScreenReader('waiting')
    vi.runAllTimers()
    announceToScreenReader('microphone off')
    vi.runAllTimers()

    clearScreenReaderAnnouncement('waiting')
    expect(shown()).toBe('microphone off')
  })

  it('keeps a pending message announced by someone else', () => {
    announceToScreenReader('waiting')
    vi.runAllTimers()
    announceToScreenReader('microphone off')

    clearScreenReaderAnnouncement('waiting')
    vi.runAllTimers()
    expect(shown()).toBe('microphone off')
  })
})
