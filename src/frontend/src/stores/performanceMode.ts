import { proxy } from 'valtio'

/**
 * The two ways a user trades video quality for a call that holds:
 * - `cpu`: the device struggles to encode and decode video.
 * - `connection`: the network struggles to carry it.
 *
 * They are independent and can be on together, see `resolveVideoProfile`.
 */
export const PERFORMANCE_MODES = ['cpu', 'connection'] as const

export type PerformanceMode = (typeof PERFORMANCE_MODES)[number]

/**
 * What turned a mode on:
 * - `auto`: Meet, on its own, when the encoder reported it was short of CPU.
 * - `suggestion`: the user, by accepting the toast offered after a bad stretch
 *   of connection.
 * - `manual`: the user, from the settings.
 */
export type PerformanceModeTrigger = 'auto' | 'suggestion' | 'manual'

type ModeState = {
  enabled: boolean
  trigger: PerformanceModeTrigger | null
}

type State = Record<PerformanceMode, ModeState> & {
  /**
   * The user refused the automatic low CPU mode: never turn it back on by
   * ourselves in this meeting.
   */
  isCpuAutoDeclined: boolean
  /** Low connection mode was already suggested in this meeting. */
  isLowConnectionSuggested: boolean
  /** Leaving low connection mode was already suggested in this meeting. */
  isRestoreSuggested: boolean
}

const getInitialState = (): State => ({
  cpu: { enabled: false, trigger: null },
  connection: { enabled: false, trigger: null },
  isCpuAutoDeclined: false,
  isLowConnectionSuggested: false,
  isRestoreSuggested: false,
})

/**
 * Single source of truth for the performance modes.
 *
 * It separates what turns a mode on (`CpuConstrainedObserver`,
 * `ConnectionQualityObserver`, the settings) from what a mode does
 * (`PerformanceModeController` for the camera we send,
 * `VideoResolutionSubscription` for the cameras we receive).
 *
 * Not persisted, and reset when leaving the room: a mode that would outlive
 * the meeting it was needed in would leave the next one in low quality for no
 * visible reason.
 */
export const performanceModeStore = proxy<State>(getInitialState())

export const enablePerformanceMode = (
  mode: PerformanceMode,
  trigger: PerformanceModeTrigger
) => {
  const state = performanceModeStore[mode]
  if (state.enabled) return
  state.enabled = true
  state.trigger = trigger
}

export const disablePerformanceMode = (mode: PerformanceMode) => {
  const state = performanceModeStore[mode]
  if (!state.enabled) return
  // Turning off what Meet turned on by itself is a refusal, wherever it is
  // done from: the toast or the settings.
  if (mode === 'cpu' && state.trigger === 'auto') {
    performanceModeStore.isCpuAutoDeclined = true
  }
  state.enabled = false
  state.trigger = null
}

export const resetPerformanceModes = () => {
  Object.assign(performanceModeStore, getInitialState())
}
