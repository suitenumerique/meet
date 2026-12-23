import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProcessorConfig } from '.'

const reportError = vi.fn()
const renderFrame = vi.fn()
const updateMask = vi.fn()
const isContextLost = vi.fn()
const wrapperInit = vi.fn()
const wrapperDestroy = vi.fn()
const segmentForVideo = vi.fn()

vi.mock('@/features/analytics/telemetry', () => ({
  reportError: (...args: unknown[]) => reportError(...args),
}))

vi.mock('@/features/files/utils/resolveMediaUrl', () => ({
  resolveMediaUrlOrFallback: async (url: string) => url,
}))

vi.mock('.', () => ({
  ProcessorType: { BLUR: 'blur', VIRTUAL: 'virtual' },
  MEDIAPIPE_PATH_WASM: '/wasm',
  SELFIE_SEGMENTER_MODEL_PATH: '/model.tflite',
}))

vi.mock('@livekit/track-processors', () => ({
  BackgroundProcessor: () => ({
    init: (opts: unknown) => wrapperInit(opts),
    restart: (opts: unknown) => wrapperInit(opts),
    destroy: () => wrapperDestroy(),
    switchTo: vi.fn(),
    transformer: {
      gl: { updateMask, renderFrame },
      inputVideo: { width: 16, height: 16 },
      canvas: { getContext: () => ({ isContextLost }) },
      isFirstFrame: true,
      async transform(
        frame: { result?: { categoryMask?: object }; output?: VideoFrame },
        controller: TransformStreamDefaultController<VideoFrame>
      ) {
        if (!frame.output) return
        if (this.isFirstFrame) controller.enqueue(frame.output)
        // The SDK can still draw and enqueue the canvas if an upload fails.
        if (frame.result?.categoryMask) {
          try {
            this.gl.updateMask(frame.result.categoryMask)
          } catch {
            // Continue to draw with the previous mask.
          }
        }
        try {
          this.gl.renderFrame(frame)
        } catch {
          // The SDK still enqueues a canvas after a failed draw.
        }
        controller.enqueue(frame.output)
      },
      imageSegmenter: { segmentForVideo },
    },
    processedTrack: 'library output',
  }),
}))

const load = async () => ({
  check: await import('./segmentationCheck'),
  effect: await import('./UnifiedBackgroundTrackProcessor'),
})

beforeEach(() => {
  vi.resetModules()
  reportError.mockReset()
  wrapperInit.mockReset()
  wrapperInit.mockResolvedValue(undefined)
  wrapperDestroy.mockReset()
  wrapperDestroy.mockResolvedValue(undefined)
  segmentForVideo.mockReset()
  segmentForVideo.mockImplementation((_frame, _ts, callback) =>
    callback({ categoryMask: {}, close: vi.fn() })
  )
  vi.stubGlobal(
    'ImageData',
    class {
      constructor(
        public width: number,
        public height: number
      ) {}
    }
  )
})

