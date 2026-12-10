import React, { useCallback, useEffect, useRef } from 'react'
import { useRoomContext } from '@livekit/components-react'
import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { getParticipantColor } from '@/features/rooms/utils/getParticipantColor'
import { annotationsStore, stopAnnotationMode } from '@/stores/annotations'
import {
  clientPointToNormalized,
  getVideoContentRect,
  normalizedPointToCanvas,
} from '../coordinates'
import { getStrokeOpacity } from '../livekitAnnotationsTransport'
import type { AnnotationStroke } from '../types'

interface ScreenShareAnnotationOverlayProps {
  trackSid?: string
  isAnnotating: boolean
}

const drawStroke = (
  ctx: CanvasRenderingContext2D,
  stroke: AnnotationStroke,
  contentRect: { left: number; top: number; width: number; height: number },
  opacity: number,
  isLocal: boolean
) => {
  if (stroke.points.length === 0 || opacity <= 0) return

  const lineWidth = Math.max(3, Math.min(7, contentRect.width * 0.0045))
  const mapped = stroke.points.map((pt) =>
    normalizedPointToCanvas(pt, contentRect)
  )

  ctx.save()
  ctx.globalAlpha = opacity
  ctx.lineCap = 'round'
  ctx.lineJoin = 'round'

  const tracePath = () => {
    ctx.beginPath()
    if (mapped.length === 1) {
      ctx.arc(mapped[0].x, mapped[0].y, lineWidth * 0.65, 0, Math.PI * 2)
      return
    }
    ctx.moveTo(mapped[0].x, mapped[0].y)
    for (let i = 1; i < mapped.length - 1; i++) {
      const midX = (mapped[i].x + mapped[i + 1].x) / 2
      const midY = (mapped[i].y + mapped[i + 1].y) / 2
      ctx.quadraticCurveTo(mapped[i].x, mapped[i].y, midX, midY)
    }
    const last = mapped[mapped.length - 1]
    ctx.lineTo(last.x, last.y)
  }

  // Subtle dark outer halo keeps strokes legible on both light and dark screens.
  tracePath()
  if (mapped.length === 1) {
    ctx.fillStyle = 'rgba(0, 0, 0, 0.35)'
    ctx.fill()
  } else {
    ctx.strokeStyle = 'rgba(0, 0, 0, 0.35)'
    ctx.lineWidth = lineWidth + 2.5
    ctx.stroke()
  }

  tracePath()
  if (mapped.length === 1) {
    ctx.fillStyle = stroke.color
    ctx.fill()
  } else {
    ctx.strokeStyle = stroke.color
    ctx.lineWidth = lineWidth
    ctx.stroke()
  }

  // Render a small participant name pill near the head of remote strokes.
  if (!isLocal && stroke.senderName) {
    const head = mapped[mapped.length - 1]
    const label = stroke.senderName
    ctx.font = '600 11px system-ui, -apple-system, sans-serif'
    const textWidth = ctx.measureText(label).width
    const padX = 6
    const pillHeight = 18
    const pillWidth = textWidth + padX * 2
    const pillX = Math.min(
      contentRect.left + contentRect.width - pillWidth - 4,
      Math.max(contentRect.left + 4, head.x + 10)
    )
    const pillY = Math.max(contentRect.top + 4, head.y - pillHeight - 6)

    ctx.fillStyle = stroke.color
    ctx.beginPath()
    if (typeof ctx.roundRect === 'function') {
      ctx.roundRect(pillX, pillY, pillWidth, pillHeight, 4)
    } else {
      ctx.rect(pillX, pillY, pillWidth, pillHeight)
    }
    ctx.fill()

    ctx.fillStyle = '#ffffff'
    ctx.textBaseline = 'middle'
    ctx.fillText(label, pillX + padX, pillY + pillHeight / 2)
  }

  ctx.restore()
}

