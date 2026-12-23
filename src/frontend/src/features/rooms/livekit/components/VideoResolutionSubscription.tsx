import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import {
  type RemoteTrack,
  type RemoteTrackPublication,
  RoomEvent,
} from 'livekit-client'
import { useSnapshot } from 'valtio'
import { userChoicesStore } from '@/stores/userChoices'
import { applyVideoReception } from '../utils/videoReception'

/**
 * Applies the saved reception quality to every remote camera.
 * LiveKit doesn't allow handling video quality preferences at the room level.
 */
export const VideoResolutionSubscription = () => {
  const { videoSubscribeQuality } = useSnapshot(userChoicesStore)
  const room = useRoomContext()

  useEffect(() => {
    if (!room || videoSubscribeQuality === undefined) return

    const apply = (publication: RemoteTrackPublication) =>
      applyVideoReception(publication, videoSubscribeQuality)

    // Cameras we are already receiving: those published before this effect ran,
    // and all of them again whenever the preference changes mid-call.
    room.remoteParticipants.forEach((participant) =>
      participant.videoTrackPublications.forEach(apply)
    )

    // TrackPublished is not raised for cameras that were already sending when we
    // joined, but it is the earliest point for the ones that start after us.
    const handleTrackSubscribed = (
      _track: RemoteTrack,
      publication: RemoteTrackPublication
    ) => apply(publication)

    room.on(RoomEvent.TrackPublished, apply)
    room.on(RoomEvent.TrackSubscribed, handleTrackSubscribed)
    return () => {
      room.off(RoomEvent.TrackPublished, apply)
      room.off(RoomEvent.TrackSubscribed, handleTrackSubscribed)
    }
  }, [room, videoSubscribeQuality])

  return null
}
