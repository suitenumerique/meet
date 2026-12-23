import { supportsBackgroundProcessors } from '@livekit/track-processors'
import { Track, VideoPresets } from 'livekit-client'
import type { VideoResolution } from '@/stores/userChoices'
import { proxy } from 'valtio'
import type {
  LocalParticipant,
  LocalVideoTrack,
  TrackProcessor,
} from 'livekit-client'
import { BackgroundCustomProcessor } from './BackgroundCustomProcessor'
import { UnifiedBackgroundTrackProcessor } from './UnifiedBackgroundTrackProcessor'
import { isSegmentationUnavailable } from './segmentationCheck'
import { FaceLandmarksOptions } from './FaceLandmarksProcessor'
import selfieSegmenterModelUrl from '@/assets/mediapipe/selfie_segmenter_landscape.tflite?url'
import faceLandmarkerModelUrl from '@/assets/mediapipe/face_landmarker.task?url'

// Imported with ?url so Vite emits each model under /assets with a content
// hash in its file name: nginx caches them for 30 days, and a new model gets
// a new URL instead of a stale cache entry.
export const SELFIE_SEGMENTER_MODEL_PATH = selfieSegmenterModelUrl

export const FACE_LANDMARKS_MODEL_PATH = faceLandmarkerModelUrl

export const MEDIAPIPE_PATH_WASM = `/assets/mediapipe/wasm/${__MEDIAPIPE_VERSION__}`

export enum ProcessorType {
  BLUR = 'blur',
  VIRTUAL = 'virtual',
  FACE_LANDMARKS = 'faceLandmarks',
}

export type ProcessorConfig =
  | { type: ProcessorType.BLUR; blurRadius: number }
  | { type: ProcessorType.VIRTUAL; imagePath: string; fileId?: string }
  | ({ type: ProcessorType.FACE_LANDMARKS } & FaceLandmarksOptions)

export interface BackgroundProcessorInterface extends TrackProcessor<Track.Kind> {
  update(opts: ProcessorConfig): Promise<void>
  options: ProcessorConfig
}

// LiveKit ignores new capture options while a camera start is pending.
export const cameraState = proxy({
  starting: false,
  // null means the current effect is being cleared.
  pending: undefined as ProcessorConfig | null | undefined,
  get busy(): boolean {
    return this.starting || this.pending !== undefined
  },
})

export class BackgroundProcessorFactory {
  private static get implementation() {
    if (supportsBackgroundProcessors()) return UnifiedBackgroundTrackProcessor
    if (BackgroundCustomProcessor.isSupported) return BackgroundCustomProcessor
    return undefined
  }

  static isSupported() {
    return !!this.implementation
  }

  static active(track?: LocalVideoTrack) {
    const processor = track?.getProcessor()
    const Processor = this.implementation
    return Processor && processor instanceof Processor ? processor : undefined
  }

  // An unavailable saved effect must never become a plain camera request.
  static cameraOptions(config?: ProcessorConfig, size?: VideoResolution) {
    const capture = size ? { resolution: VideoPresets[size].resolution } : {}
    if (!config) return { ...capture, processor: undefined }
    const Processor = this.implementation
    // A stored radius of zero would draw the original video on Firefox.
    if (
      !Processor ||
      isSegmentationUnavailable() ||
      (config.type === ProcessorType.BLUR &&
        (!Number.isFinite(config.blurRadius) || config.blurRadius < 1)) ||
      (config.type !== ProcessorType.BLUR &&
        config.type !== ProcessorType.VIRTUAL)
    )
      return false
    return { ...capture, processor: new Processor(config) }
  }

  static async applyEffect(
    track: LocalVideoTrack | undefined,
    participant: LocalParticipant | undefined,
    config?: ProcessorConfig,
    size?: VideoResolution
  ) {
    if (config && isSegmentationUnavailable()) return false
    // LiveKit would ignore our options and reuse the pending plain capture.
    if (participant?.pendingPublishing.has(Track.Source.Camera))
      throw new Error('Camera is still starting')

    // LiveKit ignores new capture options on unmute. Drop the ended
    // source before changing the effect, even when clearing it.
    if (track?.isMuted) {
      await participant?.unpublishTrack(track)
      track = undefined
    }
    if (!config) {
      await track?.stopProcessor()
      return true
    }
    const current = this.active(track)
    if (current) {
      await current.update(config)
      // An image may finish loading after a newer choice or a clear.
      return (
        !isSegmentationUnavailable() &&
        track?.getProcessor() === current &&
        current.options === config
      )
    }

    const options = this.cameraOptions(config, size)
    if (!options || !options.processor) return false
    if (track) await track.setProcessor(options.processor)
    else {
      const publication = await participant?.setCameraEnabled(true, options)
      // A concurrent camera start can win and ignore these capture options.
      if (publication?.track?.getProcessor() !== options.processor)
        throw new Error('Background effect was not applied')
    }
    return true
  }
}
