import { describe, expect, it } from 'vitest'
import {
  clientPointToNormalized,
  getVideoContentRect,
  normalizedPointToCanvas,
} from './coordinates'

describe('annotations coordinates', () => {
  it('computes horizontal letterboxing for a wider container', () => {
    // 1000x500 container (2:1) displaying a 16:9 (1600x900) video -> height=500, width=888.89
    const rect = getVideoContentRect(
      { left: 100, top: 50, width: 1000, height: 500 },
      1600,
      900
    )
    expect(rect.height).toBeCloseTo(500, 4)
    expect(rect.width).toBeCloseTo((500 * 16) / 9, 4)
    expect(rect.top).toBe(50)
    expect(rect.left).toBeCloseTo(100 + (1000 - (500 * 16) / 9) / 2, 4)
  })

  it('computes vertical letterboxing for a taller container', () => {
    // 800x800 square container displaying a 16:9 video -> width=800, height=450
    const rect = getVideoContentRect(
      { left: 0, top: 0, width: 800, height: 800 },
      1920,
      1080
    )
    expect(rect.width).toBeCloseTo(800, 4)
    expect(rect.height).toBeCloseTo(450, 4)
    expect(rect.left).toBe(0)
    expect(rect.top).toBeCloseTo(175, 4)
  })

  it('rejects pointer start inside letterbox bars when requireInside is true', () => {
    const container = { left: 0, top: 0, width: 800, height: 800 }
    // Top bar occupies y in [0, 175)
    expect(
      clientPointToNormalized(400, 50, container, 1920, 1080, {
        requireInside: true,
      })
    ).toBeNull()

    // Center of video is (400, 400) -> (0.5, 0.5)
    expect(
      clientPointToNormalized(400, 400, container, 1920, 1080, {
        requireInside: true,
      })
    ).toEqual({ x: 0.5, y: 0.5 })
  })

  it('clamps out-of-bounds drag points to [0, 1] when requireInside is false', () => {
    const container = { left: 100, top: 100, width: 800, height: 450 }
    expect(
      clientPointToNormalized(50, 600, container, 1920, 1080, {
        requireInside: false,
      })
    ).toEqual({ x: 0, y: 1 })
  })

  it('round-trips consistently across different viewer resolutions and zoom rects', () => {
    // Presenter draws on a zoomed/shifted 16:9 rect (2x zoom => 3200x1800 bounding rect)
    const zoomedContainer = { left: -400, top: -200, width: 3200, height: 1800 }
    const normalized = clientPointToNormalized(
      400, // 800 / 3200 = 0.25
      700, // 900 / 1800 = 0.5
      zoomedContainer,
      1920,
      1080,
      { requireInside: true }
    )
    expect(normalized).toEqual({ x: 0.25, y: 0.5 })

    // Remote viewer displays the same 16:9 stream in an 800x800 letterboxed tile
    const viewerContentRect = getVideoContentRect(
      { left: 0, top: 0, width: 800, height: 800 },
      1920,
      1080
    )
    const canvasPoint = normalizedPointToCanvas(normalized!, viewerContentRect)
    expect(canvasPoint.x).toBeCloseTo(200, 4) // 0.25 * 800
    expect(canvasPoint.y).toBeCloseTo(400, 4) // 175 + 0.5 * 450
  })
})
