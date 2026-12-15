import { useMemo } from 'react'
import { useSnapshot } from 'valtio'
import { performanceModeStore } from '@/stores/performanceMode'
import { resolveVideoProfile, type VideoProfile } from '../profiles'

/** The video profile of the performance modes that are on, null when none is. */
export const useVideoProfile = (): VideoProfile | null => {
  const { cpu, connection } = useSnapshot(performanceModeStore)
  return useMemo(
    () =>
      resolveVideoProfile({
        cpu: cpu.enabled,
        connection: connection.enabled,
      }),
    [cpu.enabled, connection.enabled]
  )
}
