import { useEffect, useRef } from 'react'
import { useSnapshot } from 'valtio'
import { useRoomContext } from '@livekit/components-react'
import { TrackSource } from '@livekit/protocol'
import { pushToTalkStore, setPushToTalkTalking } from '@/stores/pushToTalk'
import { documentPictureInPictureStore } from '@/stores/documentPictureInPicture'
import { getShortcutDescriptorById } from '@/features/shortcuts/catalog'
import { useCanPublishTrack } from '@/features/rooms/livekit/hooks/useCanPublishTrack'
import { useCannotUseDevice } from '@/features/rooms/livekit/hooks/useCannotUseDevice'
import { useDeviceMissing } from '@/features/rooms/livekit/hooks/useDeviceMissing'
import {
  createPushToTalkEngine,
  registerPushToTalkPointerActions,
} from '../controller'
import { shouldTriggerPushToTalkKeyDown } from '../utils'

const LEGACY_LONG_PRESS_MS = 300

export const PushToTalkProvider = () => {
  const room = useRoomContext()
  const { enabled, keyCode, releaseDelayMs } = useSnapshot(pushToTalkStore)
  const { window: pipWindowSnap } = useSnapshot(documentPictureInPictureStore)
  const pipWindow = pipWindowSnap ? documentPictureInPictureStore.window : null

  const canPublishMicrophone = useCanPublishTrack(TrackSource.MICROPHONE)
  const cannotUseMic = useCannotUseDevice('audioinput')
  const micMissing = useDeviceMissing('audioinput')
  const canUseMic = canPublishMicrophone && !cannotUseMic && !micMissing

  const canUseMicRef = useRef(canUseMic)
  canUseMicRef.current = canUseMic
  const releaseDelayRef = useRef(releaseDelayMs)
  releaseDelayRef.current = releaseDelayMs

  // Automatically mute the microphone when switching into Push-to-Talk mode.
  const prevEnabledRef = useRef(enabled)
  useEffect(() => {
    const justEnabled = enabled && !prevEnabledRef.current
    prevEnabledRef.current = enabled
    if (!justEnabled) return
    if (
      room.localParticipant.isMicrophoneEnabled &&
      !pushToTalkStore.isTalking
    ) {
      void room.localParticipant.setMicrophoneEnabled(false)
    }
  }, [enabled, room])

  // Dedicated Push-to-Talk mode.
  useEffect(() => {
    if (!enabled) {
      registerPushToTalkPointerActions(null)
      return
    }

    const engine = createPushToTalkEngine({
      setMicEnabled: async (nextEnabled) => {
        await room.localParticipant.setMicrophoneEnabled(nextEnabled)
      },
      onTalkingChange: (talking) => {
        setPushToTalkTalking(talking)
      },
      getReleaseDelayMs: () => releaseDelayRef.current,
      canActivate: () =>
        canUseMicRef.current && !pushToTalkStore.isRecordingKey,
    })

    registerPushToTalkPointerActions({
      start: () => engine.press('pointer'),
      stop: (immediate) => engine.release('pointer', { immediate }),
    })

    const targets: Window[] = [window]
    if (pipWindow && pipWindow !== window) {
      targets.push(pipWindow)
    }

    const cleanups = targets.map((targetWin) => {
      const handleKeyDown = (event: KeyboardEvent) => {
        if (pushToTalkStore.isRecordingKey || !canUseMicRef.current) return
        if (
          event.code === keyCode &&
          event.repeat &&
          engine.isSourceActive('keyboard')
        ) {
          event.preventDefault()
          event.stopPropagation()
          return
        }
        if (
          !shouldTriggerPushToTalkKeyDown(
            event,
            keyCode,
            targetWin.document.activeElement
          )
        ) {
          return
        }
        event.preventDefault()
        event.stopPropagation()
        engine.press('keyboard')
      }

      const handleKeyUp = (event: KeyboardEvent) => {
        if (event.code !== keyCode) return
        if (!engine.isSourceActive('keyboard')) return
        event.preventDefault()
        event.stopPropagation()
        engine.release('keyboard')
      }

      const handleBlur = () => {
        engine.forceRelease()
      }

      const handleVisibilityChange = () => {
        if (targetWin.document.visibilityState === 'hidden') {
          engine.forceRelease()
        }
      }

      // Use capture phase so Space/bound keys are handled before React Aria's
      // button press handlers (which otherwise activate the last focused UI
      // control and stop propagation).
      targetWin.addEventListener('keydown', handleKeyDown, true)
      targetWin.addEventListener('keyup', handleKeyUp, true)
      targetWin.addEventListener('blur', handleBlur)
      targetWin.document.addEventListener(
        'visibilitychange',
        handleVisibilityChange
      )

      return () => {
        targetWin.removeEventListener('keydown', handleKeyDown, true)
        targetWin.removeEventListener('keyup', handleKeyUp, true)
        targetWin.removeEventListener('blur', handleBlur)
        targetWin.document.removeEventListener(
          'visibilitychange',
          handleVisibilityChange
        )
      }
    })

    return () => {
      cleanups.forEach((cleanup) => cleanup())
      registerPushToTalkPointerActions(null)
      engine.dispose()
    }
  }, [enabled, keyCode, pipWindow, room])

  // Force-release if mic permission / publish capability is lost while holding PTT.
  useEffect(() => {
    if (!canUseMic && pushToTalkStore.isTalking) {
      setPushToTalkTalking(false)
      if (room.localParticipant.isMicrophoneEnabled) {
        void room.localParticipant.setMicrophoneEnabled(false)
      }
    }
  }, [canUseMic, room])

  // Legacy hold-to-unmute shortcut (Hold V for 300ms while muted) when PTT mode is off.
  useEffect(() => {
    if (enabled) return

    const legacyCode = getShortcutDescriptorById('push-to-talk')?.code
    if (!legacyCode) return

    let holdTimer: ReturnType<typeof setTimeout> | null = null
    const legacyEngine = createPushToTalkEngine({
      setMicEnabled: async (nextEnabled) => {
        await room.localParticipant.setMicrophoneEnabled(nextEnabled)
      },
      onTalkingChange: (talking) => {
        setPushToTalkTalking(talking)
      },
      getReleaseDelayMs: () => 0,
      canActivate: () =>
        canUseMicRef.current &&
        !pushToTalkStore.isRecordingKey &&
        !room.localParticipant.isMicrophoneEnabled,
    })

    const clearTimer = () => {
      if (holdTimer !== null) {
        clearTimeout(holdTimer)
        holdTimer = null
      }
    }

    const stopLegacyTalk = () => {
      clearTimer()
      legacyEngine.forceRelease()
    }

    const targets: Window[] = [window]
    if (pipWindow && pipWindow !== window) {
      targets.push(pipWindow)
    }

    const cleanups = targets.map((targetWin) => {
      const handleKeyDown = (event: KeyboardEvent) => {
        if (pushToTalkStore.isRecordingKey || !canUseMicRef.current) return
        if (holdTimer !== null || legacyEngine.isTalking()) return
        if (room.localParticipant.isMicrophoneEnabled) return
        if (
          !shouldTriggerPushToTalkKeyDown(
            event,
            legacyCode,
            targetWin.document.activeElement
          )
        ) {
          return
        }

        holdTimer = setTimeout(() => {
          holdTimer = null
          legacyEngine.press('keyboard')
        }, LEGACY_LONG_PRESS_MS)
      }

      const handleKeyUp = (event: KeyboardEvent) => {
        if (event.code !== legacyCode) return
        stopLegacyTalk()
      }

      const handleVisibilityChange = () => {
        if (targetWin.document.visibilityState === 'hidden') {
          stopLegacyTalk()
        }
      }

      targetWin.addEventListener('keydown', handleKeyDown)
      targetWin.addEventListener('keyup', handleKeyUp)
      targetWin.addEventListener('blur', stopLegacyTalk)
      targetWin.document.addEventListener(
        'visibilitychange',
        handleVisibilityChange
      )

      return () => {
        targetWin.removeEventListener('keydown', handleKeyDown)
        targetWin.removeEventListener('keyup', handleKeyUp)
        targetWin.removeEventListener('blur', stopLegacyTalk)
        targetWin.document.removeEventListener(
          'visibilitychange',
          handleVisibilityChange
        )
      }
    })

    return () => {
      cleanups.forEach((cleanup) => cleanup())
      clearTimer()
      legacyEngine.dispose()
    }
  }, [enabled, pipWindow, room])

  return null
}
