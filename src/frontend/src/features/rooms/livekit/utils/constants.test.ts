import { describe, expect, it } from 'vitest'
import {
  SCREEN_SHARE_CAPTURE_OPTIONS,
  SCREEN_SHARE_ENCODING,
  SCREEN_SHARE_PUBLISH_OPTIONS,
} from './constants'

describe('screen-share options', () => {
  it('uses a high-clarity 1080p30 encoding preset with high priority', () => {
    expect(SCREEN_SHARE_ENCODING).toEqual({
      maxBitrate: 5_000_000,
      maxFramerate: 30,
      priority: 'high',
    })
  })

  it('captures screen shares with detail contentHint and no forced resolution', () => {
    expect(SCREEN_SHARE_CAPTURE_OPTIONS).toEqual({
      audio: true,
      selfBrowserSurface: 'include',
      contentHint: 'detail',
    })
    expect(SCREEN_SHARE_CAPTURE_OPTIONS.resolution).toBeUndefined()
  })

  it('publishes screen shares as a single full-resolution VP8 layer prioritizing clarity', () => {
    expect(SCREEN_SHARE_PUBLISH_OPTIONS.videoCodec).toBe('vp8')
    expect(SCREEN_SHARE_PUBLISH_OPTIONS.degradationPreference).toBe(
      'maintain-resolution'
    )
    expect(SCREEN_SHARE_PUBLISH_OPTIONS.screenShareSimulcastLayers).toEqual([])
    expect(SCREEN_SHARE_PUBLISH_OPTIONS.screenShareEncoding).toEqual(
      SCREEN_SHARE_ENCODING
    )
  })
})
