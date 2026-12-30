import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import {
  LocalTrackPublication,
  LocalVideoTrack,
  ParticipantEvent,
  Track,
} from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'
import { closePerformanceModeToasts } from '@/features/notifications/utils'
import { resetPerformanceModes } from '@/stores/performanceMode'
import { useVideoProfile } from '../hooks/useVideoProfile'
import { syncCameraEncodings } from '../senderSync'

/**
 * How often to check that the caps still hold. Dynacast and livekit-client
 * write to the sender as well, when people start or stop watching and when the
 * camera restarts with another size, and tell nobody.
 */
const RECONCILE_INTERVAL_MS = 3_000

/**
 * Applies the performance modes to the camera we send, and clears them when
 * leaving the room.
 */
export const PerformanceModeController = () => {
  const room = useRoomContext()
  const publishProfile = useVideoProfile()?.publish ?? null

  useEffect(() => {
    const localParticipant = room.localParticipant

    const sync = (action: string, isPeriodic = false) => {
      const track = localParticipant.getTrackPublication(
        Track.Source.Camera
      )?.track
      if (!(track instanceof LocalVideoTrack)) return
      syncCameraEncodings(track, publishProfile, { isPeriodic }).catch((err) =>
        reportError('performance_mode_failure', err, { action })
      )
    }

    if (!publishProfile) {
      sync('restore')
      return
    }

    sync('apply')

    // Do not let a camera turned on during a mode start at full quality
    const handlePublished = (publication: LocalTrackPublication) => {
      if (publication.source === Track.Source.Camera) sync('publish')
    }
    localParticipant.on(ParticipantEvent.LocalTrackPublished, handlePublished)

    const interval = setInterval(
      () => sync('reconcile', true),
      RECONCILE_INTERVAL_MS
    )

    return () => {
      clearInterval(interval)
      localParticipant.off(
        ParticipantEvent.LocalTrackPublished,
        handlePublished
      )
    }
  }, [room, publishProfile])

  // The modes last for the meeting, however they were turned on
  useEffect(
    () => () => {
      closePerformanceModeToasts()
      resetPerformanceModes()
    },
    []
  )

  return null
}
