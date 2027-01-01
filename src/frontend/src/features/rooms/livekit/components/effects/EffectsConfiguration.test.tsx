import { beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { LocalVideoTrack } from 'livekit-client'
import { renderToString } from 'react-dom/server'
import type { ToggleButtonProps } from '@/primitives/ToggleButton'
import { BackgroundEffectError } from '../blur/startEffect'
import { EffectsConfiguration } from './EffectsConfiguration'

const { camera, buttons } = vi.hoisted(() => {
  vi.stubGlobal('__MEDIAPIPE_VERSION__', 'test')
  return {
    camera: {
      enabled: false,
      toggle: vi.fn<(isOn: boolean) => Promise<void>>(),
    },
    buttons: [] as ToggleButtonProps[],
  }
})

vi.mock('@/features/analytics/telemetry', () => ({ reportError: vi.fn() }))
vi.mock('@livekit/components-react', () => ({
  useMaybeRoomContext: () => ({}),
  useTrackToggle: () => camera,
}))
vi.mock('@/primitives', async (original) => ({
  ...(await original<typeof import('@/primitives')>()),
  ToggleButton: (props: ToggleButtonProps) => void buttons.push(props),
}))
vi.mock('@/primitives/VisualOnlyTooltip', () => ({
  VisualOnlyTooltip: () => null,
}))
vi.mock('../blur', async (original) => {
  const blur = await original<typeof import('../blur')>()
  blur.BackgroundProcessorFactory.isSupported = () => true
  blur.BackgroundProcessorFactory.hasModernApiSupport = () => true
  blur.BackgroundProcessorFactory.getProcessor = () => ({}) as never
  return blur
})

const pickBlur = async (videoTrack?: object) => {
  buttons.length = 0
  // Rendering on the server needs no browser, but warns about layout effects.
  vi.spyOn(console, 'error').mockImplementation(() => {})
  renderToString(
    <QueryClientProvider client={new QueryClient()}>
      <EffectsConfiguration videoTrack={videoTrack as LocalVideoTrack} />
    </QueryClientProvider>
  )
  await buttons[0].onChange?.(true)
}

const plainTrack = (error: Error) => {
  const track = {
    isMuted: !camera.enabled,
    getProcessor: () => undefined,
    setProcessor: vi.fn().mockRejectedValue(error),
  }
  camera.toggle.mockImplementation(async (isOn) => {
    track.isMuted = !isOn
  })
  return track
}

describe('EffectsConfiguration, when an effect fails', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    camera.enabled = false
  })

  it.each([
    ['cannot start', new BackgroundEffectError()],
    ['fails otherwise', new Error()],
  ])(
    'turns a camera that was off back off when it %s',
    async (_case, error) => {
      await pickBlur(plainTrack(error))
      expect(camera.toggle.mock.calls).toEqual([[true], [false]])
    }
  )

  it('leaves a camera that was on alone', async () => {
    camera.enabled = true
    await pickBlur(plainTrack(new BackgroundEffectError()))
    expect(camera.toggle).not.toHaveBeenCalled()
  })
})
