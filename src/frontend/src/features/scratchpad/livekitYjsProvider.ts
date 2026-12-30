import * as Y from 'yjs'
import {
  Awareness,
  applyAwarenessUpdate,
  encodeAwarenessUpdate,
  removeAwarenessStates,
} from 'y-protocols/awareness'
import * as encoding from 'lib0/encoding'
import * as decoding from 'lib0/decoding'
import {
  ConnectionState,
  DataPacket_Kind,
  RemoteParticipant,
  RoomEvent,
} from 'livekit-client'

export const SCRATCHPAD_TOPIC = 'meet-scratchpad'
export const REMOTE_ORIGIN = 'livekit-scratchpad-remote'

// Stay safely below LiveKit's ~15 KiB reliable data packet limit.
export const MAX_PACKET_BYTES = 12 * 1024

const CHUNK_TTL_MS = 30_000
const SYNC_RETRY_DELAY_MS = 800
const LARGE_ROOM_THRESHOLD = 10
const LARGE_ROOM_RESPONDER_COUNT = 3

const MSG_SYNC_STEP1 = 0
const MSG_SYNC_STEP2 = 1
const MSG_DOC_UPDATE = 2
const MSG_AWARENESS_UPDATE = 3
const MSG_CHUNK = 4

export type ScratchpadUser = {
  identity: string
  name: string
  color: string
  colorLight: string
}

export type LiveKitPublishOptions = {
  reliable?: boolean
  destinationIdentities?: string[]
  topic?: string
}

export interface LiveKitRoomLike {
  state: ConnectionState
  localParticipant: {
    identity: string
    permissions?: {
      canPublishData?: boolean
    }
    publishData: (
      data: Uint8Array<ArrayBuffer>,
      options?: LiveKitPublishOptions
    ) => Promise<void>
  }
  remoteParticipants: Map<string, { identity: string }>
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  on: (event: RoomEvent, listener: (...args: any[]) => void) => unknown
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  off: (event: RoomEvent, listener: (...args: any[]) => void) => unknown
}

type PendingTransfer = {
  totalChunks: number
  receivedCount: number
  chunks: Array<Uint8Array | undefined>
  createdAt: number
}

const isNonEmptyYjsUpdate = (update: Uint8Array): boolean => {
  // An empty Yjs update encoded via encodeStateAsUpdate is 2 zero bytes ([0, 0]).
  return update.byteLength > 2
}

export const buildColorLight = (color: string): string =>
  `color-mix(in srgb, ${color} 22%, transparent)`

export class LiveKitYjsProvider {
  public readonly doc: Y.Doc
  public readonly awareness: Awareness

  private readonly room: LiveKitRoomLike
  private readonly onRemoteDocUpdate?: () => void
  private readonly identityToClientIds = new Map<string, Set<number>>()
  private readonly pendingTransfers = new Map<string, PendingTransfer>()
  private nextTransferId = 1
  private syncRetryTimer: ReturnType<typeof setTimeout> | null = null
  private hasReceivedSyncResponse = false
  private destroyed = false

  constructor(options: {
    room: LiveKitRoomLike
    doc: Y.Doc
    awareness: Awareness
    onRemoteDocUpdate?: () => void
  }) {
    this.room = options.room
    this.doc = options.doc
    this.awareness = options.awareness
    this.onRemoteDocUpdate = options.onRemoteDocUpdate

    this.doc.on('update', this.handleLocalDocUpdate)
    this.awareness.on('update', this.handleLocalAwarenessUpdate)

    this.room.on(RoomEvent.DataReceived, this.handleDataReceived)
    this.room.on(RoomEvent.Connected, this.handleConnected)
    this.room.on(RoomEvent.Reconnected, this.handleConnected)
    this.room.on(
      RoomEvent.ParticipantDisconnected,
      this.handleParticipantDisconnected
    )

    if (this.room.state === ConnectionState.Connected) {
      this.handleConnected()
    }
  }

  public canPublishData(): boolean {
    return this.room.localParticipant?.permissions?.canPublishData ?? true
  }

  public setLocalUser(user: ScratchpadUser): void {
    this.awareness.setLocalStateField('user', user)
  }

  public clearLocalCursor(): void {
    if (this.destroyed) return
    const current = this.awareness.getLocalState()
    if (current?.cursor != null) {
      this.awareness.setLocalStateField('cursor', null)
    }
  }

