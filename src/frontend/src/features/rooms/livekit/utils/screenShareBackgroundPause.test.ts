import { Track, type TrackPublication } from 'livekit-client'
import { describe, expect, it } from 'vitest'
import { keepScreenSharePlayingInBackground } from './screenShareBackgroundPause'

const publicationWith = (
  settings?: { pauseVideoInBackground?: boolean },
  kind: Track.Kind = Track.Kind.Video
) =>
  ({
    track: {
      kind,
      adaptiveStreamSettings: settings,
    },
  }) as unknown as TrackPublication

describe('keepScreenSharePlayingInBackground', () => {
  it('stops the background pause and restores the previous value', () => {
    const settings = { pauseVideoInBackground: true }
    const publication = publicationWith(settings)

    const restore = keepScreenSharePlayingInBackground(publication)

    expect(publication.track).toMatchObject({
      adaptiveStreamSettings: { pauseVideoInBackground: false },
    })
    // The original object is left alone, in case LiveKit shared it.
    expect(settings.pauseVideoInBackground).toBe(true)

    restore()

    expect(publication.track).toMatchObject({
      adaptiveStreamSettings: { pauseVideoInBackground: true },
    })
  })

  it('restores an unset value rather than forcing the pause back on', () => {
    const publication = publicationWith({})

    const restore = keepScreenSharePlayingInBackground(publication)
    restore()

    expect(
      (publication.track as { adaptiveStreamSettings?: object })
        .adaptiveStreamSettings
    ).toEqual({ pauseVideoInBackground: undefined })
  })

  it('does nothing when adaptive stream is off', () => {
    const publication = publicationWith(undefined)

    expect(() =>
      keepScreenSharePlayingInBackground(publication)()
    ).not.toThrow()
    expect(publication.track).toMatchObject({
      adaptiveStreamSettings: undefined,
    })
  })
})
