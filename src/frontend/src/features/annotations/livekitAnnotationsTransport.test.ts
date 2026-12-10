import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ConnectionState,
  DataPacket_Kind,
  RemoteParticipant,
  RoomEvent,
} from 'livekit-client'
import type {
  LiveKitPublishOptions,
  LiveKitRoomLike,
} from '@/features/scratchpad/livekitYjsProvider'
import {
  getStrokeOpacity,
  LiveKitAnnotationsTransport,
} from './livekitAnnotationsTransport'
import {
  ANNOTATIONS_TOPIC,
  POINT_BATCH_INTERVAL_MS,
  STROKE_FADE_MS,
  STROKE_HOLD_MS,
  STROKE_TOTAL_MS,
} from './types'

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Listener = (...args: any[]) => void

class MockRoom implements LiveKitRoomLike {
  public state: ConnectionState = ConnectionState.Connected
  public readonly localParticipant: LiveKitRoomLike['localParticipant']
  public readonly remoteParticipants = new Map<string, { identity: string }>()
  public readonly published: Array<{
    data: Uint8Array
    options?: LiveKitPublishOptions
  }> = []

  private readonly listeners = new Map<RoomEvent, Set<Listener>>()

  constructor(
    network: MockNetwork,
    identity: string,
    canPublishData: boolean = true
  ) {
    this.localParticipant = {
      identity,
      permissions: { canPublishData },
      publishData: async (
        data: Uint8Array<ArrayBuffer>,
        options?: LiveKitPublishOptions
      ) => {
        const copy = new Uint8Array(data)
        this.published.push({ data: copy, options })
        network.deliver(identity, copy, options)
      },
    }
  }

  public on(event: RoomEvent, listener: Listener): this {
    let set = this.listeners.get(event)
    if (!set) {
      set = new Set()
      this.listeners.set(event, set)
    }
    set.add(listener)
    return this
  }

  public off(event: RoomEvent, listener: Listener): this {
    this.listeners.get(event)?.delete(listener)
    return this
  }

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  public emit(event: RoomEvent, ...args: any[]): void {
    this.listeners.get(event)?.forEach((listener) => listener(...args))
  }
}

class MockNetwork {
  private readonly rooms = new Map<string, MockRoom>()

  public join(identity: string, canPublishData = true): MockRoom {
    const room = new MockRoom(this, identity, canPublishData)
    this.rooms.set(identity, room)
    return room
  }

  public deliver(
    fromIdentity: string,
    payload: Uint8Array,
    options?: LiveKitPublishOptions
  ): void {
    this.rooms.forEach((room, identity) => {
      if (identity === fromIdentity) return
      room.emit(
        RoomEvent.DataReceived,
        payload,
        { identity: fromIdentity } as RemoteParticipant,
        DataPacket_Kind.RELIABLE,
        options?.topic
      )
    })
  }
}

