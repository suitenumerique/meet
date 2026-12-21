import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProcessorConfig } from '.'

const reportError = vi.fn()
const wrapperInit = vi.fn()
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
    transformer: { imageSegmenter: { segmentForVideo } },
  }),
}))

// Let the timer the effect schedules after a failed init run.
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
  segmentForVideo.mockReset()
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
    check.markSegmentationUnavailable(true)
    check.markSegmentationUnavailable(true)
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(listener).toHaveBeenCalledOnce()
  })
})

describe('UnifiedBackgroundTrackProcessor.init', () => {
  const blur = { type: 'blur', blurRadius: 10 } as ProcessorConfig
  // The track holds the effect under test unless the test swaps it.
  const options = () => {
    const stopProcessor = vi.fn(async () => {})
    const track = { current: undefined as unknown }
    return {
      stopProcessor,
      track,
      opts: {
        kind: 'video',
        track: {},
        localTrack: { stopProcessor, getProcessor: () => track.current },
      },
    }
  }

  // Switching effects, setProcessor stops the previous one before it assigns
  // the new one, so the track briefly holds no effect.
  it('removes itself once the track takes it after a swap', async () => {
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })
    const { effect } = await load()
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    await flush()
    expect(stopProcessor).not.toHaveBeenCalled()
    track.current = failing
    await new Promise((resolve) => setTimeout(resolve, 60))
    expect(stopProcessor).toHaveBeenCalledOnce()
  })

  it('leaves alone an effect chosen while the failing one started', async () => {
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })
    const { effect } = await load()
    const { opts, stopProcessor, track } = options()
    track.current = { name: 'another effect' }
    // @ts-expect-error the test passes only what init reads
    await new effect.UnifiedBackgroundTrackProcessor(blur).init(opts)
    await flush()
    expect(stopProcessor).not.toHaveBeenCalled()
  })

  it('keeps the effect where a frame segments', async () => {
    const { check, effect } = await load()
    const { opts, stopProcessor } = options()
    // @ts-expect-error the test passes only what init reads
    await new effect.UnifiedBackgroundTrackProcessor(blur).init(opts)
    await flush()
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(stopProcessor).not.toHaveBeenCalled()
  })

  it('resolves and removes itself where the first frame throws', async () => {
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })
    const { check, effect } = await load()
    const cannotSegment = vi.fn()
    check.onSegmentationUnavailable(cannotSegment)
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    track.current = failing
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(cannotSegment).toHaveBeenCalledExactlyOnceWith(true)
    await flush()
    expect(stopProcessor).toHaveBeenCalledOnce()
    expect(reportError).toHaveBeenCalledOnce()
  })

  it('resolves and removes itself where the library fails to start, keeping the saved effect', async () => {
    wrapperInit.mockRejectedValue(new Error('Failed to fetch'))
    const { check, effect } = await load()
    const cannotSegment = vi.fn()
    check.onSegmentationUnavailable(cannotSegment)
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    track.current = failing
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    await flush()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(cannotSegment).toHaveBeenCalledExactlyOnceWith(false)
    expect(stopProcessor).toHaveBeenCalledOnce()
  })

  it('removes itself where a restart cannot segment', async () => {
    const { check, effect } = await load()
    const { opts, stopProcessor, track } = options()
    const restarted = new effect.UnifiedBackgroundTrackProcessor(blur)
    track.current = restarted
    // @ts-expect-error the test passes only what init reads
    await restarted.init(opts)
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })
    // @ts-expect-error the test passes only what restart reads
    await restarted.restart(opts)
    await flush()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(stopProcessor).toHaveBeenCalledOnce()
  })
})
