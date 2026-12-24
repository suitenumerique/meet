import type { ImageSegmenter } from '@mediapipe/tasks-vision'
import type { ProcessorOptions, Track, TrackProcessor } from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

export class BackgroundEffectError extends Error {}

/** Emits `failure` each time an effect cannot start. */
export const effectEvents = new EventTarget()

/**
 * Starts an effect, then segments one blank image: MediaPipe can load and still
 * fail on its first frame. LiveKit does not send an effect whose start rejects.
 */
export const startEffect = async (
  effect: TrackProcessor<Track.Kind>,
  { track, localTrack }: ProcessorOptions<Track.Kind>,
  start: () => Promise<ImageSegmenter>
) => {
  try {
    const segmenter = await start()
    let hasMask = false
    segmenter.segmentForVideo(
      new ImageData(16, 16),
      performance.now(),
      (result) => {
        hasMask = !!result.categoryMask
      }
    )
    if (!hasMask) throw new Error('Missing segmentation mask')
  } catch (cause) {
    reportError('effects_processor_failure', cause, {
      context: 'Could not start background effect',
    })
    if (localTrack?.getProcessor() === effect) {
      // After a failed restart, the others would see a frozen picture.
      // LiveKit also forgets which camera was chosen.
      const deviceId = { exact: track.getSettings().deviceId! }
      void localTrack.mute().then(() => localTrack.setDeviceId(deviceId))
    } else if (!localTrack?.sender && !localTrack?.attachedElements.length) {
      // LiveKit does not release a camera it opened for this effect.
      track.stop()
    }
    await effect.destroy().catch(() => {})
    effectEvents.dispatchEvent(new Event('failure'))
    throw new BackgroundEffectError('Background effect failed', { cause })
  }
}
