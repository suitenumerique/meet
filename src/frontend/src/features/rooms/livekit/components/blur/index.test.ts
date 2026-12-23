import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@livekit/track-processors', () => ({
  supportsBackgroundProcessors: () => true,
}))
vi.mock('./BackgroundCustomProcessor', () => ({
  BackgroundCustomProcessor: class {
    static isSupported = false
  },
}))
vi.mock('./UnifiedBackgroundTrackProcessor', () => ({
  UnifiedBackgroundTrackProcessor: class {},
}))
vi.mock('./FaceLandmarksProcessor', () => ({}))
vi.mock('@/assets/mediapipe/selfie_segmenter_landscape.tflite?url', () => ({
  default: '/model.tflite',
}))
vi.mock('@/assets/mediapipe/face_landmarker.task?url', () => ({
  default: '/face.task',
}))
vi.mock('@/features/analytics/telemetry', () => ({ reportError: vi.fn() }))

const load = async () => ({
  check: await import('./segmentationCheck'),
  blur: await import('.'),
})

beforeEach(() => {
  vi.resetModules()
  vi.stubGlobal('__MEDIAPIPE_VERSION__', '0.0.0')
})

describe('BackgroundProcessorFactory', () => {
  it('builds effects until segmentation fails, then none', async () => {
    const { check, blur } = await load()
    const config = { type: 'blur', blurRadius: 10 } as Parameters<
      typeof blur.BackgroundProcessorFactory.getProcessor
    >[0]
    expect(blur.BackgroundProcessorFactory.getProcessor(config)).toBeDefined()
    expect(blur.BackgroundProcessorFactory.cameraOptions(config)).toBeTruthy()
    check.markSegmentationUnavailable()
    expect(blur.BackgroundProcessorFactory.cameraOptions(config)).toBe(false)
    expect(blur.BackgroundProcessorFactory.cameraOptions()).toEqual({
      processor: undefined,
    })
    expect(blur.BackgroundProcessorFactory.getProcessor(config)).toBeUndefined()
  })
})

it('keeps a saved personal image when the file is unavailable', async () => {
  const config = { type: 'virtual', imagePath: '/media/image', fileId: '1' }
  vi.doMock('@livekit/components-core', () => ({
    loadUserChoices: () => ({ processorConfig: config, videoEnabled: true }),
    saveUserChoices: vi.fn(),
  }))
  vi.doMock('@/features/auth/api/exchangeAccessToken', () => ({
    initializeAccessTokenFromFragment: async () => {},
  }))
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(new Response(null, { status: 503 }))
  )
  const { userChoicesStore } = await import('@/stores/userChoices')
  const { BackgroundProcessorFactory } = await import('.')
  expect(userChoicesStore.processorConfig).toEqual(config)
  expect(
    BackgroundProcessorFactory.cameraOptions(userChoicesStore.processorConfig)
  ).toHaveProperty('processor', expect.anything())
  vi.unstubAllGlobals()
})