  public requestSync(): void {
    if (this.destroyed || this.room.state !== ConnectionState.Connected) return
    this.sendSyncStep1()
    this.broadcastLocalAwareness()
  }

  public destroy(): void {
    if (this.destroyed) return
    this.destroyed = true

    if (this.syncRetryTimer) {
      clearTimeout(this.syncRetryTimer)
      this.syncRetryTimer = null
    }

    // Inform peers that our local awareness state is gone before detaching listeners.
    removeAwarenessStates(this.awareness, [this.doc.clientID], 'local')

    this.doc.off('update', this.handleLocalDocUpdate)
    this.awareness.off('update', this.handleLocalAwarenessUpdate)

    this.room.off(RoomEvent.DataReceived, this.handleDataReceived)
    this.room.off(RoomEvent.Connected, this.handleConnected)
    this.room.off(RoomEvent.Reconnected, this.handleConnected)
    this.room.off(
      RoomEvent.ParticipantDisconnected,
      this.handleParticipantDisconnected
    )

    this.identityToClientIds.clear()
    this.pendingTransfers.clear()
  }

  private readonly handleConnected = (): void => {
    if (this.destroyed) return
    this.hasReceivedSyncResponse = false
    this.sendSyncStep1()
    this.broadcastLocalAwareness()

    if (this.syncRetryTimer) {
      clearTimeout(this.syncRetryTimer)
    }
    this.syncRetryTimer = setTimeout(() => {
      this.syncRetryTimer = null
      if (
        !this.destroyed &&
        !this.hasReceivedSyncResponse &&
        this.room.state === ConnectionState.Connected &&
        this.room.remoteParticipants.size > 0
      ) {
        this.sendSyncStep1()
      }
    }, SYNC_RETRY_DELAY_MS)
  }

  private readonly handleLocalDocUpdate = (
    update: Uint8Array,
    origin: unknown
  ): void => {
    if (this.destroyed || origin === REMOTE_ORIGIN) return
    if (this.room.state !== ConnectionState.Connected) return

    const encoder = encoding.createEncoder()
    encoding.writeVarUint(encoder, MSG_DOC_UPDATE)
    encoding.writeVarUint8Array(encoder, update)
    this.publishFramed(encoding.toUint8Array(encoder), { reliable: true })
  }

  private readonly handleLocalAwarenessUpdate = (
    changes: { added: number[]; updated: number[]; removed: number[] },
    origin: unknown
  ): void => {
    if (origin === REMOTE_ORIGIN) return
    if (this.room.state !== ConnectionState.Connected) return

    const changedClients = [
      ...changes.added,
      ...changes.updated,
      ...changes.removed,
    ]
    if (changedClients.length === 0) return

    const encoded = encodeAwarenessUpdate(this.awareness, changedClients)
    const encoder = encoding.createEncoder()
    encoding.writeVarUint(encoder, MSG_AWARENESS_UPDATE)
    encoding.writeVarUint8Array(encoder, encoded)
    this.publishFramed(encoding.toUint8Array(encoder), { reliable: true })
  }

  private readonly handleParticipantDisconnected = (
    participant: RemoteParticipant
  ): void => {
    const identity = participant?.identity
    if (!identity) return

    const clientIds = this.identityToClientIds.get(identity)
    if (clientIds && clientIds.size > 0) {
      removeAwarenessStates(
        this.awareness,
        Array.from(clientIds),
        REMOTE_ORIGIN
      )
      this.identityToClientIds.delete(identity)
    }

    for (const key of this.pendingTransfers.keys()) {
      if (key.startsWith(`${identity}:`)) {
        this.pendingTransfers.delete(key)
      }
    }
  }

  private readonly handleDataReceived = (
    payload: Uint8Array,
    participant?: RemoteParticipant,
    _kind?: DataPacket_Kind,
    topic?: string
  ): void => {
    if (this.destroyed || topic !== SCRATCHPAD_TOPIC) return
    if (!payload || payload.byteLength === 0) return

    const senderIdentity = participant?.identity
    if (
      senderIdentity &&
      senderIdentity === this.room.localParticipant.identity
    ) {
      return
    }

    try {
      this.processMessage(payload, senderIdentity)
    } catch (error) {
      console.warn('[Scratchpad] Failed to process sync packet:', error)
    }
  }

