import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createLocalVideoTrack } from 'livekit-client'
import {
  saveProcessorConfig,
  saveVideoInputEnabled,
  userChoicesStore,
} from '@/stores/userChoices'
import { mount } from '@/utils/tests/mount'
import { BackgroundEffectError } from '../components/blur/startEffect'
import { useJoinTracks } from './useJoinTracks'

vi.mock('@/features/analytics/telemetry', () => ({ reportError: vi.fn() }))
vi.mock('../components/blur', () => ({
  BackgroundProcessorFactory: { fromProcessorConfig: () => ({}) },
  ProcessorType: { VIRTUAL: 'virtual' },
}))
vi.mock('../utils/mediaPermissions', () => ({
  noteDeviceReady: () => {},
  onMediaPermissionError: () => {},
}))
vi.mock('./useSyncTrackDeviceId', () => ({ useSyncTrackDeviceId: () => {} }))
vi.mock('livekit-client', async (original) => ({
  ...(await original<typeof import('livekit-client')>()),
  createLocalVideoTrack: vi.fn(),
}))
vi.stubGlobal('navigator', {
  userAgent: '',
  mediaDevices: { getUserMedia: async () => ({ getTracks: () => [] }) },
})

const camera = vi.mocked(createLocalVideoTrack)
const blur = { type: 'blur', blurRadius: 10 } as never
const makeTrack = () => {
  const handlers: Record<string, () => void> = {}
  return {
    on: (event: string, handler: () => void) => (handlers[event] = handler),
    off: () => {},
    stop: vi.fn(),
    emit: (event: string) => handlers[event](),
  }
}

let leave = () => {}
const visit = () => {
  const screen = {} as ReturnType<typeof useJoinTracks>
  const JoinScreen = () => {
    Object.assign(screen, useJoinTracks())
    return null
  }
  const root = mount(<JoinScreen />)
  leave = () => root.unmount()
  return screen
}

describe('useJoinTracks', () => {
  beforeEach(() => {
    saveProcessorConfig(blur)
    saveVideoInputEnabled(true)
  })
  afterEach(() => leave())

  it('keeps the camera off and says why until it is turned on', async () => {
    camera.mockRejectedValue(new BackgroundEffectError())
    const first = visit()
    await vi.waitFor(() => expect(first.effectFailed).toBe(true))
    expect(userChoicesStore.videoEnabled).toBe(false)
    leave()

    camera.mockClear()
    camera.mockResolvedValue(makeTrack() as never)
    const next = visit()
    await vi.waitFor(() => expect(next.effectFailed).toBe(true))
    expect(camera).not.toHaveBeenCalled()

    saveVideoInputEnabled(true)
    await vi.waitFor(() => expect(next.videoTrack).toBeDefined())
    expect(next.effectFailed).toBe(false)
  })

  it('does the same when the effect fails on a camera change', async () => {
    const track = makeTrack()
    camera.mockResolvedValue(track as never)
    const screen = visit()
    await vi.waitFor(() => expect(screen.videoTrack).toBeDefined())
    track.emit('muted')
    await vi.waitFor(() => expect(screen.effectFailed).toBe(true))
    expect(track.stop).toHaveBeenCalled()
    expect(userChoicesStore.videoEnabled).toBe(false)
  })

  it('does not blame the effect when the user turns the camera off', async () => {
    const track = makeTrack()
    camera.mockResolvedValue(track as never)
    const screen = visit()
    await vi.waitFor(() => expect(screen.videoTrack).toBeDefined())
    saveVideoInputEnabled(false)
    track.emit('muted')
    expect(userChoicesStore.effectFailed).toBe(false)
  })

  it('does not blame the effect when the device fails', async () => {
    camera.mockRejectedValue(new Error())
    const screen = visit()
    await vi.waitFor(() => expect(userChoicesStore.videoEnabled).toBe(false))
    expect(screen.effectFailed).toBe(false)
  })

  it('forgets the failure once another effect is saved', () => {
    saveVideoInputEnabled(false, true)
    saveProcessorConfig(blur)
    expect(userChoicesStore.effectFailed).toBe(false)
    expect(userChoicesStore.videoEnabled).toBe(false)
  })
})
