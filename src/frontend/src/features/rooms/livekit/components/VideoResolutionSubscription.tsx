import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import {
  type RemoteTrack,
  type RemoteTrackPublication,
  RoomEvent,
  Track,
  VideoQuality,
} from 'livekit-client'
import { useSnapshot } from 'valtio'
import { userChoicesStore } from '@/stores/userChoices'
import { performanceModeStore } from '@/stores/performanceMode'

/**
 * Applies the saved reception quality to every remote camera.
 * LiveKit doesn't allow handling video quality preferences at the room level.
 */
export const VideoResolutionSubscription = () => {
  const { videoSubscribeQuality } = useSnapshot(userChoicesStore)
  const { enabled: isPerformanceModeEnabled } =
    useSnapshot(performanceModeStore)
  const room = useRoomContext()

  // Performance mode caps the reception quality, whatever the saved preference.
  const effectiveQuality = isPerformanceModeEnabled
    ? VideoQuality.LOW
    : videoSubscribeQuality

  useEffect(() => {
    if (!room || effectiveQuality === undefined) return

    const applyQuality = (publication: RemoteTrackPublication) => {
      if (
        publication.kind !== Track.Kind.Video ||
        publication.source === Track.Source.ScreenShare ||
        publication.videoQuality === effectiveQuality
      ) {
        return
      }
      publication.setVideoQuality(effectiveQuality)
    }

    // Cameras we are already receiving: those published before this effect ran,
    // and all of them again whenever the preference changes mid-call.
    room.remoteParticipants.forEach((participant) =>
      participant.videoTrackPublications.forEach(applyQuality)
    )

    const handleTrackPublished = (publication: RemoteTrackPublication) =>
      applyQuality(publication)

    // TrackPublished is not raised for cameras that were already sending when we
    // joined, but it is the earliest point for the ones that start after us.
    const handleTrackSubscribed = (
      _track: RemoteTrack,
      publication: RemoteTrackPublication
    ) => applyQuality(publication)

    room.on(RoomEvent.TrackPublished, handleTrackPublished)
    room.on(RoomEvent.TrackSubscribed, handleTrackSubscribed)
    return () => {
      room.off(RoomEvent.TrackPublished, handleTrackPublished)
      room.off(RoomEvent.TrackSubscribed, handleTrackSubscribed)
    }
  }, [room, effectiveQuality])

  return null
}
