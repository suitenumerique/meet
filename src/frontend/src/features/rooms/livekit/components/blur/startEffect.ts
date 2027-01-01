import type { ImageSegmenter } from '@mediapipe/tasks-vision'
import type { ProcessorOptions, Track, TrackProcessor } from 'livekit-client'
import { reportError } from '@/features/analytics/telemetry'

export class BackgroundEffectError extends Error {}

/**
 * Emits `failure` when an effect cannot start on a camera already in use, with
 * `detail.isCameraOff`: whether that left the camera off.
 */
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
    let isCameraOff: boolean | undefined
    if (localTrack?.getProcessor() === effect) {
      isCameraOff = true
      // After a failed restart, the others would see a frozen picture.
      // LiveKit also forgets which camera was chosen.
      const deviceId = { exact: track.getSettings().deviceId! }
      void localTrack.mute().then(() => localTrack.setDeviceId(deviceId))
    } else if (!localTrack?.sender && !localTrack?.attachedElements.length) {
      // LiveKit does not release a camera it opened for this effect.
      track.stop()
    } else {
      isCameraOff = false
    }
    await effect.destroy().catch(() => {})
    // LiveKit may try a new camera again: its own error tells how that ended.
    if (isCameraOff !== undefined)
      effectEvents.dispatchEvent(
        new CustomEvent('failure', { detail: { isCameraOff } })
      )
    throw new BackgroundEffectError('Background effect failed', { cause })
  }
}
