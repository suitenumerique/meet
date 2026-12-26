export const ANNOTATIONS_TOPIC = 'meet-annotations'

// Strokes remain fully opaque for STROKE_HOLD_MS after their last point,
// then smoothly fade out over STROKE_FADE_MS (~3.5s total lifetime).
export const STROKE_HOLD_MS = 2500
export const STROKE_FADE_MS = 1000
export const STROKE_TOTAL_MS = STROKE_HOLD_MS + STROKE_FADE_MS

// Flush buffered pointer points at ~30 Hz to keep LiveKit data packets compact
// while feeling instantaneous.
export const POINT_BATCH_INTERVAL_MS = 35
export const MIN_POINT_DISTANCE_SQ = 0.000004 // ~0.2% of frame width

export type NormalizedPoint = {
  x: number
  y: number
}

export type AnnotationStroke = {
  id: string
  trackSid: string
  senderIdentity: string
  senderName: string
  color: string
  points: NormalizedPoint[]
  isComplete: boolean
  updatedAt: number
}

export type AnnotationPacket =
  | {
      type: 'start'
      strokeId: string
      trackSid: string
      senderName: string
      color: string
      point: [number, number]
    }
  | {
      type: 'points'
      strokeId: string
      trackSid: string
      points: Array<[number, number]>
    }
  | {
      type: 'end'
      strokeId: string
      trackSid: string
      points?: Array<[number, number]>
    }
