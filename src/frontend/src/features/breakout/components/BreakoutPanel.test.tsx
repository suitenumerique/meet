// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import { QueryClientProvider, focusManager } from '@tanstack/react-query'
import { ParticipantKind } from 'livekit-client'
import { queryClient } from '@/api/queryClient'
import { ApiError } from '@/api/ApiError'
import { BreakoutPanel } from './BreakoutPanel'
import {
  type BreakoutSession,
  closeBreakoutSession,
  fetchBreakoutSession,
  moveBreakoutParticipant,
} from '../api'

const h = vi.hoisted(() => ({
  metadata: '',
  config: { breakout_rooms: { is_enabled: true } } as object,
  remotes: [] as { identity: string; name?: string; kind?: ParticipantKind }[],
  isHost: true,
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('@livekit/components-react', () => ({
  useRoomInfo: () => ({ metadata: h.metadata }),
  useRoomContext: () => ({ localParticipant: { identity: 'host' } }),
  useRemoteParticipants: () => h.remotes,
  useLocalParticipant: () => ({ localParticipant: { identity: 'host' } }),
}))
vi.mock('@/api/useConfig', () => ({ useConfig: () => ({ data: h.config }) }))
vi.mock('@/features/rooms/livekit/hooks/useIsAdminOrOwner', () => ({
  useIsAdminOrOwner: () => h.isHost,
}))
vi.mock('@/features/rooms/livekit/hooks/useRoomData', () => ({
  useRoomData: () => ({ id: 'room-1' }),
}))
vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  fetchBreakoutSession: vi.fn(),
  closeBreakoutSession: vi.fn(async () => ({})),
  moveBreakoutParticipant: vi.fn(),
}))

const announce = (sessionId: string | null) => {
  h.metadata = sessionId
    ? JSON.stringify({
        breakout: { session_id: sessionId, rooms: [], assignments: {} },
      })
    : ''
}

const ui = () => (
  <QueryClientProvider client={queryClient}>
    <BreakoutPanel />
  </QueryClientProvider>
)

const session = {
  id: 's1',
  is_active: true,
  rooms: [{ id: 'r1', name: 'Room 1', participants: [] }],
}

afterEach(() => {
  cleanup()
  queryClient.clear()
  vi.mocked(fetchBreakoutSession).mockReset()
  h.config = { breakout_rooms: { is_enabled: true } }
  h.metadata = ''
  h.remotes = []
  h.isHost = true
})

