import { beforeEach, describe, expect, it, vi } from 'vitest'

const reportError = vi.fn()
const captureEvent = vi.fn()
const forVisionTasks = vi.fn()
const createFromOptions = vi.fn()
const segmentForVideo = vi.fn()
const outputStop = vi.fn()

vi.mock('@mediapipe/tasks-vision', () => ({
  FilesetResolver: {
    forVisionTasks: (...args: unknown[]) => forVisionTasks(...args),
  },
  ImageSegmenter: {
    createFromOptions: (...args: unknown[]) => createFromOptions(...args),
  },
}))

vi.mock('@/features/analytics/telemetry', () => ({
  reportError: (...args: unknown[]) => reportError(...args),
  captureEvent: (...args: unknown[]) => captureEvent(...args),
}))

vi.mock('@/features/files/utils/resolveMediaUrl', () => ({
  resolveMediaUrlOrFallback: async (url: string) => url,
}))

vi.mock('.', () => ({
  SELFIE_SEGMENTER_MODEL_PATH: '/model.tflite',
  MEDIAPIPE_PATH_WASM: '/wasm',
}))

vi.mock('./TimerWorker', () => ({
  CLEAR_TIMEOUT: 2,
  SET_TIMEOUT: 1,
  TIMEOUT_TICK: 3,
  timerWorkerScript: 'timer-worker.js',
}))

class FakeImageData {
  data: Uint8ClampedArray
  constructor(
    public width: number,
    public height: number
  ) {
    this.data = new Uint8ClampedArray(width * height * 4)
  }
}

const makeCtx = () => ({
  drawImage: vi.fn(),
  getImageData: () => new FakeImageData(256, 144),
  putImageData: vi.fn(),
})

const makeCanvas = () => ({
  width: 0,
  height: 0,
  setAttribute: vi.fn(),
  getContext: () => makeCtx(),
  captureStream: () => ({ getVideoTracks: () => [{ stop: outputStop }] }),
})

class FakeWorker {
  onmessage: unknown = null
  postMessage = vi.fn()
  terminate = vi.fn()
}

// Let the timers the effect schedules run.
const flush = () => new Promise((resolve) => setTimeout(resolve))

const load = async () => ({
  check: await import('./segmentationCheck'),
  blur: await import('./BackgroundCustomProcessor'),
})

beforeEach(() => {
  vi.resetModules()
  outputStop.mockReset()
  reportError.mockReset()
  captureEvent.mockReset()
  forVisionTasks.mockReset()
  forVisionTasks.mockResolvedValue({})
  createFromOptions.mockReset()
  createFromOptions.mockResolvedValue({ segmentForVideo, close: () => {} })
  segmentForVideo.mockReset()
  segmentForVideo.mockImplementation((_frame, _ts, callback) => {
    callback({ categoryMask: {}, close: () => {} })
  })
  vi.stubGlobal('ImageData', FakeImageData)
  vi.stubGlobal('Worker', FakeWorker)
  vi.stubGlobal('document', {
    querySelector: () => null,
    createElement: () => makeCanvas(),
  })
})

