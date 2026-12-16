import {
  ConnectionState,
  DataPacket_Kind,
  RemoteParticipant,
  RoomEvent,
} from 'livekit-client'
import type { LiveKitRoomLike } from '@/features/scratchpad/livekitYjsProvider'
import {
  ANNOTATIONS_TOPIC,
  MIN_POINT_DISTANCE_SQ,
  POINT_BATCH_INTERVAL_MS,
  STROKE_FADE_MS,
  STROKE_HOLD_MS,
  STROKE_TOTAL_MS,
  type AnnotationPacket,
  type AnnotationStroke,
  type NormalizedPoint,
} from './types'

type TrackListener = () => void

type OutgoingBuffer = {
  strokeId: string
  trackSid: string
  points: Array<[number, number]>
  lastPoint: NormalizedPoint
  flushTimer: ReturnType<typeof setTimeout> | null
}

const textEncoder = new TextEncoder()
const textDecoder = new TextDecoder()

export const getStrokeOpacity = (
  stroke: Pick<AnnotationStroke, 'isComplete' | 'updatedAt'>,
  now: number
): number => {
  // While the user is actively dragging a stroke, keep it fully visible unless
  // it went stale (e.g., lost end packet).
  const age = now - stroke.updatedAt
  if (age <= STROKE_HOLD_MS) return 1
  if (age >= STROKE_TOTAL_MS) return 0
  return 1 - (age - STROKE_HOLD_MS) / STROKE_FADE_MS
}

const isPointPair = (pair: unknown): pair is [number, number] =>
  Array.isArray(pair) &&
  pair.length === 2 &&
  typeof pair[0] === 'number' &&
  typeof pair[1] === 'number'

export class LiveKitAnnotationsTransport {
  private readonly room: LiveKitRoomLike
  private readonly strokesByTrack = new Map<
    string,
    Map<string, AnnotationStroke>
  >()
  private readonly listenersByTrack = new Map<string, Set<TrackListener>>()
  private readonly outgoingBuffers = new Map<string, OutgoingBuffer>()
  private nextStrokeSeq = 1
  private destroyed = false

  constructor(room: LiveKitRoomLike) {
    this.room = room
    this.room.on(RoomEvent.DataReceived, this.handleDataReceived)
  }

  public canPublishData(): boolean {
    return this.room.localParticipant?.permissions?.canPublishData ?? true
  }

  public subscribeTrack(trackSid: string, listener: TrackListener): () => void {
    let set = this.listenersByTrack.get(trackSid)
    if (!set) {
      set = new Set()
      this.listenersByTrack.set(trackSid, set)
    }
    set.add(listener)
    return () => {
      set.delete(listener)
      if (set.size === 0) {
        this.listenersByTrack.delete(trackSid)
      }
    }
  }

  public getActiveStrokes(
    trackSid: string,
    now: number = Date.now()
  ): AnnotationStroke[] {
    const trackMap = this.strokesByTrack.get(trackSid)
    if (!trackMap || trackMap.size === 0) return []

    const active: AnnotationStroke[] = []
    for (const [strokeId, stroke] of trackMap.entries()) {
      if (now - stroke.updatedAt >= STROKE_TOTAL_MS) {
        trackMap.delete(strokeId)
      } else {
        active.push(stroke)
      }
    }
    if (trackMap.size === 0) {
      this.strokesByTrack.delete(trackSid)
    }
    return active
  }

  public clearTrack(trackSid: string): void {
    for (const [strokeId, buffer] of this.outgoingBuffers.entries()) {
      if (buffer.trackSid === trackSid) {
        if (buffer.flushTimer) clearTimeout(buffer.flushTimer)
        this.outgoingBuffers.delete(strokeId)
      }
    }
    if (this.strokesByTrack.delete(trackSid)) {
      this.notifyTrack(trackSid)
    }
  }

