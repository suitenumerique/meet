import type { LocalTrack, ProcessorOptions, Track } from 'livekit-client'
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
  handleFrameFailure,
  loadBackgroundImage,
  startAndSegmentOneFrame,
} from './segmentationCheck'

export class UnifiedBackgroundTrackProcessor implements BackgroundProcessorInterface {
  processor: BackgroundProcessorWrapper
  options: ProcessorConfig
  private requested?: ProcessorConfig

  private localTrack?: LocalTrack

  constructor(opts: ProcessorConfig) {
    this.options = opts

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

    // LiveKit 0.7.2 can enqueue a frame even if uploading its mask failed.
    // Both GL calls must complete before forwarding this frame. Restart
    // replaces the GL context, so install the checks on each new context.
    const { transformer } = this.processor
    const transform = transformer.transform.bind(transformer)
    let context: typeof transformer.gl
    let masked = false
    let rendered = false
    transformer.transform = (frame, controller) => {
      const { gl } = transformer
      if (gl && gl !== context) {
        context = gl
        // The GL textures keep their initial dimensions. A resized frame
        // can draw the unblurred input even with a fresh mask.
        // LiveKit sets the element size with the textures. The probe
        // resizes the canvas, so its dimensions are no longer reliable.
        const { width, height } = transformer.inputVideo!
        const webgl = transformer.canvas!.getContext(
          'webgl2'
        ) as WebGL2RenderingContext
        const updateMask = gl.updateMask.bind(gl)
        gl.updateMask = (mask) => {
          updateMask(mask)
          masked = true
        }
        const renderFrame = gl.renderFrame.bind(gl)
        gl.renderFrame = (input) => {
          if (
            !masked ||
            webgl.isContextLost() ||
            input.displayWidth !== width ||
            input.displayHeight !== height
          )
            return
          renderFrame(input)
          rendered = true
        }
      }
      masked = rendered = false
      const valid = frame.codedWidth > 0 && frame.codedHeight > 0
      let sent = false
      const done = transform(frame, {
        enqueue: (output: VideoFrame) => {
          if (output === frame || !rendered) {
            output.close()
            return
          }
          controller.enqueue(output)
          sent = true
        },
      } as TransformStreamDefaultController<VideoFrame>)
      // A missing callback leaves the library promise pending.
      if (valid && !sent && this.localTrack && !this.localTrack.isMuted) {
        handleFrameFailure(this, this.localTrack)
      }
      return done
    }
  }

  async init(opts: ProcessorOptions<Track.Kind>) {
    return this.start(opts, 'init')
  }

  async restart(opts: ProcessorOptions<Track.Kind>) {
    return this.start(opts, 'restart')
  }

  private async start(
    opts: ProcessorOptions<Track.Kind>,
    method: 'init' | 'restart'
  ) {
    this.localTrack = opts.localTrack
    const { transformer } = this.processor
    // The library normally sends a copy of the first frame before blurring.
    transformer.isFirstFrame = false
    await startAndSegmentOneFrame(
      this,
      opts,
      async () => {
        await this.processor[method](opts)
        if (this.options.type === 'virtual') await this.update(this.options)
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
    this.requested = opts
    if (opts.type === 'virtual') {
      // LiveKit's loader changes the live texture as soon as decoding ends.
      // Only give it the bitmap if this is still the requested background.
      const image = await loadBackgroundImage(opts.imagePath)
      const imageData = await createImageBitmap(image)
      if (this.requested !== opts) return imageData.close()
      const imagePath = image.src
      const { transformer } = this.processor
      const previous = transformer.backgroundImageAndPath
      transformer.backgroundImageAndPath = { imageData, path: imagePath }
      try {
        await this.processor.switchTo({ mode: 'virtual-background', imagePath })
      } catch (error) {
        transformer.backgroundImageAndPath = previous
        imageData.close()
        throw error
      }
    } else if (opts.type === 'blur') {
      await this.processor.switchTo({
        mode: 'background-blur',
        blurRadius: opts.blurRadius,
      })
    }
    this.options = opts
  }

  get name() {
    return this.processor.name
  }

  get processedTrack() {
    return this.processor.processedTrack
  }
}
