// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, renderHook } from '@testing-library/react'
import { Track } from 'livekit-client'
import type { ReactNode } from 'react'
import { StageLayout } from '@/features/layout/components/StageLayout'
import { PipStage } from '@/features/pip/components/layout/PipStage'
import { useRaisedHandPosition } from '@/features/rooms/livekit/hooks/useRaisedHand'
import { clearPinnedTrack, layoutStore, setPinnedTrack } from '@/stores/layout'

/* eslint-disable @typescript-eslint/no-explicit-any */
const h = vi.hoisted(() => ({
  metadata: '',
  tracks: [] as any[],
  remotes: [] as any[],
}))

const names = (tracks: any[] = []) =>
  tracks.map((t) => `${t.participant.identity}:${t.source}`).join(',')

vi.mock('@livekit/components-react', () => ({
  useRoomContext: () => ({
    localParticipant: { identity: 'alice', attributes: {} },
  }),
  useRoomInfo: () => ({ metadata: h.metadata }),
  useTracks: () => h.tracks,
  usePagination: (size: number, tracks: any[]) => ({
    tracks: tracks.slice(0, size),
    totalPageCount: 1,
    currentPage: 1,
    nextPage: () => {},
    prevPage: () => {},
  }),
  useRemoteParticipants: () => h.remotes,
  useParticipantInfo: ({ participant }: any) => ({
    identity: participant.identity,
  }),
  useParticipantAttribute: (name: string, { participant }: any) =>
    participant.attributes?.[name],
  FocusLayoutContainer: ({ children }: { children: ReactNode }) => (
    <div>{children}</div>
  ),
}))
vi.mock('@/features/layout/components/GridLayout', () => ({
  GridLayout: ({ tracks }: any) => <div>grid[{names(tracks)}]</div>,
}))
vi.mock('@/features/layout/components/CarouselLayout', () => ({
  CarouselLayout: ({ tracks }: any) => <div>carousel[{names(tracks)}]</div>,
}))
vi.mock('@/features/layout/components/FocusLayout', () => ({
  FocusLayout: ({ trackRef }: any) => (
    <div>focus[{trackRef.participant.identity}]</div>
  ),
}))
vi.mock('@/features/participantTile/components/ParticipantTile', () => ({
  ParticipantTile: () => null,
}))
vi.mock('@/features/pip/components/layout/PipGridLayout', () => ({
  PipGridLayout: ({ tracks }: any) => <div>pipgrid[{names(tracks)}]</div>,
}))
vi.mock('@/features/pip/components/layout/PipFocusLayout', () => ({
  PipFocusLayout: ({ mainTrack, thumbnailTrack }: any) => (
    <div>pipfocus[{names([mainTrack, thumbnailTrack].filter(Boolean))}]</div>
  ),
}))
vi.mock('@/features/pip/components/layout/PipScreenShareLayout', () => ({
  PipScreenShareLayout: () => null,
}))
vi.mock('@/features/pip/components/layout/StageFrame', () => ({
  StageFrame: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}))
vi.mock('@/features/layout/components/PaginationControl', () => ({
  PaginationControl: () => null,
}))
vi.mock('@/features/rooms/api/updateRaiseHand', () => ({
  useRaiseHand: () => ({ raiseHand: vi.fn() }),
}))
vi.mock('@/features/analytics/telemetry', () => ({ reportError: vi.fn() }))

// Alice and Bob in Room 1, Carol in Room 2.
const split = JSON.stringify({
  breakout: {
    session_id: 's1',
    rooms: ['Room 1', 'Room 2'],
    assignments: { alice: 0, bob: 0, carol: 1 },
  },
})

const camera = (identity: string) => ({
  participant: { identity, isLocal: identity === 'alice' },
  source: Track.Source.Camera,
})

// valtio re-renders a snapshot reader on a later microtask: flush them all.
const flush = () => act(async () => {})

afterEach(() => {
  cleanup()
  clearPinnedTrack()
  h.metadata = ''
})

describe('StageLayout in a split', () => {
  it('shows the tiles of this browser’s room only', async () => {
    h.metadata = split
    h.tracks = [camera('alice'), camera('bob'), camera('carol')]
    const { container } = render(<StageLayout />)
    await flush()
    expect(container.textContent).toBe('grid[alice:camera,bob:camera]')
  })

  it('clears a tile of another room pinned before the split', async () => {
    h.tracks = [camera('alice'), camera('bob'), camera('carol')]
    setPinnedTrack(h.tracks[2])
    const { rerender, container } = render(<StageLayout />)
    await flush()
    expect(container.textContent).toContain('focus[carol]')

    h.metadata = split
    await act(async () => rerender(<StageLayout />))
    await flush()

    expect(layoutStore.pinnedTrackRef).toBeUndefined()
    expect(container.textContent).not.toContain('carol')
  })
})

describe('PipStage in a split', () => {
  it('shows the tiles of this browser’s room only', () => {
    h.metadata = split
    h.tracks = [camera('alice'), camera('bob'), camera('carol')]
    const { container } = render(<PipStage />)
    expect(container.textContent).toBe('pipfocus[bob:camera,alice:camera]')
  })
})

describe('useRaisedHandPosition in a split', () => {
  it('queues the raised hands of this browser’s room only', () => {
    h.metadata = split
    const bob = {
      identity: 'bob',
      attributes: { handRaisedAt: '2026-01-01T10:00:02Z' },
    }
    h.remotes = [
      bob,
      {
        identity: 'carol',
        attributes: { handRaisedAt: '2026-01-01T10:00:01Z' },
      },
    ]
    const { result } = renderHook(() =>
      useRaisedHandPosition({ participant: bob as any })
    )
    expect(result.current).toEqual({ positionInQueue: 1, firstInQueue: true })
  })
})
