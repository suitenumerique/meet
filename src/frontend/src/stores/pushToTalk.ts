import { proxy, subscribe } from 'valtio'
import { STORAGE_KEYS } from '@/utils/storageKeys'
import { reportError } from '@/features/analytics/telemetry'
import { isValidPushToTalkKeyCode } from '@/features/pushToTalk/utils'

export const DEFAULT_PUSH_TO_TALK_KEY_CODE = 'Space'
export const DEFAULT_PUSH_TO_TALK_RELEASE_DELAY_MS = 200
export const PUSH_TO_TALK_RELEASE_DELAY_OPTIONS = [0, 200, 400, 600] as const

export type PushToTalkReleaseDelay =
  (typeof PUSH_TO_TALK_RELEASE_DELAY_OPTIONS)[number]

export type PersistedPushToTalkState = {
  enabled: boolean
  keyCode: string
  releaseDelayMs: PushToTalkReleaseDelay
}

export type PushToTalkState = PersistedPushToTalkState & {
  /** Ephemeral: true while the user is actively holding push-to-talk */
  isTalking: boolean
  /** Ephemeral: true while the settings keybind recorder is listening */
  isRecordingKey: boolean
}

const DEFAULT_PERSISTED_STATE: PersistedPushToTalkState = {
  enabled: false,
  keyCode: DEFAULT_PUSH_TO_TALK_KEY_CODE,
  releaseDelayMs: DEFAULT_PUSH_TO_TALK_RELEASE_DELAY_MS,
}

const isValidReleaseDelay = (value: unknown): value is PushToTalkReleaseDelay =>
  typeof value === 'number' &&
  (PUSH_TO_TALK_RELEASE_DELAY_OPTIONS as readonly number[]).includes(value)

export function parsePushToTalkState(
  raw: string | null
): PersistedPushToTalkState {
  if (!raw) return { ...DEFAULT_PERSISTED_STATE }
  try {
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') {
      return { ...DEFAULT_PERSISTED_STATE }
    }
    return {
      enabled:
        typeof parsed.enabled === 'boolean'
          ? parsed.enabled
          : DEFAULT_PERSISTED_STATE.enabled,
      keyCode: isValidPushToTalkKeyCode(parsed.keyCode)
        ? parsed.keyCode
        : DEFAULT_PERSISTED_STATE.keyCode,
      releaseDelayMs: isValidReleaseDelay(parsed.releaseDelayMs)
        ? parsed.releaseDelayMs
        : DEFAULT_PERSISTED_STATE.releaseDelayMs,
    }
  } catch (error: unknown) {
    reportError('generic_failure', error, {
      context: '[PushToTalkStore] Failed to parse stored settings:',
    })
    return { ...DEFAULT_PERSISTED_STATE }
  }
}

const getBrowserStorage = (): Storage | null => {
  if (typeof window === 'undefined') return null
  try {
    return typeof window.localStorage?.getItem === 'function'
      ? window.localStorage
      : null
  } catch {
    return null
  }
}

function loadPushToTalkState(): PushToTalkState {
  const storage = getBrowserStorage()
  const persisted = storage
    ? parsePushToTalkState(storage.getItem(STORAGE_KEYS.PUSH_TO_TALK))
    : { ...DEFAULT_PERSISTED_STATE }

  return {
    ...persisted,
    isTalking: false,
    isRecordingKey: false,
  }
}

export const pushToTalkStore = proxy<PushToTalkState>(loadPushToTalkState())

subscribe(pushToTalkStore, () => {
  const storage = getBrowserStorage()
  if (!storage) return
  const persisted: PersistedPushToTalkState = {
    enabled: pushToTalkStore.enabled,
    keyCode: pushToTalkStore.keyCode,
    releaseDelayMs: pushToTalkStore.releaseDelayMs,
  }
  try {
    storage.setItem(STORAGE_KEYS.PUSH_TO_TALK, JSON.stringify(persisted))
  } catch {
    // Ignore storage quota or private-mode persistence errors
  }
})

export const setPushToTalkEnabled = (enabled: boolean) => {
  pushToTalkStore.enabled = enabled
  if (!enabled) {
    pushToTalkStore.isTalking = false
  }
}

export const setPushToTalkKeyCode = (keyCode: string) => {
  if (!isValidPushToTalkKeyCode(keyCode)) return
  pushToTalkStore.keyCode = keyCode
}

export const resetPushToTalkKeyCode = () => {
  pushToTalkStore.keyCode = DEFAULT_PUSH_TO_TALK_KEY_CODE
}

export const setPushToTalkReleaseDelayMs = (delayMs: number) => {
  if (!isValidReleaseDelay(delayMs)) return
  pushToTalkStore.releaseDelayMs = delayMs
}

export const setPushToTalkTalking = (isTalking: boolean) => {
  pushToTalkStore.isTalking = isTalking
}

export const setPushToTalkRecordingKey = (isRecordingKey: boolean) => {
  pushToTalkStore.isRecordingKey = isRecordingKey
}
