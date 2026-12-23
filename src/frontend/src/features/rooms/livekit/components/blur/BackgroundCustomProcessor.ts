import type { LocalTrack, ProcessorOptions, Track } from 'livekit-client'
import { FilesetResolver, ImageSegmenter } from '@mediapipe/tasks-vision'
import {
  CLEAR_TIMEOUT,
  SET_TIMEOUT,
  TIMEOUT_TICK,
  timerWorkerScript,
} from './TimerWorker'
import {
  BackgroundProcessorInterface,
  SELFIE_SEGMENTER_MODEL_PATH,
  type ProcessorConfig,
  MEDIAPIPE_PATH_WASM,
} from '.'
import { captureEvent, reportError } from '@/features/analytics/telemetry.ts'
import {
  handleFrameFailure,
  loadBackgroundImage,
  startAndSegmentOneFrame,
} from './segmentationCheck'

const PROCESSING_WIDTH = 256
const PROCESSING_HEIGHT = 144

const SEGMENTATION_MASK_CANVAS_ID = 'background-blur-local-segmentation'
const BLUR_CANVAS_ID = 'background-blur-local'

const DEFAULT_BLUR = '10'

/**
 * This implementation of video blurring is made to be run on CPU for browser that are
 * not compatible with track-processor-js.
 *
 * It also make possible to run blurring on browser that does not implement MediaStreamTrackGenerator and
 * MediaStreamTrackProcessor.
 */
export class BackgroundCustomProcessor implements BackgroundProcessorInterface {
  options: ProcessorConfig
  private requested?: ProcessorConfig
  name: string
  processedTrack?: MediaStreamTrack

  sourceSettings?: MediaTrackSettings
  localTrack?: LocalTrack
  videoElement?: HTMLVideoElement

  // Canvas containing the video processing result, of which we extract as stream.
  outputCanvas?: HTMLCanvasElement
  outputCanvasCtx?: CanvasRenderingContext2D

  imageSegmenter?: ImageSegmenter

  // Canvas used for resizing video source and projecting mask.
  segmentationMaskCanvas?: HTMLCanvasElement
  segmentationMaskCanvasCtx?: CanvasRenderingContext2D

  // Mask containing the inference result.
  segmentationMask?: ImageData

  timerWorker?: Worker

  virtualBackgroundImage?: HTMLImageElement

  constructor(opts: ProcessorConfig) {
    this.name = 'blur'
    this.options = opts
  }

  static get isSupported() {
    return navigator.userAgent.toLowerCase().includes('firefox')
  }

  async init(opts: ProcessorOptions<Track.Kind>, restart = false) {
    await startAndSegmentOneFrame(
      this,
      opts,
      async () => {
        if (restart) await this.destroy()
        if (!opts.element) throw new Error('Element is required for processing')
        this.sourceSettings = opts.track.getSettings()
        this.localTrack = opts.localTrack
        this.videoElement = opts.element as HTMLVideoElement
        this.segmentationMask = new ImageData(
          PROCESSING_WIDTH,
          PROCESSING_HEIGHT
        )
        await this.update(this.options)
        await this.initSegmenter()
      },
      (check) =>
        this.imageSegmenter!.segmentForVideo(
          this.segmentationMask!,
          performance.now(),
          check
        ),
      () => {
        this._createMainCanvas()
        this._createMaskCanvas()
        this.processedTrack =
          this.outputCanvas!.captureStream().getVideoTracks()[0]
        if (this.processedTrack) this._initWorker()
      }
    )

    captureEvent('firefox-blurring-init', {})
  }

  async update(opts: ProcessorConfig): Promise<void> {
    this.requested = opts
    if (opts.type === 'virtual') {
      const image = await loadBackgroundImage(opts.imagePath)
      if (this.requested !== opts) return
      this.virtualBackgroundImage = image
    }
    this.options = opts
  }

  _initWorker() {
    this.timerWorker = new Worker(timerWorkerScript, {
      name: 'Blurring',
    })
    this.timerWorker.onmessage = (data) => this.onTimerMessage(data)
    // On restart the current element may already have fired loadeddata.
    const video = this.videoElement!
    const start = () =>
      this.timerWorker?.postMessage({
        id: SET_TIMEOUT,
        timeMs: 1000 / 30,
      })
    if (video.readyState >= video.HAVE_CURRENT_DATA) start()
    else video.onloadeddata = start
  }

  onTimerMessage(response: { data: { id: number } }) {
    if (response.data.id !== TIMEOUT_TICK || !this.timerWorker) return
    try {
      this.process()
    } catch (error) {
      reportError('effects_processor_failure', error, {
        context: 'Background segmentation failed',
      })
      handleFrameFailure(this, this.localTrack)
    }
  }

