import { VideoPresets, VideoQuality } from 'livekit-client'
import {
  PERFORMANCE_MODES,
  type PerformanceMode,
} from '@/stores/performanceMode'
import { VIDEO_RESOLUTIONS, type VideoResolution } from '@/stores/userChoices'

/** Caps on the camera we send. A missing cap leaves that axis untouched. */
export type PublishProfile = {
  /** Short side of the picture, in pixels. */
  maxHeight?: number
  maxFramerate?: number
  /** In bits per second, for the whole camera stream. */
  maxBitrate?: number
}

export type VideoProfile = {
  publish: PublishProfile
  /** Cap on the cameras we receive. Shared screens are never capped. */
  subscribe: { maxQuality: VideoQuality }
}

/**
 * What each mode asks for.
 *
 * - `cpu` cuts the work: encoding and decoding cost grows with the number of
 *   pixels per second, so it lowers both the resolution and the framerate. The
 *   bitrate only follows, to what such a picture needs.
 * - `connection` cuts the bits: the camera is sent as small as the lowest
 *   layer LiveKit would publish for it, and keeps its framerate, which signing
 *   and lip-reading depend on more than on sharpness.
 *
 * Both receive the other cameras in low quality: the fewest pixels to decode,
 * and the fewest bits to download.
 */
export const MODE_PROFILES: Record<PerformanceMode, VideoProfile> = {
  cpu: {
    publish: { maxHeight: 360, maxFramerate: 15, maxBitrate: 300_000 },
    subscribe: { maxQuality: VideoQuality.LOW },
  },
  connection: {
    publish: {
      maxHeight: VideoPresets.h180.height,
      maxBitrate: VideoPresets.h180.encoding.maxBitrate,
    },
    subscribe: { maxQuality: VideoQuality.LOW },
  },
}

const minDefined = (a?: number, b?: number) => {
  if (a === undefined) return b
  if (b === undefined) return a
  return Math.min(a, b)
}

/**
 * The profile to apply for the modes that are on, or null when none is.
 * With several modes on, the strictest cap wins on each axis.
 */
export const resolveVideoProfile = (
  enabled: Record<PerformanceMode, boolean>
): VideoProfile | null => {
  const profiles = PERFORMANCE_MODES.filter((mode) => enabled[mode]).map(
    (mode) => MODE_PROFILES[mode]
  )
  if (profiles.length === 0) return null
  return profiles.reduce((merged, profile) => ({
    publish: {
      maxHeight: minDefined(
        merged.publish.maxHeight,
        profile.publish.maxHeight
      ),
      maxFramerate: minDefined(
        merged.publish.maxFramerate,
        profile.publish.maxFramerate
      ),
      maxBitrate: minDefined(
        merged.publish.maxBitrate,
        profile.publish.maxBitrate
      ),
    },
    subscribe: {
      maxQuality: Math.min(
        merged.subscribe.maxQuality,
        profile.subscribe.maxQuality
      ),
    },
  }))
}

/**
 * The sending resolution to show in the settings: the user's own, lowered to
 * what the profile lets through.
 */
export const capPublishResolution = (
  resolution: VideoResolution,
  profile: VideoProfile | null
): VideoResolution => {
  const maxHeight = profile?.publish.maxHeight
  if (maxHeight === undefined) return resolution
  if (VideoPresets[resolution].height <= maxHeight) return resolution
  // VIDEO_RESOLUTIONS goes from the largest to the smallest.
  return (
    VIDEO_RESOLUTIONS.find((r) => VideoPresets[r].height <= maxHeight) ??
    VIDEO_RESOLUTIONS[VIDEO_RESOLUTIONS.length - 1]
  )
}

/**
 * The reception quality to request: the user's own, capped by the profile.
 * High is what LiveKit sends when nothing is requested.
 */
export const capSubscribeQuality = (
  quality: VideoQuality | undefined,
  profile: VideoProfile | null
): VideoQuality =>
  Math.min(
    quality ?? VideoQuality.HIGH,
    profile?.subscribe.maxQuality ?? VideoQuality.HIGH
  )
