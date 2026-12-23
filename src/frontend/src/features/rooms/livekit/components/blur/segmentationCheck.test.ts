import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProcessorConfig } from '.'

const reportError = vi.fn()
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
      isFirstFrame: true,
      async transform(
        frame: { result?: object; output?: VideoFrame },
        controller: TransformStreamDefaultController<VideoFrame>
      ) {
        if (!frame.output) return
        if (this.isFirstFrame) controller.enqueue(frame.output)
        Object.assign(this, { segmentationResults: frame.result })
        controller.enqueue(frame.output)
      },
      loadAndSetBackground: vi.fn(),
      imageSegmenter: { segmentForVideo },
    },
    processedTrack: 'library output',
  }),
}))

// Let the timers and promise callbacks already queued run.
const flush = () => new Promise((resolve) => setTimeout(resolve))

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

describe('markSegmentationUnavailable', () => {
  it('tells each listener once', async () => {
    const { check } = await load()
    const listener = vi.fn()
    check.onSegmentationUnavailable(listener)
    check.markSegmentationUnavailable()
    check.markSegmentationUnavailable()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(listener).toHaveBeenCalledOnce()
  })
})

describe('muteIfAttached', () => {
  const effect = { name: 'failed effect' }
  // Calls muteIfAttached for a camera track holding `current`, and
  // returns that track's mute.
  const muteOn = async (current: unknown, mute = vi.fn(async () => {})) => {
    const { check } = await load()
    // @ts-expect-error the test passes only what the helper reads
    check.muteIfAttached(effect, {
      mute,
      getProcessor: () => current,
    })
    return mute
  }

  it('mutes the track holding the effect', async () => {
    expect(await muteOn(effect)).toHaveBeenCalledOnce()
  })

  it('leaves alone an effect the track holds instead', async () => {
    expect(await muteOn({ name: 'another effect' })).not.toHaveBeenCalled()
  })

  it('reports a mute that fails', async () => {
    await muteOn(
      effect,
      vi.fn(async () => {
        throw new Error('track ended')
      })
    )
    // Lets the rejected mute's catch run.
    await flush()
    expect(reportError).toHaveBeenCalledOnce()
  })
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
      result: { categoryMask: {} },
      output: { close: vi.fn() },
    }
    const send = () =>
      transformer.transform(frame as never, { enqueue } as never)
    await send()
    expect(frame.output.close).not.toHaveBeenCalled()
    expect(enqueue).toHaveBeenCalledOnce()
    processor.processor.transformer.isFirstFrame = true
    await processor.restart(opts)
    frame.result = { categoryMask: {} }
    await send()
    expect(frame.output.close).not.toHaveBeenCalled()
    expect(enqueue).toHaveBeenCalledTimes(2)
    expect(segmentForVideo).toHaveBeenCalledTimes(2)
    expect(processor.processedTrack).toBe('library output')
  })

  it('rejects and releases a new capture when the first frame fails', async () => {
    const { processor, opts, check, stop } = await setup()
    failSegmenting()
    await expect(processor.init(opts)).rejects.toThrow(
      check.BackgroundEffectError
    )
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
      failSegmenting()
      await expect(processor.init(opts)).rejects.toThrow(
        check.BackgroundEffectError
      )
      expect(stop).not.toHaveBeenCalled()
      expect(mute).not.toHaveBeenCalled()
    }
  )

  it('rejects a failed download without disabling retries', async () => {
    const { processor, opts, check, stop } = await setup()
    wrapperInit.mockRejectedValue(new Error('Failed to fetch'))
    await expect(processor.init(opts)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(stop).toHaveBeenCalledOnce()
    expect(wrapperDestroy).toHaveBeenCalledOnce()
  })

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

  it('mutes if a frame has no fresh segmentation result', async () => {
    const { processor, opts, check, localTrack, mute } = await setup()
    await processor.init(opts)
    localTrack.getProcessor.mockReturnValue(processor)
    const { transformer } = processor.processor
    const controller = { enqueue: vi.fn() }
    const frame = {
      codedWidth: 16,
      codedHeight: 16,
      result: { categoryMask: {} },
      output: { close: vi.fn() },
    }
    await transformer.transform(frame as never, controller as never)
    expect(controller.enqueue).toHaveBeenCalledOnce()
    expect(mute).not.toHaveBeenCalled()
    await transformer.transform(frame as never, controller as never)
    expect(controller.enqueue).toHaveBeenCalledOnce()
    expect(frame.output.close).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(mute).toHaveBeenCalledOnce()
  })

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
    vi.mocked(
      processor.processor.transformer.loadAndSetBackground
    ).mockRejectedValue(new Error('image failed'))
    await expect(
      processor.update({
        type: 'virtual',
        imagePath: '/missing',
      } as ProcessorConfig)
    ).rejects.toThrow('image failed')
    expect(processor.processor.switchTo).not.toHaveBeenCalled()
    expect(processor.options).toEqual(blur)
    const output = { close: vi.fn() }
    const enqueue = vi.fn()
    await processor.processor.transformer.transform(
      { result: { categoryMask: {} }, output } as never,
      { enqueue } as never
    )
    expect(enqueue).toHaveBeenCalledWith(output)
  })
})
