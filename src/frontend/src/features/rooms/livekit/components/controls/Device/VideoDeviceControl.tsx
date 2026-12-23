import { useTranslation } from 'react-i18next'
import {
  useMaybeRoomContext,
  useTrackToggle,
  UseTrackToggleProps,
} from '@livekit/components-react'
import { Button, Popover } from '@/primitives'
import { RiArrowUpSLine, RiImageCircleAiFill } from '@remixicon/react'
import { Track } from 'livekit-client'

import { ToggleDevice } from './ToggleDevice'
import { css } from '@/styled-system/css'
import { useCanPublishTrack } from '../../../hooks/useCanPublishTrack'
import { useCannotUseDevice } from '../../../hooks/useCannotUseDevice'
import { PanelId, useSidePanel } from '../../../hooks/useSidePanel'
import { layoutStore } from '@/stores/layout'
import { useEffectsPreload } from '../../../hooks/useEffectsPreload'
import { BackgroundEffectError } from '../../blur/segmentationCheck'
import { BackgroundProcessorFactory, cameraState } from '../../blur'
import Source = Track.Source
import * as React from 'react'
import { SelectDevice } from './SelectDevice'
import { SettingsButton } from './SettingsButton'
import { SettingsDialogExtendedKey } from '@/features/settings/type'
import { TrackSource } from '@livekit/protocol'
import { useSnapshot } from 'valtio'

import {
  saveVideoInputDeviceId,
  saveVideoInputEnabled,
  userChoicesStore,
} from '@/stores/userChoices'

const EffectsButton = ({ onPress }: { onPress: () => void }) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'selectDevice' })
  const { isEffectsOpen, toggleEffects } = useSidePanel()
  const { hoverProps, focusProps } = useEffectsPreload()
  return (
    <Button
      size="sm"
      square
      {...hoverProps}
      {...focusProps}
      tooltip={t('effects')}
      aria-label={t('effects')}
      variant="primaryDark"
      onPress={() => {
        if (!isEffectsOpen) toggleEffects()
        onPress()
      }}
    >
      <RiImageCircleAiFill size={24} />
    </Button>
  )
}

type VideoDeviceControlProps = Omit<
  UseTrackToggleProps<Source.Camera>,
  'source' | 'onChange'
> & {
  hideMenu?: boolean
}

export const VideoDeviceControl = ({
  hideMenu,
  onDeviceError,
  ...props
}: VideoDeviceControlProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'selectDevice' })

  const { videoDeviceId, processorConfig, videoPublishResolution } =
    useSnapshot(userChoicesStore)

  const onChange = React.useCallback(
    (enabled: boolean, isUserInitiated: boolean) =>
      isUserInitiated ? saveVideoInputEnabled(enabled) : null,
    []
  )

  const trackProps = useTrackToggle({
    source: Source.Camera,
    onChange,
    ...props,
  })

  const kind = 'videoinput'
  const cannotUseDevice = useCannotUseDevice(kind)

  const { toggleEffects } = useSidePanel()
  const room = useMaybeRoomContext()
  const toggleWithProcessor = async () => {
    if (!trackProps.enabled && (cameraState.starting || cameraState.pending))
      return
    try {
      if (trackProps.enabled)
        return (await trackProps.toggle(false)) ?? undefined
      cameraState.starting = true
      const options = BackgroundProcessorFactory.cameraOptions(
        processorConfig,
        videoPublishResolution
      )
      if (options) {
        // A face filter can replace the saved background. LiveKit would
        // unmute that track without applying the requested processor.
        const track = trackProps.track?.videoTrack
        if (
          options.processor &&
          track?.isMuted &&
          !(track.getProcessor() instanceof options.processor.constructor)
        )
          await room?.localParticipant.unpublishTrack(track)
        return (await trackProps.toggle(true, options)) ?? undefined
      }
    } catch (error) {
      if (!(error instanceof BackgroundEffectError)) {
        if (!onDeviceError || !(error instanceof Error)) throw error
        onDeviceError(error)
        return
      }
    } finally {
      cameraState.starting = false
    }
    if (layoutStore.activePanelId !== PanelId.EFFECTS) toggleEffects()
    return false
  }

  const selectLabel = t(`settings.${SettingsDialogExtendedKey.VIDEO}`)
  const canPublishTrack = useCanPublishTrack(TrackSource.CAMERA)

  return (
    <div
      className={css({
        display: 'flex',
        gap: '1px',
      })}
    >
      <ToggleDevice
        {...trackProps}
        isDisabled={!canPublishTrack}
        kind={kind}
        toggle={toggleWithProcessor}
        overrideToggleButtonProps={{
          ...(hideMenu
            ? {
                groupPosition: undefined,
              }
            : {}),
        }}
      />
      {!hideMenu && (
        <Popover variant="dark" withArrow={false}>
          <Button
            tooltip={selectLabel}
            aria-label={selectLabel}
            groupPosition="right"
            square
            variant={
              !canPublishTrack || !trackProps.enabled || cannotUseDevice
                ? 'error2'
                : 'primaryDark'
            }
          >
            <RiArrowUpSLine />
          </Button>
          {({ close }) => (
            <div
              className={css({
                maxWidth: '36rem',
                padding: '0.15rem',
                display: 'flex',
                gap: '0.5rem',
              })}
            >
              <div
                style={{
                  flex: '1 1 0',
                  minWidth: 0,
                }}
              >
                <SelectDevice
                  context="room"
                  kind={kind}
                  id={videoDeviceId}
                  onSubmit={saveVideoInputDeviceId}
                />
              </div>
              <EffectsButton onPress={close} />
              <SettingsButton
                settingTab={SettingsDialogExtendedKey.VIDEO}
                onPress={close}
              />
            </div>
          )}
        </Popover>
      )}
    </div>
  )
}