  async initSegmenter() {
    const vision = await FilesetResolver.forVisionTasks(MEDIAPIPE_PATH_WASM)
    this.imageSegmenter = await ImageSegmenter.createFromOptions(vision, {
      baseOptions: {
        modelAssetPath: SELFIE_SEGMENTER_MODEL_PATH,
        delegate: 'CPU', // Use CPU for Firefox.
      },
      runningMode: 'VIDEO',
      outputCategoryMask: true,
      outputConfidenceMasks: false,
    })
  }

  private draw(mask: Uint8Array) {
    if (mask.length !== PROCESSING_WIDTH * PROCESSING_HEIGHT)
      throw new Error('Incomplete segmentation mask')
    const video = this.videoElement!
    const output = this.outputCanvasCtx!
    for (let i = 0; i < mask.length; ++i) {
      this.segmentationMask!.data[i * 4 + 3] = 255 - mask[i]
    }

    this.segmentationMaskCanvasCtx!.putImageData(this.segmentationMask!, 0, 0)

    output.globalCompositeOperation = 'copy'
    output.filter = 'blur(8px)'

    // Put opacity mask.
    output.drawImage(
      this.segmentationMaskCanvas!,
      0,
      0,
      video.videoWidth,
      video.videoHeight
    )

    // Draw clear body.
    output.globalCompositeOperation = 'source-in'
    output.filter = 'none'
    output.drawImage(video, 0, 0)

    output.globalCompositeOperation = 'destination-over'
    if (this.options.type === 'blur') {
      output.filter = `blur(${this.options.blurRadius ?? DEFAULT_BLUR}px)`
      output.drawImage(video, 0, 0)
      return
    }
    output.drawImage(
      this.virtualBackgroundImage!,
      0,
      0,
      this.outputCanvas!.width,
      this.outputCanvas!.height
    )
  }

  private process() {
    const source = this.segmentationMaskCanvasCtx!
    source.drawImage(
      this.videoElement!,
      0,
      0,
      PROCESSING_WIDTH,
      PROCESSING_HEIGHT
    )
    // MediaPipe owns the mask for the duration of the synchronous callback.
    let drawn = false
    this.imageSegmenter!.segmentForVideo(
      source.getImageData(0, 0, PROCESSING_WIDTH, PROCESSING_HEIGHT),
      performance.now(),
      (result) => {
        if (!result.categoryMask) return
        this.draw(result.categoryMask.getAsUint8Array())
        drawn = true
      }
    )
    if (!drawn) throw new Error('Missing segmentation mask')
    this.timerWorker!.postMessage({
      id: SET_TIMEOUT,
      timeMs: 1000 / 30,
    })
  }

  _createMainCanvas() {
    this.outputCanvas = document.querySelector(
      'canvas#background-blur-local'
    ) as HTMLCanvasElement
    if (!this.outputCanvas) {
      this.outputCanvas = this._createCanvas(
        BLUR_CANVAS_ID,
        this.sourceSettings!.width!,
        this.sourceSettings!.height!
      )
    }
    this.outputCanvasCtx = this.outputCanvas.getContext('2d')!
  }

  _createMaskCanvas() {
    this.segmentationMaskCanvas = document.querySelector(
      `#${SEGMENTATION_MASK_CANVAS_ID}`
    ) as HTMLCanvasElement
    if (!this.segmentationMaskCanvas) {
      this.segmentationMaskCanvas = this._createCanvas(
        SEGMENTATION_MASK_CANVAS_ID,
        PROCESSING_WIDTH,
        PROCESSING_HEIGHT
      )
    }
    this.segmentationMaskCanvasCtx =
      this.segmentationMaskCanvas.getContext('2d')!
  }

  _createCanvas(id: string, width: number, height: number) {
    const element = document.createElement('canvas')
    element.setAttribute('id', id)
    element.setAttribute('width', '' + width)
    element.setAttribute('height', '' + height)
    return element
  }

  async restart(opts: ProcessorOptions<Track.Kind>) {
    return this.init(opts, true)
  }

  async destroy() {
    this.timerWorker?.postMessage({
      id: CLEAR_TIMEOUT,
    })

    if (this.videoElement) this.videoElement.onloadeddata = null
    this.timerWorker?.terminate()
    this.timerWorker = undefined
    // A failed init destroys itself and livekit destroys again when it
    // replaces the effect: close each segmenter once.
    const segmenter = this.imageSegmenter
    this.imageSegmenter = undefined
    this.processedTrack?.stop()
    this.processedTrack = undefined
    this.outputCanvas = undefined
    this.outputCanvasCtx = undefined
    this.segmentationMaskCanvas = undefined
    this.segmentationMaskCanvasCtx = undefined
    this.segmentationMask = undefined
    this.virtualBackgroundImage = undefined
    segmenter?.close()
  }
}
