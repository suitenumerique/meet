import { useEffect } from 'react'
import { useRoomContext } from '@livekit/components-react'
import { ConnectionQuality, ParticipantEvent } from 'livekit-client'
import { useSnapshot } from 'valtio'

import { captureEvent } from '@/features/analytics/telemetry'
import {
  notifyConnectionConstrained,
  notifyConnectionRecovered,
} from '@/features/notifications/utils'
import { performanceModeStore } from '@/stores/performanceMode'
import { createStretchWatcher, type Stretch } from '../connectionStretch'

/**
 * Suggests low connection mode after a bad stretch of connection, and leaving
 * it after a good one.
 *
 * Unlike the low CPU mode, it never acts on its own: the quality LiveKit
 * reports wavers with the network, and the server and the browser already
 * adapt to it. The mode is the stable answer to a connection that stays bad,
 * which is for the user to call.
 */
export const ConnectionQualityObserver = () => {
  const room = useRoomContext()
  const { enabled } = useSnapshot(performanceModeStore).connection

  useEffect(() => {
    const localParticipant = room.localParticipant

    const handleStretch = (stretch: Stretch, quality: ConnectionQuality) => {
      const store = performanceModeStore
      const context = {
        quality,
        low_connection_mode_enabled: store.connection.enabled,
        low_cpu_mode_enabled: store.cpu.enabled,
      }

      if (stretch === 'bad') {
        const isSuggested =
          !store.connection.enabled && !store.isLowConnectionSuggested
        captureEvent('connection-constrained', {
          ...context,
          suggested: isSuggested,
        })
        if (!isSuggested) return
        store.isLowConnectionSuggested = true
        notifyConnectionConstrained()
        return
      }

      // Someone who chose the mode from the settings did not ask for our
      // opinion on when to leave it.
      if (
        store.connection.trigger !== 'suggestion' ||
        store.isRestoreSuggested
      ) {
        return
      }
      captureEvent('connection-recovered', context)
      store.isRestoreSuggested = true
      notifyConnectionRecovered()
    }

    const watcher = createStretchWatcher(handleStretch)
    watcher.update(localParticipant.connectionQuality)
    localParticipant.on(
      ParticipantEvent.ConnectionQualityChanged,
      watcher.update
    )

    return () => {
      watcher.stop()
      localParticipant.off(
        ParticipantEvent.ConnectionQualityChanged,
        watcher.update
      )
    }
    // `enabled` starts the stretches over when the mode changes: what counts
    // is how the connection has been doing since.
  }, [room, enabled])

  return null
}
