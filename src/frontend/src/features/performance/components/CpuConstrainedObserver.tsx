import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import {
  LocalTrackPublication,
  LocalVideoTrack,
  ParticipantEvent,
  Track,
} from 'livekit-client'

import { captureHardwareEvent } from '@/features/analytics/telemetry'
import { notifyCpuConstrained } from '@/features/notifications/utils'
import { isFireFox } from '@/utils/livekit'
import {
  enablePerformanceMode,
  performanceModeStore,
} from '@/stores/performanceMode'

/**
 * Turns low CPU mode on when the encoder reports it is short of CPU, and tells
 * the user, who can refuse it.
 *
 * It acts before asking: the signal comes from the device itself and does not
 * waver, and a device that struggles is not one to wait on for an answer.
 */
export const CpuConstrainedObserver = () => {
  const room = useRoomContext()

  useEffect(() => {
    const localParticipant = room.localParticipant

    const handleCpuConstrained = (
      _track: LocalVideoTrack,
      publication: LocalTrackPublication
    ) => {
      const { cpu, connection, isCpuAutoDeclined } = performanceModeStore

      const shouldEnable =
        publication.source === Track.Source.Camera &&
        !cpu.enabled &&
        !isCpuAutoDeclined

      void captureHardwareEvent('cpu-constrained', {
        firefox: isFireFox(),
        source: publication.source,
        degraded: shouldEnable,
        trackOptions: publication.options,
        low_cpu_mode_enabled: cpu.enabled,
        low_connection_mode_enabled: connection.enabled,
        user_declined_auto: isCpuAutoDeclined,
      })

      if (!shouldEnable) return

      enablePerformanceMode('cpu', 'auto')
      notifyCpuConstrained()
    }

    localParticipant.on(
      ParticipantEvent.LocalTrackCpuConstrained,
      handleCpuConstrained
    )

    return () => {
      localParticipant.off(
        ParticipantEvent.LocalTrackCpuConstrained,
        handleCpuConstrained
      )
    }
  }, [room])

  return null
}
