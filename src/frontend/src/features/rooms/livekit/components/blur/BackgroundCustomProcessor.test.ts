import { beforeEach, describe, expect, it, vi } from 'vitest'

const reportError = vi.fn()
const captureEvent = vi.fn()
const createFromOptions = vi.fn()
const segmentForVideo = vi.fn()
const outputStop = vi.fn()

vi.mock('@mediapipe/tasks-vision', () => ({
  FilesetResolver: {
    forVisionTasks: async () => ({}),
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

const load = async () => ({
  check: await import('./segmentationCheck'),
  blur: await import('./BackgroundCustomProcessor'),
})

beforeEach(() => {
  vi.resetModules()
  outputStop.mockReset()
  reportError.mockReset()
  captureEvent.mockReset()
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

  const setup = async () => {
    const { check, blur } = await load()
    const processor = new blur.BackgroundCustomProcessor(config)
    const mute = vi.fn(async () => {})
    const track = { current: undefined as unknown }
    const localTrack = {
      mute,
      attachedElements: [],
      getProcessor: () => track.current,
    }
    return {
      check,
      processor,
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
    const { check, processor, opts } = await setup()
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
    const { check, processor, opts, mute } = await setup()
    await expect(processor.init(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(opts.track.stop).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(mute).not.toHaveBeenCalled()
    expect(processor.timerWorker).toBeUndefined()
  })

  it('rejects and frees its segmenter when the probe frame throws', async () => {
    const close = vi.fn()
    createFromOptions.mockResolvedValue({ segmentForVideo, close })
    segmentForVideo.mockImplementation(() => {
      throw new Error('unsupported shader version')
    })
    const { check, processor, opts, mute } = await setup()
    await expect(processor.init(opts as never)).rejects.toThrow(
      check.BackgroundEffectError
    )
    expect(opts.track.stop).toHaveBeenCalledOnce()
    expect(check.isSegmentationUnavailable()).toBe(true)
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
    const { check, processor, opts, mute } = await setup()
    Object.assign(opts.localTrack, { sender: {} })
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
    const { check, processor, opts, localTrack } = await setup()
    await processor.init(opts as never)
    expect(check.isSegmentationUnavailable()).toBe(false)
    expect(probeResult.close).toHaveBeenCalledOnce()
    expect(localTrack.mute).not.toHaveBeenCalled()
    expect(processor.timerWorker).toBeDefined()
    processor.videoElement!.onloadeddata!(new Event('loadeddata'))
    expect(processor.timerWorker!.postMessage).toHaveBeenCalledOnce()
    segmentForVideo.mockImplementationOnce((_frame, _ts, callback) =>
      callback({
        categoryMask: { getAsUint8Array: () => new Uint8Array(256 * 144) },
      })
    )
    processor.onTimerMessage({ data: { id: 3 } })
    expect(processor.outputCanvasCtx!.filter).toBe('blur(10px)')
    expect(processor.timerWorker!.postMessage).toHaveBeenCalledTimes(2)
    // A restart destroys and starts again; the old canvas capture must end.
    await processor.destroy()
    expect(outputStop).toHaveBeenCalledOnce()
    expect(processor.processedTrack).toBeUndefined()
    // A final queued tick must be harmless after shutdown.
    processor.onTimerMessage({ data: { id: 3 } })
    expect(check.isSegmentationUnavailable()).toBe(false)
  })

  it('waits on restart only if the new video is not ready', async () => {
    const { processor, opts } = await setup()
    await processor.init(opts as never)
    processor.videoElement!.onloadeddata!(new Event('loadeddata'))
    const element = { readyState: 0, HAVE_CURRENT_DATA: 2 }
    await processor.restart({ ...opts, element } as never)
    expect(outputStop).toHaveBeenCalledOnce()
    expect(processor.timerWorker!.postMessage).not.toHaveBeenCalled()
    processor.videoElement!.onloadeddata!(new Event('loadeddata'))
    expect(processor.timerWorker!.postMessage).toHaveBeenCalledOnce()
    element.readyState = element.HAVE_CURRENT_DATA
    await processor.restart({ ...opts, element } as never)
    expect(processor.timerWorker!.postMessage).toHaveBeenCalledOnce()
  })

  it('mutes the camera and releases the new capture on a failed restart', async () => {
    const close = vi.fn()
    createFromOptions.mockResolvedValue({ segmentForVideo, close })
    const { check, processor, opts, mute, track } = await setup()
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

  it.each(['throw', 'no callback', 'short mask'])(
    'mutes on a live segmentation failure (%s)',
    async (failure) => {
      const { check, processor, opts, mute, track } = await setup()
      track.current = processor
      await processor.init(opts as never)
      segmentForVideo.mockImplementationOnce((_frame, _ts, callback) => {
        if (failure === 'throw')
          throw new Error('shader failed on a real frame')
        if (failure === 'short mask')
          callback({
            categoryMask: { getAsUint8Array: () => new Uint8Array(1) },
          })
      })
      processor.onTimerMessage({ data: { id: 3 } })
      expect(check.isSegmentationUnavailable()).toBe(true)
      expect(mute).toHaveBeenCalledOnce()
      expect(processor.processedTrack).toBeDefined()
      expect(processor.timerWorker!.postMessage).not.toHaveBeenCalled()
    }
  )
})