  private processMessage(payload: Uint8Array, senderIdentity?: string): void {
    const decoder = decoding.createDecoder(payload)
    const messageType = decoding.readVarUint(decoder)

    switch (messageType) {
      case MSG_CHUNK: {
        this.handleChunk(decoder, senderIdentity ?? 'unknown')
        break
      }
      case MSG_SYNC_STEP1: {
        const remoteStateVector = decoding.readVarUint8Array(decoder)
        if (!senderIdentity) break
        this.handleSyncStep1(remoteStateVector, senderIdentity)
        break
      }
      case MSG_SYNC_STEP2: {
        const update = decoding.readVarUint8Array(decoder)
        this.hasReceivedSyncResponse = true
        if (isNonEmptyYjsUpdate(update)) {
          Y.applyUpdate(this.doc, update, REMOTE_ORIGIN)
          this.onRemoteDocUpdate?.()
        }
        break
      }
      case MSG_DOC_UPDATE: {
        const update = decoding.readVarUint8Array(decoder)
        if (update.byteLength > 0) {
          Y.applyUpdate(this.doc, update, REMOTE_ORIGIN)
          this.onRemoteDocUpdate?.()
        }
        break
      }
      case MSG_AWARENESS_UPDATE: {
        const awarenessUpdate = decoding.readVarUint8Array(decoder)
        if (senderIdentity) {
          this.trackAwarenessClients(senderIdentity, awarenessUpdate)
        }
        applyAwarenessUpdate(this.awareness, awarenessUpdate, REMOTE_ORIGIN)
        break
      }
      default:
        break
    }
  }

  private handleChunk(decoder: decoding.Decoder, senderIdentity: string): void {
    const transferId = decoding.readUint32(decoder)
    const chunkIndex = decoding.readVarUint(decoder)
    const totalChunks = decoding.readVarUint(decoder)
    const chunkBytes = decoding.readVarUint8Array(decoder)

    if (totalChunks === 0 || chunkIndex >= totalChunks) return

    this.pruneExpiredTransfers()

    const key = `${senderIdentity}:${transferId}`
    let transfer = this.pendingTransfers.get(key)
    if (!transfer || transfer.totalChunks !== totalChunks) {
      transfer = {
        totalChunks,
        receivedCount: 0,
        chunks: new Array<Uint8Array | undefined>(totalChunks),
        createdAt: Date.now(),
      }
      this.pendingTransfers.set(key, transfer)
    }

    if (!transfer.chunks[chunkIndex]) {
      transfer.chunks[chunkIndex] = chunkBytes
      transfer.receivedCount += 1
    }

    if (transfer.receivedCount === transfer.totalChunks) {
      this.pendingTransfers.delete(key)
      let totalLength = 0
      for (const part of transfer.chunks) {
        totalLength += part ? part.byteLength : 0
      }
      const assembled = new Uint8Array(totalLength)
      let offset = 0
      for (const part of transfer.chunks) {
        if (part) {
          assembled.set(part, offset)
          offset += part.byteLength
        }
      }
      this.processMessage(assembled, senderIdentity)
    }
  }

  private handleSyncStep1(
    remoteStateVector: Uint8Array,
    requesterIdentity: string
  ): void {
    if (this.shouldRespondToSync(requesterIdentity)) {
      const diff = Y.encodeStateAsUpdate(this.doc, remoteStateVector)
      if (isNonEmptyYjsUpdate(diff)) {
        const encoder = encoding.createEncoder()
        encoding.writeVarUint(encoder, MSG_SYNC_STEP2)
        encoding.writeVarUint8Array(encoder, diff)
        this.publishFramed(encoding.toUint8Array(encoder), {
          reliable: true,
          destinationIdentities: [requesterIdentity],
        })
      }
    }

    // Always share our current awareness state with the joining participant so they
    // immediately see active cursors and collaborator badges.
    this.sendLocalAwarenessTo(requesterIdentity)
  }

  private shouldRespondToSync(requesterIdentity: string): boolean {
    if (this.room.remoteParticipants.size <= LARGE_ROOM_THRESHOLD) {
      return true
    }
    const localIdentity = this.room.localParticipant.identity
    const candidates = [localIdentity]
    this.room.remoteParticipants.forEach((p) => {
      if (p.identity !== requesterIdentity && p.identity !== localIdentity) {
        candidates.push(p.identity)
      }
    })
    candidates.sort((a, b) => a.localeCompare(b))
    const rank = candidates.indexOf(localIdentity)
    return rank >= 0 && rank < LARGE_ROOM_RESPONDER_COUNT
  }

