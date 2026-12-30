import { describe, expect, it, vi } from 'vitest'
import * as Y from 'yjs'
import { Awareness } from 'y-protocols/awareness'
import {
  ConnectionState,
  DataPacket_Kind,
  RemoteParticipant,
  RoomEvent,
} from 'livekit-client'
import {
  LiveKitYjsProvider,
  MAX_PACKET_BYTES,
  SCRATCHPAD_TOPIC,
  type LiveKitPublishOptions,
  type LiveKitRoomLike,
} from './livekitYjsProvider'

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Listener = (...args: any[]) => void

class MockLiveKitRoom implements LiveKitRoomLike {
  public state: ConnectionState = ConnectionState.Connected
  public readonly localParticipant: LiveKitRoomLike['localParticipant']
  public readonly remoteParticipants = new Map<string, { identity: string }>()
  public readonly publishedPackets: Array<{
    data: Uint8Array
    options?: LiveKitPublishOptions
  }> = []

  private readonly listeners = new Map<RoomEvent, Set<Listener>>()
  private readonly network: MockLiveKitNetwork
  private canPublish: boolean

  constructor(
    network: MockLiveKitNetwork,
    identity: string,
    options?: { canPublishData?: boolean; state?: ConnectionState }
  ) {
    this.network = network
    this.canPublish = options?.canPublishData ?? true
    this.state = options?.state ?? ConnectionState.Connected

    this.localParticipant = {
      identity,
      permissions: {
        get canPublishData() {
          return roomRef.canPublish
        },
      },
      publishData: async (
        data: Uint8Array,
        publishOptions?: LiveKitPublishOptions
      ) => {
        const copy = new Uint8Array(data)
        this.publishedPackets.push({ data: copy, options: publishOptions })
        this.network.deliver(identity, copy, publishOptions)
      },
    }
    // eslint-disable-next-line @typescript-eslint/no-this-alias
    const roomRef = this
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

class MockLiveKitNetwork {
  private readonly rooms = new Map<string, MockLiveKitRoom>()

  public join(
    identity: string,
    options?: { canPublishData?: boolean }
  ): MockLiveKitRoom {
    const room = new MockLiveKitRoom(this, identity, options)
    this.rooms.forEach((existing, existingId) => {
      existing.remoteParticipants.set(identity, { identity })
      room.remoteParticipants.set(existingId, { identity: existingId })
    })
    this.rooms.set(identity, room)
    return room
  }

  public disconnect(identity: string): void {
    const leaving = this.rooms.get(identity)
    if (!leaving) return
    leaving.state = ConnectionState.Disconnected
    this.rooms.delete(identity)
    this.rooms.forEach((other) => {
      other.remoteParticipants.delete(identity)
      other.emit(RoomEvent.ParticipantDisconnected, {
        identity,
      } as RemoteParticipant)
    })
  }

  public deliver(
    fromIdentity: string,
    payload: Uint8Array,
    options?: LiveKitPublishOptions
  ): void {
    const targets = options?.destinationIdentities
    this.rooms.forEach((room, identity) => {
      if (identity === fromIdentity) return
      if (targets && !targets.includes(identity)) return
      if (room.state !== ConnectionState.Connected) return
      room.emit(
        RoomEvent.DataReceived,
        payload,
        { identity: fromIdentity } as RemoteParticipant,
        options?.reliable === false
          ? DataPacket_Kind.LOSSY
          : DataPacket_Kind.RELIABLE,
        options?.topic
      )
    })
  }
}

const createPeer = (
  network: MockLiveKitNetwork,
  identity: string,
  options?: {
    canPublishData?: boolean
    onRemoteDocUpdate?: () => void
  }
) => {
  const room = network.join(identity, {
    canPublishData: options?.canPublishData,
  })
  const doc = new Y.Doc()
  const yText = doc.getText('scratchpad')
  const awareness = new Awareness(doc)
  const provider = new LiveKitYjsProvider({
    room,
    doc,
    awareness,
    onRemoteDocUpdate: options?.onRemoteDocUpdate,
  })
  return { room, doc, yText, awareness, provider }
}

describe('LiveKitYjsProvider', () => {
  it('synchronizes real-time edits between two participants', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    const bob = createPeer(network, 'bob')

    alice.yText.insert(0, '# Agenda\n- Item 1')
    expect(bob.yText.toString()).toBe('# Agenda\n- Item 1')

    bob.yText.insert(bob.yText.length, '\n- Item 2')
    expect(alice.yText.toString()).toBe('# Agenda\n- Item 1\n- Item 2')

    // All packets must be scoped to the scratchpad topic.
    expect(
      alice.room.publishedPackets.every(
        (p) => p.options?.topic === SCRATCHPAD_TOPIC
      )
    ).toBe(true)

    alice.provider.destroy()
    bob.provider.destroy()
  })

  it('converges concurrent edits without losing text', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    const bob = createPeer(network, 'bob')

    alice.yText.insert(0, 'Hello ')
    expect(bob.yText.toString()).toBe('Hello ')

    // Simulate simultaneous offline/partitioned edits before reconnecting.
    alice.room.state = ConnectionState.Reconnecting
    bob.room.state = ConnectionState.Reconnecting

    alice.yText.insert(alice.yText.length, 'Alice')
    bob.yText.insert(bob.yText.length, 'Bob')

    alice.room.state = ConnectionState.Connected
    bob.room.state = ConnectionState.Connected
    alice.room.emit(RoomEvent.Reconnected)
    bob.room.emit(RoomEvent.Reconnected)

    expect(alice.yText.toString()).toBe(bob.yText.toString())
    expect(alice.yText.toString()).toContain('Alice')
    expect(alice.yText.toString()).toContain('Bob')

    alice.provider.destroy()
    bob.provider.destroy()
  })

  it('syncs existing document state and awareness to late joiners', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    alice.provider.setLocalUser({
      identity: 'alice',
      name: 'Alice',
      color: 'hsl(200, 60%, 40%)',
      colorLight: 'color-mix(in srgb, hsl(200, 60%, 40%) 22%, transparent)',
    })
    alice.yText.insert(0, 'Notes written before Charlie joined')

    const onRemoteUpdate = vi.fn()
    const charlie = createPeer(network, 'charlie', {
      onRemoteDocUpdate: onRemoteUpdate,
    })

    expect(charlie.yText.toString()).toBe('Notes written before Charlie joined')
    expect(onRemoteUpdate).toHaveBeenCalledTimes(1)

    const aliceAwareness = charlie.awareness.getStates().get(alice.doc.clientID)
    expect(aliceAwareness?.user?.name).toBe('Alice')

    alice.provider.destroy()
    charlie.provider.destroy()
  })

