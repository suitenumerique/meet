import type { LocalTrack, Track, TrackProcessor } from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

let unavailable = false
const listeners = new Set<() => void>()

// True once an effect failed to segment a frame in this page.
export const isSegmentationUnavailable = () => unavailable

/**
 * Records that this browser cannot run background effects and tells each
 * listener; the settings store's listener drops the saved effect.
 */
export const markSegmentationUnavailable = () => {
  if (unavailable) return
  unavailable = true
  listeners.forEach((listener) => listener())
}

/**
 * Called by an effect whose start failed to segment a frame: its camera goes
 * out without it, never frozen nor unprocessed under the effect's name. The
 * effect's init then resolves, so no caller fails to start the camera.
 */
export const dropUnavailableEffect = (
  effect: TrackProcessor<Track.Kind>,
  localTrack: LocalTrack | undefined,
  error: unknown
) => {
  reportError('effects_processor_failure', error, {
    context: 'Background segmentation unavailable, effect dropped',
  })
  markSegmentationUnavailable()
  // setProcessor holds the track until init returns, so this runs after it,
  // and leaves alone an effect chosen in the meantime.
  setTimeout(() => {
    if (localTrack?.getProcessor() === effect) void localTrack.stopProcessor()
  })
}

export const onSegmentationUnavailable = (listener: () => void) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
