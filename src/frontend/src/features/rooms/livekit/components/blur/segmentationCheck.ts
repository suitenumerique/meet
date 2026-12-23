import type { ImageSegmenterResult } from '@mediapipe/tasks-vision'
import type {
  LocalTrack,
  ProcessorOptions,
  Track,
  TrackProcessor,
} from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

let unavailable = false
const listeners = new Set<() => void>()

export class BackgroundEffectError extends Error {}

export const isSegmentationUnavailable = () => unavailable

export const markSegmentationUnavailable = () => {
  if (unavailable) return
  unavailable = true
  notifyEffectFailure()
}

export const notifyEffectFailure = () =>
  listeners.forEach((listener) => listener())

export const onEffectFailure = (listener: () => void) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export const onSegmentationUnavailable = (listener: () => void) =>
  onEffectFailure(() => {
    if (unavailable) listener()
  })

// Removing the processor would put the raw camera back on the sender.
export const muteIfAttached = (
  effect: TrackProcessor<Track.Kind>,
  localTrack?: LocalTrack
) => {
  if (localTrack?.getProcessor() !== effect) return
  void localTrack.mute().catch((error: unknown) => {
    reportError('effects_processor_failure', error, {
      context: 'Could not mute the camera after a background effect failed',
    })
  })
}

// LiveKit awaits init before publishing or replacing an existing processor.
// Rejecting here keeps an existing camera as it was and a new one unpublished.
export const startAndSegmentOneFrame = async (
  effect: TrackProcessor<Track.Kind>,
  { track, localTrack }: ProcessorOptions<Track.Kind>,
  start: () => Promise<unknown>,
  segmentOneFrame: (check: (result: ImageSegmenterResult) => void) => void,
  startOutput?: () => void
) => {
  let probing = false
  try {
    await start()
    // The stream can process a real frame while an image is still loading.
    if (unavailable)
      throw new BackgroundEffectError('Background effect unavailable')
    probing = true
    // MediaPipe only builds the graph when it processes the first frame.
    let hasMask = false
    segmentOneFrame((result) => {
      hasMask = !!result.categoryMask
      result.close()
    })
    if (!hasMask) throw new Error('Missing segmentation mask')
    probing = false
    startOutput?.()
  } catch (error) {
    reportError('effects_processor_failure', error, {
      context: 'Could not start background effect',
    })
    if (probing) markSegmentationUnavailable()
    // Release a new capture (including a device restart), but leave an
    // existing live camera or preview alone when adding an effect fails.
    if (
      localTrack?.getProcessor() === effect ||
      (!localTrack?.sender && !localTrack?.attachedElements.length)
    ) {
      if (!unavailable) notifyEffectFailure()
      track.stop()
      muteIfAttached(effect, localTrack)
    }
    await effect.destroy().catch((teardownError: unknown) => {
      reportError('effects_processor_failure', teardownError, {
        context: 'Could not tear down a failed effect',
      })
    })
    throw new BackgroundEffectError('Background effect failed', {
      cause: error,
    })
  }
}
