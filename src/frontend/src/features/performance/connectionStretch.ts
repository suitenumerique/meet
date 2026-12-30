import { ConnectionQuality } from 'livekit-client'

export type Stretch = 'bad' | 'good'

/**
 * How long the connection has to stay bad before low connection mode is
 * suggested, and good before leaving it is.
 *
 * They differ on purpose, so that a connection that wavers triggers neither.
 * The good one is much longer: a connection always looks better once the mode
 * is on, which says little about what it would carry without it.
 */
export const STRETCH_DURATION_MS: Record<Stretch, number> = {
  bad: 20_000,
  good: 120_000,
}

export const getStretch = (quality: ConnectionQuality): Stretch | null => {
  switch (quality) {
    case ConnectionQuality.Poor:
    case ConnectionQuality.Lost:
      return 'bad'
    case ConnectionQuality.Good:
    case ConnectionQuality.Excellent:
      return 'good'
    default:
      return null
  }
}

/**
 * Calls `onStretch` once the connection quality has stayed bad, or good, for
 * the whole duration of the stretch. Any change in between starts over.
 */
export const createStretchWatcher = (
  onStretch: (stretch: Stretch, quality: ConnectionQuality) => void
) => {
  let current: Stretch | null = null
  let timeout: ReturnType<typeof setTimeout> | undefined

  return {
    update: (quality: ConnectionQuality) => {
      const next = getStretch(quality)
      if (next === current) return
      current = next
      clearTimeout(timeout)
      if (!next) return
      timeout = setTimeout(
        () => onStretch(next, quality),
        STRETCH_DURATION_MS[next]
      )
    },
    stop: () => {
      current = null
      clearTimeout(timeout)
    },
  }
}
