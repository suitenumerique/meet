import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import {
  LocalTrackPublication,
  Participant,
  RemoteTrackPublication,
  RoomEvent,
} from 'livekit-client'
import {
  annotationsStore,
  initAnnotationsSession,
  resetAnnotationsStore,
  stopAnnotationMode,
} from '@/stores/annotations'
import { LiveKitAnnotationsTransport } from '../livekitAnnotationsTransport'

// Headless room-level provider that owns the LiveKit annotations transport and
// clears strokes whenever a screen-share track ends.
export const AnnotationsProvider = () => {
  const room = useRoomContext()

  useEffect(() => {
    const transport = new LiveKitAnnotationsTransport(room)

    const syncPermissions = () => {
      const canAnnotate = transport.canPublishData()
      annotationsStore.canAnnotate = canAnnotate
      if (!canAnnotate) {
        stopAnnotationMode()
      }
    }

    initAnnotationsSession(transport, transport.canPublishData())

    const handlePermissionsChanged = (
      _prev: unknown,
      participant: Participant
    ) => {
      if (participant.isLocal) syncPermissions()
    }

    const handleTrackEnded = (
      publication: RemoteTrackPublication | LocalTrackPublication
    ) => {
      if (publication.trackSid) {
        transport.clearTrack(publication.trackSid)
        stopAnnotationMode(publication.trackSid)
      }
    }

    room.on(RoomEvent.ParticipantPermissionsChanged, handlePermissionsChanged)
    room.on(RoomEvent.Connected, syncPermissions)
    room.on(RoomEvent.TrackUnpublished, handleTrackEnded)
    room.on(RoomEvent.LocalTrackUnpublished, handleTrackEnded)

    return () => {
      room.off(
        RoomEvent.ParticipantPermissionsChanged,
        handlePermissionsChanged
      )
      room.off(RoomEvent.Connected, syncPermissions)
      room.off(RoomEvent.TrackUnpublished, handleTrackEnded)
      room.off(RoomEvent.LocalTrackUnpublished, handleTrackEnded)

      transport.destroy()
      resetAnnotationsStore()
    }
  }, [room])

  return null
}
