import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProcessorOptions, Track } from 'livekit-client'
import { BackgroundCustomProcessor } from './BackgroundCustomProcessor'
import { BackgroundEffectError, effectEvents } from './startEffect'
import { UnifiedBackgroundTrackProcessor } from './UnifiedBackgroundTrackProcessor'

const { loadModel, segmentForVideo, segmenter } = vi.hoisted(() => {
  const segmentForVideo = vi.fn()
  const segmenter = { segmentForVideo, close: vi.fn() }
  return { loadModel: vi.fn(), segmentForVideo, segmenter }
})

vi.mock('@/features/analytics/telemetry', () => ({
  reportError: vi.fn(),
  captureEvent: vi.fn(),
}))
vi.mock('@/features/files/utils/resolveMediaUrl', () => ({
  resolveMediaUrlOrFallback: async (url: string) => url,
}))
vi.mock('.', () => ({
  ProcessorType: { BLUR: 'blur', VIRTUAL: 'virtual' },
  MEDIAPIPE_PATH_WASM: '/wasm',
  SELFIE_SEGMENTER_MODEL_PATH: '/model.tflite',
}))
vi.mock('./TimerWorker', () => ({
  timerWorkerScript: 'timer-worker.js',
  CLEAR_TIMEOUT: 2,
}))
vi.mock('@livekit/track-processors', () => ({
  BackgroundProcessor: () => ({
    init: loadModel,
    restart: loadModel,
    destroy: async () => {},
    transformer: { imageSegmenter: segmenter },
  }),
}))
vi.mock('@mediapipe/tasks-vision', () => ({
  FilesetResolver: { forVisionTasks: async () => ({}) },
  ImageSegmenter: { createFromOptions: () => loadModel() },
}))

const canvas = {
  setAttribute: () => {},
  getContext: () => ({}),
  captureStream: () => ({ getVideoTracks: () => [{}] }),
}
vi.stubGlobal('document', {
  querySelector: () => null,
  createElement: () => canvas,
})
vi.stubGlobal('ImageData', class {})
vi.stubGlobal(
  'Worker',
  class {
    postMessage() {}
    terminate() {}
  }
)

const onFailure = vi.fn()
effectEvents.addEventListener('failure', onFailure)

beforeEach(() => {
  vi.clearAllMocks()
  loadModel.mockImplementation(async () => segmenter)
  segmentForVideo.mockImplementation((_image, _time, callback) =>
    callback({ categoryMask: {} })
  )
})

const makeOptions = (localTrack = {}) => {
  const track = { stop: vi.fn(), getSettings: () => ({ deviceId: 'usb' }) }
  const camera = {
    attachedElements: [] as unknown[],
    getProcessor: (): unknown => undefined,
    mute: vi.fn(async () => {}),
    setDeviceId: vi.fn(),
    ...localTrack,
  }
  const options = { track, element: {}, localTrack: camera }
  return {
    track,
    camera,
    options: options as unknown as ProcessorOptions<Track.Kind>,
  }
}

const failOnFirstFrame = () =>
  segmentForVideo.mockImplementation(() => {
    throw new Error('unsupported shader version')
  })

describe.each([
  ['UnifiedBackgroundTrackProcessor', UnifiedBackgroundTrackProcessor],
  ['BackgroundCustomProcessor', BackgroundCustomProcessor],
])('%s', (_name, Processor) => {
  const make = () => new Processor({ type: 'blur', blurRadius: 10 } as never)

  it('starts once a frame has a mask', async () => {
    const { track, camera, options } = makeOptions()
    await make().init(options)
    expect(segmentForVideo).toHaveBeenCalledOnce()
    expect(track.stop).not.toHaveBeenCalled()
    expect(camera.mute).not.toHaveBeenCalled()
    expect(onFailure).not.toHaveBeenCalled()
  })

  it.each([
    ['the model does not load', () => loadModel.mockRejectedValue(new Error())],
    ['the first frame fails', failOnFirstFrame],
    [
      'the first frame has no mask',
      () => segmentForVideo.mockImplementation((_i, _t, done) => done({})),
    ],
  ])('releases a new camera when %s', async (_case, fail) => {
    fail()
    const { track, options } = makeOptions()
    const effect = make()
    const destroy = vi.spyOn(effect, 'destroy')
    await expect(effect.init(options)).rejects.toThrow(BackgroundEffectError)
    expect(track.stop).toHaveBeenCalledOnce()
    expect(destroy).toHaveBeenCalledOnce()
    expect(onFailure).toHaveBeenCalledOnce()
  })

  it.each([
    ['published', { sender: {} }],
    ['previewed', { attachedElements: [{}] }],
  ])('leaves a %s plain camera on', async (_case, localTrack) => {
    failOnFirstFrame()
    const { track, camera, options } = makeOptions(localTrack)
    await expect(make().init(options)).rejects.toThrow(BackgroundEffectError)
    expect(track.stop).not.toHaveBeenCalled()
    expect(camera.mute).not.toHaveBeenCalled()
  })

  it('mutes the camera and remembers it when a restart fails', async () => {
    failOnFirstFrame()
    const effect = make()
    const { camera, options } = makeOptions({ getProcessor: () => effect })
    await expect(effect.restart(options)).rejects.toThrow(BackgroundEffectError)
    expect(camera.mute).toHaveBeenCalledOnce()
    expect(camera.setDeviceId).toHaveBeenCalledWith({ exact: 'usb' })
  })
})
