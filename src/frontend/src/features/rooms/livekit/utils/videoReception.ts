import {
  type RemoteTrackPublication,
  Track,
  VideoQuality,
} from 'livekit-client'

export const applyVideoReception = (
  publication: RemoteTrackPublication,
  reception: VideoQuality | 'off'
) => {
  if (
    publication.kind !== Track.Kind.Video ||
    publication.source === Track.Source.ScreenShare
  ) {
    return
  }
  if (reception === 'off') {
    if (publication.isDesired) publication.setSubscribed(false)
    return
  }
  // Resubscribe first: LiveKit refuses a quality for an unwanted track.
  if (!publication.isDesired) publication.setSubscribed(true)
  if (publication.videoQuality !== reception) {
    publication.setVideoQuality(reception)
  }
}
