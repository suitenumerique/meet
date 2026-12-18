import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@livekit/track-processors', () => ({
  ProcessorWrapper: { hasModernApiSupport: true },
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
  it('offers and builds effects until segmentation fails, then neither', async () => {
    const { check, blur } = await load()
    const config = { type: 'blur', blurRadius: 10 } as Parameters<
      typeof blur.BackgroundProcessorFactory.getProcessor
    >[0]
    expect(blur.BackgroundProcessorFactory.isSupported()).toBe(true)
    expect(blur.BackgroundProcessorFactory.getProcessor(config)).toBeDefined()
    check.markSegmentationUnavailable()
    expect(blur.BackgroundProcessorFactory.isSupported()).toBe(false)
    expect(blur.BackgroundProcessorFactory.getProcessor(config)).toBeUndefined()
  })
})
