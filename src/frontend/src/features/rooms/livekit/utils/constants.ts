import {
  ScreenSharePresets,
  type ScreenShareCaptureOptions,
  type TrackPublishOptions,
  type VideoEncoding,
} from 'livekit-client'

export const VOICE_AUDIO_CONSTRAINTS = {
  noiseSuppression: true,
  echoCancellation: true,
  autoGainControl: true,
  voiceIsolation: false,
  sampleRate: 48000,
  channelCount: 1,
  sampleSize: 16,
} as const

export const SCREEN_SHARE_ENCODING: VideoEncoding = {
  ...ScreenSharePresets.h1080fps30.encoding,
  priority: 'high',
}

export const SCREEN_SHARE_CAPTURE_OPTIONS: ScreenShareCaptureOptions = {
  audio: true,
  selfBrowserSurface: 'include',
  contentHint: 'detail',
}

export const SCREEN_SHARE_PUBLISH_OPTIONS: TrackPublishOptions = {
  // VP8 avoids livekit-client's SVC override that forces contentHint='motion';
  // cameras stay on the room default codec (VP9).
  videoCodec: 'vp8',
  degradationPreference: 'maintain-resolution',
  screenShareEncoding: SCREEN_SHARE_ENCODING,
  screenShareSimulcastLayers: [],
}
