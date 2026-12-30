import type { TrackPublication } from 'livekit-client'
import { Track } from 'livekit-client'

// livekit-client keeps these settings on the track and does not expose a
// setter. With adaptiveStream: true each track gets its own object, so
// replacing it only affects this share. Checked against livekit-client 2.26.0.
type AdaptiveVideoTrack = Track & {
  adaptiveStreamSettings?: {
    pauseVideoInBackground?: boolean
  }
}

const adaptiveSettings = (publication: TrackPublication) => {
  const track = publication.track as AdaptiveVideoTrack | undefined
  if (!track || track.kind !== Track.Kind.Video) return
  return track.adaptiveStreamSettings
}

/**
 * LiveKit pauses a remote video 5 s after the meeting tab is hidden.
 * The separate window stays visible, but LiveKit only watches the meeting
 * document, so the share would freeze there. Turn that pause off while the
 * share is popped out, and restore the previous value afterwards.
 */
export const keepScreenSharePlayingInBackground = (
  publication: TrackPublication
) => {
  const settings = adaptiveSettings(publication)
  if (!settings) return () => {}

  const previous = settings.pauseVideoInBackground
  const track = publication.track as AdaptiveVideoTrack
  track.adaptiveStreamSettings = {
    ...settings,
    pauseVideoInBackground: false,
  }

  return () => {
    const current = adaptiveSettings(publication)
    if (!current) return
    const currentTrack = publication.track as AdaptiveVideoTrack
    currentTrack.adaptiveStreamSettings = {
      ...current,
      pauseVideoInBackground: previous,
    }
  }
}
