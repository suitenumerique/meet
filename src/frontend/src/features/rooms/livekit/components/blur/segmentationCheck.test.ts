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
    transformer: { imageSegmenter: { segmentForVideo } },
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

describe('removeIfAttached', () => {
  const effect = { name: 'failed effect' }
  // Calls removeIfAttached for a camera track holding `current`, and
  // returns that track's stopProcessor.
  const removeFrom = async (
    current: unknown,
    stopProcessor = vi.fn(async () => {})
  ) => {
    const { check } = await load()
    // @ts-expect-error the test passes only what the helper reads
    check.removeIfAttached(effect, {
      stopProcessor,
      getProcessor: () => current,
    })
    return stopProcessor
  }

  it('stops the effect the track holds', async () => {
    expect(await removeFrom(effect)).toHaveBeenCalledOnce()
  })

  it('leaves alone an effect the track holds instead', async () => {
    expect(await removeFrom({ name: 'another effect' })).not.toHaveBeenCalled()
  })

  it('reports a stop that fails', async () => {
    await removeFrom(
      effect,
      vi.fn(async () => {
        throw new Error('track ended')
      })
    )
    // Lets the rejected stop's catch run.
    await flush()
    expect(reportError).toHaveBeenCalledOnce()
  })
})

describe('UnifiedBackgroundTrackProcessor.init', () => {
  const blur = { type: 'blur', blurRadius: 10 } as ProcessorConfig
  const opts = { kind: 'video', track: {} }
  const failSegmenting = () =>
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })

  // livekit hands the sender the processed track whenever it has one, in
  // setProcessor, after a restart and in its backup-codec loop.
  it('reports no output once dropped, so the camera itself stays on the senders', async () => {
    failSegmenting()
    const { effect } = await load()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    expect(failing.processedTrack).toBe('library output')
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(failing.processedTrack).toBeUndefined()
  })

  it('keeps the effect where a frame segments', async () => {
    const { check, effect } = await load()
    const working = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await working.init(opts)
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(check.dropReason(working)).toBeUndefined()
    expect(wrapperDestroy).not.toHaveBeenCalled()
  })

  it('resolves, tears its pipeline down and turns effects off where the first frame throws', async () => {
    failSegmenting()
    const { check, effect } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(check.dropReason(failing)).toBe('cannot-segment')
    expect(unavailable).toHaveBeenCalledOnce()
    expect(wrapperDestroy).toHaveBeenCalledOnce()
    expect(reportError).toHaveBeenCalledOnce()
  })

  it('resolves where the library fails to start, leaving effects on', async () => {
    wrapperInit.mockRejectedValue(new Error('Failed to fetch'))
    const { check, effect } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failing.init(opts)
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(check.dropReason(failing)).toBe('start-failed')
    expect(unavailable).not.toHaveBeenCalled()
    // The real wrapper ignores this destroy, since it never reached running.
    expect(wrapperDestroy).toHaveBeenCalledOnce()
  })

  it('resolves where the teardown of a dropped effect fails, and reports it', async () => {
    failSegmenting()
    wrapperDestroy.mockRejectedValue(new Error('already torn down'))
    const { effect } = await load()
    const failing = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await expect(failing.init(opts)).resolves.toBeUndefined()
    // One report for the drop, one for the teardown that failed.
    expect(reportError).toHaveBeenCalledTimes(2)
  })

  it('drops itself where a restart cannot segment', async () => {
    const { check, effect } = await load()
    const restarted = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await restarted.init(opts)
    failSegmenting()
    // @ts-expect-error the test passes only what restart reads
    await restarted.restart(opts)
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(restarted.processedTrack).toBeUndefined()
    expect(wrapperDestroy).toHaveBeenCalledOnce()
  })

  // An unmute restarts the effect; one whose start failed must not come
  // back on without a click.
  it('stays dropped through a restart', async () => {
    wrapperInit.mockRejectedValueOnce(new Error('Failed to fetch'))
    const { check, effect } = await load()
    const failed = new effect.UnifiedBackgroundTrackProcessor(blur)
    // @ts-expect-error the test passes only what init reads
    await failed.init(opts)
    // @ts-expect-error the test passes only what restart reads
    await failed.restart(opts)
    expect(wrapperInit).toHaveBeenCalledOnce()
    expect(check.dropReason(failed)).toBe('start-failed')
    expect(failed.processedTrack).toBeUndefined()
  })
})
