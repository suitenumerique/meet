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
export const markSegmentationUnavailable = (cannotSegment = true) => {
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
  cannotSegment = true
) => {
  reportError('effects_processor_failure', error, {
    context: 'Background segmentation unavailable, effect dropped',
  })
  markSegmentationUnavailable(cannotSegment)
  // setProcessor holds the track until init returns, so this runs after it,
  // and leaves alone an effect chosen in the meantime.
  setTimeout(() => {
    if (localTrack?.getProcessor() === effect) void localTrack.stopProcessor()
  })
}

export const onSegmentationUnavailable = (
  listener: (cannotSegment: boolean) => void
) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