  public startLocalStroke(options: {
    trackSid: string
    point: NormalizedPoint
    senderName: string
    color: string
    now?: number
  }): string | null {
    if (this.destroyed || !this.canPublishData()) return null
    const now = options.now ?? Date.now()
    const identity = this.room.localParticipant.identity || 'local'
    const strokeId = `${identity}:${this.nextStrokeSeq++}:${now}`

    const stroke: AnnotationStroke = {
      id: strokeId,
      trackSid: options.trackSid,
      senderIdentity: identity,
      senderName: options.senderName,
      color: options.color,
      points: [options.point],
      isComplete: false,
      updatedAt: now,
    }

    this.getOrCreateTrackMap(options.trackSid).set(strokeId, stroke)
    this.outgoingBuffers.set(strokeId, {
      strokeId,
      trackSid: options.trackSid,
      points: [],
      lastPoint: options.point,
      flushTimer: null,
    })

    this.publishPacket({
      type: 'start',
      strokeId,
      trackSid: options.trackSid,
      senderName: options.senderName,
      color: options.color,
      point: [options.point.x, options.point.y],
    })
    this.notifyTrack(options.trackSid)
    return strokeId
  }

  public appendLocalPoint(
    strokeId: string,
    point: NormalizedPoint,
    now: number = Date.now()
  ): void {
    if (this.destroyed) return
    const buffer = this.outgoingBuffers.get(strokeId)
    if (!buffer) return

    const dx = point.x - buffer.lastPoint.x
    const dy = point.y - buffer.lastPoint.y
    if (dx * dx + dy * dy < MIN_POINT_DISTANCE_SQ) return

    buffer.lastPoint = point
    buffer.points.push([point.x, point.y])

    const stroke = this.strokesByTrack.get(buffer.trackSid)?.get(strokeId)
    if (stroke) {
      stroke.points.push(point)
      stroke.updatedAt = now
      this.notifyTrack(buffer.trackSid)
    }

    if (!buffer.flushTimer) {
      buffer.flushTimer = setTimeout(() => {
        this.flushBuffer(strokeId)
      }, POINT_BATCH_INTERVAL_MS)
    }
  }

  public endLocalStroke(strokeId: string, now: number = Date.now()): void {
    if (this.destroyed) return
    const buffer = this.outgoingBuffers.get(strokeId)
    if (!buffer) return

    if (buffer.flushTimer) {
      clearTimeout(buffer.flushTimer)
      buffer.flushTimer = null
    }

    const remainingPoints = buffer.points.length > 0 ? buffer.points : undefined
    this.outgoingBuffers.delete(strokeId)

    const stroke = this.strokesByTrack.get(buffer.trackSid)?.get(strokeId)
    if (stroke) {
      stroke.isComplete = true
      stroke.updatedAt = now
      this.notifyTrack(buffer.trackSid)
    }

    this.publishPacket({
      type: 'end',
      strokeId,
      trackSid: buffer.trackSid,
      ...(remainingPoints ? { points: remainingPoints } : {}),
    })
  }

  public destroy(): void {
    if (this.destroyed) return
    this.destroyed = true
    this.room.off(RoomEvent.DataReceived, this.handleDataReceived)

    for (const buffer of this.outgoingBuffers.values()) {
      if (buffer.flushTimer) clearTimeout(buffer.flushTimer)
    }
    this.outgoingBuffers.clear()
    this.strokesByTrack.clear()
    this.listenersByTrack.clear()
  }

  private flushBuffer(strokeId: string): void {
    const buffer = this.outgoingBuffers.get(strokeId)
    if (!buffer) return
    buffer.flushTimer = null
    if (buffer.points.length === 0) return

    const batch = buffer.points
    buffer.points = []

    this.publishPacket({
      type: 'points',
      strokeId: buffer.strokeId,
      trackSid: buffer.trackSid,
      points: batch,
    })
  }

