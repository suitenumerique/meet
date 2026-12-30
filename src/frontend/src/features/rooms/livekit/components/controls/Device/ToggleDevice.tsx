import { ToggleButton } from '@/primitives'
import { useRegisterKeyboardShortcut } from '@/features/shortcuts/useRegisterKeyboardShortcut'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'
import { useEffect, useMemo, useRef, useState } from 'react'
import { appendShortcutLabel } from '@/features/shortcuts/utils'
import { useTranslation } from 'react-i18next'
import { PermissionNeededButton } from './PermissionNeededButton'
import { ActiveSpeaker } from '@/features/rooms/components/ActiveSpeaker'
import {
  useIsSpeaking,
  useMaybeRoomContext,
  useRoomContext,
} from '@livekit/components-react'
import { MediaDeviceFailure } from 'livekit-client'
import { MediaDeviceErrorAlert } from '@/features/rooms/components/MediaDeviceErrorAlert'
import type { ButtonRecipeProps } from '@/primitives/buttonRecipe'
import type { ToggleButtonProps } from '@/primitives/ToggleButton'
import { openPermissionsDialog } from '@/stores/permissions'
import { openSilentMicDialog, silentMicStore } from '@/stores/silentMic'
import { useSnapshot } from 'valtio'
import { useCannotUseDevice } from '../../../hooks/useCannotUseDevice'
import { useDeviceInUse } from '../../../hooks/useDeviceInUse'
import { useDeviceMissing } from '../../../hooks/useDeviceMissing'
import { requestDevicePermission } from '../../../utils/mediaPermissions'
import { userChoicesStore } from '@/stores/userChoices'
import { useDeviceIcons } from '../../../hooks/useDeviceIcons'
import { useDeviceShortcut } from '../../../hooks/useDeviceShortcut'
import type {
  ToggleSource,
  CaptureOptionsBySource,
} from '@livekit/components-core'
import { pushToTalkStore } from '@/stores/pushToTalk'
import {
  formatPushToTalkKeyLabel,
  startPushToTalkPointer,
  stopPushToTalkPointer,
} from '@/features/pushToTalk'

type ToggleDeviceStyleProps = {
  variant?: NonNullable<ButtonRecipeProps>['variant']
  errorVariant?: NonNullable<ButtonRecipeProps>['variant']
  toggleButtonProps?: Partial<ToggleButtonProps>
}

type ToggleVariantOptions = ToggleDeviceStyleProps & {
  enabled: boolean
  isDisabled?: boolean
  isPushToTalkActive: boolean
  cannotUseDevice: boolean
}

const resolveToggleVariant = ({
  enabled,
  isDisabled,
  isPushToTalkActive,
  cannotUseDevice,
  variant,
  errorVariant,
}: ToggleVariantOptions) => {
  if (isPushToTalkActive && !isDisabled && !cannotUseDevice) return 'primary'
  if (isDisabled || cannotUseDevice || !enabled) return errorVariant
  return variant
}

export type ToggleDeviceProps<T extends ToggleSource> = {
  enabled: boolean
  isDisabled?: boolean
  toggle: (
    forceState?: boolean,
    captureOptions?: CaptureOptionsBySource<T>
  ) => Promise<boolean | undefined>
  context?: 'room' | 'join'
  kind: 'audioinput' | 'videoinput'
  overrideToggleButtonProps?: Partial<ToggleButtonProps>
}

