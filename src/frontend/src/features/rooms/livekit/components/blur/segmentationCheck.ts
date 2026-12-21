import type { LocalTrack, Track, TrackProcessor } from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

let unavailable = false
// Each listener learns whether the failure proves the browser cannot segment,
// which drops the saved effect too, or only that this start failed.
const listeners = new Set<(cannotSegment: boolean) => void>()

// True once an effect failed to segment a frame in this page.
export const isSegmentationUnavailable = () => unavailable

/**
 * Records that this browser cannot run background effects and tells each
 * listener; the settings store's listener drops the saved effect.
 */
export const markSegmentationUnavailable = (cannotSegment: boolean) => {
  if (unavailable) return
  unavailable = true
  listeners.forEach((listener) => listener(cannotSegment))
}

/**
 * Called by an effect whose start failed to segment a frame: its camera goes
 * out without it, never frozen nor unprocessed under the effect's name. The
 * effect's init then resolves, so no caller fails to start the camera.
 */
export const dropUnavailableEffect = (
  effect: TrackProcessor<Track.Kind>,
  localTrack: LocalTrack | undefined,
  error: unknown,
  cannotSegment: boolean
) => {
  reportError('effects_processor_failure', error, {
    context: 'Background segmentation unavailable, effect dropped',
  })
  markSegmentationUnavailable(cannotSegment)
  // setProcessor assigns the effect only after init returns, and its swap of
  // the previous effect spans real time, so keep looking while the track has
  // no processor; an effect chosen in the meantime is left alone.
  const stopOnceAttached = (attempts: number) => {
    const current = localTrack?.getProcessor()
    if (current === effect) {
      void localTrack?.stopProcessor()
    } else if (current === undefined && attempts > 0) {
      setTimeout(() => stopOnceAttached(attempts - 1), 50)
    } else if (current === undefined) {
      // The track never took the failed effect within the window: report
      // rather than leave the give-up silent.
      reportError('effects_processor_failure', error, {
        context: 'Failed effect never attached; could not stop it',
      })
    }
  }
  setTimeout(() => stopOnceAttached(40))
}

export const onSegmentationUnavailable = (
  listener: (cannotSegment: boolean) => void
) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
