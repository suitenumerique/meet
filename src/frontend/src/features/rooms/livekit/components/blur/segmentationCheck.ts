import type { LocalTrack, Track, TrackProcessor } from 'livekit-client'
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

/**
 * Called by an effect whose start or frame failed: records why. Each
 * effect's processedTrack reads undefined once dropReason is set, so livekit
 * sends the camera itself wherever it reads one: setProcessor, a restart and
 * the loop over backup-codec senders. The effect's init still resolves, so
 * no caller fails to start the camera; a caller learns what happened from
 * dropReason. Only a failure to segment turns effects off for the page; a
 * failed start leaves the next try free.
 */
export const dropUnavailableEffect = (
  effect: TrackProcessor<Track.Kind>,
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
}

/**
 * Removes an effect the track holds, for a frame that fails after the effect
 * started running. The sender already carries its output then, and livekit
 * reads processedTrack again only on setProcessor or a restart, so an
 * undefined one alone would leave the frozen output on the sender. An effect
 * dropped in init or restart was never sent: it stays on the track, inert,
 * until another effect replaces it or the track ends.
 */
export const removeIfAttached = (
  effect: TrackProcessor<Track.Kind>,
  localTrack: LocalTrack | undefined
) => {
  if (localTrack?.getProcessor() !== effect) return
  localTrack.stopProcessor().catch((error: unknown) => {
    reportError('effects_processor_failure', error, {
      context: 'Could not remove a failed effect from the camera',
    })
  })
}

/**
 * Runs an effect's start, then segments one frame: MediaPipe sets up its
 * graph on the first frame and throws there when the browser cannot run it.
 * On a failure the effect is dropped for good, torn down so a pipeline it
 * started stops reading the camera while it stays on the track, and this
 * returns false. A library start that failed leaves nothing its destroy can
 * reach.
 * Only a failure on the frame proves the browser cannot segment, so a
 * download that fails keeps the saved effect.
 */
export const startAndSegmentOneFrame = async (
  effect: TrackProcessor<Track.Kind>,
  start: () => Promise<unknown>,
  segmentOneFrame: () => void
) => {
  let started = false
  try {
    await start()
    started = true
    segmentOneFrame()
    return true
  } catch (error) {
    dropUnavailableEffect(effect, error, started)
    // livekit destroys the effect again when it replaces it; each effect's
    // destroy does nothing the second time.
    await effect.destroy().catch((teardownError: unknown) => {
      reportError('effects_processor_failure', teardownError, {
        context: 'Could not tear down a dropped effect',
      })
    })
    return false
  }
}

export const onSegmentationUnavailable = (listener: () => void) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
