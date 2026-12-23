import type { LocalTrack, ProcessorOptions, Track } from 'livekit-client'
import { resolveMediaUrlOrFallback } from '@/features/files/utils/resolveMediaUrl'
import {
  BackgroundProcessor,
  type BackgroundProcessorWrapper,
} from '@livekit/track-processors'
import {
  type ProcessorConfig,
  BackgroundProcessorInterface,
  MEDIAPIPE_PATH_WASM,
  SELFIE_SEGMENTER_MODEL_PATH,
} from '.'
import {
  markSegmentationUnavailable,
  muteIfAttached,
  startAndSegmentOneFrame,
} from './segmentationCheck'

export class UnifiedBackgroundTrackProcessor implements BackgroundProcessorInterface {
  processor: BackgroundProcessorWrapper
  opts: ProcessorConfig

  private localTrack?: LocalTrack

  constructor(opts: ProcessorConfig) {
    this.opts = opts

    if (opts.type !== 'virtual' && opts.type !== 'blur') {
      throw new Error('Expected a virtual background or blur')
    }
    this.processor = BackgroundProcessor({
      // The library constructor starts an unawaited image load. Start with
      // blur and await the chosen image in init, before publishing.
      mode: 'background-blur',
      blurRadius: opts.type === 'blur' ? opts.blurRadius : undefined,
      assetPaths: {
        tasksVisionFileSet: MEDIAPIPE_PATH_WASM,
        modelAssetPath: SELFIE_SEGMENTER_MODEL_PATH,
      },
    })

    // LiveKit 0.7.2 catches segmentation errors and still enqueues a frame
    // using the previous mask. Only forward output with a fresh result.
    const { transformer } = this.processor
    const transform = transformer.transform.bind(transformer)
    transformer.transform = async (frame, controller) => {
      const previous = transformer.segmentationResults
      const valid = frame.codedWidth > 0 && frame.codedHeight > 0
      let sent = false
      await transform(frame, {
        enqueue: (output: VideoFrame) => {
          const result = transformer.segmentationResults
          if (
            output === frame ||
            !result?.categoryMask ||
            result === previous
          ) {
            output.close()
            return
          }
          controller.enqueue(output)
          sent = true
        },
      } as TransformStreamDefaultController<VideoFrame>)
      // A render failure can also return without enqueueing anything.
      if (valid && !sent && this.localTrack && !this.localTrack.isMuted) {
        muteIfAttached(this, this.localTrack)
        markSegmentationUnavailable()
      }
    }
  }

  async init(opts: ProcessorOptions<Track.Kind>) {
    return this.start(opts, false)
  }

  async restart(opts: ProcessorOptions<Track.Kind>) {
    return this.start(opts, true)
  }

  private async start(opts: ProcessorOptions<Track.Kind>, restart: boolean) {
    this.localTrack = opts.localTrack
    const { transformer } = this.processor
    // The library normally sends a copy of the first frame before blurring.
    transformer.isFirstFrame = false
    await startAndSegmentOneFrame(
      this,
      opts,
      async () => {
        if (restart) await this.processor.restart(opts)
        else await this.processor.init(opts)
        if (!this.processor.processedTrack)
          throw new Error('Missing effect output')
        if (this.opts.type === 'virtual') await this.update(this.opts)
      },
      (check) => {
        if (!transformer.imageSegmenter) throw new Error('Missing segmenter')
        transformer.imageSegmenter.segmentForVideo(
          new ImageData(16, 16),
          performance.now(),
          check
        )
      }
    )
  }

  async destroy() {
    this.localTrack = undefined
    return this.processor.destroy()
  }

  async update(opts: ProcessorConfig): Promise<void> {
    if (opts.type === 'virtual') {
      const imagePath = await resolveMediaUrlOrFallback(opts.imagePath)
      // switchTo clears the old blur before loading the new image. Load
      // it first so a failed download leaves the old effect running.
      await this.processor.transformer.loadAndSetBackground(imagePath)
      await this.processor.switchTo({ mode: 'virtual-background', imagePath })
    } else if (opts.type === 'blur') {
      await this.processor.switchTo({
        mode: 'background-blur',
        blurRadius: opts.blurRadius,
      })
    }
    this.opts = opts
  }

  get name() {
    return this.processor.name
  }

  get processedTrack() {
    return this.processor.processedTrack
  }

  get options() {
    return this.opts
  }
}
