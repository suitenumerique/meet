import type { ProcessorOptions, Track } from 'livekit-client'
import { resolveMediaUrlOrFallback } from '@/features/files/utils/resolveMediaUrl'
import {
  BackgroundProcessor,
  type BackgroundProcessorWrapper,
} from '@livekit/track-processors'
import {
  type ProcessorConfig,
  BackgroundProcessorInterface,
  ProcessorType,
  MEDIAPIPE_PATH_WASM,
  SELFIE_SEGMENTER_MODEL_PATH,
} from '.'
import { dropReason, startAndSegmentOneFrame } from './segmentationCheck'

export class UnifiedBackgroundTrackProcessor implements BackgroundProcessorInterface {
  processor: BackgroundProcessorWrapper
  opts: ProcessorConfig
  processorType: ProcessorType

  constructor(opts: ProcessorConfig) {
    this.opts = opts

    if (opts.type === 'virtual') {
      this.processorType = ProcessorType.VIRTUAL
      this.processor = BackgroundProcessor({
        mode: 'virtual-background',
        imagePath: opts.imagePath,
        assetPaths: {
          tasksVisionFileSet: MEDIAPIPE_PATH_WASM,
          modelAssetPath: SELFIE_SEGMENTER_MODEL_PATH,
        },
      })
    } else if (opts.type === 'blur') {
      this.processorType = ProcessorType.BLUR
      this.processor = BackgroundProcessor({
        mode: 'background-blur',
        blurRadius: opts.blurRadius,
        assetPaths: {
          tasksVisionFileSet: MEDIAPIPE_PATH_WASM,
          modelAssetPath: SELFIE_SEGMENTER_MODEL_PATH,
        },
      })
    } else {
      throw new Error(
        'Must provide either imagePath for virtual background or blurRadius for blur'
      )
    }
  }

  async init(opts: ProcessorOptions<Track.Kind>) {
    if (
      !(await startAndSegmentOneFrame(
        this,
        () => this.processor.init(opts),
        () => this.segmentOneFrame()
      ))
    )
      return
    // Embedded (token) mode: the constructor passed the raw imagePath,
    // whose native load cannot carry the Authorization header. Swap it
    // for a resolved blob object URL. No-op in regular mode.
    if (this.opts.type === 'virtual') {
      const imagePath = await resolveMediaUrlOrFallback(this.opts.imagePath)
      if (imagePath !== this.opts.imagePath) {
        await this.processor.updateTransformerOptions({ imagePath })
      }
    }
  }

  // A camera unmuted or switched restarts the effect, which builds a new
  // segmenter, so it is checked again. A dropped effect stays dropped.
  async restart(opts: ProcessorOptions<Track.Kind>) {
    if (dropReason(this)) return
    await startAndSegmentOneFrame(
      this,
      () => this.processor.restart(opts),
      () => this.segmentOneFrame()
    )
  }

  // MediaPipe sets up its GPU steps on the first frame, and a driver that
  // rejects them makes this call throw.
  private segmentOneFrame() {
    this.processor.transformer.imageSegmenter?.segmentForVideo(
      new ImageData(16, 16),
      performance.now(),
      (result) => result.close()
    )
  }

  async destroy() {
    return this.processor.destroy()
  }

  async update(opts: ProcessorConfig): Promise<void> {
    if (opts.type === 'virtual') {
      opts = {
        ...opts,
        imagePath: await resolveMediaUrlOrFallback(opts.imagePath),
      }
    }
    this.opts = opts

    const newProcessorType =
      opts.type === 'virtual' ? ProcessorType.VIRTUAL : ProcessorType.BLUR

    if (newProcessorType !== this.processorType) {
      this.processorType = newProcessorType
      if (newProcessorType === ProcessorType.VIRTUAL) {
        this.processor.name = 'virtual-background'
      } else {
        this.processor.name = 'background-blur'
      }
    }
    await this.processor.updateTransformerOptions(
      opts as { imagePath?: string; blurRadius?: number }
    )
  }

  get name() {
    return this.processor.name
  }

  // A dropped effect has no output, so livekit keeps the camera itself on
  // every sender, whether it assigns the effect or restarts it.
  get processedTrack(): MediaStreamTrack | undefined {
    return dropReason(this) ? undefined : this.processor.processedTrack
  }

  get options() {
    return this.opts
  }
}