describe('BreakoutPanel', () => {
  it('refetches when someone is moved elsewhere in the same session', async () => {
    vi.mocked(fetchBreakoutSession).mockResolvedValue(session)
    announce('s1')
    const { rerender } = render(ui())
    await screen.findByRole('button', { name: 'active.close' })
    const calls = vi.mocked(fetchBreakoutSession).mock.calls.length
    h.metadata = JSON.stringify({
      breakout: { session_id: 's1', rooms: [], assignments: { alice: 0 } },
    })
    rerender(ui())
    await waitFor(() =>
      expect(vi.mocked(fetchBreakoutSession).mock.calls).toHaveLength(calls + 1)
    )
  })

  it('lets the host join a room, then go back to the main room', async () => {
    const host = { identity: 'host' }
    const rooms = (inFirst: (typeof host)[]) => [
      { id: 'r1', name: 'Room 1', participants: inFirst },
      { id: 'r2', name: 'Room 2', participants: [] },
    ]
    // Each read after a move answers the rooms that move left.
    vi.mocked(fetchBreakoutSession)
      .mockResolvedValue({ ...session, rooms: rooms([]) })
      .mockResolvedValueOnce({ ...session, rooms: rooms([]) })
      .mockResolvedValueOnce({ ...session, rooms: rooms([host]) })
    vi.mocked(moveBreakoutParticipant)
      .mockResolvedValueOnce({ ...session, rooms: rooms([host]) })
      .mockResolvedValueOnce({ ...session, rooms: rooms([]) })
    render(ui())
    await screen.findByRole('button', { name: 'active.close' })
    expect(
      screen.queryByRole('button', { name: 'active.backToMain' })
    ).toBeNull()

    fireEvent.click(
      screen.getAllByRole('button', { name: 'active.joinRoom' })[0]
    )
    await waitFor(() =>
      expect(moveBreakoutParticipant).toHaveBeenCalledWith('room-1', 's1', {
        ...host,
        room: 0,
      })
    )
    // In Room 1 now: only Room 2 offers Join, and the way back shows.
    const back = await screen.findByRole('button', {
      name: 'active.backToMain',
    })
    expect(
      screen.getAllByRole('button', { name: 'active.joinRoom' })
    ).toHaveLength(1)

    fireEvent.click(back)
    await waitFor(() =>
      expect(moveBreakoutParticipant).toHaveBeenLastCalledWith('room-1', 's1', {
        ...host,
        room: null,
      })
    )
    await waitFor(() =>
      expect(
        screen.getAllByRole('button', { name: 'active.joinRoom' })
      ).toHaveLength(2)
    )
  })

  it('says a failed join went wrong and reads the session again', async () => {
    vi.mocked(fetchBreakoutSession).mockResolvedValue({
      ...session,
      rooms: [
        { id: 'r1', name: 'Room 1', participants: [] },
        { id: 'r2', name: 'Room 2', participants: [] },
      ],
    })
    vi.mocked(moveBreakoutParticipant).mockRejectedValueOnce(
      new ApiError(409, { detail: 'The rooms closed.' })
    )
    render(ui())
    await screen.findByRole('button', { name: 'active.close' })
    const calls = vi.mocked(fetchBreakoutSession).mock.calls.length

    fireEvent.click(
      screen.getAllByRole('button', { name: 'active.joinRoom' })[0]
    )
    expect(await screen.findByRole('alert')).toBeTruthy()
    await waitFor(() =>
      expect(vi.mocked(fetchBreakoutSession).mock.calls).toHaveLength(calls + 1)
    )
  })

  it('moves one person to another room, and shows where they went', async () => {
    const alice = { identity: 'alice' }
    h.remotes = [{ identity: 'alice', name: 'Alice' }]
    const moved = {
      ...session,
      rooms: [
        { id: 'r1', name: 'Room 1', participants: [] },
        { id: 'r2', name: 'Room 2', participants: [alice] },
      ],
    }
    vi.mocked(fetchBreakoutSession)
      .mockResolvedValue(moved)
      .mockResolvedValueOnce({
        ...session,
        rooms: [
          { id: 'r1', name: 'Room 1', participants: [alice] },
          { id: 'r2', name: 'Room 2', participants: [] },
        ],
      })
    vi.mocked(moveBreakoutParticipant).mockResolvedValueOnce(moved)
    render(ui())
    fireEvent.click(
      await screen.findByRole('button', { name: /setup\.assign/ })
    )
    fireEvent.click(await screen.findByRole('option', { name: 'Room 2' }))
    await waitFor(() =>
      expect(moveBreakoutParticipant).toHaveBeenCalledWith('room-1', 's1', {
        identity: 'alice',
        room: 1,
      })
    )
    // Room 1 and the main room are empty now, Alice is in Room 2.
    await waitFor(() =>
      expect(screen.getAllByText('active.empty')).toHaveLength(2)
    )
  })

  it('lists the people still connected under their names now, not one who left', async () => {
    h.remotes = [{ identity: 'alice', name: 'Alice Renamed' }]
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce({
      ...session,
      rooms: [
        {
          id: 'r1',
          name: 'Room 1',
          participants: [{ identity: 'alice' }, { identity: 'gone' }],
        },
      ],
    })
    render(ui())
    expect(await screen.findByText('Alice Renamed')).toBeTruthy()
    expect(screen.queryByText(/gone/)).toBeNull()
  })

  it('reads the session again after a move, past an older answer', async () => {
    const standard = ParticipantKind.STANDARD
    h.remotes = [
      { identity: 'alice', name: 'Alice', kind: standard },
      { identity: 'bob', name: 'Bob', kind: standard },
    ]
    const rooms = (first: string[], second: string[]) => ({
      ...session,
      rooms: [
        {
          id: 'r1',
          name: 'Room 1',
          participants: first.map((identity) => ({ identity })),
        },
        {
          id: 'r2',
          name: 'Room 2',
          participants: second.map((identity) => ({ identity })),
        },
      ],
    })
    announce('s1')
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(rooms([], []))
    let answer!: (moved: ReturnType<typeof rooms>) => void
    vi.mocked(moveBreakoutParticipant).mockReturnValueOnce(
      new Promise((resolve) => (answer = resolve))
    )
    const { rerender } = render(ui())
    await screen.findByRole('button', { name: 'active.close' })
    // This host sends Alice to Room 1.
    fireEvent.click(screen.getAllByRole('button', { name: /setup\.assign/ })[0])
    fireEvent.click(await screen.findByRole('option', { name: 'Room 1' }))
    // Another host sends Bob to Room 2, and this panel reads that first.
    vi.mocked(fetchBreakoutSession).mockResolvedValue(rooms(['alice'], ['bob']))
    h.metadata = JSON.stringify({
      breakout: { session_id: 's1', rooms: [], assignments: { bob: 1 } },
    })
    rerender(ui())
    await waitFor(() => expect(fetchBreakoutSession).toHaveBeenCalledTimes(2))
    // Alice's answer, older than that read, lands last.
    await act(async () => answer(rooms(['alice'], [])))
    await waitFor(() =>
      expect(queryClient.getQueryData(['breakoutSession', 'room-1'])).toEqual(
        rooms(['alice'], ['bob'])
      )
    )
  })

  it('keeps a move answer out of the list while the read after a close is out', async () => {
    h.remotes = [
      { identity: 'alice', name: 'Alice', kind: ParticipantKind.STANDARD },
    ]
    announce('s1')
    // Every read after the first is still out when the test looks.
    vi.mocked(fetchBreakoutSession)
      .mockReturnValue(new Promise(() => {}))
      .mockResolvedValueOnce(session)
    let answer!: (moved: BreakoutSession) => void
    vi.mocked(moveBreakoutParticipant).mockReturnValueOnce(
      new Promise((resolve) => (answer = resolve))
    )
    render(ui())
    // This host sends Alice to Room 1, then closes before the move answers.
    fireEvent.click(
      await screen.findByRole('button', { name: /setup\.assign/ })
    )
    fireEvent.click(await screen.findByRole('option', { name: 'Room 1' }))
    fireEvent.click(screen.getByRole('button', { name: 'active.close' }))
    await waitFor(() => expect(fetchBreakoutSession).toHaveBeenCalledTimes(2))
    // The move answers while the close's read is out: the list keeps what it read.
    await act(async () =>
      answer({
        ...session,
        rooms: [
          { id: 'r1', name: 'Room 1', participants: [{ identity: 'alice' }] },
        ],
      })
    )
    expect(queryClient.getQueryData(['breakoutSession', 'room-1'])).toEqual(
      session
    )
  })

  it('says a phone caller in the main room cannot be placed', async () => {
    h.remotes = [{ identity: 'caller', kind: ParticipantKind.SIP }]
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(session)
    render(ui())
    expect(await screen.findByText('setup.notInBrowser')).toBeTruthy()
  })

  it('offers close, and no Join, with the flag off', async () => {
    h.config = { breakout_rooms: { is_enabled: false } }
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(session)
    render(ui())
    expect(
      await screen.findByRole('button', { name: 'active.close' })
    ).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'active.joinRoom' })).toBeNull()
  })

  it('offers no Close to someone who is no longer a host', async () => {
    h.isHost = false
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(session)
    render(ui())
    await waitFor(() =>
      expect(
        queryClient.getQueryState(['breakoutSession', 'room-1'])?.status
      ).toBe('success')
    )
    expect(screen.queryByRole('button', { name: 'active.close' })).toBeNull()
  })

  it('offers no Open with the flag off', async () => {
    h.config = { breakout_rooms: { is_enabled: false } }
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(null)
    render(ui())
    await waitFor(() =>
      expect(
        queryClient.getQueryState(['breakoutSession', 'room-1'])?.status
      ).toBe('success')
    )
    expect(screen.queryByRole('button', { name: 'setup.open' })).toBeNull()
  })

  it('shows an error, and no form, when the list fails otherwise', async () => {
    vi.mocked(fetchBreakoutSession).mockRejectedValue(
      new ApiError(503, { detail: 'Unavailable.' })
    )
    render(ui())
    await screen.findByRole('alert')
    expect(screen.queryByRole('button', { name: 'active.close' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'setup.open' })).toBeNull()
  })

  it('keeps the session and a running close when the split leaves the metadata', async () => {
    // Opened from the panel: the list answered no session first.
    announce(null)
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(null)
    const { rerender } = render(ui())
    await screen.findByRole('button', { name: 'setup.open' })
    announce('s1')
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(session)
    rerender(ui())
    const close = await screen.findByRole('button', { name: 'active.close' })

    vi.mocked(closeBreakoutSession).mockReturnValueOnce(new Promise(() => {}))
    fireEvent.click(close)
    await waitFor(() => expect(close.hasAttribute('disabled')).toBe(true))
    // The split leaves the metadata before the close answers: the session stays shown.
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(session)
    announce(null)
    rerender(ui())
    await waitFor(() => expect(fetchBreakoutSession).toHaveBeenCalledTimes(3))
    expect(screen.queryByRole('button', { name: 'setup.open' })).toBeNull()
    expect(
      screen
        .getByRole('button', { name: 'active.close' })
        .hasAttribute('disabled')
    ).toBe(true)
  })

  it('keeps the session with an error when a later refetch fails', async () => {
    announce('s1')
    vi.mocked(fetchBreakoutSession).mockResolvedValueOnce(session)
    render(ui())
    await screen.findByRole('button', { name: 'active.close' })
    vi.mocked(fetchBreakoutSession).mockRejectedValueOnce(
      new ApiError(503, { detail: 'Service unavailable.' })
    )
    await act(async () => {
      focusManager.setFocused(false)
      focusManager.setFocused(true)
    })
    await screen.findByRole('alert')
    expect(screen.getByRole('button', { name: 'active.close' })).toBeTruthy()
  })

  it('shows a failed close and lets the host close again', async () => {
    announce('s1')
    vi.mocked(fetchBreakoutSession).mockResolvedValue(session)
    render(ui())
    const close = await screen.findByRole('button', { name: 'active.close' })
    vi.mocked(closeBreakoutSession).mockRejectedValueOnce(
      new ApiError(503, { detail: 'Service unavailable.' })
    )
    fireEvent.click(close)
    await screen.findByRole('alert')
    await waitFor(() => expect(close.hasAttribute('disabled')).toBe(false))
  })
})