  private publishPacket(packet: AnnotationPacket): void {
    if (
      this.destroyed ||
      !this.canPublishData() ||
      this.room.state !== ConnectionState.Connected
    ) {
      return
    }
    const payload = new Uint8Array(textEncoder.encode(JSON.stringify(packet)))
    void this.room.localParticipant
      .publishData(payload, {
        reliable: true,
        topic: ANNOTATIONS_TOPIC,
      })
      .catch((error) => {
        console.warn('[Annotations] Failed to publish packet:', error)
      })
  }

  private readonly handleDataReceived = (
    payload: Uint8Array,
    participant?: RemoteParticipant,
    _kind?: DataPacket_Kind,
    topic?: string
  ): void => {
    if (this.destroyed || topic !== ANNOTATIONS_TOPIC) return
    if (!payload || payload.byteLength === 0) return

    const senderIdentity = participant?.identity
    if (
      senderIdentity &&
      senderIdentity === this.room.localParticipant.identity
    ) {
      return
    }

    const packet = this.decodePacket(payload)
    if (!packet) return

    const now = Date.now()
    switch (packet.type) {
      case 'start':
        this.handleStartPacket(packet, participant, senderIdentity, now)
        break
      case 'points':
        this.handlePointsPacket(packet, now)
        break
      case 'end':
        this.handleEndPacket(packet, now)
        break
    }
  }

  private decodePacket(payload: Uint8Array): AnnotationPacket | null {
    try {
      const packet = JSON.parse(
        textDecoder.decode(payload)
      ) as AnnotationPacket | null
      if (!packet || typeof packet.trackSid !== 'string' || !packet.strokeId) {
        return null
      }
      return packet
    } catch {
      return null
    }
  }

  private handleStartPacket(
    packet: Extract<AnnotationPacket, { type: 'start' }>,
    participant: RemoteParticipant | undefined,
    senderIdentity: string | undefined,
    now: number
  ): void {
    if (!isPointPair(packet.point)) return
    const [x, y] = packet.point
    const stroke: AnnotationStroke = {
      id: packet.strokeId,
      trackSid: packet.trackSid,
      senderIdentity: senderIdentity || 'remote',
      senderName:
        packet.senderName || participant?.name || senderIdentity || '',
      color: packet.color || 'rgb(87, 44, 216)',
      points: [{ x, y }],
      isComplete: false,
      updatedAt: now,
    }
    this.getOrCreateTrackMap(packet.trackSid).set(packet.strokeId, stroke)
    this.notifyTrack(packet.trackSid)
  }

  private handlePointsPacket(
    packet: Extract<AnnotationPacket, { type: 'points' }>,
    now: number
  ): void {
    const stroke = this.strokesByTrack
      .get(packet.trackSid)
      ?.get(packet.strokeId)
    if (!stroke || !Array.isArray(packet.points)) return
    this.appendRemotePoints(stroke, packet.points)
    stroke.updatedAt = now
    this.notifyTrack(packet.trackSid)
  }

  private handleEndPacket(
    packet: Extract<AnnotationPacket, { type: 'end' }>,
    now: number
  ): void {
    const stroke = this.strokesByTrack
      .get(packet.trackSid)
      ?.get(packet.strokeId)
    if (!stroke) return
    this.appendRemotePoints(stroke, packet.points)
    stroke.isComplete = true
    stroke.updatedAt = now
    this.notifyTrack(packet.trackSid)
  }

  private appendRemotePoints(stroke: AnnotationStroke, points: unknown): void {
    if (!Array.isArray(points)) return
    for (const pair of points) {
      if (!isPointPair(pair)) continue
      stroke.points.push({ x: pair[0], y: pair[1] })
    }
  }

  private getOrCreateTrackMap(trackSid: string): Map<string, AnnotationStroke> {
    let map = this.strokesByTrack.get(trackSid)
    if (!map) {
      map = new Map()
      this.strokesByTrack.set(trackSid, map)
    }
    return map
  }

  private notifyTrack(trackSid: string): void {
    this.listenersByTrack.get(trackSid)?.forEach((listener) => listener())
  }
}