export const ToggleDevice = <T extends ToggleSource>({
  kind,
  enabled,
  isDisabled,
  toggle,
  context = 'room',
  overrideToggleButtonProps,
}: ToggleDeviceProps<T>) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'selectDevice' })
  const { t: tRooms } = useTranslation('rooms')

  const {
    variant,
    errorVariant,
    toggleButtonProps: computedToggleButtonProps,
  } = useMemo<ToggleDeviceStyleProps>(() => {
    if (context === 'join') {
      return {
        variant: 'whiteCircle',
        errorVariant: 'errorCircle',
        toggleButtonProps: {
          groupPosition: undefined,
        },
      } as ToggleDeviceStyleProps
    }
    return {
      variant: 'primaryDark',
      errorVariant: 'error2',
      toggleButtonProps: {
        groupPosition: 'left',
      },
    } as ToggleDeviceStyleProps
  }, [context])

  const roomContext = useMaybeRoomContext()
  const {
    enabled: isPushToTalkEnabled,
    keyCode: pushToTalkKeyCode,
    isTalking: isPushToTalkTalking,
  } = useSnapshot(pushToTalkStore)
  const isRoomMic = kind === 'audioinput' && context === 'room' && !!roomContext
  const isPushToTalkMode = isRoomMic && isPushToTalkEnabled
  const isPushToTalkActive = isRoomMic && isPushToTalkTalking

  const pointerActiveRef = useRef(false)
  const pointerCleanupRef = useRef<(() => void) | null>(null)

  useEffect(() => {
    return () => {
      pointerCleanupRef.current?.()
      pointerCleanupRef.current = null
      if (pointerActiveRef.current) {
        pointerActiveRef.current = false
        stopPushToTalkPointer(true)
      }
    }
  }, [])

  const deviceIcons = useDeviceIcons(kind)
  const cannotUseDevice = useCannotUseDevice(kind)
  const deviceMissing = useDeviceMissing(kind)
  const deviceInUse = useDeviceInUse(kind)
  const explainDeviceInUse = deviceInUse && context === 'room'
  const { status: silentMicStatus } = useSnapshot(silentMicStore)
  const silentMicWarning =
    kind === 'audioinput' &&
    silentMicStatus === 'silent' &&
    !cannotUseDevice &&
    !deviceMissing &&
    !deviceInUse
  const deviceShortcut = useDeviceShortcut(kind)
  const announce = useScreenReaderAnnounce()

  const isRequestingPermission = useRef(false)
  const [alertError, setAlertError] = useState<MediaDeviceFailure | null>(null)

  const mediaPath = context === 'join' ? 'join_preview' : 'room'

  const onPress = async () => {
    if (!enabled && deviceMissing) {
      setAlertError(MediaDeviceFailure.NotFound)
      return
    }
    if (!cannotUseDevice && !deviceInUse) {
      if (isPushToTalkMode) return
      toggle()
      return
    }
    if (isRequestingPermission.current) return
    isRequestingPermission.current = true
    try {
      const selectedDeviceId = cannotUseDevice
        ? undefined
        : kind === 'videoinput'
          ? userChoicesStore.videoDeviceId
          : userChoicesStore.audioDeviceId
      const acquired = await requestDevicePermission(
        kind,
        mediaPath,
        selectedDeviceId || undefined
      )
      if (acquired) {
        toggle()
      } else if (cannotUseDevice) {
        openPermissionsDialog(kind)
      } else if (explainDeviceInUse) {
        setAlertError(MediaDeviceFailure.DeviceInUse)
      }
    } finally {
      isRequestingPermission.current = false
    }
  }

  const handlePointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!isPushToTalkMode || isDisabled) return
    if (event.pointerType === 'mouse' && event.button !== 0) return
    if (deviceMissing || cannotUseDevice || deviceInUse) return

    pointerActiveRef.current = true
    startPushToTalkPointer()

    const ownerWin = event.currentTarget.ownerDocument.defaultView ?? window
    const finishPointerHold = () => {
      if (!pointerActiveRef.current) return
      pointerActiveRef.current = false
      pointerCleanupRef.current?.()
      pointerCleanupRef.current = null
      stopPushToTalkPointer()
    }

    ownerWin.addEventListener('pointerup', finishPointerHold)
    ownerWin.addEventListener('pointercancel', finishPointerHold)
    ownerWin.addEventListener('blur', finishPointerHold)
    pointerCleanupRef.current = () => {
      ownerWin.removeEventListener('pointerup', finishPointerHold)
      ownerWin.removeEventListener('pointercancel', finishPointerHold)
      ownerWin.removeEventListener('blur', finishPointerHold)
    }
  }

  useRegisterKeyboardShortcut({
    id: deviceShortcut?.id,
    handler: async () => {
      const nextState = !enabled
      try {
        const enabledAfter = await toggle(nextState)
        if (enabledAfter !== nextState) return

        const message = t(nextState ? 'turnedOn' : 'turnedOff', {
          keyPrefix: `selectDevice.${kind}`,
        })
        announce(message, 'assertive')
      } catch {
        // no announce
      }
    },
    isDisabled: cannotUseDevice || isPushToTalkMode,
  })

  const toggleLabel = useMemo(() => {
    if (isPushToTalkMode) {
      return tRooms('pushToTalk.buttonTooltip', {
        key: formatPushToTalkKeyLabel(pushToTalkKeyCode),
      })
    }
    const label = t(enabled ? 'disable' : 'enable', {
      keyPrefix: `selectDevice.${kind}`,
    })
    return deviceShortcut?.shortcut
      ? appendShortcutLabel(label, deviceShortcut.shortcut)
      : label
  }, [
    enabled,
    kind,
    deviceShortcut,
    isPushToTalkMode,
    pushToTalkKeyCode,
    t,
    tRooms,
  ])

  const Icon =
    isDisabled || !enabled ? deviceIcons.toggleOff : deviceIcons.toggleOn

  const getToggleTooltip = () => {
    if (deviceMissing) return t(`deviceNotFound.${kind}`)
    if (explainDeviceInUse) return t(`deviceInUse.${kind}`)
    if (cannotUseDevice) return t('tooltip', { keyPrefix: 'permissionsButton' })
    return toggleLabel
  }
  const toggleTooltip = getToggleTooltip()
  const toggleVariant = resolveToggleVariant({
    enabled,
    isDisabled,
    isPushToTalkActive,
    cannotUseDevice,
    variant,
    errorVariant,
  })

  return (
    <div style={{ position: 'relative' }} onPointerDown={handlePointerDown}>
      {(cannotUseDevice || deviceMissing) && (
        <PermissionNeededButton
          tooltip={deviceMissing ? t(`deviceNotFound.${kind}`) : undefined}
          onPress={
            deviceMissing
              ? () => setAlertError(MediaDeviceFailure.NotFound)
              : undefined
          }
        />
      )}
      {deviceInUse && (
        <PermissionNeededButton
          tooltip={explainDeviceInUse ? t(`deviceInUse.${kind}`) : null}
          ariaLabel={t(`deviceInUse.${kind}`)}
          onPress={
            explainDeviceInUse
              ? () => setAlertError(MediaDeviceFailure.DeviceInUse)
              : null
          }
        />
      )}
      {silentMicWarning && (
        <PermissionNeededButton
          tooltip={t('tooltip', { keyPrefix: 'silentMic' })}
          onPress={openSilentMicDialog}
        />
      )}
      <ToggleButton
        isSelected={!enabled && !isPushToTalkActive}
        isDisabled={isDisabled}
        variant={toggleVariant}
        shySelected
        onPress={onPress}
        aria-label={toggleLabel}
        tooltip={toggleTooltip}
        {...computedToggleButtonProps}
        {...overrideToggleButtonProps}
      >
        {isPushToTalkActive ? <ActiveSpeakerWrapper /> : <Icon />}
      </ToggleButton>
      <MediaDeviceErrorAlert
        error={alertError}
        kind={kind}
        onClose={() => setAlertError(null)}
      />
    </div>
  )
}

const ActiveSpeakerWrapper = () => {
  const room = useRoomContext()
  const isSpeaking = useIsSpeaking(room.localParticipant)
  return <ActiveSpeaker isSpeaking={isSpeaking} />
}
