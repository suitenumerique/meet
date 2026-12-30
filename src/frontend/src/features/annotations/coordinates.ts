import type { NormalizedPoint } from './types'

export type RectLike = {
  left: number
  top: number
  width: number
  height: number
}

/**
 * Computes the rendered rectangle of an `object-fit: contain` video inside its
 * container rect. Both inputs and output use the same coordinate space
 * (screen pixels when passed `getBoundingClientRect()`, or local CSS pixels
 * when passed `{ left: 0, top: 0, width: clientWidth, height: clientHeight }`).
 */
export const getVideoContentRect = (
  containerRect: RectLike,
  videoWidth: number,
  videoHeight: number
): RectLike => {
  if (
    containerRect.width <= 0 ||
    containerRect.height <= 0 ||
    videoWidth <= 0 ||
    videoHeight <= 0
  ) {
    return {
      left: containerRect.left,
      top: containerRect.top,
      width: Math.max(0, containerRect.width),
      height: Math.max(0, containerRect.height),
    }
  }

  const containerRatio = containerRect.width / containerRect.height
  const videoRatio = videoWidth / videoHeight

  if (containerRatio > videoRatio) {
    // Letterboxed horizontally (bars on left/right).
    const renderedWidth = containerRect.height * videoRatio
    const offsetX = (containerRect.width - renderedWidth) / 2
    return {
      left: containerRect.left + offsetX,
      top: containerRect.top,
      width: renderedWidth,
      height: containerRect.height,
    }
  }

  // Letterboxed vertically (bars on top/bottom).
  const renderedHeight = containerRect.width / videoRatio
  const offsetY = (containerRect.height - renderedHeight) / 2
  return {
    left: containerRect.left,
    top: containerRect.top + offsetY,
    width: containerRect.width,
    height: renderedHeight,
  }
}

export const quantizeCoord = (value: number): number =>
  Math.round(Math.max(0, Math.min(1, value)) * 10000) / 10000

/**
 * Maps a pointer event's client coordinates onto normalized `[0..1]` video
 * coordinates. If `requireInside` is true, points in the letterbox bars return
 * `null`; otherwise coordinates are clamped to `[0..1]`.
 */
export const clientPointToNormalized = (
  clientX: number,
  clientY: number,
  containerRect: RectLike,
  videoWidth: number,
  videoHeight: number,
  options?: { requireInside?: boolean }
): NormalizedPoint | null => {
  const contentRect = getVideoContentRect(
    containerRect,
    videoWidth,
    videoHeight
  )
  if (contentRect.width <= 0 || contentRect.height <= 0) {
    return null
  }

  const rawX = (clientX - contentRect.left) / contentRect.width
  const rawY = (clientY - contentRect.top) / contentRect.height

  if (
    options?.requireInside &&
    (rawX < 0 || rawX > 1 || rawY < 0 || rawY > 1)
  ) {
    return null
  }

  return {
    x: quantizeCoord(rawX),
    y: quantizeCoord(rawY),
  }
}

export const normalizedPointToCanvas = (
  point: NormalizedPoint,
  contentRect: RectLike
): { x: number; y: number } => ({
  x: contentRect.left + point.x * contentRect.width,
  y: contentRect.top + point.y * contentRect.height,
})
