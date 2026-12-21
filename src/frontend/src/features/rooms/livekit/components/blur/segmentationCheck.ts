import {
  type LocalTrack,
  type Track,
  type TrackProcessor,
  TrackEvent,
} from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

/**
 * Why an effect was dropped: the browser cannot segment a frame, which holds
 * for the whole page, or this one start failed, a download for one, which the
 * next attempt may not.
 */
type DropReason = 'cannot-segment' | 'start-failed'

let unavailable = false
const listeners = new Set<() => void>()
const dropped = new WeakMap<TrackProcessor<Track.Kind>, DropReason>()

// True once an effect failed to segment a frame in this page.
export const isSegmentationUnavailable = () => unavailable

// Why this effect was dropped, or undefined while it runs.
export const dropReason = (effect: TrackProcessor<Track.Kind>) =>
  dropped.get(effect)

/**
 * Records that this browser cannot run background effects and tells each
 * listener; the settings store's listener drops the saved effect.
 */
export const markSegmentationUnavailable = () => {
  if (unavailable) return
  unavailable = true
  listeners.forEach((listener) => listener())
}

// The wait for the track to take the failed effect gives up after this
// long: a camera turned off mid-init emits neither event the wait listens
// for, so without a bound the pair would listen forever.
const NEVER_ATTACHED_WINDOW_MS = 2000

/**
 * Stops the effect once the track holds it. setProcessor assigns it only
 * after its init returns and the previous effect is gone, and announces it
 * with TrackProcessorUpdate while it still holds the track's lock, so the
 * stop asked for there runs before any later change. The update without a
 * processor, sent as the previous effect leaves, is not the one awaited.
 * Nothing attaching within the window gives up with a report rather than
 * listening forever.
 *
 * Until the stop runs, the dropped effect reports no processedTrack, so
 * setProcessor, a restart and the video track's loop over its backup-codec
 * senders, which runs after the lock is released, all leave the camera
 * itself on the senders.
 */
const stopWhenAttached = (
  effect: TrackProcessor<Track.Kind>,
  localTrack: LocalTrack | undefined,
  error: unknown
) => {
  if (!localTrack) return
  if (localTrack.getProcessor() === effect) {
    void localTrack.stopProcessor()
    return
  }
  const giveUp = setTimeout(() => {
    stopListening()
    reportError('effects_processor_failure', error, {
      context: 'Failed effect never attached; could not stop it',
    })
  }, NEVER_ATTACHED_WINDOW_MS)
  const onUpdate = (processor?: TrackProcessor<Track.Kind>) => {
    if (processor === undefined) return
    stopListening()
    if (processor === effect) void localTrack.stopProcessor()
  }
  const stopListening = () => {
    clearTimeout(giveUp)
    localTrack.off(TrackEvent.TrackProcessorUpdate, onUpdate)
    localTrack.off(TrackEvent.Ended, stopListening)
  }
  localTrack.on(TrackEvent.TrackProcessorUpdate, onUpdate)
  localTrack.on(TrackEvent.Ended, stopListening)
}

/**
 * Called by an effect whose start or frame failed: its camera goes out
 * without it, never frozen nor unprocessed under the effect's name. The
 * effect's init then resolves, so no caller fails to start the camera; a
 * caller learns what happened from dropReason. Only a failure to segment
 * turns effects off for the page; a failed start leaves the next try free.
 */
export const dropUnavailableEffect = (
  effect: TrackProcessor<Track.Kind>,
  localTrack: LocalTrack | undefined,
  error: unknown,
  cannotSegment: boolean
) => {
  const reason: DropReason = cannotSegment ? 'cannot-segment' : 'start-failed'
  reportError('effects_processor_failure', error, {
    context:
      reason === 'cannot-segment'
        ? 'Background segmentation unavailable, effect dropped'
        : 'Background effect failed to start, effect dropped',
  })
  dropped.set(effect, reason)
  if (reason === 'cannot-segment') markSegmentationUnavailable()
  stopWhenAttached(effect, localTrack, error)
}

/**
 * Runs an effect's start, then segments one frame: MediaPipe sets up its
 * graph on the first frame and throws there when the browser cannot run it.
 * On a failure the effect is dropped and this returns false; only a failure
 * on the frame proves the browser cannot segment, so a download that fails
 * keeps the saved effect. A start that succeeds, a restart included, gives
 * the effect its output back.
 */
export const startAndSegmentOneFrame = async (
  effect: TrackProcessor<Track.Kind>,
  localTrack: LocalTrack | undefined,
  start: () => Promise<unknown>,
  segmentOneFrame: () => void
) => {
  let started = false
  try {
    await start()
    started = true
    segmentOneFrame()
    dropped.delete(effect)
    return true
  } catch (error) {
    dropUnavailableEffect(effect, localTrack, error, started)
    return false
  }
}

export const onSegmentationUnavailable = (listener: () => void) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