describe('LiveKitAnnotationsTransport', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('broadcasts strokes over the annotations topic and delivers them to remote peers', () => {
    vi.useFakeTimers()
    const network = new MockNetwork()
    const aliceRoom = network.join('alice')
    const bobRoom = network.join('bob')

    const alice = new LiveKitAnnotationsTransport(aliceRoom)
    const bob = new LiveKitAnnotationsTransport(bobRoom)
    const onBobUpdate = vi.fn()
    bob.subscribeTrack('TR_screen_1', onBobUpdate)

    const strokeId = alice.startLocalStroke({
      trackSid: 'TR_screen_1',
      point: { x: 0.1, y: 0.2 },
      senderName: 'Alice',
      color: 'hsl(200, 60%, 40%)',
    })
    expect(strokeId).toBeTruthy()

    alice.appendLocalPoint(strokeId!, { x: 0.25, y: 0.35 })
    alice.appendLocalPoint(strokeId!, { x: 0.4, y: 0.5 })
    vi.advanceTimersByTime(POINT_BATCH_INTERVAL_MS + 5)

    alice.appendLocalPoint(strokeId!, { x: 0.6, y: 0.7 })
    alice.endLocalStroke(strokeId!)

    const bobStrokes = bob.getActiveStrokes('TR_screen_1')
    expect(bobStrokes).toHaveLength(1)
    expect(bobStrokes[0].senderName).toBe('Alice')
    expect(bobStrokes[0].isComplete).toBe(true)
    expect(bobStrokes[0].points).toEqual([
      { x: 0.1, y: 0.2 },
      { x: 0.25, y: 0.35 },
      { x: 0.4, y: 0.5 },
      { x: 0.6, y: 0.7 },
    ])
    expect(onBobUpdate).toHaveBeenCalled()
    expect(
      aliceRoom.published.every((p) => p.options?.topic === ANNOTATIONS_TOPIC)
    ).toBe(true)

    alice.destroy()
    bob.destroy()
  })

  it('scopes strokes per trackSid and clears them on clearTrack', () => {
    const network = new MockNetwork()
    const alice = new LiveKitAnnotationsTransport(network.join('alice'))
    const bob = new LiveKitAnnotationsTransport(network.join('bob'))

    const s1 = alice.startLocalStroke({
      trackSid: 'TR_A',
      point: { x: 0.2, y: 0.2 },
      senderName: 'Alice',
      color: '#ff0000',
    })
    const s2 = alice.startLocalStroke({
      trackSid: 'TR_B',
      point: { x: 0.8, y: 0.8 },
      senderName: 'Alice',
      color: '#ff0000',
    })
    alice.endLocalStroke(s1!)
    alice.endLocalStroke(s2!)

    expect(bob.getActiveStrokes('TR_A')).toHaveLength(1)
    expect(bob.getActiveStrokes('TR_B')).toHaveLength(1)

    bob.clearTrack('TR_A')
    expect(bob.getActiveStrokes('TR_A')).toHaveLength(0)
    expect(bob.getActiveStrokes('TR_B')).toHaveLength(1)

    alice.destroy()
    bob.destroy()
  })

  it('fades strokes smoothly after STROKE_HOLD_MS and prunes them after STROKE_TOTAL_MS', () => {
    const network = new MockNetwork()
    const alice = new LiveKitAnnotationsTransport(network.join('alice'))

    const t0 = 10_000
    const strokeId = alice.startLocalStroke({
      trackSid: 'TR_fade',
      point: { x: 0.5, y: 0.5 },
      senderName: 'Alice',
      color: '#00ff00',
      now: t0,
    })
    alice.endLocalStroke(strokeId!, t0)

    const [stroke] = alice.getActiveStrokes('TR_fade', t0)
    expect(getStrokeOpacity(stroke, t0)).toBe(1)
    expect(getStrokeOpacity(stroke, t0 + STROKE_HOLD_MS)).toBe(1)
    expect(
      getStrokeOpacity(stroke, t0 + STROKE_HOLD_MS + STROKE_FADE_MS / 2)
    ).toBeCloseTo(0.5, 4)
    expect(getStrokeOpacity(stroke, t0 + STROKE_TOTAL_MS)).toBe(0)

    // Pruning happens once TTL elapses.
    expect(alice.getActiveStrokes('TR_fade', t0 + STROKE_TOTAL_MS)).toEqual([])

    alice.destroy()
  })

  it('ignores non-annotation topics and respects canPublishData permission', () => {
    const network = new MockNetwork()
    const aliceRoom = network.join('alice')
    const readerRoom = network.join('reader', false)

    const alice = new LiveKitAnnotationsTransport(aliceRoom)
    const reader = new LiveKitAnnotationsTransport(readerRoom)

    // Reader cannot publish local strokes.
    expect(
      reader.startLocalStroke({
        trackSid: 'TR_1',
        point: { x: 0.1, y: 0.1 },
        senderName: 'Reader',
        color: '#000',
      })
    ).toBeNull()
    expect(readerRoom.published).toHaveLength(0)

    // Reader still receives remote strokes.
    const strokeId = alice.startLocalStroke({
      trackSid: 'TR_1',
      point: { x: 0.3, y: 0.4 },
      senderName: 'Alice',
      color: '#123456',
    })
    alice.endLocalStroke(strokeId!)
    expect(reader.getActiveStrokes('TR_1')).toHaveLength(1)

    // Other topics are safely ignored even if payload is binary garbage.
    expect(() => {
      readerRoom.emit(
        RoomEvent.DataReceived,
        new Uint8Array([0, 255, 128]),
        { identity: 'alice' } as RemoteParticipant,
        DataPacket_Kind.RELIABLE,
        'meet-scratchpad'
      )
    }).not.toThrow()

    alice.destroy()
    reader.destroy()
  })
})