export const ScreenShareAnnotationOverlay = ({
  trackSid,
  isAnnotating,
}: ScreenShareAnnotationOverlayProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'screenShareAnnotations' })
  const room = useRoomContext()
  const snap = useSnapshot(annotationsStore)

  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const rafIdRef = useRef<number | null>(null)
  const activeStrokeIdRef = useRef<string | null>(null)
  const activePointerIdRef = useRef<number | null>(null)

  const transport = snap.transport
  const canAnnotate = snap.canAnnotate

  const findSiblingVideo = useCallback((): HTMLVideoElement | null => {
    const parent = canvasRef.current?.parentElement
    return parent ? parent.querySelector('video') : null
  }, [])

  const syncCanvasResolution = useCallback(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const width = canvas.clientWidth
    const height = canvas.clientHeight
    if (width <= 0 || height <= 0) return

    const dpr = window.devicePixelRatio || 1
    const targetW = Math.round(width * dpr)
    const targetH = Math.round(height * dpr)
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW
      canvas.height = targetH
    }
  }, [])

  const renderFrame = useCallback(() => {
    rafIdRef.current = null
    const canvas = canvasRef.current
    if (!canvas || !trackSid || !transport) return

    syncCanvasResolution()
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const dpr = window.devicePixelRatio || 1
    const cssWidth = canvas.clientWidth
    const cssHeight = canvas.clientHeight

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, cssWidth, cssHeight)

    const now = Date.now()
    const strokes = transport.getActiveStrokes(trackSid, now)
    if (strokes.length === 0) return

    const video = findSiblingVideo()
    const contentRect = getVideoContentRect(
      { left: 0, top: 0, width: cssWidth, height: cssHeight },
      video?.videoWidth ?? 0,
      video?.videoHeight ?? 0
    )

    const localIdentity = room.localParticipant?.identity
    for (const stroke of strokes) {
      const opacity = getStrokeOpacity(stroke, now)
      if (opacity > 0) {
        drawStroke(
          ctx,
          stroke,
          contentRect,
          opacity,
          stroke.senderIdentity === localIdentity
        )
      }
    }

    rafIdRef.current = requestAnimationFrame(renderFrame)
  }, [
    trackSid,
    transport,
    syncCanvasResolution,
    findSiblingVideo,
    room.localParticipant?.identity,
  ])

  const scheduleRender = useCallback(() => {
    if (rafIdRef.current == null) {
      rafIdRef.current = requestAnimationFrame(renderFrame)
    }
  }, [renderFrame])

  useEffect(() => {
    if (!trackSid || !transport) return
    const unsubscribe = transport.subscribeTrack(trackSid, scheduleRender)
    scheduleRender()

    return () => {
      unsubscribe()
      if (rafIdRef.current != null) {
        cancelAnimationFrame(rafIdRef.current)
        rafIdRef.current = null
      }
    }
  }, [trackSid, transport, scheduleRender])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    const observer = new ResizeObserver(() => {
      syncCanvasResolution()
      scheduleRender()
    })
    observer.observe(canvas)

    const video = findSiblingVideo()
    const onVideoResize = () => scheduleRender()
    video?.addEventListener('loadedmetadata', onVideoResize)
    video?.addEventListener('resize', onVideoResize)

    return () => {
      observer.disconnect()
      video?.removeEventListener('loadedmetadata', onVideoResize)
      video?.removeEventListener('resize', onVideoResize)
    }
  }, [syncCanvasResolution, scheduleRender, findSiblingVideo])

  // Exit annotation mode on Escape, and finish any in-progress stroke when disabled.
  useEffect(() => {
    if (!isAnnotating) {
      if (activeStrokeIdRef.current) {
        transport?.endLocalStroke(activeStrokeIdRef.current)
        activeStrokeIdRef.current = null
        activePointerIdRef.current = null
      }
      return
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        stopAnnotationMode(trackSid)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      if (activeStrokeIdRef.current) {
        transport?.endLocalStroke(activeStrokeIdRef.current)
        activeStrokeIdRef.current = null
        activePointerIdRef.current = null
      }
    }
  }, [isAnnotating, trackSid, transport])

  const mapPointerEvent = (
    e: React.PointerEvent<HTMLCanvasElement>,
    requireInside: boolean
  ) => {
    const canvas = canvasRef.current
    if (!canvas) return null
    const video = findSiblingVideo()
    return clientPointToNormalized(
      e.clientX,
      e.clientY,
      canvas.getBoundingClientRect(),
      video?.videoWidth ?? 0,
      video?.videoHeight ?? 0,
      { requireInside }
    )
  }

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!isAnnotating || !canAnnotate || !trackSid || !transport) return
    if (e.button !== 0) return

    const point = mapPointerEvent(e, true)
    if (!point) return

    e.preventDefault()
    e.stopPropagation()

    const localParticipant = room.localParticipant
    const strokeId = transport.startLocalStroke({
      trackSid,
      point,
      senderName:
        localParticipant?.name || localParticipant?.identity || 'Anonymous',
      color: localParticipant
        ? getParticipantColor(localParticipant)
        : 'rgb(87, 44, 216)',
    })

    if (strokeId) {
      activeStrokeIdRef.current = strokeId
      activePointerIdRef.current = e.pointerId
      try {
        e.currentTarget.setPointerCapture(e.pointerId)
      } catch {
        // Ignore if pointer capture is unavailable in synthetic events.
      }
    }
  }

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (
      !activeStrokeIdRef.current ||
      activePointerIdRef.current !== e.pointerId ||
      !transport
    ) {
      return
    }
    e.preventDefault()
    e.stopPropagation()
    const point = mapPointerEvent(e, false)
    if (point) {
      transport.appendLocalPoint(activeStrokeIdRef.current, point)
    }
  }

  const finishStroke = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (
      !activeStrokeIdRef.current ||
      activePointerIdRef.current !== e.pointerId ||
      !transport
    ) {
      return
    }
    e.stopPropagation()
    transport.endLocalStroke(activeStrokeIdRef.current)
    activeStrokeIdRef.current = null
    activePointerIdRef.current = null
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId)
      }
    } catch {
      // Ignore release errors.
    }
  }

  if (!trackSid) return null

  return (
    <canvas
      ref={canvasRef}
      aria-label={isAnnotating ? t('canvasLabel') : undefined}
      aria-hidden={!isAnnotating}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={finishStroke}
      onPointerCancel={finishStroke}
      style={{
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        zIndex: 1,
        pointerEvents: isAnnotating ? 'auto' : 'none',
        touchAction: isAnnotating ? 'none' : 'auto',
        cursor: isAnnotating ? 'crosshair' : 'default',
      }}
    />
  )
}
