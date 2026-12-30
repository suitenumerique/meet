import { VideoQuality } from 'livekit-client'
import { describe, expect, it, vi } from 'vitest'
import {
  capPublishResolution,
  capSubscribeQuality,
  MODE_PROFILES,
  resolveVideoProfile,
} from './profiles'

// The real store reads the saved choices, and checks them, as it loads
vi.mock('@/stores/userChoices', () => ({
  VIDEO_RESOLUTIONS: ['h1080', 'h720', 'h360', 'h180'],
}))

const cpu = resolveVideoProfile({ cpu: true, connection: false })
const connection = resolveVideoProfile({ cpu: false, connection: true })

describe('resolveVideoProfile', () => {
  it('is null when no mode is on', () => {
    expect(resolveVideoProfile({ cpu: false, connection: false })).toBeNull()
  })

  it('is the profile of the only mode that is on', () => {
    expect(cpu).toEqual(MODE_PROFILES.cpu)
    expect(connection).toEqual(MODE_PROFILES.connection)
  })

  it('takes the strictest cap of each mode when both are on', () => {
    expect(resolveVideoProfile({ cpu: true, connection: true })).toEqual({
      // the size and the bitrate of low connection mode...
      publish: { maxHeight: 180, maxBitrate: 160_000, maxFramerate: 15 },
      // ...and the framerate of low CPU mode
      subscribe: { maxQuality: VideoQuality.LOW },
    })
  })

  it('lets low connection mode keep the framerate', () => {
    expect(connection?.publish.maxFramerate).toBeUndefined()
  })
})

describe('capPublishResolution', () => {
  it('is the saved resolution when no mode is on', () => {
    expect(capPublishResolution('h1080', null)).toBe('h1080')
  })

  it('lowers the saved resolution to what the profile lets through', () => {
    expect(capPublishResolution('h720', cpu)).toBe('h360')
    expect(capPublishResolution('h720', connection)).toBe('h180')
  })

  it('never raises a resolution saved below the profile', () => {
    expect(capPublishResolution('h180', cpu)).toBe('h180')
    expect(capPublishResolution('h360', cpu)).toBe('h360')
  })
})

describe('capSubscribeQuality', () => {
  it('is the saved quality when no mode is on, high by default', () => {
    expect(capSubscribeQuality(VideoQuality.MEDIUM, null)).toBe(
      VideoQuality.MEDIUM
    )
    expect(capSubscribeQuality(undefined, null)).toBe(VideoQuality.HIGH)
  })

  it('is capped to low by either mode', () => {
    expect(capSubscribeQuality(VideoQuality.HIGH, cpu)).toBe(VideoQuality.LOW)
    expect(capSubscribeQuality(undefined, connection)).toBe(VideoQuality.LOW)
  })
})
