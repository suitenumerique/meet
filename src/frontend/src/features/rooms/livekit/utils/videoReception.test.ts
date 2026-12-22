import { TrackInfo, TrackSource, TrackType } from '@livekit/protocol'
import {
  RemoteTrackPublication,
  Track,
  TrackEvent,
  VideoQuality,
} from 'livekit-client'
import { describe, expect, it } from 'vitest'
import { applyVideoReception } from './videoReception'

/** A real publication, recording what it asks of the server, in order. */
const publish = (kind: Track.Kind, source: TrackSource) => {
  const type = kind === Track.Kind.Audio ? TrackType.AUDIO : TrackType.VIDEO
  const publication = new RemoteTrackPublication(
    kind,
    new TrackInfo({ sid: 'TR_1', type, source }),
    true
  )
  const sent: object[] = []
  publication.on(TrackEvent.UpdateSubscription, ({ subscribe }) =>
    sent.push({ subscribe })
  )
  publication.on(TrackEvent.UpdateSettings, ({ quality }) =>
    sent.push({ quality })
  )
  return { publication, sent }
}

const remoteCamera = () => publish(Track.Kind.Video, TrackSource.CAMERA)

describe('applyVideoReception', () => {
  it.each([
    ['microphone audio', Track.Kind.Audio, TrackSource.MICROPHONE],
    ['screen share audio', Track.Kind.Audio, TrackSource.SCREEN_SHARE_AUDIO],
    ['shared screen', Track.Kind.Video, TrackSource.SCREEN_SHARE],
  ])('keeps receiving the %s, whatever the choice', (_, kind, source) => {
    const { publication, sent } = publish(kind, source)

    applyVideoReception(publication, 'off')
    applyVideoReception(publication, VideoQuality.LOW)

    expect(sent).toEqual([])
    expect(publication.isDesired).toBe(true)
  })

  it('stops receiving a camera when off, asking the server only once', () => {
    const { publication, sent } = remoteCamera()

    applyVideoReception(publication, 'off')
    applyVideoReception(publication, 'off')

    expect(publication.isDesired).toBe(false)
    expect(sent).toEqual([{ subscribe: false }])
  })

  it('brings a camera back at the newly chosen quality', () => {
    const { publication, sent } = remoteCamera()
    applyVideoReception(publication, 'off')
    sent.length = 0

    applyVideoReception(publication, VideoQuality.LOW)

    expect(publication.isDesired).toBe(true)
    expect(sent).toEqual([{ subscribe: true }, { quality: VideoQuality.LOW }])
  })

  it('sends a quality only when it differs from the current one', () => {
    const { publication, sent } = remoteCamera()

    // A camera nobody has configured is already received in high quality.
    applyVideoReception(publication, VideoQuality.HIGH)
    expect(sent).toEqual([])

    applyVideoReception(publication, VideoQuality.LOW)
    applyVideoReception(publication, VideoQuality.LOW)
    expect(sent).toEqual([{ quality: VideoQuality.LOW }])
  })
})