  private sendSyncStep1(): void {
    const stateVector = Y.encodeStateVector(this.doc)
    const encoder = encoding.createEncoder()
    encoding.writeVarUint(encoder, MSG_SYNC_STEP1)
    encoding.writeVarUint8Array(encoder, stateVector)
    this.publishFramed(encoding.toUint8Array(encoder), { reliable: true })
  }

  private broadcastLocalAwareness(): void {
    if (!this.awareness.getLocalState()) return
    const encoded = encodeAwarenessUpdate(this.awareness, [this.doc.clientID])
    const encoder = encoding.createEncoder()
    encoding.writeVarUint(encoder, MSG_AWARENESS_UPDATE)
    encoding.writeVarUint8Array(encoder, encoded)
    this.publishFramed(encoding.toUint8Array(encoder), { reliable: true })
  }

  private sendLocalAwarenessTo(destinationIdentity: string): void {
    if (!this.awareness.getLocalState()) return
    const encoded = encodeAwarenessUpdate(this.awareness, [this.doc.clientID])
    const encoder = encoding.createEncoder()
    encoding.writeVarUint(encoder, MSG_AWARENESS_UPDATE)
    encoding.writeVarUint8Array(encoder, encoded)
    this.publishFramed(encoding.toUint8Array(encoder), {
      reliable: true,
      destinationIdentities: [destinationIdentity],
    })
  }

  private trackAwarenessClients(
    senderIdentity: string,
    awarenessUpdate: Uint8Array
  ): void {
    try {
      const decoder = decoding.createDecoder(awarenessUpdate)
      const len = decoding.readVarUint(decoder)
      let set = this.identityToClientIds.get(senderIdentity)
      if (!set) {
        set = new Set<number>()
        this.identityToClientIds.set(senderIdentity, set)
      }
      for (let i = 0; i < len; i++) {
        const clientID = decoding.readVarUint(decoder)
        decoding.readVarUint(decoder) // clock
        decoding.readVarString(decoder) // JSON state
        if (clientID !== this.doc.clientID) {
          set.add(clientID)
        }
      }
    } catch {
      // Malformed awareness payload will be ignored by applyAwarenessUpdate.
    }
  }

  private pruneExpiredTransfers(): void {
    const now = Date.now()
    for (const [key, transfer] of this.pendingTransfers.entries()) {
      if (now - transfer.createdAt > CHUNK_TTL_MS) {
        this.pendingTransfers.delete(key)
      }
    }
  }

  private publishFramed(
    payload: Uint8Array,
    options: Omit<LiveKitPublishOptions, 'topic'>
  ): void {
    if (!this.canPublishData()) return

    if (payload.byteLength <= MAX_PACKET_BYTES) {
      const data = new Uint8Array(payload)
      void this.room.localParticipant
        .publishData(data, {
          ...options,
          topic: SCRATCHPAD_TOPIC,
        })
        .catch((error) => {
          console.warn('[Scratchpad] Failed to publish data:', error)
        })
      return
    }

    // Split large payloads (e.g. full state sync for long notes) into chunks.
    const chunkBodyLimit = MAX_PACKET_BYTES - 32
    const totalChunks = Math.ceil(payload.byteLength / chunkBodyLimit)
    const transferId = this.nextTransferId++

    for (let index = 0; index < totalChunks; index++) {
      const start = index * chunkBodyLimit
      const end = Math.min(start + chunkBodyLimit, payload.byteLength)
      const slice = payload.subarray(start, end)

      const encoder = encoding.createEncoder()
      encoding.writeVarUint(encoder, MSG_CHUNK)
      encoding.writeUint32(encoder, transferId)
      encoding.writeVarUint(encoder, index)
      encoding.writeVarUint(encoder, totalChunks)
      encoding.writeVarUint8Array(encoder, slice)

      const chunkPacket = new Uint8Array(encoding.toUint8Array(encoder))
      void this.room.localParticipant
        .publishData(chunkPacket, {
          ...options,
          reliable: true,
          topic: SCRATCHPAD_TOPIC,
        })
        .catch((error) => {
          console.warn('[Scratchpad] Failed to publish data chunk:', error)
        })
    }
  }
}