describe('UnifiedBackgroundTrackProcessor.init', () => {
  const blur = { type: 'blur', blurRadius: 10 } as ProcessorConfig
  const setup = async () => {
    const { check, effect } = await load()
    const processor = new effect.UnifiedBackgroundTrackProcessor(blur)
    const stop = vi.fn()
    const mute = vi.fn(async () => {})
    const localTrack = {
      attachedElements: [] as unknown[],
      sender: undefined as unknown,
      getProcessor: vi.fn(),
      mute,
    }
    const opts = { kind: 'video', track: { stop }, localTrack } as never
    return { check, processor, opts, localTrack, stop, mute }
  }

  const failSegmenting = () =>
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })

  it('skips the raw first frame at startup and on restart', async () => {
    const { processor, opts } = await setup()
    await processor.init(opts)
    const { transformer } = processor.processor
    const enqueue = vi.fn()
    const frame = {
      codedWidth: 16,
      codedHeight: 16,
      displayWidth: 16,
      displayHeight: 16,
      result: { categoryMask: {} },
      output: { close: vi.fn() },
    }
    const send = () =>
      transformer.transform(frame as never, { enqueue } as never)
    await send()
    expect(frame.output.close).not.toHaveBeenCalled()
    expect(enqueue).toHaveBeenCalledOnce()
    transformer.isFirstFrame = true
    wrapperInit.mockImplementationOnce(async () => {
      Object.assign(transformer, {
        gl: { updateMask: vi.fn(), renderFrame: vi.fn() },
      })
    })
    await processor.restart(opts)
    await send()
    expect(frame.output.close).not.toHaveBeenCalled()
    expect(enqueue).toHaveBeenCalledTimes(2)
    expect(segmentForVideo).toHaveBeenCalledTimes(2)
    expect(processor.processedTrack).toBe('library output')
  })

  it('rejects and releases a new capture when the first frame fails', async () => {
    const { processor, opts, check, stop } = await setup()
    const warn = vi.fn()
    check.onSegmentationUnavailable(warn)
    failSegmenting()
    await expect(processor.init(opts)).rejects.toThrow(
      check.BackgroundEffectError
    )
    check.markSegmentationUnavailable()
    expect(warn).toHaveBeenCalledOnce()
    expect(stop).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(wrapperDestroy).toHaveBeenCalledOnce()
    expect(reportError).toHaveBeenCalledOnce()
  })

  it.each(['preview', 'live'])(
    'leaves an existing %s camera running',
    async (kind) => {
      const { processor, opts, check, localTrack, stop, mute } = await setup()
      if (kind === 'live') localTrack.sender = {}
      else localTrack.attachedElements.push({})
      localTrack.getProcessor.mockReturnValue({ name: 'previous' })
      failSegmenting()
      await expect(processor.init(opts)).rejects.toThrow(
        check.BackgroundEffectError
      )
      expect(stop).not.toHaveBeenCalled()
      expect(mute).not.toHaveBeenCalled()
    }
  )

  it.each(['new', 'live'])(
    'reports new capture failures and delegates live errors to the picker (%s)',
    async (kind) => {
      const { processor, opts, check, localTrack, stop } = await setup()
      if (kind === 'live') localTrack.sender = {}
      const warn = vi.fn()
      check.onEffectFailure(warn)
      wrapperInit.mockRejectedValue(new Error('Failed to fetch'))
      const failed = processor.init(opts)
      await expect(failed).rejects.toThrow(check.BackgroundEffectError)
      // On a live camera the picker owns the warning.
      await expect(failed).rejects.toMatchObject({ notified: kind === 'new' })
      expect(warn).toHaveBeenCalledTimes(kind === 'new' ? 1 : 0)
      expect(check.isSegmentationUnavailable()).toBe(false)
      expect(stop).toHaveBeenCalledTimes(kind === 'new' ? 1 : 0)
      expect(wrapperDestroy).toHaveBeenCalledOnce()
    }
  )

  it('still rejects if teardown fails', async () => {
    const { processor, opts, check } = await setup()
    failSegmenting()
    wrapperDestroy.mockRejectedValue(new Error('already torn down'))
    await expect(processor.init(opts)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(reportError).toHaveBeenCalledTimes(2)
  })

  it('rejects startup if a live frame fails before the local check finishes', async () => {
    const { processor, opts, check, stop } = await setup()
    wrapperInit.mockImplementationOnce(async () => {
      await processor.processor.transformer.transform(
        { codedWidth: 16, codedHeight: 16 } as never,
        {} as never
      )
    })
    await expect(processor.init(opts)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(stop).toHaveBeenCalledOnce()
  })

  it('mutes on a failed restart instead of returning the raw track', async () => {
    const { processor, opts, check, localTrack, stop, mute } = await setup()
    await processor.init(opts)
    localTrack.getProcessor.mockReturnValue(processor)
    failSegmenting()
    await expect(processor.restart(opts)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(stop).toHaveBeenCalledOnce()
    expect(mute).toHaveBeenCalledOnce()
  })

  it.each(['mask upload', 'draw', 'size mismatch', 'context loss'])(
    'drops unsafe output on %s',
    async (failure) => {
      const { processor, opts, check, localTrack, mute } = await setup()
      await processor.init(opts)
      localTrack.getProcessor.mockReturnValue(processor)
      const { transformer } = processor.processor
      const controller = { enqueue: vi.fn() }
      const frame = {
        codedWidth: 16,
        codedHeight: 16,
        displayWidth: 16,
        displayHeight: 16,
        result: { categoryMask: {} },
        output: { close: vi.fn() },
      }
      await transformer.transform(frame as never, controller as never)
      expect(controller.enqueue).toHaveBeenCalledOnce()
      expect(mute).not.toHaveBeenCalled()
      if (failure === 'size mismatch') frame.displayHeight = 12
      else if (failure === 'context loss')
        isContextLost.mockReturnValueOnce(true)
      else {
        const fail = failure === 'draw' ? renderFrame : updateMask
        fail.mockImplementationOnce(() => {
          throw new Error(failure)
        })
      }
      await transformer.transform(frame as never, controller as never)
      expect(controller.enqueue).toHaveBeenCalledOnce()
      expect(frame.output.close).toHaveBeenCalledOnce()
      expect(check.isSegmentationUnavailable()).toBe(true)
      expect(mute).toHaveBeenCalledOnce()
    }
  )

  it('mutes if the transformer drops a nonempty frame', async () => {
    const { processor, opts, localTrack, mute } = await setup()
    await processor.init(opts)
    localTrack.getProcessor.mockReturnValue(processor)
    const { transformer } = processor.processor
    await transformer.transform(
      { codedWidth: 0, codedHeight: 0 } as never,
      {} as never
    )
    expect(mute).not.toHaveBeenCalled()
    await transformer.transform(
      { codedWidth: 16, codedHeight: 16 } as never,
      {} as never
    )
    expect(mute).toHaveBeenCalledOnce()
  })

  it('keeps the current blur if the replacement image fails', async () => {
    const { processor, opts } = await setup()
    await processor.init(opts)
    vi.stubGlobal(
      'Image',
      class {
        decode = vi.fn().mockRejectedValue(new Error('image failed'))
      }
    )
    await expect(
      processor.update({
        type: 'virtual',
        imagePath: '/missing',
      } as ProcessorConfig)
    ).rejects.toThrow('image failed')
    vi.unstubAllGlobals()
    expect(processor.processor.switchTo).not.toHaveBeenCalled()
    expect(processor.options).toEqual(blur)
  })
})
