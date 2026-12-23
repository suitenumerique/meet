import { resolveMediaUrlOrFallback } from '@/features/files/utils/resolveMediaUrl'
import type { ImageSegmenter } from '@mediapipe/tasks-vision'
import type {
  LocalTrack,
  ProcessorOptions,
  Track,
  TrackProcessor,
} from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

export const loadBackgroundImage = async (path: string) => {
  if (!path) throw new Error('Missing background image')
  const image = new Image()
  image.crossOrigin = 'anonymous'
  image.src = await resolveMediaUrlOrFallback(path)
  await image.decode()
  if (unavailable) throw new BackgroundEffectError()
  return image
}

let unavailable = false
const listeners = new Set<() => void>()

export class BackgroundEffectError extends Error {
  notified = false
}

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
const muteIfAttached = (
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

export const handleFrameFailure = (
  effect: TrackProcessor<Track.Kind>,
  localTrack?: LocalTrack
) => {
  muteIfAttached(effect, localTrack)
  markSegmentationUnavailable()
}

// LiveKit awaits init before publishing or replacing an existing processor.
// Rejecting here keeps an existing camera as it was and a new one unpublished.
export const startAndSegmentOneFrame = async (
  effect: TrackProcessor<Track.Kind>,
  { track, localTrack }: ProcessorOptions<Track.Kind>,
  start: () => Promise<ImageSegmenter | undefined>,
  startOutput?: () => void
) => {
  let probing = false
  try {
    const segmenter = await start()
    // The stream can process a real frame while an image is still loading.
    if (unavailable)
      throw new BackgroundEffectError('Background effect unavailable')
    probing = true
    // MediaPipe only builds the graph when it processes the first frame.
    let hasMask = false
    segmenter?.segmentForVideo(
      new ImageData(16, 16),
      performance.now(),
      (result) => {
        hasMask = !!result.categoryMask
        result.close()
      }
    )
    if (!hasMask) throw new Error('Missing segmentation mask')
    probing = false
    startOutput?.()
    if (!effect.processedTrack) throw new Error('Missing effect output')
  } catch (error) {
    reportError('effects_processor_failure', error, {
      context: 'Could not start background effect',
    })
    if (probing) markSegmentationUnavailable()
    const failure = new BackgroundEffectError('Background effect failed', {
      cause: error,
    })
    // Release a new capture (including a device restart), but leave an
    // existing live camera or preview alone when adding an effect fails.
    if (
      localTrack?.getProcessor() === effect ||
      (!localTrack?.sender && !localTrack?.attachedElements.length)
    ) {
      if (!unavailable) notifyEffectFailure()
      failure.notified = true
      track.stop()
      muteIfAttached(effect, localTrack)
    }
    await effect.destroy().catch((teardownError: unknown) => {
      reportError('effects_processor_failure', teardownError, {
        context: 'Could not tear down a failed effect',
      })
    })
    throw failure
  }
}
