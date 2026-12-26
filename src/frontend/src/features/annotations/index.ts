export { AnnotationsProvider } from './components/AnnotationsProvider'
export { ScreenShareAnnotationOverlay } from './components/ScreenShareAnnotationOverlay'
export { ScreenShareAnnotateButton } from './components/ScreenShareAnnotateButton'
export {
  LiveKitAnnotationsTransport,
  getStrokeOpacity,
} from './livekitAnnotationsTransport'
export {
  getVideoContentRect,
  clientPointToNormalized,
  normalizedPointToCanvas,
  quantizeCoord,
  type RectLike,
} from './coordinates'
export {
  ANNOTATIONS_TOPIC,
  STROKE_HOLD_MS,
  STROKE_FADE_MS,
  STROKE_TOTAL_MS,
  type AnnotationStroke,
  type AnnotationPacket,
  type NormalizedPoint,
} from './types'