  it('chunks and reassembles payloads larger than MAX_PACKET_BYTES', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    const largeContent = 'Line of meeting notes for chunking test.\n'.repeat(
      1200
    )
    expect(largeContent.length).toBeGreaterThan(MAX_PACKET_BYTES * 3)

    alice.yText.insert(0, largeContent)

    const bob = createPeer(network, 'bob')
    expect(bob.yText.toString()).toBe(largeContent)
    expect(
      alice.room.publishedPackets.every(
        (p) => p.data.byteLength <= MAX_PACKET_BYTES
      )
    ).toBe(true)

    alice.provider.destroy()
    bob.provider.destroy()
  })

  it('syncs cursors via awareness and removes ghost cursors on disconnect', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    const bob = createPeer(network, 'bob')

    alice.provider.setLocalUser({
      identity: 'alice',
      name: 'Alice',
      color: 'hsl(120, 60%, 40%)',
      colorLight: 'color-mix(in srgb, hsl(120, 60%, 40%) 22%, transparent)',
    })
    alice.awareness.setLocalStateField('cursor', { anchor: 0, head: 0 })

    expect(bob.awareness.getStates().get(alice.doc.clientID)?.user?.name).toBe(
      'Alice'
    )
    expect(
      bob.awareness.getStates().get(alice.doc.clientID)?.cursor
    ).toBeDefined()

    network.disconnect('alice')

    expect(bob.awareness.getStates().has(alice.doc.clientID)).toBe(false)

    alice.provider.destroy()
    bob.provider.destroy()
  })

  it('ignores data packets from other topics', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    const invalidBytes = new Uint8Array([255, 254, 253])

    expect(() => {
      alice.room.emit(
        RoomEvent.DataReceived,
        invalidBytes,
        { identity: 'bob' } as RemoteParticipant,
        DataPacket_Kind.RELIABLE,
        undefined
      )
      alice.room.emit(
        RoomEvent.DataReceived,
        invalidBytes,
        { identity: 'bob' } as RemoteParticipant,
        DataPacket_Kind.RELIABLE,
        'some-other-topic'
      )
    }).not.toThrow()

    alice.provider.destroy()
  })

  it('prevents publishing when canPublishData is false while still receiving updates', () => {
    const network = new MockLiveKitNetwork()
    const alice = createPeer(network, 'alice')
    const reader = createPeer(network, 'reader', { canPublishData: false })

    expect(reader.provider.canPublishData()).toBe(false)
    expect(reader.room.publishedPackets).toHaveLength(0)

    alice.yText.insert(0, 'Host announcement')
    expect(reader.yText.toString()).toBe('Host announcement')

    reader.yText.insert(0, 'Local ignored edit ')
    expect(reader.room.publishedPackets).toHaveLength(0)
    expect(alice.yText.toString()).toBe('Host announcement')

    alice.provider.destroy()
    reader.provider.destroy()
  })

  it('fires onRemoteDocUpdate only for remote edits, not local edits', () => {
    const network = new MockLiveKitNetwork()
    const aliceCallback = vi.fn()
    const bobCallback = vi.fn()

    const alice = createPeer(network, 'alice', {
      onRemoteDocUpdate: aliceCallback,
    })
    const bob = createPeer(network, 'bob', {
      onRemoteDocUpdate: bobCallback,
    })

    alice.yText.insert(0, 'Local text')
    expect(aliceCallback).not.toHaveBeenCalled()
    expect(bobCallback).toHaveBeenCalledTimes(1)

    alice.provider.destroy()
    bob.provider.destroy()
  })
})