describe('BackgroundCustomProcessor', () => {
  const config = { type: 'blur', blurRadius: 10 } as never

  const options = () => {
    const mute = vi.fn(async () => {})
    const track = { current: undefined as unknown }
    const localTrack = {
      mute,
      attachedElements: [],
      getProcessor: () => track.current,
    }
    return {
      mute,
      localTrack,
      track,
      opts: {
        kind: 'video',
        track: {
          stop: vi.fn(),
          getSettings: () => ({ width: 320, height: 240 }),
        },
        element: { videoWidth: 320, videoHeight: 240 },
        localTrack,
      },
    }
  }

  it('releases a new capture if the canvas produces no track', async () => {
    vi.stubGlobal('document', {
      querySelector: () => null,
      createElement: () => ({
        ...makeCanvas(),
        captureStream: () => ({ getVideoTracks: () => [] }),
      }),
    })
    const { check, blur } = await load()
    const { opts } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    await expect(processor.init(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(opts.track.stop).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(false)
  })

  // The wasm loader and the model are fetched by createFromOptions, after
  // forVisionTasks has resolved.
  it('rejects and allows a retry when the download fails', async () => {
    createFromOptions.mockRejectedValue(new Error('Failed to fetch'))
    const { check, blur } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const { opts, mute } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    await expect(processor.init(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(opts.track.stop).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(unavailable).not.toHaveBeenCalled()
    expect(mute).not.toHaveBeenCalled()
    expect(processor.timerWorker).toBeUndefined()
  })

  it('rejects and frees its segmenter when the probe frame throws', async () => {
    const close = vi.fn()
    createFromOptions.mockResolvedValue({ segmentForVideo, close })
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })
    const { check, blur } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const { opts, mute } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    await expect(processor.init(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(opts.track.stop).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(unavailable).toHaveBeenCalledOnce()
    expect(mute).not.toHaveBeenCalled()
    expect(close).toHaveBeenCalledOnce()
    expect(reportError).toHaveBeenCalledOnce()
    expect(processor.timerWorker).toBeUndefined()
    expect(processor.processedTrack).toBeUndefined()
    expect(outputStop).not.toHaveBeenCalled()
  })

  it('rejects a maskless probe before replacing an existing camera', async () => {
    const close = vi.fn()
    segmentForVideo.mockImplementationOnce((_frame, _ts, callback) =>
      callback({ close })
    )
    const { check, blur } = await load()
    const { opts, mute } = options()
    Object.assign(opts.localTrack, { sender: {} })
    const processor = new blur.BackgroundCustomProcessor(config)
    await expect(processor.init(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(close).toHaveBeenCalledOnce()
    expect(opts.track.stop).not.toHaveBeenCalled()
    expect(mute).not.toHaveBeenCalled()
  })

  it('keeps the effect and arms the worker when the probe frame segments', async () => {
    const probeResult = { categoryMask: {}, close: vi.fn() }
    segmentForVideo.mockImplementationOnce((_frame, _ts, callback) =>
      callback(probeResult)
    )
    const { check, blur } = await load()
    const { opts, localTrack } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    await processor.init(opts as never)
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(probeResult.close).toHaveBeenCalledOnce()
    expect(localTrack.mute).not.toHaveBeenCalled()
    expect(processor.timerWorker).toBeDefined()
    // @ts-expect-error the stub element takes the callback the code assigns
    processor.videoElement.onloadeddata()
    expect(processor.timerWorker!.postMessage).toHaveBeenCalledOnce()
    // A restart destroys and starts again; the old canvas capture must end.
    await processor.destroy()
    expect(outputStop).toHaveBeenCalledOnce()
    expect(processor.processedTrack).toBeUndefined()
  })

  it('waits for the new video element after restarting', async () => {
    const { blur } = await load()
    const processor = new blur.BackgroundCustomProcessor(config)
    await processor.init(options().opts as never)
    processor.videoElement!.onloadeddata!(new Event('loadeddata'))
    await processor.restart(options().opts as never)
    expect(processor.timerWorker!.postMessage).not.toHaveBeenCalled()
    processor.videoElement!.onloadeddata!(new Event('loadeddata'))
    expect(processor.timerWorker!.postMessage).toHaveBeenCalledOnce()
  })

  it('mutes the camera and releases the new capture on a failed restart', async () => {
    const close = vi.fn()
    createFromOptions.mockResolvedValue({ segmentForVideo, close })
    const { check, blur } = await load()
    const { opts, mute, track } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    await processor.init(opts as never)
    track.current = processor
    Object.assign(opts.localTrack, { sender: {} })
    const warn = vi.fn()
    check.onEffectFailure(warn)
    createFromOptions.mockRejectedValueOnce(new Error('Failed to fetch'))
    await expect(processor.restart(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(opts.track.stop).toHaveBeenCalledOnce()
    expect(mute).toHaveBeenCalledOnce()
    expect(warn).toHaveBeenCalledOnce()
    await processor.destroy()
    expect(close).toHaveBeenCalledOnce()
  })

  const failPastTheProbe = () =>
    segmentForVideo.mockImplementation((_frame, _ts, callback) => {
      if (segmentForVideo.mock.calls.length === 1) {
        callback({ categoryMask: {}, close: () => {} })
        return
      }
      throw new Error('shader failed on a real frame')
    })

  it('mutes the camera when segmentation fails past the probe', async () => {
    failPastTheProbe()
    const { check, blur } = await load()
    const unavailable = vi.fn()
    check.onSegmentationUnavailable(unavailable)
    const { opts, mute, track } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    track.current = processor
    await processor.init(opts as never)
    expect(check.isSegmentationUnavailable()).toBe(false)
    // @ts-expect-error the stub element takes the callback the code assigns
    processor.videoElement.onloadeddata()
    const postMessage = processor.timerWorker!.postMessage as ReturnType<
      typeof vi.fn
    >
    const armedCalls = postMessage.mock.calls.length
    processor.onTimerMessage({ data: { id: 3 } })
    await flush()
    await flush()
    expect(check.isSegmentationUnavailable()).toBe(true)
    expect(unavailable).toHaveBeenCalledOnce()
    expect(mute).toHaveBeenCalledOnce()
    expect(reportError).toHaveBeenCalledOnce()
    expect(processor.processedTrack).toBeDefined()
    expect(postMessage.mock.calls.length).toBe(armedCalls)
  })

  // Turning the effect off destroys it; a frame already queued then reads
  // the emptied fields and throws.
  it('does not turn effects off when a frame runs after a destroy', async () => {
    const { check, blur } = await load()
    const { opts, mute, track } = options()
    const processor = new blur.BackgroundCustomProcessor(config)
    track.current = processor
    await processor.init(opts as never)
    // @ts-expect-error the stub element takes the callback the code assigns
    processor.videoElement.onloadeddata()
    await processor.destroy()
    processor.onTimerMessage({ data: { id: 3 } })
    await flush()
    await flush()
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(mute).not.toHaveBeenCalled()
  })
})
