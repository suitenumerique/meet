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
    processedTrack: 'library output',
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
    check.markSegmentationUnavailable()
    check.markSegmentationUnavailable()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(listener).toHaveBeenCalledOnce()
  })

  // The join screen can turn effects off before the room's toast listens.
  it('tells a listener that asks to replay a latch that already fired', async () => {
    const { check } = await load()
    check.markSegmentationUnavailable()
    const replayed = vi.fn()
    const later = vi.fn()
    check.onSegmentationUnavailable(replayed, true)
    check.onSegmentationUnavailable(later)
    expect(replayed).toHaveBeenCalledOnce()
    expect(later).not.toHaveBeenCalled()
  })
})

describe('UnifiedBackgroundTrackProcessor.init', () => {
  const blur = { type: 'blur', blurRadius: 10 } as ProcessorConfig
  // A camera track as setProcessor drives it: it holds one effect and tells
  // its listeners each time that changes.
  const options = () => {
    const stopProcessor = vi.fn(async () => {})
    const handlers = new Map<string, Set<(arg?: unknown) => void>>()
    const track = {
      current: undefined as unknown,
      emit: (event: string, arg?: unknown) =>
        [...(handlers.get(event) ?? [])].forEach((handler) => handler(arg)),
      listening: () =>
        [...handlers.values()].reduce((sum, set) => sum + set.size, 0),
    }
    return {
      stopProcessor,
      track,
      opts: {
        kind: 'video',
        track: {},
        localTrack: {
          stopProcessor,
          getProcessor: () => track.current,
          on: (event: string, handler: (arg?: unknown) => void) => {
            handlers.set(event, (handlers.get(event) ?? new Set()).add(handler))
          },
          off: (event: string, handler: (arg?: unknown) => void) => {
            handlers.get(event)?.delete(handler)
          },
        },
      },
    }
  }
  const failSegmenting = () =>
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })

  // Switching effects, setProcessor stops the previous one, which announces
  // no processor, before it assigns and announces the new one.
  it('removes itself once the track takes it after a swap', async () => {
    failSegmenting()
    const { effect } = await load()
    const { opts, stopProcessor, track } = options()
    track.current = { name: 'previous effect' }
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(stopProcessor).not.toHaveBeenCalled()
    track.current = undefined
    track.emit('trackProcessorUpdate')
    expect(stopProcessor).not.toHaveBeenCalled()
    track.current = failing
    track.emit('trackProcessorUpdate', failing)
    expect(stopProcessor).toHaveBeenCalledOnce()
    expect(track.listening()).toBe(0)
  })

  it('leaves alone an effect the track takes instead', async () => {
    failSegmenting()
    const { effect } = await load()
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    track.emit('trackProcessorUpdate', { name: 'another effect' })
    track.emit('trackProcessorUpdate', failing)
    expect(stopProcessor).not.toHaveBeenCalled()
    expect(track.listening()).toBe(0)
  })

  it('stops listening when the track ends before taking it', async () => {
    failSegmenting()
    const { effect } = await load()
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    track.emit('ended')
    expect(track.listening()).toBe(0)
    track.emit('trackProcessorUpdate', failing)
    expect(stopProcessor).not.toHaveBeenCalled()
  })

  // A camera turned off while the effect starts emits neither event.
  it('gives up and reports when the track never takes it', async () => {
    vi.useFakeTimers()
    try {
      failSegmenting()
      const { effect } = await load()
      const { opts, stopProcessor, track } = options()
      // @ts-expect-error the test passes only what init reads
      await new effect.UnifiedBackgroundTrackProcessor(blur).init(opts)
      expect(track.listening()).toBe(2)
      vi.advanceTimersByTime(2000)
      expect(track.listening()).toBe(0)
      expect(stopProcessor).not.toHaveBeenCalled()
      expect(reportError).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })

  // livekit hands the sender the processed track whenever it has one, in
  // setProcessor, after a restart and in its backup-codec loop.
  it('reports no output once dropped, so the camera itself stays on the senders', async () => {
    failSegmenting()
    const { effect } = await load()
    const { opts } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    expect(failing.processedTrack).toBe('library output')
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(failing.processedTrack).toBeUndefined()
  })

  it('gives its output back once a restart segments again', async () => {
    failSegmenting()
    const { effect } = await load()
    const { opts } = options()
    const effectOnce = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await effectOnce.init(opts)
    expect(effectOnce.processedTrack).toBeUndefined()
    segmentForVideo.mockReset()
    // @ts-expect-error the test passes only what restart reads
    await effectOnce.restart(opts)
    expect(effectOnce.processedTrack).toBe('library output')
  })

  it('keeps the effect where a frame segments', async () => {
    const { check, effect } = await load()
    const { opts, stopProcessor } = options()
    const working = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await working.init(opts)
    await flush()
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(check.dropReason(working)).toBeUndefined()
    expect(stopProcessor).not.toHaveBeenCalled()
  })

  it('resolves, removes itself and turns effects off where the first frame throws', async () => {
    failSegmenting()
    const { check, effect } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    track.current = failing
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(check.dropReason(failing)).toBe('cannot-segment')
    expect(unavailable).toHaveBeenCalledOnce()
    expect(stopProcessor).toHaveBeenCalledOnce()
    expect(reportError).toHaveBeenCalledOnce()
  })

  it('resolves and removes itself where the library fails to start, leaving effects on', async () => {
    wrapperInit.mockRejectedValue(new Error('Failed to fetch'))
    const { check, effect } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const { opts, stopProcessor, track } = options()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    track.current = failing
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(check.dropReason(failing)).toBe('start-failed')
    expect(unavailable).not.toHaveBeenCalled()
    expect(stopProcessor).toHaveBeenCalledOnce()
  })

  it('removes itself where a restart cannot segment', async () => {
    const { check, effect } = await load()
    const { opts, stopProcessor, track } = options()
    const restarted = new effect.UnifiedBackgroundTrackProcessor(blur)
    track.current = restarted
    // @ts-expect-error the test passes only what init reads
    await restarted.init(opts)
    failSegmenting()
    // @ts-expect-error the test passes only what restart reads
    await restarted.restart(opts)
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(stopProcessor).toHaveBeenCalledOnce()
  })
})
