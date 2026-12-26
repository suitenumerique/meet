import { toastQueue } from './components/ToastProvider'
import { NotificationType } from './NotificationType'
import { NotificationDuration } from './NotificationDuration'
import type { Participant } from 'livekit-client'
import type { NotificationPayload } from './NotificationPayload'
import type { RecordingMode } from '@/features/recording'
import { reportError } from '@/features/analytics/telemetry'

export const notifyAutoMutedOnJoin = () => {
  toastQueue.add(
    {
      type: NotificationType.AutoMuteLargeRoom,
    },
    { timeout: NotificationDuration.ALERT }
  )
}

const PERFORMANCE_MODE_TYPES: NotificationType[] = [
  NotificationType.CpuConstrained,
  NotificationType.ConnectionConstrained,
  NotificationType.ConnectionRecovered,
]

const notifyPerformanceMode = (
  type:
    | NotificationType.CpuConstrained
    | NotificationType.ConnectionConstrained
    | NotificationType.ConnectionRecovered
) => {
  toastQueue.add({ type }, { timeout: NotificationDuration.PERFORMANCE_MODE })
}

/** Their buttons act on the meeting they were shown in. */
export const closePerformanceModeToasts = () => {
  toastQueue.visibleToasts.forEach((toast) => {
    if (PERFORMANCE_MODE_TYPES.includes(toast.content.type)) {
      toastQueue.close(toast.key)
    }
  })
}

/** Low CPU mode was turned on automatically, and can be refused. */
export const notifyCpuConstrained = () =>
  notifyPerformanceMode(NotificationType.CpuConstrained)

/** The connection has been bad for a while: suggest low connection mode. */
export const notifyConnectionConstrained = () =>
  notifyPerformanceMode(NotificationType.ConnectionConstrained)

/** The connection has been good for a while: suggest leaving the mode. */
export const notifyConnectionRecovered = () =>
  notifyPerformanceMode(NotificationType.ConnectionRecovered)

export const showLowerHandToast = (
  participant: Participant,
  onClose: () => void
) => {
  toastQueue.add(
    {
      participant,
      type: NotificationType.LowerHand,
    },
    {
      timeout: NotificationDuration.LOWER_HAND,
      onClose,
    }
  )
}

export const closeLowerHandToasts = () => {
  toastQueue.visibleToasts.forEach((toast) => {
    if (toast.content.type === NotificationType.LowerHand) {
      toastQueue.close(toast.key)
    }
  })
}

export const decodeNotificationDataReceived = (
  payload: Uint8Array
): NotificationPayload | undefined => {
  if (!payload || !(payload instanceof Uint8Array)) {
    throw new Error('Invalid payload: expected Uint8Array')
  }
  try {
    const decoder = new TextDecoder()
    const jsonString = decoder.decode(payload)
    if (!jsonString || typeof jsonString !== 'string') {
      throw new Error('Invalid decoded content')
    }
    // Parse with additional validation if needed
    const parsed = JSON.parse(jsonString)
    return parsed as NotificationPayload
  } catch (error) {
    // Handle errors appropriately for your application
    reportError('generic_failure', error, {
      context: 'Failed to decode notification payload:',
    })
    return
  }
}

export const notifyRecordingSaveInProgress = (
  mode: RecordingMode,
  participant: Participant
) => {
  toastQueue.add(
    {
      participant,
      mode,
      type: NotificationType.RecordingSaving,
    },
    { timeout: NotificationDuration.RECORDING_SAVING }
  )
}
